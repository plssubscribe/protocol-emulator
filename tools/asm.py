# SPDX-License-Identifier: Apache-2.0
"""PinRelay assembler. Run python -m tools.asm --help from the repository root."""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import NamedTuple

CLOCK = 40_000_000
DEPTH = 32


class Statement(NamedTuple):
    line: int
    op: str
    args: tuple[str, ...]


def _parse(source: str) -> tuple[dict[str, int], list[Statement]]:
    labels, code = {}, []
    for line, text in enumerate(source.splitlines(), 1):
        text = re.split("[#;]", text, 1)[0].strip()
        if not text:
            continue
        if ":" in text:
            name, text = (part.strip() for part in text.split(":", 1))
            if not re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name):
                raise ValueError(f"line {line}: invalid label {name!r}")
            if name in labels:
                raise ValueError(f"line {line}: duplicate label {name!r}")
            labels[name] = len(code)
        if text:
            if len(code) == DEPTH:
                raise ValueError(f"line {line}: program exceeds {DEPTH} words")
            if re.search(r",\s*(,|$)", text):
                raise ValueError(f"line {line}: missing operand")
            op, *args = text.replace(",", " ").split()
            code.append(Statement(line, op.lower(), tuple(args)))
    if not code:
        raise ValueError("empty program")
    return labels, code


_CONDITIONS = (
    "p0", "p1", "p2", "p3", "trigger", "txready", "rxspace", "mail",
    "tx0", "tx7", "rx0", "rx7", "rxzero", "txzero", "xzero", "always",
)
_SIMPLE = {
    "halt": 0x0000, "pull": 0x7000, "push": 0x8000, "send": 0xB000,
    "recv": 0xC000, "tx2rx": 0xE000, "rx2tx": 0xE100,
    "time_lo": 0xE600, "time_hi": 0xE700,
}
_IMMEDIATE = {
    "setx": 0x5000, "ldi": 0xD000, "xor_rx": 0xE200, "xor_tx": 0xE300,
    "ldrx": 0xE400, "add_rx": 0xE500,
}


def _encode(stmt: Statement, labels: dict[str, int], size: int) -> int:
    """Encode exactly one word. Unused bits must stay zero."""
    _, op, args = stmt

    def count(*valid: int):
        if len(args) not in valid:
            raise ValueError(f"{op} expects {' or '.join(map(str, valid))} operands")

    def num(i: int, maximum: int, minimum=0, aliases=()) -> int:
        arg = args[i]
        try:
            n = aliases.index(arg.lower()) if arg.lower() in aliases else int(arg, 0)
        except ValueError:
            raise ValueError(f"invalid {op} operand {arg!r}") from None
        if not minimum <= n <= maximum:
            raise ValueError(f"{arg} outside [{minimum}, {maximum}]")
        return n

    def extra(i, maximum=255):
        return num(i, maximum) if len(args) > i else 0

    def target(i):
        addr = labels.get(args[i])
        if addr is None:
            addr = num(i, DEPTH - 1)
        if addr >= size:
            raise ValueError(f"branch outside program to word {addr}")
        return addr

    if op in ("push", "send") and args:
        count(1)
        return _SIMPLE[op] | 0x100 | num(0, 255)
    if op in _SIMPLE:
        count(0)
        return _SIMPLE[op]
    if op in _IMMEDIATE:
        count(1)
        return _IMMEDIATE[op] | num(0, 255)
    if op == "drive":
        count(2, 3)
        return 0x1000 | extra(2, 15) << 8 | num(0, 15) << 4 | num(1, 15)
    if op == "delay":
        count(1)
        return 0x2000 | (num(0, 4096, 1) - 1)
    if op == "wait":
        count(2, 3)
        return 0x3000 | extra(2) << 4 | num(1, 1) << 3 | num(0, 7, aliases=_CONDITIONS[:8])
    if op in ("br", "brn"):
        count(2)
        return 0x4000 | int(op == "brn") << 9 | num(0, 15, aliases=_CONDITIONS) << 5 | target(1)
    if op in ("jmp", "loop"):
        count(1)
        return (0x41E0 if op == "jmp" else 0x6000) | target(0)
    if op in ("out", "in"):
        sending = op == "out"
        count(3, 4) if sending else count(2, 3)
        opcode = 0x9000 if sending else 0xA000
        order = num(1, 1, aliases=("lsb", "msb"))
        od = num(2, 1, aliases=("pp", "od")) if sending else 0
        return opcode | extra(3 if sending else 2) << 4 | od << 3 | order << 2 | num(0, 3)
    if op == "set":
        count(3, 4)
        return 0xE800 | extra(3, 15) << 4 | num(1, 1) << 3 | num(2, 1) << 2 | num(0, 3)
    raise ValueError(f"unknown instruction {op!r}")


def assemble(source: str) -> list[int]:
    """Two passes resolve labels, then produce unpadded words or a line-numbered error."""
    labels, code = _parse(source)
    result = []
    for stmt in code:
        try:
            result.append(_encode(stmt, labels, len(code)))
        except ValueError as exc:
            raise ValueError(f"line {stmt.line}: {exc}") from exc
    return result


def _delay(ticks: int) -> str:
    """Split long idle times at the ISA limit without introducing extra ticks."""
    if not isinstance(ticks, int) or not 0 <= ticks <= DEPTH * 4096:
        raise ValueError("invalid delay budget")
    return "\n".join(f"delay {min(4096, ticks - i)}" for i in range(0, ticks, 4096))


def _period(baud: int) -> int:
    if not isinstance(baud, int) or baud <= 0:
        raise ValueError("baud must be a positive integer")
    ticks = round(CLOCK / baud)
    if ticks < 16:
        raise ValueError("UART needs at least 16 clocks per bit")
    return ticks


def _serial_tx(ticks: int, load: str, gap=0) -> list[int]:
    # First bit has no LOOP. The stop bit pays for JMP, the load, and SETX.
    return assemble(f"""
        drive 1 1
next:   {load}
        setx 7
        drive 1 0
        {_delay(ticks - 1)}
data:   out 0 lsb pp
        {_delay(ticks - 2)}
        loop data
        drive 1 1
        {_delay(ticks - 4 + gap)}
        jmp next
    """)


def uart_tx(baud=115200, relay=False) -> list[int]:
    """Transmit 8N1 frames, P0, from the TX FIFO or the preceding lane."""
    return _serial_tx(_period(baud), "recv" if relay else "pull")


def uart_m1() -> list[int]:
    """The original test pattern in clock cycles. For 115200 baud clock at 50 MHz."""
    return _serial_tx(434, "ldi 0x55", gap=1)


def uart_rx(baud=115200, relay=False, match=None) -> list[int]:
    """Receive 8N1 on P0. Discard false starts, bad stops and optional mismatches."""
    ticks = _period(baud)
    check = ""
    if match is not None:
        if not isinstance(match, int) or not 0 <= match <= 255:
            raise ValueError("match must be a byte")
        check = f"xor_rx {match}\nbrn rxzero arm\nxor_rx {match}"
    return assemble(f"""
arm:    wait p0 1
        wait p0 0
        {_delay(ticks // 2 - 1)}
        br p0 arm
        setx 7
        {_delay(ticks - 2)}
data:   in 0 lsb
        {_delay(ticks - 2)}
        loop data
        brn p0 arm
        {check}
        {"send" if relay else "push"}
        jmp arm
    """)


def pulse(delay=16, width=8) -> list[int]:
    """Raise P0 a fixed delay after RECV, then record the token on the host."""
    if delay < 1 or width < 1:
        raise ValueError("pulse delay and width must both be positive")
    return assemble(f"""
        drive 1 0
arm:    recv
        {_delay(delay - 1)}
        drive 1 1
        {_delay(width - 1)}
        drive 1 0
        tx2rx
        push
        jmp arm
    """)


def spi(mode=0, half=8, relay=False) -> list[int]:
    """Controller, one CSn interval per byte. P0..3 = SCLK, MOSI, MISO, CSn."""
    if not isinstance(mode, int) or mode not in range(4):
        raise ValueError("SPI mode must be 0..3")
    if not isinstance(half, int) or not 5 <= half <= 256:
        raise ValueError("SPI half period must be 5..256 clocks")
    idle, phase = divmod(mode, 2)
    # IN executes three ticks after the sampling edge. With the two input
    # synchronizers it observes the pin on the first rising tick after that edge.
    if phase == 0:
        body = f"""
        set 3 1 0 1
data:   out 1 msb pp {half - 3}
        set 0 1 {1-idle} 2
        in 2 msb {half - 4}
        set 0 1 {idle}
        loop data
        delay {half - 2}
        """
    else:
        body = f"""
        set 3 1 0
        delay {half - 1}
data:   set 0 1 {1-idle}
        out 1 msb pp {half - 2}
        set 0 1 {idle} 2
        in 2 msb {half - 5}
        loop data
        """
    return assemble(f"""
        drive 0xb {8 | idle}
next:   {"recv" if relay else "pull"}
        setx 7
        {body}
        set 3 1 1
        {"send" if relay else "push"}
        delay {half}
        jmp next
    """)


def spi_target() -> list[int]:
    """Mode 0 peer. Preload TX before CSn falls and supply exactly eight clocks."""
    return assemble("""
arm:    wait p3 1
        pull
        setx 7
        wait p3 0
data:   out 2 msb pp
        wait p0 1
        in 1 msb
        wait p0 0
        loop data
        set 2 0 0
        push
        jmp arm
    """)


def _i2c(hz, reading):
    # Every clock release has a WAIT. A zero-rise-time bus takes three ticks
    # from that release to observing a synchronized high. Stretching automatically
    # extends only the low interval. Hold SDA for 12 ticks after falling SCL.
    if hz not in (100_000, 400_000):
        raise ValueError("supported I2C clocks are 100000 and 400000 Hz")
    low, high = (208, 192) if hz == 100_000 else (56, 44)

    # Read fits in 32 words by using one shared cell for the ADDRESS ACK,
    # eight data clocks and the controller NACK. After eight MSB-first shifts
    # TX is zero. LDI marks the transition from address to data. RX starts at 0.
    if reading:
        response = f"""
        br txzero ack
        br xzero stop
        in 1 msb
        loop response
ack:    in 1 msb
        br rx0 stop
        push
        ldi 1
        setx 8
        jmp response
stop:   delay 2
        """
        ack_extra = high - 8
    else:
        response = """
        in 1 msb
        push
        br rx0 stop
        brn txready stop
        pull
        setx 7
        jmp data
stop:
        """
        ack_extra = high - 7

    return assemble(f"""
        pull
        setx 7
        drive 2 0
        delay {high - 1}
data:   set 0 1 0 11
        out 1 msb od {low - 13}
        set 0 0 0
        wait p0 1 {high - 5}
        loop data
response:
        set 0 1 0 11
        drive 1 0
        delay {low - 13}
        drive 0 0
        wait p0 1 {ack_extra}
        {response}
        set 0 1 0 11
        drive 3 0
        delay {low - 13}
        drive 2 0
        wait p0 1 {high - 4}
        {"push" if reading else ""}
        halt
    """)


def i2c_write(hz=400000) -> list[int]:
    """Preload address<<1 and 0..3 payload bytes. Stops on NACK or TX empty."""
    return _i2c(hz, False)


def i2c_read(hz=400000) -> list[int]:
    """Preload address<<1|1. Return status and, on ACK, one byte. NACK then STOP."""
    return _i2c(hz, True)


def ws2812(green=0x12, red=0x34, blue=0x56) -> list[int]:
    """One repeating GRB pixel, locally sourced so that host stalls cannot split a bit."""
    # Pulse begins high, then TX determines the middle level, then always low.
    # Byte transitions pay the next LDI and SETX from the low tail.
    code = ["drive 1 0", "reset:", _delay(12_000)]
    for i, byte in enumerate((green, red, blue)):
        if not isinstance(byte, int) or not 0 <= byte <= 255:
            raise ValueError("each pixel component must be a byte")
        code.append(f"""
            ldi {byte}
            setx 7
            jmp bit{i}
tail{i}:     delay 3
bit{i}:     drive 1 1 11
            out 0 msb pp 12
            drive 1 0
            delay 20
            loop tail{i}
        """)
    code.append("jmp reset")
    return assemble("\n".join(code))


def tap() -> list[int]:
    """Forward every token, retaining a timestamped copy if the host has space."""
    return assemble("""
next:   recv
        tx2rx
        send
        brn rxspace next
        push
        jmp next
    """)


def bridge(baud=115200, mode=0, half=8) -> list[list[int]]:
    """One UART command initiates one SPI exchange and returns its response on UART."""
    return [
        spi(mode, half, relay=True), tap(),
        uart_tx(baud, relay=True), uart_rx(baud, relay=True),
    ]


def _decode(w: int) -> str:
    op, byte, pin = w >> 12, w & 255, w & 3
    for name, value in _SIMPLE.items():
        if w == value:
            return name
    for name, value in _IMMEDIATE.items():
        if w & 0xFF00 == value:
            return f"{name} 0x{byte:02x}"
    extra = (w >> 4) & 255
    if op == 1:
        return f"drive {extra & 15} {w & 15} {w >> 8 & 15}"
    if op == 2:
        return f"delay {(w & 4095) + 1}"
    if op == 3:
        return f"wait {_CONDITIONS[w & 7]} {w >> 3 & 1} {extra}"
    if op == 4:
        cond = _CONDITIONS[w >> 5 & 15]
        if cond == "always" and not w & 0x200:
            return f"jmp {w & 31}"
        return f"{'brn' if w & 0x200 else 'br'} {cond} {w & 31}"
    if op == 6:
        return f"loop {w & 31}"
    if op in (8, 11):
        return f"{'send' if op == 11 else 'push'} 0x{byte:02x}"
    order = "msb" if w & 4 else "lsb"
    if op == 9:
        return f"out {pin} {order} {'od' if w & 8 else 'pp'} {extra}"
    if op == 10:
        return f"in {pin} {order} {extra}"
    if w >> 8 == 0xE8:
        return f"set {pin} {w >> 3 & 1} {w >> 2 & 1} {extra & 15}"
    raise ValueError(f"unrecognized word 0x{w:04x}")


def listing(words: list[int]) -> str:
    """Canonical assembly, with word addresses and hex codes in comments."""
    text = "\n".join(f"{_decode(w):<25} # {i:02d}  {w:04x}" for i, w in enumerate(words))
    if words != assemble(text):
        raise ValueError("noncanonical encoding")
    return text


PROGRAMS = {
    fn.__name__: fn for fn in (
        uart_tx, uart_rx, uart_m1, spi, spi_target, i2c_write, i2c_read,
        ws2812, pulse, tap,
    )
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", help="source file or " + ", ".join(PROGRAMS))
    parser.add_argument("args", nargs="*", metavar="NAME=VALUE",
                        help="integer parameters of a built-in program, e.g. mode=3 half=8")
    parser.add_argument("--format", choices=["hex", "asm", "bin"], default="hex",
                        help="one hex word per line, annotated assembly, or big-endian words")
    parser.add_argument("-o", "--output", type=Path)
    ns = parser.parse_args()
    try:
        if ns.program in PROGRAMS:
            kwargs = {}
            for pair in ns.args:
                name, value = pair.split("=", 1)
                if name in kwargs:
                    parser.error(f"duplicate parameter {name}")
                kwargs[name] = int(value, 0)
                if name == "relay" and kwargs[name] not in (0, 1):
                    parser.error("relay must be 0 or 1")
            words = PROGRAMS[ns.program](**kwargs)
        else:
            if ns.args:
                parser.error("source files take no parameters")
            words = assemble(Path(ns.program).read_text(encoding="utf-8"))
        if ns.format == "bin":
            if not ns.output:
                parser.error("binary output requires -o FILE")
            ns.output.write_bytes(b"".join(w.to_bytes(2, "big") for w in words))
        else:
            text = listing(words) if ns.format == "asm" else "\n".join(f"{w:04x}" for w in words)
            if ns.output:
                ns.output.write_text(text + "\n", encoding="utf-8")
            else:
                print(text)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
