# A timing budget for every external signal

At 40 MHz a device can have ample setup time and still fail a hold check.
We asked OpenSTA how early or late each external signal could arrive at
the **PinRelay block boundary**. Use these results when deciding what to
measure during integration. They use the reference layout, the same
nominal parasitics at all three cell corners and the assumptions documented
in [the timing study](timing-frontier.md).

## The limiting signals

These are the intersections of the timing intervals for all signals in
each group, taken over all three corners. The table shows **zero-slack
boundaries** in ns, rounded to the nearest ps. Choose values inside the
interval with engineering margin.

| External SDC delay | Minimum | Maximum at 40 MHz | 60 MHz | 80 MHz | 90 MHz |
| --- | ---: | ---: | ---: | ---: | ---: |
| Synchronous reset input | 0.372 | 18.931 | 10.597 | 6.431 | 5.042 |
| 16 data inputs | 1.082 | 24.966 | 16.633 | 12.466 | 11.077 |
| 24 outputs including enables | −0.390 | 20.725 | 12.391 | 8.225 | 6.836 |

For example, at 80 MHz with 5 ns maximum external delay, the reset
path has only 1.431 ns setup margin. At 90 MHz that falls to 42 ps.
The earliest reset boundary of 0.372 ns comes from the **typical**
corner. The limiting data-input hold boundary is UI3 at the slow corner.
Consequently, a clock-frequency reduction cannot resolve an interface
that permits a synchronous reset change too close to the active edge.

Every input is timed as synchronous here. External asynchronous data can
take any phase, including inside the setup and hold aperture of the first
synchronizer. This table cannot predict its metastability failure rate.
It also cannot describe an entire round trip through the chip, mux,
pads, board and peer. The unused enable and the clock itself do not appear
in the table. The output delay is the external SDC budget for the receiving
path. A negative minimum output delay is a hold constraint and does not
mean negative propagation time. Check actual insertion delays, reference
edges, clock skew and reset behavior before using any proposed frequency.

## How to check it

The generated `windows.csv` gives every active port and its limiting
corners. At each frequency, start at 0 ns minimum and 5 ns maximum
external delay. Measure the worst slack from each input and to each output
for setup and hold. Subtract the hold slack from the minimum delay and add
the setup slack to the maximum delay. Intersect the three corners.

The generated `challenge.csv` records a second measurement. Move both
edges of every port budget inward by 100 ps at once, then outward by
100 ps. Re-run all three corners in each case. The combined worst setup
and hold slack should each change from +100 ps to −100 ps. The script
checks the result within 0.05 ps to detect report parsing or sign errors.
Numerical checking precision is much finer than model fidelity.

## Reproduce

Use the [timing prerequisites and archives](timing-frontier.md#reproduce-the-measurement).
Run from the root with a new output directory.

```sh
python3 scripts/pin-budgets.py tt_submission.zip GDS_logs.zip --out build/pins
```

The [driver](../scripts/pin-budgets.py) checks the ZIP and original SDC.
It writes 12 port reports and 24 challenge reports alongside the CSVs.
The 36 OpenSTA checks reproduced the predicted boundaries within the
stated numerical tolerance. The original implementation and sign-off
constraints stay unchanged.
