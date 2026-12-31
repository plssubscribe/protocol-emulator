# Project status · 2026-12-31

| Milestone | Evidence | Still open |
| --- | --- | --- |
| M1 · UART bring-up | [Preserved project](../baseline/README.md), [8×2 preview](physical-build.md) | Physical pin capture |
| M2 · Programmable waveforms | Host-reloaded 32-word stores, cycle tests and 8×4 synthesis | Review final routed timing |
| M3 · Byte streams | Synchronized inputs, bounded queues, UART transmit and receive | Hardware validation |
| M4 · Protocol composition | SPI, I2C, UART, LED and four-lane bridge tests | Characterize real board margins |
| M5 · Competition | Public branch, source, toolchain and reproducible verification | Check final GDS, precheck, gate test and submission receipt |

[ADR 0003](decisions/0003-pinrelay.md) records the new timing and interface.
The previous milestones remain runnable with `make baseline`.
