# SPDX-License-Identifier: Apache-2.0
"""PinRelay register correspondence and combinational proof obligations."""

import re
from collections import Counter


def require(condition, message):
    if not condition:
        raise ValueError(message)


def named_state():
    """Canonical RTL register fields, excluding all combinational aliases."""
    yield from "meta sync cs_d sck_d nbits frame reply snap_valid host_error collision now".split()
    for lane in range(4):
        prefix = f"lanes[{lane}].engine."
        for name in ("drive enable running fault full mail length pc tx rx x delay_left "
                     "timeout stalled tw tr rw rr nt nr").split():
            yield prefix + name
        for memory, depth in (("code", 32), ("txq", 4), ("rxq", 4)):
            for addr in range(depth):
                yield f"{prefix}{memory}[{addr}]"


def packed(values):
    """Verilog concatenation takes the highest bit first."""
    return "{" + ",".join(reversed(values)) + "}"


def map_q(label):
    """The physical read-address replicas have anonymous Q nets _00000_.._00035_."""
    match = re.fullmatch(r"_(\d{5})_", label)
    if not match:
        return label
    lane, bit = divmod(int(match[1]), 9)
    require(lane < 4, f"unrecognized Q net {label}")
    if bit < 5:
        return f"lanes[{lane}].engine.pc[{bit}]"
    if bit < 7:
        return f"lanes[{lane}].engine.rr[{bit - 5}]"
    return f"lanes[{lane}].engine.tr[{bit - 7}]"


def aliases(module):
    table = {}
    for name, net in module["netnames"].items():
        if net["hide_name"]:
            continue
        bits = net["bits"]
        require(not net.get("upto"), f"unexpected bit order for {name}")
        for i, bit in enumerate(bits):
            alias = name if len(bits) == 1 else f"{name}[{i + net.get('offset', 0)}]"
            require(alias not in table or table[alias] == bit, f"ambiguous name {alias}")
            table[alias] = bit
    return table


class Mapping:
    def __init__(self, rtl, impl, r_ff, g_ff, source):
        self.fields = {}
        self.r_q = []
        self.labels = []
        for field in named_state():
            net = rtl["netnames"][field]
            require(not net.get("offset") and not net.get("upto"), f"field order {field}")
            start, width = len(self.r_q), len(net["bits"])
            self.fields[field] = (start, width)
            self.r_q.extend(net["bits"])
            for i in range(width):
                self.labels.append(field if width == 1 else f"{field}[{i}]")
        require(len(self.r_q) == len(r_ff) == 3139 and set(self.r_q) == set(r_ff),
                "canonical RTL fields do not cover the RTL flop bits exactly once")
        r_index = {q: i for i, q in enumerate(self.r_q)}
        names = aliases(rtl)
        self.g_q = []
        self.order = []
        self.rows = []
        # Recover just the original instance and Q net spellings. Yosys, not
        # this regexp, parses the physical cells and their Boolean functions.
        pairs = re.findall(r"\bsg13cmos5l_dfrbpq_1\s+(\w+)\s*\([^;]+?\.Q\(\\?([^\s\)]+)",
                           source)
        for instance, label in pairs:
            (g,) = impl["netnames"][instance + ".Q"]["bits"]
            require(impl["netnames"][instance + ".D"]["bits"] == [g_ff[g]],
                    f"D mismatch on {instance}")
            field = map_q(label)
            index = r_index[names[field]]
            replica = label != field
            if replica:
                require(field == self.labels[index], f"replica label {field}")
            else:
                require(impl["netnames"][label]["bits"] == [g], f"Q alias {label}")
            self.rows.append((len(self.g_q), instance, label, index, self.labels[index], int(replica)))
            self.g_q.append(g)
            self.order.append(index)

        require(len(self.g_q) == len(g_ff) == 3175 and set(self.g_q) == set(g_ff),
                "not every routed flop was matched exactly once")
        primary = sorted(row[3] for row in self.rows if not row[5])
        require(primary == list(range(3139)), "primary mapping is not bijective")
        expected = [map_q(f"_{i:05d}_") for i in range(36)]
        require(Counter(row[4] for row in self.rows if row[5]) == Counter(expected),
                "unexpected replication pattern")
        # This is the lone structurally identical transition slot. It must
        # be precisely the mapped current collision register on both sides.
        index = self.labels.index("collision")
        require(rtl["ports"]["uo_out"]["bits"][5] == self.r_q[index]
                and impl["ports"]["uo_out"]["bits"][5] == self.g_q[self.order.index(index)],
                "unexpected driver of uo_out[5]")

    def project(self, name):
        return packed([f"{name}[{i}]" for i in self.order])

    def health(self):
        """Mask controls and live memory, and define the inductive invariant."""
        lines = ["module health(input [3138:0] s, output legal, empty, output [3138:0] mask);"]

        def alias(local, path):
            start, width = self.fields[path]
            lines.append(f"wire [{width-1}:0] {local} = s[{start} +: {width}];")

        for name in ("nbits", "frame", "snap_valid"):
            alias(name, name)
        guards, empty = [], []
        live = ["1'b1"] * 3139
        for i in range(4):
            prefix = f"lanes[{i}].engine."
            for name in ("length", "rw", "rr", "tw", "tr", "nr", "nt"):
                alias(f"{name}{i}", prefix + name)
            guards.extend([f"(length{i} <= 32)", f"(nr{i} <= 4)", f"(nt{i} <= 4)",
                           f"(((rw{i}-rr{i})&3) == (nr{i}&3))",
                           f"(((tw{i}-tr{i})&3) == (nt{i}&3))"])
            empty.append(f"(length{i}==0 && nt{i}==0 && nr{i}==0)")
            for name, depth, count, ptr in (("code", 32, "length", ""),
                                             ("txq", 4, "nt", "tr"),
                                             ("rxq", 4, "nr", "rr")):
                for addr in range(depth):
                    dist = str(addr) if name == "code" else f"(({addr}-{ptr}{i})&3)"
                    flag = f"live_{i}_{name}_{addr}"
                    lines.append(f"wire {flag} = {count}{i} > {dist};")
                    start, width = self.fields[f"{prefix}{name}[{addr}]"]
                    live[start:start + width] = [flag] * width
        require(live.count("1'b1") == 579, "memory mask size changed")
        # A host RX pop is enabled by the cached snapshot. Its lane field
        # advances as more bits arrive. At bit count 40 it is frame[35:34].
        lines.append("wire [1:0] which = frame >> (nbits-6);")
        lines.append("wire [3:0] has_rx = {nr3!=0,nr2!=0,nr1!=0,nr0!=0};")
        guards.append("(!snap_valid || nbits<8 || nbits>40 || has_rx[which])")
        lines.append("assign legal = " + " && ".join(guards) + ";")
        lines.append("assign empty = " + " && ".join(empty) + ";")
        lines.append("assign mask = " + packed(live) + ";")
        lines.append("endmodule")
        return "\n".join(lines)

    def harness(self):
        # Output-only $equiv cells are grouped for incremental SAT. None of
        # their Y pins feed back into either side of the comparison.
        return (HARNESS.replace("__CURRENT__", self.project("state"))
                .replace("__NEXT__", self.project("newstate"))
                .replace("__MASK__", self.project("next_mask")) + self.health() + "\n")


HARNESS = r"""
module transition(input [3138:0] state, input clk, ena, rst_n, input [7:0] ui_in, uio_in,
                  output [3198:0] slots);
  wire [3138:0] newstate;
  wire [3174:0] newgate;
  wire [23:0] a, b;
  gold r(.state(state), .nxt(newstate), .clk(clk), .ena(ena), .rst_n(rst_n),
         .ui_in(ui_in), .uio_in(uio_in), .uo_out(a[23:16]), .uio_oe(a[15:8]), .uio_out(a[7:0]));
  impl g(.state(__CURRENT__), .nxt(newgate), .clk(clk), .ena(ena), .rst_n(rst_n),
         .ui_in(ui_in), .uio_in(uio_in), .uo_out(b[23:16]), .uio_oe(b[15:8]), .uio_out(b[7:0]));
  wire [3198:0] lhs = {a,__NEXT__};
  wire [3198:0] rhs = {b,newgate};
  genvar k;
  generate for (k=0;k<3199;k=k+1) begin:cmp
    \$equiv cmp_cell (.A(lhs[k]), .B(rhs[k]), .Y(slots[k]));
  end endgenerate
endmodule

// Both current states, even the replica bits, are independent here.
// Only rst_n is constrained for this one edge.
module base(input [3138:0] state, input [3174:0] other, input clk, ena,
            input [7:0] ui_in, uio_in, output bad);
  wire rst_n = 1'b0;
  wire [3138:0] next_mask, newstate;
  wire [3174:0] newgate;
  wire next_legal, empty;
  health h(.s(newstate), .mask(next_mask), .legal(next_legal), .empty(empty));
  gold r(.state(state), .nxt(newstate), .clk(clk), .ena(ena), .rst_n(rst_n),
         .ui_in(ui_in), .uio_in(uio_in));
  impl g(.state(other), .nxt(newgate), .clk(clk), .ena(ena), .rst_n(rst_n),
         .ui_in(ui_in), .uio_in(uio_in));
  wire [3174:0] routed_mask = __MASK__;
  wire control_bad = |((__NEXT__ ^ newgate) & routed_mask);
  wire ram_changed = (|((newgate ^ other) & ~routed_mask)) |
                     (|((newstate ^ state) & ~next_mask));
  assign bad = control_bad || ram_changed || !next_legal || !empty;
endmodule

// Two RTL copies, equal only in controls and currently live memory.
// The destination mask is recomputed from the first copy's NEXT state.
module independent(input [3138:0] state, other, input clk, ena, rst_n,
                   input [7:0] ui_in, uio_in, output [3163:0] slots);
  wire [3138:0] now_mask, next_mask, newstate, newother;
  wire [23:0] a,b;
  wire legal, next_legal;
  health h1(.s(state), .mask(now_mask), .legal(legal));
  health h2(.s(newstate), .mask(next_mask), .legal(next_legal));
  gold r1(.state(state), .nxt(newstate), .clk(clk), .ena(ena), .rst_n(rst_n),
          .ui_in(ui_in), .uio_in(uio_in), .uo_out(a[23:16]), .uio_oe(a[15:8]), .uio_out(a[7:0]));
  gold r2(.state((state & now_mask) | (other & ~now_mask)), .nxt(newother),
          .clk(clk), .ena(ena), .rst_n(rst_n), .ui_in(ui_in), .uio_in(uio_in),
          .uo_out(b[23:16]), .uio_oe(b[15:8]), .uio_out(b[7:0]));
  wire [3162:0] active = {3163{legal}} & {24'hffffff,next_mask};
  wire [3163:0] lhs = {1'b1, (active & {a,newstate})};
  wire [3163:0] rhs = {(!legal || next_legal), (active & {b,newother})};
  genvar k;
  generate for (k=0;k<3164;k=k+1) begin:cmp
    \$equiv cmp_cell (.A(lhs[k]), .B(rhs[k]), .Y(slots[k]));
  end endgenerate
endmodule
"""
