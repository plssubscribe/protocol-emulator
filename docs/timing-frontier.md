# How fast can this route run?

**PinRelay targets 40 MHz.** On the reference route, 60 and 80 MHz also
pass the block setup and hold checks under both I/O assumptions below.
At 80 MHz the smaller setup margin is **+1.431 ns**. By 90 MHz it is just
**+0.042 ns**. At 100 MHz both models fail setup. Keep the 40 MHz program
timings unless you recalculate them for the new clock.

This experiment uses the [named 8×4 build](https://github.com/plssubscribe/protocol-emulator/actions/runs/52985993029)
of [7cdff457](https://github.com/plssubscribe/protocol-emulator/commit/7cdff457a827954bed73656dcaa07eedda200891).
OpenSTA reads the final gate netlist and the extracted nominal routing
resistances and capacitances (SPEF) packaged with that GDS. No cell,
wire, RTL, clock target or path exception changed in the project.

## What limits setup?

Setup slack is time remaining before the capture deadline. The table gives
the smallest slack over three cell corners. A negative value misses the
deadline. The slow corner limits setup in both sweeps.

| Clock | Fixed 5 ns I/O | I/O at 20% of period | Failing setup endpoints, fixed / scaled |
| ---: | ---: | ---: | ---: |
| 40 MHz | +13.931 ns | +13.931 ns | 0 / 0 |
| 60 MHz | +5.597 ns | +6.128 ns | 0 / 0 |
| 80 MHz | +1.431 ns | +1.961 ns | 0 / 0 |
| 90 MHz | +0.042 ns | +0.572 ns | 0 / 0 |
| 100 MHz | −1.069 ns | −0.539 ns | 103 / 4 |

**Fixed.** Keep the archived 5 ns delay for each input and output as
the clock changes. This models an external circuit whose timing budget
stays constant. The longest path starts at synchronous `rst_n` and ends
at `_24137_/D`, lane 3's `stalled[6]`. The reset path is fully timed.

**Scaled.** Recalculate the template fallback as 20% of each period.
At 80 MHz the I/O budget shrinks to 2.5 ns. This asks more of the
surrounding circuit. The critical path now runs from `_24561_/Q`
through lane 3's instruction selection logic to `_24138_/D`
(`stalled[7]`). In the netlist, multiplexer `_20867_` on that path
selects bit 1 of program word 6 or 7.

Starting with 90 MHz passing and 100 MHz failing, bisection retimed
all three corners at each candidate. The fixed budget **passes at 90.34
MHz and fails at 90.35 MHz**. The scaled budget **passes at 94.88 MHz
and fails at 94.89 MHz**. These adjacent samples locate the model's
boundary. At 90.34 MHz the fixed-delay slack is only +0.000018 ns.
The numerical precision of the search greatly exceeds the precision
of a practical clock recommendation.

## Hold depends on the external interface

Hold slack measures how long the old value remains safe to sample.
The archived SDC applies each I/O delay to both minimum and maximum
timing. Under that convention all the sweep points have zero hold
violations. The smallest margin is **+0.113 ns**, on the fast corner
between the first and second host clock synchronizer registers
(`_23974_` to `_23958_`).

The sweep treats input arrival as a single number. To test its sensitivity,
two more runs kept both maximum delays at 5 ns and set minimum output
delay to zero. The first assumes inputs arrive between 1.5 and 5 ns
after the reference edge. The second allows an immediate change.
These are illustrative timing windows at the block boundary.

| Minimum input delay | Clock | Slow hold | Typical hold | Fast hold | Failing endpoints, slow / typical / fast |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1.5 ns | 80 MHz | +0.418 ns | +0.298 ns | +0.113 ns | 0 / 0 / 0 |
| 0 ns | 40 MHz | −1.082 ns | −0.808 ns | −0.648 ns | 30 / 46 / 179 |

With immediate arrivals, every corner reports a violation on each of
the 16 first-stage synchronizers. The worst path starts at `ui_in[3]`.
The other failing endpoints have paths from synchronous `rst_n`.
The two-stage input design handles asynchronous sampling separately
from the synchronous reset. Static timing cannot determine the
metastability failure rate. For integration, check earliest data and
reset arrival against actual clock insertion delay. Lengthening the
period alone does not repair a same-edge hold failure.

The [per-port analysis](pin-budgets.md) separates reset from the other
inputs. It checks all 41 active data, enable and reset signals by moving
both sides of the calculated window by 100 ps in either direction.

## Reproduce the measurement

Use the original `tt_submission.zip` and `GDS_logs.zip` from the linked
run. The second argument can also be the unmodified
`runs/wokwi/final/sdc/tt_um_plssubscribe_pinrelay.sdc` from that archive.
The script checks SHA-256 for the submission ZIP and the final SDC.
Use the matching IHP CMOS5L PDK at
`e73adb4045731ddec21634146d536380057f6a26`. Set `PDK_ROOT` to the
directory containing `ihp-sg13cmos5l/libs.ref`. This run used Python
3.12 and OpenSTA 3.1.0 from the Linux wheel below.

```sh
python3 -m pip install lln-openroad==26.4.post6
sta -version
python3 scripts/timing-frontier.py tt_submission.zip GDS_logs.zip --out build/timing
```

Use a new output directory for each run. Add `--jobs 1` to run corners
serially. The [driver](../scripts/timing-frontier.py) starts a fresh
[OpenSTA process](../scripts/timing-frontier.tcl) for each point and
corner. It checks all six baseline slacks against the hosted metrics,
then writes each SDC, a path report per corner, `sweep.csv` with failing
endpoint counts and `brackets.json` with the bisection results.

| Cell corner | Supply | Temperature | Setup at 40 MHz | Hold at 40 MHz |
| --- | ---: | ---: | ---: | ---: |
| Slow | 1.08 V | 125 °C | +13.9307 ns | +0.6285 ns |
| Typical | 1.20 V | 25 °C | +16.1627 ns | +0.2977 ns |
| Fast | 1.32 V | −40 °C | +17.4343 ns | +0.1129 ns |

The propagated clock, 0.25 ns uncertainty, 0.15 ns clock transition,
0.95/1.05 timing derates, `sg13cmos5l_buf_4` input driver and 6 fF output
load come from the archived SDC. All corners share one nominal SPEF.
OpenSTA reports 53 unannotated drivers comprising unused `ena` and
52 dummy clock loads, with zero partially annotated drivers. The hosted
filter leaves zero unannotated nets. Three existing max-fanout violations
remain on `fanout882/X`, `fanout894/X` and `fanout850/X`. The hosted
reports show zero max-slew and max-capacitance violations.

The result characterizes this block and these models. It excludes other
routing corners, chip-level multiplexers, pad and board timing, clock
source quality and silicon variation beyond the supplied models.
A higher protocol rate also requires a suitable peer and a program that
meets the protocol's timing requirements.
