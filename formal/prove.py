#!/usr/bin/env python3
"""Prove PinRelay safety properties on the current Verilog using Yosys' built-in SAT."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
RTL = HERE.parent / "src" / "project.v"

# Time step 1 is the state *before* an edge. Step 2 observes its effects.
# Reset establishes the invariants from arbitrary flop and memory contents.
# The step then universally quantifies over all states that satisfy them.
JOBS = {
    "tt_um_plssubscribe_pinrelay": {
        "reset and host invariant": (
            "-seq 2 -set-at 1 rst_n 0 -prove-skip 1 -prove f_state 1 "
            "-prove uo_out 0 -prove uio_out 0 -prove uio_oe 0"),
        "host induction, collision report and release": (
            "-seq 2 -set-at 1 f_state 1 -prove-skip 1 -prove f_state 1 -prove f_step 1"),
        "all eight pin owners and all four RX pop guards": (
            "-seq 1 -set f_state 1 -prove f_owners 1 " +
            " ".join(f"-prove lanes[{i}].engine.f_pop_ok 1" for i in range(4))),
        "abort pin to release after three rising edges": (
            "-seq 4 -set-at 1 f_abort_pin 1 -prove-skip 3 -prove active 0 -prove uio_oe 0"),
    },
    "pinrelay_lane": {
        "lane reset": "-seq 2 -set-at 1 reset_all 1 -prove-skip 1 -prove f_state 1",
        "lane induction, code, FIFO, timeout, delay, I/O and mail": (
            "-seq 2 -set-at 1 f_state 1 -set-at 1 f_pop_ok 1 -prove-skip 1 "
            "-prove f_state 1 -prove f_step 1"),
        "issue and transfer guards": "-seq 1 -set f_state 1 -prove f_local 1",
    },
}


def instrument():
    """Add read-only observers to a temporary copy. Fail on unfamiliar structure."""
    source = RTL.read_text()
    if re.findall(r"^module\s+(\w+)", source, re.M) != list(JOBS):
        raise SystemExit("Module structure changed. Review observer placement.")
    top, lane, end = source.split("endmodule")
    return ("endmodule".join((top + (HERE / "top.vh").read_text(),
                              lane + (HERE / "lane.vh").read_text(), end)))


def run(folder, module, obligations, verbose, negative=False):
    define = "-DLANE_JOB " if module == "pinrelay_lane" else ""
    steps = [f"read_verilog -formal {define}observed.v", f"hierarchy -top {module}",
             "proc", "flatten", "opt", "memory_map", "opt"]
    check = "-falsify" if negative else "-verify"
    steps.extend(f"sat {check} {args}" for args in obligations.values())
    script = "; ".join(steps)
    if shutil.which("yosys"):
        command = ["yosys", "-p", script]
    else:
        command = [sys.executable, "-c",
                   "import sys; from pyosys import libyosys as ys; "
                   "ys.run_pass(sys.argv[1], ys.Design())", script]
    result = subprocess.run(command, cwd=folder, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    marker = "model found: FAIL!" if negative else "no model found: SUCCESS!"
    successes = result.stdout.count("SAT proof finished - " + marker)
    if result.returncode or successes != len(obligations):
        print(result.stdout)
        raise SystemExit(f"{module} proof failed or Yosys output unrecognized")
    if verbose:
        print(result.stdout)
    label = "DETECTED" if negative else "PASS"
    for name in obligations:
        print(f"{label}  {name}", flush=True)


def mutations(folder, source, verbose):
    # These are deliberate faults in disposable copies. Each job requires a
    # counterexample to its safety property, not merely a nonzero exit code.
    cases = [
        ("tt_um_plssubscribe_pinrelay", "RX pop without a valid snapshot",
         "addressed && op == 4 && snap_valid", "addressed && op == 4",
         "-seq 1 -set f_state 1 -set ready 0 -prove lanes[0].engine.f_pop_ok 1 "
         "-show snap_valid -show nbits -show ready -show lanes[0].engine.dequeue"),
        ("pinrelay_lane", "watchdog one clock late",
         "stalled == timeout - 1'b1", "stalled == timeout",
         "-seq 2 -set-at 1 f_state 1 -set-at 1 f_pop_ok 1 -set-at 1 timeout 8 "
         "-set-at 1 stalled 7 -prove-skip 1 -prove f_step 1 "
         "-show timeout -show stalled -show block_op -show running -show fault"),
    ]
    for module, name, original, changed, query in cases:
        if source.count(original) != 1:
            raise SystemExit(f"Review mutation site for {name}")
        (Path(folder) / "observed.v").write_text(source.replace(original, changed))
        run(folder, module, {name: query}, verbose, negative=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verbose", action="store_true", help="show Yosys SAT logs")
    parser.add_argument("--mutations", action="store_true", help="also run two negative controls")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        source = instrument()
        (Path(folder) / "observed.v").write_text(source)
        for module, obligations in JOBS.items():
            run(folder, module, obligations, options.verbose)
        if options.mutations:
            mutations(folder, source, options.verbose)
