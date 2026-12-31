# SPDX-License-Identifier: Apache-2.0
"""Compile one Ethernet II frame for a 40 MHz PinRelay. No host service in flight."""
from binascii import crc32

from tools.asm import assemble


def frame(payload: bytes, dst: bytes = bytes.fromhex("020000000002"),
          src: bytes = bytes.fromhex("020000000001"), ethertype: int = 0x88B5) -> bytes:
    """Return destination through FCS. Firmware supplies preamble and SFD separately."""
    if any(not isinstance(addr, bytes) or len(addr) != 6 for addr in (dst, src)):
        raise ValueError("use six-byte MAC addresses")
    if src[0] & 1 or src == bytes(6):
        raise ValueError("source must be an individual, nonzero address")
    if type(ethertype) is not int or not 0x600 <= ethertype <= 0xFFFF:
        raise ValueError("use an Ethernet II type in 0x0600..0xffff")
    if not isinstance(payload, bytes) or len(payload) > 1500:
        raise ValueError("payload must be bytes of length 0..1500")
    body = dst + src + ethertype.to_bytes(2, "big") + payload.ljust(46, b"\0")
    return body + crc32(body).to_bytes(4, "little")


def _blocks(data: bytes):
    """Emit indivisible groups of SEND words, compressing long frames with LOOP."""
    i = 0
    while i < len(data):
        best, width, repeats = 0, 1, 1
        # Always use literals for a minimum frame. The 58-byte capacity is exact.
        if len(data) > 58:
            for n in range(1, min(16, (len(data) - i) // 2) + 1):
                pattern = data[i:i+n]
                count = 1
                while count < 256 and data.startswith(pattern, i + count*n):
                    count += 1
                saved = (count - 1) * n - 2
                if saved > best:
                    best, width, repeats = saved, n, count
        block = [f"send {b}" for b in data[i:i+width]]
        if repeats > 1:
            block[0] = f"repeat{i}: " + block[0]
            block = [f"setx {repeats - 1}", *block, f"loop repeat{i}"]
        yield block
        i += width * repeats


def _sources(data: bytes):
    # The first 27 SEND words fit beside the five-word forwarding loop.
    # Reserve at least one group for lane 0. No loop crosses a store boundary.
    groups = list(_blocks(data))
    first, rest = [], []
    for i, block in enumerate(groups):
        if not rest and len(first) + len(block) <= 27 and i < len(groups) - 1:
            first.extend(block)
        else:
            rest.extend(block)
    if len(rest) > 31:
        raise ValueError("frame does not fit the two byte-source programs")
    lane0 = assemble("\n".join(rest + ["halt"]))
    lane1 = assemble("\n".join(first) + """
copy:   recv
        tx2rx
        send
        br mail copy
        halt
    """)
    return lane0, lane1


# Lane 2 owns UIO6 (a serial bit) and UIO7 (stream valid). The preamble
# and delimiter are 31 repetitions of 1,0 followed by two ones, LSB first.
def _serializer(first, second):
    return assemble(f"""
        drive 12 0 3
        setx 30
pre:    drive 12 12 3
        drive 12 8 2
        loop pre
        drive 12 12 5
        ldi {first}
        setx 6
a:      out 2 lsb pp 2
        loop a
        out 2 lsb pp 1
        ldi {second}
        setx 6
b:      out 2 lsb pp 2
        loop b
        out 2 lsb pp 1
next:   recv
        setx 6
bit:    out 2 lsb pp 2
        loop bit
        out 2 lsb pp
        br mail next
fcs:    pull
        setx 6
check:  out 2 lsb pp 2
        loop check
        out 2 lsb pp
        br txready fcs
        delay 2
        drive 12 0 7
        halt
    """)


# Lane 3 sees the serial stream at local P0/P1. Its local P2/P3 are UIO0/1.
# Even a control-flow change costs no extra tick: one DRIVE and one BR per half.
MANCHESTER = """
        delay 3
        wait p1 0
        wait p1 1
        push 0x55
        br p0 one
zero:   drive 12 4
        brn p1 last0
low:    drive 12 8
        brn p0 zero
one:    drive 12 8
        br p1 high
last1:  drive 12 4
        jmp gap
high:   drive 12 4
        br p0 one
        drive 12 4
        br p1 low
last0:  drive 12 8 1
gap:    drive 0 0
        delay 383
        push 0xd5
        halt
"""


def images(packet: bytes):
    """Four programs. Also preload packet[-4:] into lane 2's TX FIFO before START."""
    if not isinstance(packet, bytes) or not 64 <= len(packet) <= 1518:
        raise ValueError("expected a 64..1518 byte frame including FCS")
    if crc32(packet[:-4]).to_bytes(4, "little") != packet[-4:]:
        raise ValueError("bad frame check sequence")
    lane0, lane1 = _sources(packet[2:-4])
    return [lane0, lane1, _serializer(packet[0], packet[1]), assemble(MANCHESTER)]


def load(chip, packet: bytes):
    """Install on four idle, clean lanes. A single chip.start(15) launches the burst."""
    programs = images(packet)
    for lane in range(4):
        status = chip.check(lane)
        if any(status[key] for key in ("running", "incoming", "fault", "host_error", "conflict", "rx", "tx")):
            raise RuntimeError("Ethernet needs four idle, drained lanes and a clean status")
    for lane, words in enumerate(programs):
        chip.load(lane, words, timeout=65535)
    for byte in packet[-4:]:
        chip.tx(2, byte)
