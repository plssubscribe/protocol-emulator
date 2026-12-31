# ADR 0004 · Freeze the circuit before the next experiment

Accepted 2026-12-31. [ADR 0003](0003-pinrelay.md) still specifies the
circuit. The reference is [7cdff457](https://github.com/plssubscribe/protocol-emulator/tree/7cdff457a827954bed73656dcaa07eedda200891).

After fabrication, a missing instruction costs a new chip. We chose to
test that constraint immediately. Leave the RTL, layout configuration,
interface, clock and resource limits unchanged. Add new applications by
writing programs and host tools. Keep their tests reproducible on the
existing gate netlist and on a fresh Tiny Tapeout build. Inspect the
early and late timing assumptions separately from logic simulation.

One consequence is that the host must choose how much structure it is
willing to assume. A small state graph can use program addresses as
memory. A longer periodic response can use a counter, provided we
know what resets it. Neither gives us a universal learner. An external
device can have hidden behavior that no finite test exposed.

A second consequence is that optimizations cross the boundary between
software and hardware. Replacing a jump with fall-through shortens a
pulse unless the compiler compensates. Decode the generated words again
and check their timing against the original when both images exist.
Include a deliberately broken image. A user should be able to see the
first bad clock on the same simulated pins as the successful run.

For the routed comparison we pin the RTL, gate netlist and Liberty hashes.
A rebuilt route may need a new register map. CI keeps the standard GDS
and gate checks for every build. It runs the additional formal comparison
on a matching netlist and reports a warning if the map needs review.
