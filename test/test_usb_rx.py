"""Supply only wire samples to the actual receiver. The clock slips between edges."""
import unittest
from tools import usb, usb_rx
from tools.rig import Rig


def bits(value, n):
    return [value >> i & 1 for i in range(n)]


def token(pid, field):
    # Independent MSB-first checker. Find the unique suffix with the prescribed
    # final remainder rather than reusing the transmitter or its reflected LFSR.
    for suffix in range(32):
        body = bits(field, 11) + bits(suffix, 5)
        remainder = 31
        for bit in body:
            tap = (remainder >> 4) ^ bit
            remainder = (remainder << 1) & 31
            if tap:
                remainder ^= 5
        if remainder == 12:
            return bits(0x80, 8) + bits(pid, 8) + body
    raise AssertionError("no valid CRC")


def stuff(data):
    stuffed = []
    ones = 0
    for bit in data:
        stuffed.append(bit)
        ones = ones + 1 if bit else 0
        if ones == 6:
            stuffed.append(0)
            ones = 0
    return stuffed


def levels(data, ending=(0, 0, 1)):
    symbol = 1
    line = []
    for bit in data:
        if not bit:
            symbol = 3 - symbol
        line.append(symbol)
    return line + list(ending)


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        self.chip = Rig()
        for lane, words in enumerate(usb_rx.images()):
            self.chip.load(lane, words, timeout=1000)

    def capture(self, symbols, period=2000, phase=0):
        """period in hundredths of one 30 MHz tick. The start phase is fractional."""
        d = self.chip
        # These isolated cases all halt with drained mail and RX FIFOs after
        # read(), so the next start can reuse the same four instruction stores.
        d.start(15)
        def tick(value):
            if d.oe & ~0x14:
                self.fail("unexpected drive on USB inputs or unused pins")
            d.tick((value << 6) | (d.out & d.oe))
        for _ in range(12):
            tick(1)
        for i, value in enumerate(symbols):
            first = (phase + period*i) // 100
            last = (phase + period*(i + 1)) // 100
            for _ in range(last - first):
                tick(value)
        for _ in range(96):
            tick(1)
        self.assertEqual(d.status & 0xE0, 0, "running or faulted after packet")
        self.assertEqual(d.oe, 0)
        return usb_rx.read(d)

    def test_two_chips(self):
        # Two independent RTL instances. Connect only D- and D+ between them.
        tx, rx = Rig(), self.chip
        for lane, words in enumerate(usb.images()):
            tx.load(lane, words, timeout=1000)
        for value in usb.token("IN", 12, 8):
            tx.tx(0, value)
        rx.start(15)
        tx.start(15)
        for _ in range(900):
            wires = (tx.out & tx.oe & 192) | (64 & ~tx.oe)
            rx.tick(wires | (rx.out & rx.oe))
            tx.tick((tx.out & tx.oe) | (64 & ~tx.oe))
            self.assertFalse(rx.oe & 192)
        self.assertFalse(tx.oe or rx.oe)
        self.assertEqual(usb_rx.read(rx), dict(pid="IN", address=12, endpoint=8,
                                                crc5=31, stuffed=1))

    def test_wire_clock_drift(self):
        counts = set()
        for name, pid in (("OUT", 0xE1), ("IN", 0x69), ("SETUP", 0x2D)):
            for field in (0, 1, 63, 254, 509, 1023, 1036, 2047):
                data = token(pid, field)
                stuffed = stuff(data)
                crc = sum(bit << i for i, bit in enumerate(data[27:]))
                for period, phase in ((1960, 0), (1970, 55), (2000, 0),
                                      (2030, 37), (2040, 85)):
                    with self.subTest(name=name, field=field, period=period):
                        result = self.capture(levels(stuffed), period, phase)
                        self.assertEqual(result, dict(pid=name, address=field & 127,
                                                     endpoint=field >> 7, crc5=crc,
                                                     stuffed=len(stuffed) - 32))
                        counts.add(result["stuffed"])
        self.assertTrue({0, 1, 2} <= counts)

    def test_bad_packets(self):
        data = token(0x69, 1036)
        stuffed = stuff(data)
        self.assertEqual(stuffed[-7:], [1] * 6 + [0])
        for damaged, reason in (
            (levels(stuffed[:-1]), "stuffing"),
            (levels(stuffed[:-1] + [1]), "stuffing"),
            (levels(stuff(data[:3] + [1] + data[4:])), "SYNC"),
            (levels(stuff(token(0xE0, 0))), "PID"),
            (levels(stuff(data[:22])), "length"),
            (levels(stuffed + [0]), "length"),
            (levels(stuffed, (0, 1, 1)), "line ending"),
            (levels(stuffed, (0, 0, 0)), "line ending"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                self.capture(damaged)

    def test_every_single_crc_or_field_bit_flip(self):
        valid = token(0x2D, 319)
        for pos in range(16, 32):
            corrupt = valid.copy()
            corrupt[pos] ^= 1
            with self.subTest(bit=pos), self.assertRaisesRegex(ValueError, "CRC5"):
                self.capture(levels(stuff(corrupt)))
