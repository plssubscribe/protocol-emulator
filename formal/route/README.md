# PinRelay, one edge at a time

**The routed netlist and RTL agree on all 3,175 D inputs and 24 output
bits for every corresponding current state and every binary input.**
This includes the 36 extra address registers introduced by synthesis.
A separate reset proof and an inductive check establish identical
sampled outputs after one synchronous reset edge even when the two
copies power up with completely different memory contents.

The proof uses [run 52985993029](https://github.com/plssubscribe/protocol-emulator/actions/runs/52985993029),
commit `7cdff457a827954bed73656dcaa07eedda200891`. It checks the
functional Verilog in that run's Tiny Tapeout submission against the
source packaged alongside it. The result applies to those exact files.

## Reproduce

Run these commands from `formal/route/` with the ZIP in that directory.

Use Python 3.12 and the listed Yosys bindings. Download
`tt_submission.zip` from the linked run and use IHP CMOS5L PDK revision
`e73adb4045731ddec21634146d536380057f6a26`. Set `PDK_ROOT` to the directory
containing `ihp-sg13cmos5l/libs.ref` or pass the path to
`sg13cmos5l_stdcell_typ_1p20V_25C.lib` via `--lib`. No synthesis logs,
layout tools or network access are needed during the proof.

```sh
python3 -m pip install pyosys==0.72
python3 prove.py tt_submission.zip --work rerun --map state-map.csv.gz > rerun.log
diff -u result.txt rerun.log
```

Choose new paths for `--work` and `--map`. Omitting both leaves just
the console report. The optional `--netlist path/to/pinrelay.v` also
checks a separately extracted copy byte for byte. The reference run used
this check. `prove.py` rejects a different tool version, RTL,
routed file or Liberty hash. The checked SHA-256 values are in the
[reference result](result.txt). The state map hash covers uncompressed CSV.
A new run on identical files will print its own commit on the first line.

The command also accepts the unpacked `tt_submission` directory in place
of a ZIP. In that case the source comes from the current checkout.
The gate workflow runs the proof when the routed netlist matches the
reference hash. With a different route, check the cell and net mapping
before applying any result.

With `--work`, inspect the Yosys commands and raw results in `rerun/`.
The directory includes `harness.v` for the comparisons and `cuts.json` for
the two combinational designs. The two logs `mutant-transition.log` and
`negative.log` must show the injected fault.

## What was checked

| Check | Result |
| --- | --- |
| One-edge transition | 3,198 direct SAT proofs and one shared wire, 0 unproven |
| Reset from independent states | UNSAT, 46,244 variables and 106,529 clauses |
| Inactive storage cannot affect behavior | 3,164 direct SAT proofs, 0 unproven |
| Deliberately damaged routed copy | Counterexample found as expected |

**Matching registers.** Yosys elaborates `src/project.v`, maps memories
to registers and moves synchronous reset and enable logic to the data
inputs. It separately reads the standard-cell Boolean functions and
`tt_submission/tt_um_plssubscribe_pinrelay.v`. All 3,175 physical
registers must use the rising edge of `clk`. Every asynchronous clear
must be held inactive. The design-level `rst_n` remains in the data
logic. Two unused clock-gate definitions lack Liberty output functions.
The importer checks exactly these omissions and rejects an unresolved
cell, a residual memory or an unsupported cell type.

`relation.py` matches 3,139 primary Q nets to RTL bits using Yosys net
aliases. Each RTL bit must have exactly one primary match. The 36 extra
Q nets `_00000_` through `_00035_` are nine copies per lane, in order
`pc[0..4]`, `rr[0..1]`, `tr[0..1]`. This proposed correspondence is
checked by the reset and transition proofs. `state-map.csv.gz` lists
each physical instance, original Q net, RTL field and replica flag.
Indices are zero-based, with bit 0 at the right of each Verilog vector.

**Transition.** Remove each register, expose its Q as an input and
its actual D as an output. Give both sides the same arbitrary inputs
and 3,139 arbitrary state bits, duplicating the address bits only on
the routed side. Compare every routed D against the corresponding RTL
next bit, including replicas. Compare `uio_out`, `uio_oe` and `uo_out`
in full, including data when a driver is disabled. Slot 3,196,
`uo_out[5]`, is the same current collision bit on both sides. The
remaining 3,198 slots use Yosys `equiv_simple` and
`equiv_status -assert`. Each comparison drives only a result port.
No legal-state, valid-frame or reset restriction is used in this step.
The harness converts residual literal undefined bits to symbolic inputs
before solving.

**Reset.** Start the two sides with independent states, including all
replicas. Tie only `rst_n` low. A single SAT miter checks that the next
controls match, all program lengths and queue counts are zero, the
invariant below holds and every memory bit retains its own prior value.
The 2,560 stored bits per copy may still differ.

**Independent storage.** Compare two RTL copies that agree on all 579
control bits and live storage. All inactive bits may differ arbitrarily.
Program addresses below `length` are live. A FIFO address is live if its
distance from the read pointer modulo four is below occupancy. The
inductive invariant requires program lengths at most 32, counts at most
four and each write pointer minus its read pointer equal to the count
modulo four. During host bit counts 8 through 40 a valid receive snapshot
also requires that its selected lane still has data. The lane occupies
two bits starting at `nbits - 6` in the shifting frame.

The proof checks all 24 outputs, all 3,139 next bits under the **next**
live mask, and preservation of the invariant. The mask always includes
controls. This makes the live sets equal on both sides at the next edge.
To compose the checks, take an RTL state with the routed controls and
the routed copy's own memory. Reset establishes this correspondence,
including the replicas. The transition check advances it exactly. The
independent-storage check relates that RTL state to the reference RTL
at every subsequent step. This extends the result to arbitrary-length
binary traces after the reset edge, including malformed host traffic.

**Negative control.** The script ties `_23976_.D` (`meta[3]`) to zero
in a disposable copy of the routed file. It imports the changed
netlist afresh and reruns the same transition comparison at slot 22.
That check fails. The script then runs `sat -falsify` on that next bit. With
`rst_n=1` and `ui_in[3]=1` the solver finds RTL 1 and mutated netlist 0.

## Scope

This proves correspondence of two-state, zero-delay models at clock
boundaries. It relies on Yosys elaboration, the selected Liberty logic
functions, the mapping checks and SAT solving. It does not check the
layout polygons, transistor connectivity, timing, glitches, four-state
simulation, supply sequencing, metastability, or equivalence before
reset from unrelated states. A shared error in the RTL specification
and implementation would pass this proof.
