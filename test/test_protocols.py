"""Wire-level tests. No internal signals or instruction decoder are used here."""
import unittest

from tools import asm
from tools.rig import Rig


def bits(value, msb=True):
    return [(value >> i) & 1 for i in (range(7, -1, -1) if msb else range(8))]


def frame(value, period, stop=1):
    for bit in [0, *bits(value, msb=False), stop]:
        yield from [bit] * period


def cycles(d, count, pins=255):
    for _ in range(count):
        d.tick(pins)


class SpiPeer:
    """Target on pins 0..3. Drive on the shifting edge, latch on the sampling edge."""

    def __init__(self, case, mode, half, command, reply):
        self.case = case
        self.idle, self.phase = divmod(mode, 2)
        self.half = half
        self.command, self.reply = bits(command), bits(reply)
        self.samples, self.edges = [], []
        self.select = self.deselect = None
        self.previous = self.idle
        self.miso = 1

    def observe(self, d, t):
        ck, data, _, cs = [(d.out >> i) & 1 for i in range(4)]
        self.case.assertEqual(d.oe & 0xF, 0xB, f"SPI pin directions at {t}")
        if cs:
            self.case.assertEqual(ck, self.idle)
            if self.select is not None and self.deselect is None:
                self.deselect = t
                self.case.assertEqual(len(self.edges), 16)
                self.case.assertEqual(self.samples, self.command, "SPI data mismatch")
                self.case.assertGreater(t, self.edges[-1])
        elif self.select is None:
            self.select = t
            self.case.assertEqual(ck, self.idle)
            if not self.phase:
                self.miso = self.reply[0]
        else:
            self.case.assertIsNone(self.deselect, "extra SPI transaction")
            if ck != self.previous:
                last = self.edges[-1] if self.edges else self.select
                self.case.assertEqual(t - last, self.half, f"SPI edge {len(self.edges)}")
                self.edges.append(t)
                if (ck != self.idle) ^ self.phase:
                    self.case.assertEqual(data, self.previous_data, "MOSI changed on sample")
                    self.samples.append(data)
                elif len(self.samples) < 8:
                    self.miso = self.reply[len(self.samples)]
        self.previous, self.previous_data = ck, data
        return (1 - self.miso) << 2  # Pins driven low by the peer


class I2cPeer:
    """An open-drain target. Its only inputs from the controller are SCL and SDA."""

    def __init__(self, case, hz, write_bytes, *, reply=None, nack=None, stretch=None, base=0):
        self.case, self.base = case, base
        self.low, self.high = {400000: (56, 44), 100000: (208, 192)}[hz]
        self.stretch = stretch or {}
        # The plan is (target owns this bit, level on the wire), MSB first.
        self.plan, self.responses = [], []
        for i, value in enumerate(write_bytes):
            self.plan.extend((False, b) for b in bits(value))
            self.plan.append((True, int(i == nack)))
            self.responses.append(int(i == nack))
            if i == nack:
                break
        if reply is not None and nack is None:
            self.plan.extend((True, b) for b in bits(reply))
            self.plan.append((False, 1))  # The controller must NACK the last byte.
            self.responses.append(reply)
        self.sda = self.scl = 1
        self.pull_data = self.remaining = 0
        self.start = self.stop = self.fall = self.rise = None
        self.count = 0

    def observe(self, d, t):
        """Return the external low drivers. Released wires resolve high."""
        oe = (d.oe >> self.base) & 3
        self.case.assertFalse(oe & (d.out >> self.base), f"push-pull high at {t}")
        stretch = not (oe & 1) and self.remaining > 0
        if stretch:
            self.remaining -= 1
        scl = int(not (oe & 1 or stretch))
        if self.scl and not scl:
            self.case.assertIsNotNone(self.start)
            if self.rise is not None:
                if self.count % 9:
                    self.case.assertEqual(t - self.rise, self.high, f"high after bit {self.count}")
                else:
                    self.case.assertGreaterEqual(t - self.rise, self.high)
            else:
                self.case.assertGreaterEqual(t - self.start, 24 if self.low == 56 else 160)
            self.fall = t
            self.remaining = self.stretch.get(self.count, 0)
        # Both endpoints retain SDA for 300 ns after SCL falls.
        if not scl and t - self.fall == 12:
            self.pull_data = 0
            if self.count < len(self.plan):
                target, level = self.plan[self.count]
                self.pull_data = int(target and not level)
        sda = int(not (oe & 2 or self.pull_data))
        if not scl and t - self.fall < 12:
            self.case.assertEqual(sda, self.sda, "SDA hold time")
        if self.scl and scl and self.sda != sda:
            if not sda:
                self.case.assertIsNone(self.start, "unexpected START")
                self.start = t
            else:
                self.case.assertEqual(self.count, len(self.plan), "premature STOP")
                self.case.assertGreaterEqual(t - self.rise, 24 if self.low == 56 else 160)
                self.stop = t
        if not self.scl and scl:
            self.rise = t
            if self.count < len(self.plan):
                self.case.assertEqual(t - self.fall, self.low + self.stretch.get(self.count, 0),
                                      f"low before bit {self.count}")
                target, expected = self.plan[self.count]
                self.case.assertEqual(sda, expected, f"SDA on bit {self.count}")
                self.case.assertEqual(bool(oe & 2), not target and not expected,
                                      f"SDA direction on bit {self.count}")
                self.case.assertEqual(sda, self.sda, "SDA changed on SCL rising edge")
                self.count += 1
            else:
                self.case.assertEqual(sda, 0, "STOP setup")
        self.scl, self.sda = scl, sda
        return (int(stretch) | self.pull_data << 1) << self.base


class ProtocolTest(unittest.TestCase):
    def check_fifo(self, d, lane, expected):
        events = []
        for value in expected:
            event = d.rx(lane)
            self.assertIsNotNone(event, f"missing byte {value:#04x} on lane {lane}")
            self.assertEqual(event[0], value)
            events.append(event[1])
        self.assertIsNone(d.rx(lane), f"unexpected extra byte on lane {lane}")
        self.assertFalse(d.status & 0x60, "pin conflict or lane fault")
        return events

    def test_uart_tx_and_milestone_cadence(self):
        for baud, period in ((9600, 4167), (115200, 347), (1000000, 40), (None, 434)):
            with self.subTest(baud=baud):
                d = Rig()
                d.load(0, asm.uart_tx(baud) if baud else asm.uart_m1())
                payload = [0x00, 0x55, 0x96, 0xFF] if baud else [0x55] * 4
                if baud:
                    for b in payload:
                        d.tx(0, b)
                d.start(1)
                for _ in range(32):
                    d.tick()
                    if d.oe == 1 and not (d.out & 1):
                        break
                for b in payload:
                    for i, bit in enumerate(frame(b, period)):
                        if d.oe != 1 or (d.out & 1) != bit:
                            self.fail(f"UART {b:#04x}, cycle {i}, expected {bit}, "
                                      f"got out={d.out:#x}, oe={d.oe:#x}")
                        d.tick()
                    if not baud:
                        self.assertEqual(d.out & 1, 1)
                        d.tick()
                if baud:
                    for _ in range(period):
                        self.assertEqual((d.oe, d.out & 1), (1, 1))
                        d.tick()
                self.assertEqual(d.status & 0x60, 0)

    def test_uart_rx_drift_and_framing(self):
        for period in (340, 347, 354):  # Approximately +/- 2% around 115200 baud
            with self.subTest(period=period):
                d = Rig()
                d.load(0, asm.uart_rx())
                d.start(1)
                cycles(d, 40)
                cycles(d, 20, 0xFE)  # False start
                cycles(d, 500)
                for b, stop in ((0xDA, 0), (0x01, 1), (0xA6, 1), (0x00, 1), (0xFF, 1)):
                    for bit in frame(b, period, stop):
                        d.tick(0xFE | bit)
                        self.assertEqual(d.oe, 0)
                    if not stop:
                        cycles(d, 2 * period)
                cycles(d, 40)
                stamps = self.check_fifo(d, 0, [0x01, 0xA6, 0x00, 0xFF])
                self.assertEqual([(b - a) % 65536 for a, b in zip(stamps, stamps[1:])],
                                 [period * 10] * 3)

    def test_spi_modes(self):
        for mode in range(4):
            for half in (5, 8, 15, 256):
                with self.subTest(mode=mode, half=half):
                    d = Rig()
                    peer = SpiPeer(self, mode, half, 0x65, 0xB4)
                    d.load(0, asm.spi(mode=mode, half=half))
                    d.tx(0, 0x65)
                    d.start(1)
                    d.tick()
                    for t in range(24 * half):
                        low = peer.observe(d, t)
                        d.tick((d.out | ~d.oe) & ~low & 255)
                    self.assertIsNotNone(peer.deselect, "CS never released")
                    self.check_fifo(d, 0, [0xB4])

    def test_i2c_pullups_stretch_and_nack(self):
        for hz in (100000, 400000):
            for read, nack in ((False, None), (False, 0), (False, 1), (True, None), (True, 0)):
                with self.subTest(hz=hz, read=read, nack=nack):
                    d = Rig()
                    data = [0xA1] if read else [0xA0, 0x93]
                    peer = I2cPeer(self, hz, data, reply=0x65 if read else None, nack=nack,
                                   stretch={2: 117, 8: 31, 11: 76})
                    d.load(0, asm.i2c_read(hz) if read else asm.i2c_write(hz))
                    for value in data:
                        d.tx(0, value)
                    d.start(1)
                    for t in range(26 * (40_000_000 // hz) + 500):
                        self.assertFalse(d.oe & 0xFC)
                        low = peer.observe(d, t)
                        d.tick((d.out | ~d.oe) & ~low & 255)
                    self.assertIsNotNone(peer.stop, "no STOP observed")
                    self.assertEqual(d.oe, 0)
                    self.check_fifo(d, 0, peer.responses)

    def test_four_lanes_one_start(self):
        """SPI, passive CS timing, stretched I2C and UART share one timeline."""
        d = Rig()
        spi = SpiPeer(self, 3, 12, 0x36, 0xD4)
        i2c = I2cPeer(self, 400000, [0x52, 0x13], stretch={1: 111}, base=4)
        d.load(0, asm.spi(mode=3, half=12))
        # Lane 1 sees pin 3 as local 1. Timestamp CS assertion and deassertion.
        d.load(1, [0x3009, 0x3001, 0x81A0, 0x3009, 0x81A1, 0])
        d.load(2, asm.i2c_write())
        d.load(3, asm.uart_rx())
        d.tx(0, 0x36)
        d.tx(2, 0x52)
        d.tx(2, 0x13)
        d.start(15)
        d.tick()
        uart = [1] * 32 + list(frame(0xE2, 347)) + [1] * 64
        for t, bit in enumerate(uart):
            self.assertFalse(d.status & 0x60, f"conflict or fault at {t}")
            self.assertFalse(d.oe & 0xC0)
            low = spi.observe(d, t) | i2c.observe(d, t) | ((1 - bit) << 6)
            d.tick((d.out | ~d.oe) & ~low & 255)
        self.assertIsNotNone(i2c.stop)
        self.assertIsNotNone(spi.deselect)
        self.assertEqual(d.status & 0x1E, 0x1E)
        self.check_fifo(d, 0, [0xD4])
        a, b = self.check_fifo(d, 1, [0xA0, 0xA1])
        self.assertEqual((b - a) % 65536, spi.deselect - spi.select)
        self.check_fifo(d, 2, i2c.responses)
        self.check_fifo(d, 3, [0xE2])

    def test_spi_target(self):
        d = Rig()
        d.load(0, asm.spi_target())
        d.tx(0, 0xAD)
        d.start(1)
        cycles(d, 24, 8)
        self.assertEqual(d.oe, 0)
        for mosi, miso in zip(bits(0x61), bits(0xAD)):
            cycles(d, 8, mosi << 1)
            for _ in range(8):
                self.assertEqual((d.oe, d.out & 4), (4, miso << 2))
                d.tick(mosi << 1 | 1)
        cycles(d, 8, 0)
        cycles(d, 16, 8)
        self.assertEqual(d.oe, 0)
        self.check_fifo(d, 0, [0x61])

    def test_uart_relay(self):
        """Forward accepted bytes from lane 3 into lane 0, no host transfers."""
        d = Rig()
        d.load(3, asm.uart_rx(relay=True))
        d.load(0, asm.uart_tx(relay=True))
        d.start(9)
        cycles(d, 24)
        stream = list(frame(0xAA, 347)) + list(frame(0x37, 347))
        # Two input flops + 9.5 bits to STOP + SEND, RECV, SETX, start.
        latency = 2 + 9 * 347 + 173 + 4
        for t, bit in enumerate(stream + [1] * (latency + 80)):
            d.tick(0xBF | bit << 6)
            self.assertEqual(d.oe, 1)
            expected = stream[t - latency] if latency <= t < latency + len(stream) else 1
            self.assertEqual(d.out & 1, expected, f"relay at cycle {t}")
        self.assertEqual(d.status & 0x7E, 0)

    def test_match_trigger(self):
        d = Rig()
        d.load(3, asm.uart_rx(relay=True, match=0x5A))
        d.load(0, asm.pulse(delay=16, width=8))
        d.start(9)
        cycles(d, 24)
        for value in (0xDA, 0x5A, 0x58, 0x5A):
            active = []
            for t, bit in enumerate(frame(value, 347)):
                d.tick(0xBF | bit << 6)
                self.assertEqual(d.oe, 1)
                if d.out & 1:
                    active.append(t)
            # STOP observed at t=3298, then three match ops, SEND, RECV and delay.
            self.assertEqual(active, list(range(3319, 3327)) if value == 0x5A else [])
        a, b = self.check_fifo(d, 0, [0x5A, 0x5A])
        self.assertEqual((b - a) % 65536, 2 * 3470)

    def test_ws2812_pixel(self):
        d = Rig()
        d.load(0, asm.ws2812())
        d.start(1)
        for _ in range(12500):
            d.tick()
            if d.out & 1:
                break
        for i, bit in enumerate(bits(0x12) + bits(0x34) + bits(0x56)):
            for offset in range(50):
                high = offset < (25 if bit else 12)
                self.assertEqual((d.oe, d.out & 1), (1, high), f"pixel bit {i} tick {offset}")
                d.tick()
        for _ in range(12000 - 25):
            self.assertEqual((d.oe, d.out & 1), (1, 0))
            d.tick()
        self.assertEqual(d.status & 0x60, 0)

    def test_bridge_with_full_trace_fifo(self):
        """Trace four replies, then keep translating despite the full trace FIFO."""
        d = Rig()
        for lane, image in enumerate(asm.bridge()):
            d.load(lane, image)
        d.start(15)
        cycles(d, 24)
        commands = [0x05, 0x7C, 0x80, 0xB9, 0x01, 0x33]
        replies = [0xF5, 0x00, 0x9C, 0x13, 0xEA, 0x41]
        peers = [SpiPeer(self, 0, 8, x, y) for x, y in zip(commands, replies)]
        sent = [v for x in commands for v in frame(x, 347)]
        expected = [v for y in replies for v in frame(y, 347)]
        i = 0
        # First CS observed at tick 3303. 17 half-periods later it rises.
        # SEND, RECV, TX2RX, SEND, RECV and SETX precede the reply start.
        latency = 3303 + 17 * 8 + 6
        for t, bit in enumerate(sent + [1] * (latency + 80)):
            peer = peers[i]
            low = peer.observe(d, t) | ((1 - bit) << 6)
            if peer.deselect is not None and i < len(peers) - 1:
                i += 1
            d.tick((d.out | ~d.oe) & ~low & 255)
            self.assertEqual(d.oe, 0x1B)
            wire = expected[t - latency] if latency <= t < latency + len(expected) else 1
            self.assertEqual(d.out >> 4 & 1, wire, f"reply at tick {t}")
        self.assertEqual([p.select for p in peers], [3303 + 3470 * n for n in range(6)])
        self.assertIsNotNone(peers[-1].deselect)
        self.assertEqual(d.status & 0x7E, 4)
        stamps = self.check_fifo(d, 1, replies[:4])
        self.assertEqual([(b - a) % 65536 for a, b in zip(stamps, stamps[1:])], [3470] * 3)

    def test_all_uart_bytes_on_a_wire(self):
        """Loop UIO0 to UIO6 one tick later. Check TX independently of RX."""
        d = Rig()
        d.load(0, asm.uart_tx(1000000))
        d.load(3, asm.uart_rx(1000000))
        for base in range(0, 256, 4):
            payload = range(base, base + 4)
            for value in payload:
                d.tx(0, value)
            d.start(9)
            cycles(d, 3)  # Idle, PULL, SETX
            for value in payload:
                for bit in frame(value, 40):
                    d.tick(0xBF | (d.out & 1) << 6)
                    self.assertEqual(d.oe, 1)
                    self.assertEqual(d.out & 1, bit, f"TX {value:#04x}")
            d.stop(9)
            stamps = self.check_fifo(d, 3, payload)
            self.assertEqual([(b - a) % 65536 for a, b in zip(stamps, stamps[1:])], [400] * 3)

    def test_hot_reload_does_not_move_uart_edges(self):
        """Observe UIO0 every cycle, including during control-port transactions."""
        cadence = list(frame(0x55, 434)) + [1]
        case = self

        class WatchedRig(Rig):
            elapsed = None

            def raw(self, ui, rst_n=1):
                super().raw(ui, rst_n)
                if self.elapsed is not None:
                    case.assertEqual(self.oe & 1, 1)
                    case.assertEqual(self.out & 1, cadence[self.elapsed % len(cadence)])
                    case.assertFalse(self.status & 0x60)
                    self.elapsed += 1

        d = WatchedRig()
        d.load(0, asm.uart_m1())
        d.start(1)
        cycles(d, 3)
        d.elapsed = 0
        d.load(1, asm.spi())
        d.tx(1, 0xC2)
        d.start(2)
        cycles(d, 200)  # MISO pulled high
        self.check_fifo(d, 1, [0xFF])
        d.load(1, asm.ws2812())  # Wipe an active lane, reload, restart
        d.start(2)
        cycles(d, 13000)
        d.stop(2)
        self.assertGreater(d.elapsed, 6 * len(cadence))

    def test_negative_controls(self):
        """One-bit firmware mutations must fail for the expected wire-level reason."""
        for bit, reason in ((4, "SPI edge 0"), (2, "SPI data mismatch"), (3, "push-pull high")):
            with self.subTest(reason=reason):
                d = Rig()
                if bit == 3:
                    peer = I2cPeer(self, 400000, [0xA0])
                    image, byte, word = asm.i2c_write(), 0xA0, 0x92BD  # OUT open-drain
                else:
                    peer = SpiPeer(self, 0, 8, 0x65, 0xB4)
                    image, byte, word = asm.spi(), 0x65, 0x9055  # OUT MSB first, +5 ticks
                image[image.index(word)] ^= 1 << bit
                d.load(0, image)
                d.tx(0, byte)
                d.start(1)
                d.tick()
                with self.assertRaisesRegex(AssertionError, reason):
                    for t in range(1200):
                        low = peer.observe(d, t)
                        d.tick((d.out | ~d.oe) & ~low & 255)
