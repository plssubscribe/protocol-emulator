# ADR 0003 · Four independently timed programs

Accepted 2026-12-31 for the programmable milestone. Supersedes the application
interface in ADR 0001 and retires the ADR 0002 preview for current builds.
The earlier UART and its tests are preserved under `baseline/`. Its Makefile
uses CURDIR so nested builds resolve files correctly.

A controller has to keep sampling even when the host pauses. Dedicate one
instruction read port per active wire protocol. Each lane uses 32 × 16
standard-cell bits, enough for a one-byte I2C read with stretching. Wider
applications pass data around a ring through one-byte mailboxes. Independent
stores avoid arbitration jitter and let the host reprogram a stopped lane
while another keeps working. A blocked receiver can backpressure its sender.
A cyclic wait is possible. Use the timeout register for bounded recovery.

The new top is `tt_um_plssubscribe_pinrelay`. The control SPI return occupies output 0. All
emulated wires use bidirectional pins. The remaining outputs expose queue
and fault state. Retain the single digital clock, synchronous active-low
reset, ignored ena, and 8×4 CMOS5L target. Use 40 MHz (25 ns) to obtain
integer 100 and 400 kHz bit periods and a 50-clock pixel period while
leaving timing margin for combinational instruction reads. A new lane
starts released, with an empty program after reset. The loader replaces
the fixed boot waveform. The M1 434-clock pattern is a separate regression
run with the original 50 MHz interpretation.

The overlapping four-pin windows trade arbitrary pin routing for a small,
auditable ownership rule. Never hand a driven pin directly between lanes
without a released interval. The conflict interlock deals with logical
claims only. It cannot police a connected external driver. Two stages
synchronize inputs. A program must budget the observation latency and
external pad delays.
