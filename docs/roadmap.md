# Project status · 2026-12-31

| Milestone | Evidence | Still open |
| --- | --- | --- |
| M1 · UART bring-up | [Preserved project](../baseline/README.md), [8×2 preview](physical-build.md) | Physical pin capture |
| M2 · Programmable waveforms | Host-reloaded 32-word stores, cycle tests and 8×4 synthesis | Measure earliest board arrivals |
| M3 · Byte streams | Synchronized inputs, bounded queues, UART transmit and receive | Hardware validation |
| M4 · Protocol composition | SPI, I2C, UART, LED and four-lane bridge tests | Characterize real board margins |
| M5 · Competition | [Hosted GDS, precheck and gate results](flow.md) | Team review before submission |
| M6 · New programs after routing | [Learn and replace](identify.md), [256-state counter](periodic.md), [sampling](scope.md), [Ethernet](ethernet.md), [offline lab](browser-core.md) | Check board I/O, source jitter and reset timing in hardware |

[ADR 0004](decisions/0004-frozen-rtl.md) explains why M6 leaves the design untouched.
[ADR 0003](decisions/0003-pinrelay.md) records the new timing and interface.
The previous milestones remain runnable with `make baseline`.
