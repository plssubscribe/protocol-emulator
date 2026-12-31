# SPDX-License-Identifier: Apache-2.0
"""Transmit and independently decode a 10 Mbit/s Ethernet II burst in PinRelay RTL."""
import argparse
from pathlib import Path
import struct

from tools import ethernet
from tools.rig import Rig


def capture(packet):
    """Capture (drive enables, values) at every active edge, including the idle gap."""
    chip = Rig()
    ethernet.load(chip, packet)
    chip.start(15)
    rows = []
    for _ in range(50_000):
        # A digital pad driven now is sampled at the next rising edge.
        chip.tick((chip.out & chip.oe) | (255 & ~chip.oe))
        rows.append((chip.oe, chip.out))
        if chip.status & 0x60:
            raise RuntimeError(f"fault or conflicting drivers at tick {len(rows) - 1}")
        if not chip.status & 128:
            break
    else:
        raise RuntimeError("no release within 50,000 clocks")
    if chip.oe:
        raise RuntimeError("output still driven after transmission")
    return rows


def decode(rows):
    """Decode only UIO0/1. Neither the requested packet nor the serial tap is used."""
    active = [i for i, (oe, _) in enumerate(rows) if oe & 3]
    if not active or len(active) != active[-1] - active[0] + 1 or len(active) % 32:
        raise ValueError("missing, interrupted or partial burst")
    if len(rows) - active[-1] - 1 < 384:
        raise ValueError("short idle interval")
    # UIO0 is positive. 10 -> 01 means a rising transition on UIO0.
    alphabet = {(2, 2, 1, 1): 1, (1, 1, 2, 2): 0}
    wire_bits = []
    for i in active[::4]:
        cell = tuple(out & 3 if (oe & 3) == 3 else 0 for oe, out in rows[i:i+4])
        if cell not in alphabet:
            raise ValueError(f"Manchester error at tick {i}")
        wire_bits.append(alphabet[cell])
    octets = bytes(sum(b << n for n, b in enumerate(wire_bits[i:i+8]))
                   for i in range(0, len(wire_bits), 8))
    if octets[:8] != b"\x55" * 7 + b"\xd5" or not 72 <= len(octets) <= 1526:
        raise ValueError("invalid preamble, delimiter or frame length")
    # Independent MSB-first checker in wire order, including all transmitted FCS bits.
    remainder = 0xFFFFFFFF
    for bit in wire_bits[64:]:
        feedback = bit ^ (remainder >> 31)
        remainder = (remainder << 1) & 0xFFFFFFFF
        if feedback:
            remainder ^= 0x04C11DB7
    if remainder != 0xC704DD7B:
        raise ValueError("CRC residue mismatch")
    return octets[8:]


def write_pcap(path, observed):
    """One Ethernet packet with relative timestamp zero. Omit preamble and FCS."""
    body = observed[:-4]
    header = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
    record = struct.pack("<IIII", 0, 0, len(body), len(body))
    path.write_bytes(header + record + body)


def write_vcd(path, rows):
    """Write observed pin changes with high impedance marked explicitly."""
    pins = ((0, "positive"), (1, "negative"), (6, "serial"), (7, "valid"))
    with path.open("w", encoding="ascii") as f:
        print("$timescale 1 ns $end\n$scope module pinrelay $end", file=f)
        for pin, name in pins:
            print(f"$var wire 1 p{pin} {name} $end", file=f)
        print("$upscope $end\n$enddefinitions $end", file=f)
        previous = {}
        for t, (oe, out) in enumerate(rows):
            values = {i: str(out >> i & 1) if oe >> i & 1 else "z" for i, _ in pins}
            if values != previous:
                print(f"#{25 * t}", file=f)
                for pin, value in values.items():
                    if previous.get(pin) != value:
                        print(f"{value}p{pin}", file=f)
                previous = values
        print(f"#{25 * len(rows)}", file=f)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--hex", help="payload bytes in hex, up to 46 arbitrary bytes")
    source.add_argument("--long", action="store_true", help="use a repeated 1,500-byte payload")
    parser.add_argument("--vcd", type=Path, help="write the four digital wires")
    parser.add_argument("--pcap", type=Path, help="export the observed frame to Wireshark")
    args = parser.parse_args()
    payload = b"PinRelay at ten megabits per second"
    if args.long:
        payload = b"PinRelay" * 187 + b"done"
    elif args.hex is not None:
        payload = bytes.fromhex(args.hex)
    packet = ethernet.frame(payload)
    rows = capture(packet)
    observed = decode(rows)
    if observed != packet:
        raise RuntimeError("decoded bytes differ from the requested frame")
    ticks = sum(bool(oe & 3) for oe, _ in rows)
    print("Lane words", [len(p) for p in ethernet.images(packet)])
    print(f"{len(observed)} frame bytes including FCS, plus seven preamble bytes and SFD")
    print(f"{ticks} driven clocks, {ticks/40:.3f} us at 40 MHz, 10 Mbit/s")
    print(f"FCS on wire {observed[-4:].hex(' ')}. CRC residue and every byte verified.")
    if args.vcd:
        write_vcd(args.vcd, rows)
    if args.pcap:
        write_pcap(args.pcap, observed)


if __name__ == "__main__":
    main()
