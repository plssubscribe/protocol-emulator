"""Echo UART through a simulated SPI wire loopback. Run make fast first."""
import argparse
from pathlib import Path

from tools.asm import bridge
from tools.rig import Rig


PERIOD = 347
LATENCY = 3445
SIGNALS = ("uart_rx", "spi_csn", "spi_sclk", "spi_mosi", "spi_miso", "uart_tx", "trace_pending")


def frame(value):
    for bit in (0, *((value >> i) & 1 for i in range(8)), 1):
        yield from [bit] * PERIOD


def dump_vcd(path, samples):
    """Output delta-compressed signals, time in ns, sampled just after every clock."""
    ids = "abcdefg"
    with path.open("w", encoding="ascii") as f:
        print("$timescale 1 ns $end", file=f)
        print("$scope module pinrelay $end", file=f)
        for tag, name in zip(ids, SIGNALS):
            print(f"$var wire 1 {tag} {name} $end", file=f)
        print("$upscope $end\n$enddefinitions $end", file=f)
        last = [None] * len(SIGNALS)
        for t, row in enumerate(samples):
            if row != last:
                print(f"#{25 * t}", file=f)
                for tag, old, bit in zip(ids, last, row):
                    if old != bit:
                        print(f"{bit}{tag}", file=f)
            last = row
        print(f"#{25 * len(samples)}", file=f)


def trace(data):
    """The DUT is the Verilated chip. Feed MOSI directly back to MISO after each edge."""
    device = Rig()
    for lane, program in enumerate(bridge()):
        device.load(lane, program)
    device.start(0xF)
    for _ in range(16):
        device.tick()

    samples, starts, finish = [], [], []
    stream = [bit for byte in data for bit in frame(byte)]
    rx = [1] * 64 + stream + [1] * (LATENCY + 64)
    expected = [1] * (64 + LATENCY) + stream + [1] * 64
    last_cs = 1
    for t, bit in enumerate(rx):
        mosi = (device.out >> 1) & 1
        device.tick((device.out & 0x1B) | (mosi << 2) | (bit << 6) | 0xA0)
        if device.status & 0x60 or device.oe != 0x1B:
            raise RuntimeError(f"pin directions, collision or fault at tick {t}")
        sclk, mosi, _, cs, tx = ((device.out >> i) & 1 for i in range(5))
        if last_cs != cs:
            (finish if cs else starts).append(t)
        last_cs = cs
        samples.append((bit, cs, sclk, mosi, mosi, tx, device.status >> 2 & 1))
        if tx != expected[t]:
            raise RuntimeError(f"incorrect UART output at tick {t}")

    log = []
    while (item := device.rx(1)) is not None:
        log.append(item)
    if bytes(v for v, _ in log) != data[:4]:
        raise RuntimeError("trace tap recorded the wrong bytes")
    if len(starts) != len(data) or len(finish) != len(data):
        raise RuntimeError("unexpected SPI transaction count")
    print("byte   RX start   CS low   CS high   TX start   tap timestamp")
    for n, value in enumerate(data):
        start = 64 + n * 10 * PERIOD
        stamp = str(log[n][1]) if n < len(log) else "full"
        print(f"0x{value:02x} {start:10} {starts[n]:8} {finish[n]:9} {start + LATENCY:10} {stamp:>15}")
    print(f"Verified {len(data)} bytes. RX to TX latency {LATENCY} clocks ({LATENCY / 40:.3f} us).")
    return samples


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vcd", type=Path, help="waveform to write, e.g. build/bridge.vcd")
    parser.add_argument("--hex", default="4c494e4b", help="hex bytes to echo, default LINK")
    args = parser.parse_args()
    data = bytes.fromhex(args.hex)
    if not 1 <= len(data) <= 64:
        parser.error("please supply 1..64 payload bytes")
    result = trace(data)
    if args.vcd:
        dump_vcd(args.vcd, result)
