"""A virtual cable between two complete Verilated copies of PinRelay.

The two clocks advance on independent schedules. Only two digital wire
levels go from the sender to the listener. No bits or packet boundaries
are communicated to the receiver by the fixture.
"""
import argparse
from tools import usb, usb_rx
from tools.rig import Rig


def run(pid, address, endpoint, ppm=0):
    source, sink = Rig(), Rig()
    for chip, programs in ((source, usb.images()), (sink, usb_rx.images())):
        for i, words in enumerate(programs):
            chip.load(i, words, timeout=1600)
    for byte in usb.token(pid, address, endpoint):
        source.tx(0, byte)
    # J on the idle bus. UIO2 and UIO4 start low on the receiver.
    source.pins = sink.pins = 64
    sink.start(15)
    for _ in range(12):
        sink.tick(64)
    source.start(15)
    # Time in millionths of a nominal tick. Offset the receiver by 0.37
    # clocks so that the nominal run never samples on a transmitter edge.
    st, rt, cable = 0, 370_000, 64
    changes = 0
    while st < 950_000_000 or rt < 950_000_000:
        if st <= rt:
            source.tick(source.out & source.oe | (64 & ~source.oe))
            value = (source.out & 192) if source.oe & 192 else 64
            changes += int(value != cable)
            cable = value
            st += 1_000_000 + ppm
        else:
            sink.tick(cable | (sink.out & sink.oe))
            rt += 1_000_000
    if source.status & 0xE0 or source.oe or sink.oe:
        raise RuntimeError("link failed to release or transmitter faulted")
    result = usb_rx.read(sink)
    if (result["pid"], result["address"], result["endpoint"]) != (pid, address, endpoint):
        raise AssertionError(result)
    if source.rx(1)[0] != result["crc5"]:
        raise AssertionError("transmitted and recovered CRC differ")
    return changes, result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pid", choices=("OUT", "IN", "SETUP"), default="IN")
    p.add_argument("--address", type=int, default=12)
    p.add_argument("--endpoint", type=int, default=8)
    p.add_argument("--ppm", type=int, default=0, help="TX period offset in parts per million")
    args = p.parse_args()
    if not -15000 <= args.ppm <= 15000:
        p.error("choose a TX period offset within ±15000 ppm")
    edges, packet = run(args.pid, args.address, args.endpoint, args.ppm)
    print(f"{edges} bus changes, TX period offset {args.ppm:+d} ppm")
    print("Receiver decoded", packet)
