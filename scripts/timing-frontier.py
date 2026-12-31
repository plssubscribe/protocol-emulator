#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Recheck the routed PinRelay 7cdff457 block without modifying or rebuilding it."""

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile


TOP = "tt_um_plssubscribe_pinrelay"
TCL = Path(__file__).resolve().with_suffix(".tcl")
SDC = f"runs/wokwi/final/sdc/{TOP}.sdc"
PDK = "ihp-sg13cmos5l"
CORNER_LIBS = {
    "slow_1p08V_125C": "slow_1p08V_3p0V_125C",
    "typ_1p20V_25C": "typ_1p2V_3p3V_25C",
    "fast_1p32V_m40C": "fast_1p32V_3p6V_m40C",
}


def checked(data, digest, name):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"{name} differs from run 52985993029")


def inputs(submission, constraints, out):
    checked(submission.read_bytes(),
            "a589edb7cba5aac8dfa7abdc89c2b36c1527274a3e7af62469a42672e61f91fe",
            submission)
    with ZipFile(submission) as archive:
        for suffix in (".v", ".nom.spef"):
            (out / (TOP + suffix)).write_bytes(archive.read("tt_submission/" + TOP + suffix))
        metrics = archive.read("tt_submission/stats/metrics.csv").decode().splitlines()
    if constraints.suffix.lower() == ".zip":
        with ZipFile(constraints) as archive:
            data = archive.read(SDC)
    else:
        data = constraints.read_bytes()
    # SDC is executable Tcl. Only run the exact archived constraints.
    checked(data, "b9a3cabb843da133f252ee324194e2bb6678c5b03f638f6074bcd6fff12ca13b", SDC)
    return data.decode(), dict(csv.reader(metrics))


def scenario(base, model, mhz):
    period = 1000 / mhz
    sdc = base.replace("-period 25.0000", f"-period {period:.10f}")
    if model in ("early", "zero"):
        # Keep the original setup budget. Vary earliest launch and output hold.
        early = 1.5 if model == "early" else 0.0
        sdc = sdc.replace("_delay 5.0000", "_delay -max 5.0")
        sdc += f"\nset_input_delay -min {early} -clock clk [all_inputs -no_clocks]\n"
        sdc += "set_output_delay -min 0.0 -clock clk [all_outputs]\n"
    else:
        delay = period * 0.2 if model == "scaled" else 5.0
        sdc = sdc.replace("_delay 5.0000", f"_delay {delay:.10f}")
    return sdc


def analyze(out, lib, sdc, corner, tcl=TCL):
    report = out / f"{sdc.stem}-{corner}.rpt"
    env = dict(os.environ, PINRELAY_SDC=sdc.name,
               PINRELAY_STD=str(lib / "sg13cmos5l_stdcell/lib" / f"sg13cmos5l_stdcell_{corner}.lib"),
               PINRELAY_IO=str(lib / "sg13cmos5l_io/lib" / f"sg13cmos5l_io_{CORNER_LIBS[corner]}.lib"))
    cmd = ["sta", "-threads", "2", "-no_init", "-no_splash", "-exit", str(tcl)]
    with report.open("w") as log:
        subprocess.run(cmd, cwd=out, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
    text = report.read_text()
    lines = [line.split() for line in text.splitlines() if line.startswith("RESULT ")]
    if (len(lines) != 1 or "Error" in text or "Warning" in text
            or "Found 53 unannotated drivers." not in text
            or "Found 0 partially unannotated drivers." not in text):
        raise RuntimeError(f"Check OpenSTA output in {report}")
    _, setup, hold, ns, nh = lines[0]
    return float(setup), float(hold), int(ns), int(nh)


def sweep(pool, out, lib, base, metrics, csv_out):
    writer = csv.writer(csv_out)
    writer.writerow(("model", "MHz", "corner", "setup_ns", "hold_ns",
                     "setup_failing_endpoints", "hold_failing_endpoints"))

    def point(model, hundredths):
        mhz = hundredths / 100
        sdc = out / f"{model}-{mhz:.2f}.sdc"
        sdc.write_text(scenario(base, model, mhz))
        jobs = {c: pool.submit(analyze, out, lib, sdc, c) for c in CORNER_LIBS}
        results = []
        for corner, job in jobs.items():
            row = job.result()
            if not all(map(math.isfinite, row)):
                raise RuntimeError(f"Invalid timing result at {corner}")
            if model == "fixed" and mhz == 40:
                for kind, value in zip(("setup", "hold"), row):
                    ref = float(metrics[f"timing__{kind}__ws__corner:nom_{corner}"])
                    if abs(value - ref) > 0.00005:
                        raise RuntimeError(f"Hosted baseline mismatch at {corner}, {kind}")
            writer.writerow((model, f"{mhz:.2f}", corner, *row))
            results.append(row)
        csv_out.flush()
        setup, hold, ns, nh = zip(*results)
        print(f"{model:6} {mhz:6.2f} MHz    setup {min(setup):+.6f} ns    "
              f"hold {min(hold):+.6f} ns", flush=True)
        return min(setup) >= 0 and min(hold) >= 0 and not any(ns + nh)

    bounds = {}
    for model in ("fixed", "scaled"):
        # Integer hundredths of MHz make the endpoints actual STA points.
        for rate in (4000, 6000, 8000, 9000):
            if not point(model, rate):
                raise RuntimeError(f"{model} lower bracket failed")
        lo, hi = 9000, 10000
        if point(model, hi):
            raise RuntimeError(f"{model} upper bracket passed unexpectedly")
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if point(model, mid):
                lo = mid
            else:
                hi = mid
        bounds[model] = {"pass_MHz": lo / 100, "fail_MHz": hi / 100}
        print(model, bounds[model], flush=True)
    early_pass = point("early", 8000)
    zero_pass = point("zero", 4000)
    if not early_pass or zero_pass:
        raise RuntimeError("Unexpected result from minimum delay checks")
    (out / "brackets.json").write_text(json.dumps(bounds, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("submission", type=Path, help="original tt_submission.zip")
    parser.add_argument("constraints", type=Path, help="GDS_logs.zip or the archived final .sdc")
    parser.add_argument("--out", type=Path, default=Path("build/timing"), help="new directory")
    parser.add_argument("--jobs", type=int, default=3, choices=(1, 2, 3))
    args = parser.parse_args()
    if not shutil.which("sta") or not os.getenv("PDK_ROOT"):
        parser.error("Provide OpenSTA (sta on PATH) and set PDK_ROOT as in docs/timing-frontier.md")
    lib = Path(os.environ["PDK_ROOT"]).resolve() / PDK / "libs.ref"
    if not lib.is_dir():
        parser.error(f"No CMOS5L libraries at {lib}")
    if args.out.exists():
        parser.error("Choose a new --out directory to preserve earlier reports")
    args.out.mkdir(parents=True, exist_ok=False)
    base, metrics = inputs(args.submission, args.constraints, args.out)
    with ThreadPoolExecutor(args.jobs) as pool, (args.out / "sweep.csv").open("w", newline="") as stream:
        sweep(pool, args.out, lib, base, metrics, stream)


if __name__ == "__main__":
    main()
