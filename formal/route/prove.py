#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check PinRelay's routed functional netlist against the RTL in tt_submission.zip."""

import argparse
import csv
import gzip
import hashlib
from importlib.metadata import version
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from relation import Mapping, require

TOP = "tt_um_plssubscribe_pinrelay"
RTL_SHA = "8f9e689cb4fa1e5efe65d79477f2c1245159a69b23e906aab312b46db18c66aa"
NET_SHA = "2d75eb3094bca127db897c72e812fb2b590f7ed0914deeef5cbfc8e0bd08a4aa"
LIB_SHA = "34163f3e7de9f854afac57332ba06f1739b78e7ac35660a8a5ddd39c570124ad"
LIB_PATH = "ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib"

RTL_COMB = set("""$mux $and $eq $logic_and $logic_not $logic_or $reduce_bool $pmux
                  $ne $add $reduce_and $or $not $sub $shift $xor $shiftx $reduce_or
                  $gt $lt $ge $neg""".split())
GATE_COMB = {"$_AND_", "$_NOT_", "$_OR_", "$_XOR_"}
RTL_FLOW = (f"read_verilog project.v; hierarchy -check -top {TOP}; proc; flatten -noscopeinfo; "
            "opt; memory_collect; memory_map; dffunmap; opt_clean; check -assert; write_json rtl.json")
GATE_FLOW = ("read_liberty -ignore_miss_func cells.lib; read_verilog gate.v; "
             f"hierarchy -check -top {TOP}; flatten -noscopeinfo; opt_clean; "
             "check -assert; write_json gate.json")


def report(text):
    print(text, flush=True)


def checked(name, data, expected):
    digest = hashlib.sha256(data).hexdigest()
    require(digest == expected, f"unexpected {name} SHA-256 {digest}")
    report(f"{name} SHA-256 {digest}")
    return data


def yosys(work, tag, command):
    # A separate process for each stage keeps every proof independent.
    code = "import sys; from pyosys import libyosys as ys; ys.run_pass(sys.argv[1], ys.Design())"
    env = dict(os.environ, TMPDIR=str(work), TEMP=str(work), TMP=str(work), OMP_NUM_THREADS="1")
    path = work / (tag + ".log")
    with path.open("w") as log:
        proc = subprocess.run([sys.executable, "-c", code, command], cwd=work, env=env,
                              stdout=log, stderr=subprocess.STDOUT)
    result = path.read_text()
    if (proc.returncode or "ERROR:" in result or "TIMEOUT!" in result
            or "Found and reported 0 problems." not in result):
        raise RuntimeError(f"{tag} failed\n{result[-2000:]}")
    return result


def read(work, name):
    modules = json.loads((work / f"{name}.json").read_bytes())["modules"]
    require(set(modules) == {TOP}, f"{name} must be fully flattened")
    m = modules[TOP]
    port_shape = {n: (p["direction"], len(p["bits"])) for n, p in m["ports"].items()}
    require(port_shape == {"clk": ("input", 1), "rst_n": ("input", 1), "ena": ("input", 1),
                           "ui_in": ("input", 8), "uio_in": ("input", 8),
                           "uo_out": ("output", 8), "uio_oe": ("output", 8),
                           "uio_out": ("output", 8)}, "unexpected interface")
    require(not m.get("memories") and not m.get("processes"), f"residual storage in {name}")
    return m


def cut(m, routed):
    """Check all sequential boundaries, then extract Q-to-D bit associations."""
    typ = "$_DFF_PP0_" if routed else "$dff"
    (clk,) = m["ports"]["clk"]["bits"]
    inverse = {c["connections"]["Y"][0]: c["connections"]["A"][0]
               for c in m["cells"].values() if c["type"] == "$_NOT_"}
    ffs = {}
    for key, cell in list(m["cells"].items()):
        ports = cell["connections"]
        if cell["type"] != typ:
            require(cell["type"] in (GATE_COMB if routed else RTL_COMB),
                    f"unsupported cell {cell['type']}")
            require(all(clk not in bits for bits in ports.values()), "clock used as data")
            continue
        if routed:
            # Liberty expresses clear as an inverted RESET_B. Every instance
            # has RESET_B tied high. This is separate from synchronous rst_n.
            require(ports["C"] == [clk] and inverse[ports["R"][0]] == "1",
                    f"unexpected routed clock or clear on {key}")
        else:
            require(ports["CLK"] == [clk] and int(cell["parameters"]["CLK_POLARITY"], 2) == 1,
                    f"unexpected RTL clock on {key}")
        require(len(ports["Q"]) == len(ports["D"]) and clk not in ports["D"], key)
        for q, d in zip(ports["Q"], ports["D"]):
            require(isinstance(q, int) and q not in ffs, f"duplicate Q driver {q}")
            ffs[q] = d
        del m["cells"][key]
    return ffs


def expose(module, q_order, ffs):
    """Turn current state into inputs and all actual D nets into outputs."""
    module["attributes"] = {}
    for name, direction, bits in (("state", "input", q_order),
                                  ("nxt", "output", [ffs[q] for q in q_order])):
        require(name not in module["netnames"], f"port conflict {name}")
        module["ports"][name] = dict(direction=direction, bits=bits)
        module["netnames"][name] = dict(hide_name=0, bits=bits, attributes={})


def prepare(work, gate_source, tag):
    name = "gate" if tag == "cuts" else "changed"
    (work / (name + ".v")).write_text(gate_source)
    command = GATE_FLOW.replace("gate.v", name + ".v").replace("gate.json", name + ".json")
    log = yosys(work, tag + "-import", command)
    ignored = set(re.findall(r"^Ignoring cell (\S+)", log, re.M))
    require(ignored == {"sg13cmos5l_lgcp_1", "sg13cmos5l_slgcp_1"}, "unexpected ignored cells")
    rtl, gate = read(work, "rtl"), read(work, name)
    rf, gf = cut(rtl, False), cut(gate, True)
    mapping = Mapping(rtl, gate, rf, gf, gate_source)
    expose(rtl, mapping.r_q, rf)
    expose(gate, mapping.g_q, gf)
    with (work / (tag + ".json")).open("w") as f:
        json.dump({"modules": {"gold": rtl, "impl": gate}}, f, separators=(",", ":"))
    return mapping


def mapping_csv(mapping):
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(("gate_bit", "instance", "gate_Q", "rtl_bit", "rtl_field", "replica"))
    writer.writerows(mapping.rows)
    return stream.getvalue().encode()


def setup(top, tag="cuts"):
    return (f"read_json {tag}.json; read_verilog -icells harness.v; "
            f"hierarchy -check -top {top}; flatten -noscopeinfo; opt_clean; "
            "check -assert; setundef -anyseq; ")


def equiv(work, name, count, structural):
    commands = setup(name)
    if name == "independent":
        commands += "opt; "
    log = yosys(work, name, commands + "opt_clean; stat; equiv_simple; equiv_status -assert")
    tried = re.findall(r"Trying to prove \$equiv for \\slots \[(\d+)\]", log)
    expected = set(range(count)) - set(structural)
    require(set(map(int, tried)) == expected and len(tried) == len(expected)
            and log.count("    success!") == len(expected)
            and f"{count} are proven and 0 are unproven" in log
            and "Equivalence successfully proven!" in log, f"unverified {name} result")
    report(f"PASS {name}  {len(tried)} direct SAT checks, {len(structural)} structurally identical, "
           f"{count} proven, 0 unproven")


def negative(work, source, mapping):
    # Physically change one pin connection in a disposable Verilog file.
    # Re-parse and re-cut it, check the exact same transition slot, and
    # obtain an explicit counterexample with an ordinary SAT miter.
    target = next(row for row in mapping.rows if row[4] == "meta[3]")
    gi, instance, _, ri, _, _ = target
    pattern = rf"(sg13cmos5l_dfrbpq_1\s+{instance}\s*\([^;]+?\.D\()[^)]+(\))"
    mutant, count = re.subn(pattern, r"\g<1>1'b0\2", source)
    require(count == 1, "mutation site not unique")
    altered = prepare(work, mutant, "mutant")
    require(altered.rows == mapping.rows, "mutation changed state labels")
    cell = f"transition/c:cmp?{gi}?.cmp_cell"
    log = yosys(work, "mutant-transition", setup("transition", "mutant") +
                f"opt_clean; select -assert-count 1 {cell}; equiv_simple {cell}; equiv_status {cell}")
    require("0 are proven and 1 are unproven" in log
            and f"Unproven $equiv cmp[{gi}].cmp_cell" in log and " failed." in log,
            "mutant unexpectedly passed transition comparison")
    report(f"DETECTED mutated transition slot {gi} with equiv_simple")
    probe = f"""
module probe(input [3138:0] state, input clk, ena, rst_n, input [7:0] ui_in, uio_in,
             output expected_d, actual_d, mismatch);
  wire [3138:0] newstate;
  wire [3174:0] newgate;
  gold r(.state(state), .nxt(newstate), .clk(clk), .ena(ena), .rst_n(rst_n),
         .ui_in(ui_in), .uio_in(uio_in));
  impl g(.state({mapping.project('state')}), .nxt(newgate), .clk(clk), .ena(ena), .rst_n(rst_n),
         .ui_in(ui_in), .uio_in(uio_in));
  assign expected_d = newstate[{ri}];
  assign actual_d = newgate[{gi}];
  assign mismatch = expected_d ^ actual_d;
endmodule
"""
    with (work / "harness.v").open("a") as f:
        f.write(probe)
    log = yosys(work, "negative", setup("probe", "mutant") +
                "opt_clean; sat -falsify -prove mismatch 0 "
                "-show rst_n -show ui_in -show expected_d -show actual_d")
    require("SAT proof finished - model found: FAIL!" in log, "missing counterexample")
    values = {n: int(d) for n, d in re.findall(r"^\s*\\(rst_n|ui_in|expected_d|actual_d)\s+(\d+)", log, re.M)}
    require(values["rst_n"] and values["ui_in"] & 8 and
            values["expected_d"] == 1 and values["actual_d"] == 0, "unexpected counterexample")
    report(f"DETECTED {instance}.D (meta[3]) tied to 0  "
           "rst_n=1, ui_in[3]=1, RTL next=1, mutated next=0")


def run(args, work):
    require(version("pyosys") == "0.72", "install pyosys==0.72")
    if args.submission.is_dir():
        # A fresh Actions workspace after the Tiny Tapeout gate step.
        folder = args.submission
        revision = json.loads((folder / "commit_id.json").read_text())["commit"]
        rtl = (Path(__file__).resolve().parents[2] / "src/project.v").read_bytes()
        route = (folder / f"{TOP}.v").read_bytes()
    else:
        with ZipFile(args.submission) as z:
            revision = json.loads(z.read("tt_submission/commit_id.json"))["commit"]
            rtl = z.read("src/project.v")
            route = z.read(f"tt_submission/{TOP}.v")
    report(f"PinRelay single-edge equivalence  {revision}")
    report("pyosys 0.72, IHP sg13cmos5l typical Liberty")
    # Repeat builds are accepted only with the very same proof inputs.
    checked("RTL", rtl, RTL_SHA)
    checked("Routed", route, NET_SHA)
    if args.netlist:
        require(route == args.netlist.read_bytes(), "separate routed Verilog differs from ZIP")
    lib = checked("Liberty", args.lib.read_bytes(), LIB_SHA)
    (work / "project.v").write_bytes(rtl)
    (work / "cells.lib").write_bytes(lib)
    yosys(work, "rtl-import", RTL_FLOW)
    mapping = prepare(work, route.decode(), "cuts")
    (work / "harness.v").write_text(mapping.harness())
    data = mapping_csv(mapping)
    report(f"Register map SHA-256 (CSV) {hashlib.sha256(data).hexdigest()}")
    report("MATCH 3139 RTL state bits, 3175 routed DFFs, 36 read-address replicas")
    report("CHECK 3175 rising-edge clock connections to clk, 3175 asynchronous clears tied inactive")
    # Slot 3175 + 16 + 5 is uo_out[5], wired to the same current collision bit.
    equiv(work, "transition", 3199, [3196])
    log = yosys(work, "base", setup("base") +
                "opt; opt_clean; sat -verify -prove bad 0 -show bad")
    require("SAT proof finished - no model found: SUCCESS!" in log, "reset proof failed")
    size = re.search(r"Solving problem with (\d+) variables and (\d+) clauses", log)
    require(size is not None, "missing reset SAT problem")
    report(f"PASS reset base  UNSAT, {size[1]} variables, {size[2]} clauses, "
           "rst_n=0 and independent initial bits")
    equiv(work, "independent", 3164, [])
    negative(work, route.decode(), mapping)
    if args.map:
        with args.map.open("xb") as target:
            with gzip.GzipFile(filename="", mode="wb", fileobj=target, mtime=0) as f:
                f.write(data)
    report("PASS all requested checks including negative control")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("submission", type=Path, help="tt_submission.zip or unpacked tt_submission folder")
    parser.add_argument("--lib", type=Path, help="typical 1.20 V 25 C Liberty, defaults to PDK_ROOT")
    parser.add_argument("--netlist", type=Path, help="also check a separate routed file byte-for-byte")
    parser.add_argument("--map", type=Path, help="write the state mapping to a new .csv.gz")
    parser.add_argument("--work", type=Path, help="keep generated miters and raw logs in a new directory")
    args = parser.parse_args()
    if args.lib is None:
        if not os.getenv("PDK_ROOT"):
            parser.error("set PDK_ROOT or provide --lib")
        args.lib = Path(os.environ["PDK_ROOT"]) / LIB_PATH
    if args.map and args.map.exists():
        parser.error("choose a new path for --map")
    if args.work:
        args.work.mkdir(exist_ok=False, parents=True)
        run(args, args.work.resolve())
    else:
        with tempfile.TemporaryDirectory() as work:
            run(args, Path(work).resolve())


if __name__ == "__main__":
    main()
