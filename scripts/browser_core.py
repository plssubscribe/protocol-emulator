#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compile PinRelay RTL to a self-contained createCore().tick using WebAssembly."""

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TOP = "tt_um_plssubscribe_pinrelay"
FLOPS = {"$dff", "$sdff", "$sdffe"}
BINARY = {"$add", "$sub", "$and", "$or", "$xor", "$eq", "$ne", "$lt", "$gt", "$ge"}


def netlist(source):
    # Use a fixed temporary filename. No machine paths enter the generated JS.
    script = (f"read_verilog project.v; hierarchy -check -top {TOP}; proc; flatten; "
              "opt; memory_collect; opt_clean; check -assert; write_json rtl.json")
    if importlib.util.find_spec("pyosys"):
        command = [sys.executable, "-c", "import sys; from pyosys import libyosys as ys; "
                   "ys.run_pass(sys.argv[1], ys.Design())", script]
    else:
        command = ["yosys", "-p", script]
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "project.v").write_bytes(source)
        run = subprocess.run(command, cwd=folder, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
        if run.returncode:
            raise SystemExit(run.stdout)
        return json.loads((folder / "rtl.json").read_text())["modules"][TOP]


def require(condition, detail):
    if not condition:
        raise ValueError(f"Unsupported RTL in browser core: {detail}")


def param(cell, name):
    return int(cell["parameters"].get(name, "0"), 2)


# WebAssembly MVP. Operands are expressions in stack order. Restrict generation
# to i32 values, no imports, and one private page for the compact RAMs.
OP = {
    "select": 0x1B, "eqz": 0x45, "eq": 0x46, "ne": 0x47, "lt": 0x49,
    "gt": 0x4B, "ge": 0x4F, "add": 0x6A, "sub": 0x6B,
    "and": 0x71, "or": 0x72, "xor": 0x73, "shl": 0x74, "shr": 0x76,
}


def leb(n, signed=False):
    """LEB128 numbers encode unsigned indices and signed i32 constants."""
    require(signed or n >= 0, "negative index")
    out = bytearray()
    while True:
        byte = n & 127
        n >>= 7
        if n == (-1 if signed and byte & 64 else 0):
            return bytes(out) + bytes([byte])
        out.append(byte | 128)


def num(n):
    return b"\x41" + leb(((n + 2**31) % 2**32) - 2**31, signed=True)


def op(code, *args):
    return b"".join(args) + bytes([OP[code]])


def truncate(expr, width):
    require(1 <= width <= 32, f"{width}-bit operand")
    return expr if width == 32 else op("and", expr, num((1 << width) - 1))


def encoded(data):
    return leb(len(data)) + data


def wasm(body, nlocals, nregs):
    def section(tag, data):
        return bytes([tag]) + encoded(data)

    i32 = b"\x7f"
    func_type = b"\x60\x03" + i32 * 3 + b"\x01" + i32
    register = i32 + b"\x01" + num(0) + b"\x0b"
    function = b"\x01" + leb(nlocals) + i32 + bytes(body) + b"\x0b"
    return (b"\x00asm\x01\x00\x00\x00"
            + section(1, b"\x01" + func_type)          # one function signature
            + section(3, b"\x01\x00")                # tick uses type zero
            + section(5, b"\x01\x01\x01\x01")        # exactly one page
            + section(6, leb(nregs) + register * nregs)
            + section(7, b"\x01\x04tick\x00\x00")    # export function zero
            + section(10, b"\x01" + encoded(function)))


class Compiler:
    """Map each Yosys bit to its owner and keep adjacent bits packed in i32s."""

    def __init__(self, module):
        self.ports = {p: d["bits"] for p, d in module["ports"].items()}
        expected = {"clk": 1, "rst_n": 1, "ena": 1, "ui_in": 8, "uio_in": 8,
                    "uo_out": 8, "uio_out": 8, "uio_oe": 8}
        require({port: len(bits) for port, bits in self.ports.items()} == expected,
                "unexpected package interface")
        self.wires = {}
        self.gates = []
        self.registers = []
        self.memories = {}
        self.body = bytearray()
        self.nlocals = 0
        self.cache = {}
        self.visiting = set()
        require(all("init" not in n["attributes"] for n in module["netnames"].values()),
                "register initializers")
        for index, port in enumerate(("ui_in", "uio_in", "rst_n")):
            self.bind(self.ports[port], b"\x20" + leb(index))  # local.get
        self.bind(self.ports["ena"], num(1))
        offset = 0
        for cell in module["cells"].values():
            kind, c = cell["type"], cell["connections"]
            if kind == "$scopeinfo":
                continue
            if kind in FLOPS:
                require(c["CLK"] == self.ports["clk"] and param(cell, "CLK_POLARITY"),
                        "clock other than posedge clk")
                # The SPI shifter is 40 bits. Divide it at a word boundary.
                for start in range(0, len(c["Q"]), 32):
                    reg = b"\x23" + leb(len(self.registers))  # global.get
                    self.bind(c["Q"][start:start + 32], reg)
                    self.registers.append((reg, cell, start))
                continue
            index = len(self.gates)
            if kind == "$mem_v2":
                self.check_memory(cell)
                self.memories[index] = leb(offset)
                self.bind(c["RD_DATA"], index)
                offset += 4 * param(cell, "SIZE")
            else:
                require("Y" in c and len(c["Y"]) <= 32, kind)
                self.bind(c["Y"], index)
            self.gates.append(cell)
        require(offset <= 65536, "memory larger than one page")

    def check_memory(self, cell):
        c = cell["connections"]
        require(param(cell, "RD_PORTS") == param(cell, "WR_PORTS") == 1
                and param(cell, "SIZE") == 1 << param(cell, "ABITS")
                and param(cell, "OFFSET") == 0 and param(cell, "WIDTH") <= 32
                and set(cell["parameters"]["INIT"]) == {"x"}
                and param(cell, "RD_CLK_ENABLE") == 0 and c["RD_EN"] == ["1"]
                and c["RD_ARST"] == c["RD_SRST"] == ["0"]
                and param(cell, "WR_CLK_ENABLE") == param(cell, "WR_CLK_POLARITY") == 1
                and c["WR_CLK"] == self.ports["clk"] and len(set(c["WR_EN"])) == 1,
                "memory other than async read and one rising-edge whole-word write")

    def bind(self, bits, source):
        for index, bit in enumerate(bits):
            require(isinstance(bit, int) and bit not in self.wires, f"driver for bit {bit}")
            self.wires[bit] = (source, index, len(bits))

    def signal(self, bits):
        """Reassemble little-endian slices, including cross-word concatenations."""
        require(0 < len(bits) <= 32, f"bus width {len(bits)}")
        terms = []
        constant = 0
        pos = 0
        while pos < len(bits):
            bit = bits[pos]
            if isinstance(bit, str):
                require(bit in ("0", "1", "x"), f"literal {bit}")
                # Two-state evaluation, including Yosys don't-care branches.
                if bit == "1":
                    constant |= 1 << pos
                pos += 1
                continue
            source, start, width = self.wires[bit]
            count = 1
            while (pos + count < len(bits) and
                   self.wires.get(bits[pos + count]) == (source, start + count, width)):
                count += 1
            word = self.gate(source) if isinstance(source, int) else source
            if start:
                word = op("shr", word, num(start))
            if count + start < width:
                word = truncate(word, count)
            if pos:
                word = op("shl", word, num(pos))
            terms.append(word)
            pos += count
        if constant or not terms:
            terms.append(num(constant))
        result = terms[0]
        for word in terms[1:]:
            result = op("or", result, word)
        return result

    def save(self, expr):
        # The three input arguments precede temporary locals in the same index space.
        index = leb(3 + self.nlocals)
        self.nlocals += 1
        self.body.extend(expr + b"\x21" + index)  # local.set
        return b"\x20" + index                    # local.get

    def gate(self, index):
        # Recursive demand order emits a straight-line topological evaluation.
        if index not in self.cache:
            require(index not in self.visiting, "combinational feedback")
            self.visiting.add(index)
            cell = self.gates[index]
            if cell["type"] == "$mem_v2":
                addr = self.signal(cell["connections"]["RD_ADDR"])
                expr = op("shl", addr, num(2)) + b"\x28\x02" + self.memories[index]
            else:
                expr = truncate(self.expression(cell), len(cell["connections"]["Y"]))
            self.cache[index] = self.save(expr)
            self.visiting.remove(index)
        return self.cache[index]

    def expression(self, cell):
        kind, c = cell["type"], cell["connections"]
        a = self.signal(c["A"])
        require(not param(cell, "A_SIGNED") or kind == "$neg", f"signed {kind}")
        require(not param(cell, "B_SIGNED") or kind == "$shift", f"signed {kind}")
        if kind == "$mux":
            return op("select", self.signal(c["B"]), a, self.signal(c["S"]))
        if kind == "$pmux":
            # The case decoders are one-hot. Each B slice has the width of A.
            width = len(c["Y"])
            for i, select in enumerate(c["S"]):
                branch = self.signal(c["B"][i * width:(i + 1) * width])
                a = op("select", branch, a, self.signal([select]))
            return a
        if kind == "$neg":
            require(len(c["A"]) == len(c["Y"]), "widening negation")
            return op("sub", num(0), a)
        if kind == "$not":
            return op("xor", a, num(-1))
        if kind == "$logic_not":
            return op("eqz", a)
        if kind == "$reduce_and":
            return op("eq", a, num((1 << len(c["A"])) - 1))
        if kind in ("$reduce_bool", "$reduce_or"):
            return op("ne", a, num(0))
        b = self.signal(c["B"])
        if kind in BINARY:
            return op(kind.removeprefix("$"), a, b)
        if kind in ("$logic_and", "$logic_or"):
            require(len(c["A"]) == len(c["B"]) == 1, "logic operation on bus")
            return op(kind.removeprefix("$logic_"), a, b)
        if kind == "$shiftx":
            require(len(c["B"]) <= 5, "index wider than five bits")
            return op("shr", a, b)
        if kind == "$shift":
            # A signed negative count shifts left in RTLIL. The dynamic pin
            # assignment uses this operator to construct a mask for one bit.
            n = len(c["B"])
            require(param(cell, "B_SIGNED") and 0 < n <= 5, "shift count")
            left = op("shl", a, truncate(op("sub", num(0), b), n))
            return op("select", left, op("shr", a, b), op("and", b, num(1 << (n - 1))))
        raise ValueError(f"Unsupported Yosys cell {kind}")

    def next_state(self, reg, cell, start):
        c = cell["connections"]
        bits = c["D"][start:start + 32]
        expr = self.signal(bits)
        for pin in ("EN", "SRST"):
            if pin not in c:
                continue
            cond = self.signal(c[pin])
            if not param(cell, pin + "_POLARITY"):
                cond = op("eqz", cond)
            if pin == "EN":
                expr = op("select", expr, reg, cond)
            else:
                reset = (param(cell, "SRST_VALUE") >> start) & ((1 << len(bits)) - 1)
                expr = op("select", num(reset), expr, cond)
        return self.save(expr)

    def generate(self):
        new = [self.next_state(*r) for r in self.registers]
        writes = []
        for index, offset in self.memories.items():
            c = self.gates[index]["connections"]
            enable = self.signal(c["WR_EN"][:1])
            addr = op("shl", self.signal(c["WR_ADDR"]), num(2))
            data = self.signal(c["WR_DATA"])
            # if enabled, store a full word at the array base plus address * 4
            writes.append(enable + b"\x04\x40" + addr + data + b"\x36\x02" + offset + b"\x0b")
        # Commit only after evaluating every D, write and asynchronous read.
        self.body.extend(b"".join(writes))
        for index, expr in enumerate(new):
            self.body.extend(expr + b"\x24" + leb(index))  # global.set
        # Verilator observes package outputs *after* the rising edge.
        # Re-evaluate only their combinational fan-in with the new state.
        self.cache.clear()
        out = self.signal(self.ports["uio_out"] + self.ports["uio_oe"] + self.ports["uo_out"])
        self.body.extend(out)
        return wasm(self.body, self.nlocals, len(self.registers))


def javascript(source):
    binary = Compiler(netlist(source)).generate()
    header = ("// SPDX-License-Identifier: Apache-2.0\n"
              "// Generated by scripts/browser_core.py from src/project.v\n"
              f"// RTL SHA-256 {hashlib.sha256(source).hexdigest()}\n")
    js = """function createCore() {
  // Compile once. Registers and RAM are private to each instance.
  if (!createCore.module) {
    const bytes = Uint8Array.from("__BIN__".match(/../g), x => parseInt(x, 16));
    createCore.module = new WebAssembly.Module(bytes);
  }
  const step = new WebAssembly.Instance(createCore.module).exports.tick;
  return { tick(ui, pins, reset_n = 1) { return step(ui & 255, pins & 255, reset_n & 1); } };
}
"""
    return header + js.replace("__BIN__", binary.hex())


def main():
    output = ROOT / "build/core.js"
    output.parent.mkdir(exist_ok=True)
    output.write_text(javascript((ROOT / "src/project.v").read_bytes()))
    print(f"Generated build/core.js ({output.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
