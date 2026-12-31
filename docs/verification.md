# How we tried to break PinRelay

Consider an RX read that starts while the queue is empty. The host has
clocked the header, so its reply is already fixed. Before it releases
chip select, a program produces a byte. A naive implementation would pop
the new byte even though the host was told there was nothing to read.

The [directed test](../test/test_model.py) schedules exactly that race.
The [formal proof](formal.md) follows the snapshot's lane selector through
the moving command register and proves that a pop always has an available
entry. Removing the guard gives a concrete counterexample. That combination
of example, invariant and deliberate breakage is the pattern behind this
verification strategy.

## What runs

| Task | Tool and workload | Evidence |
| --- | --- | --- |
| `make fast` | Python unittest on Verilated RTL | 34 tests across assembler, instruction model, protocols, timing replay and USB |
| `make integration` | Icarus and cocotb | 269.325 µs of black-box host, pin, mailbox and reset checks |
| `make baseline` | Original fixed UART | All 256 bytes at four divisors and the pin-level 0x55 cadence |
| `python3 formal/prove.py --mutations` | Yosys SAT | Seven proof queries and two required counterexamples |
| `PINRELAY_USB_ALL=1 make fast` | Longer USB sweep | Three token PIDs × 128 addresses × 16 endpoints |
| Tiny Tapeout GDS workflow | LibreLane and shuttle tools | [Physical checks are tracked separately](flow.md) |

Use [the setup commands](../README.md) first. Use `FST=-none make test`
if the local simulator cannot create a waveform file. CI keeps the
waveform. All protocol traffic goes through the chip pins. Neither
simulator preloads code or writes internal registers.

### The model takes a different route

[The Python interpreter](../tools/model.py) treats each output as a zero,
one or released value. It uses a deque for incoming bytes, a list for
replies and a copy of the previous mailbox state for simultaneous execution.
It has no circular pointers or SPI shift register. The test drives the real
loader, then starts the model at the same timestamp as the chip.

For 64 independent seeds, all four lanes receive 32-word images and
preloaded queues. A common prefix forces a simultaneous mailbox exchange
and exposes its result. The remaining instructions mix shifts, delay,
conditions, host transfers, loops, arithmetic and faults. Random pin and
trigger inputs drive 256 cycles per seed, giving 16,384 comparisons of all
three output buses. The test checks the final data and timestamp records,
occupancies and status. If a program is still running, a synchronized abort
holds its queues before readout. Coverage assertions require every opcode,
all nine legal E functions and an illegal E function to be attempted.
The programs are constrained samples. This is not exhaustive equivalence.

Directed cases include 39-, 41- and 96-bit frames, bad headers, a write
during execution, store overflow and wrap, FIFO backpressure, a pin
conflict, the watchdog boundary, abort, reset, falling off the end of code
and the exact square wave in the datasheet.

### Could two wrong implementations agree?

[Wire tests](protocol-tests.md) construct independent peers and check
output enables as well as levels. They deliberately shorten one SPI half
cycle, reverse bit order and turn an open-drain pin into a push-pull
driver. Each mutation has to fail at its intended assertion. The
[USB decoder](../test/test_usb.py) checks the transmitted bit stream with
a different shift direction and a CRC residue. The [replay tests](replay.md)
compare both absolute edge times and intervals observed by another capture.

The [cocotb contract](../test/test.py) sends a malformed frame, loads two
lanes, measures the output cells of 0xA6, checks the inverted reply from a
different lane and resets during a stall. It passed on RTL and the local
post-synthesis standard-cell netlist. The routed gate simulation is a
separate check. Zero-delay gate tests cannot establish analog performance,
clock-domain behavior near an aperture or electrical compliance.

## AI use

OpenAI Codex wrote the programmable RTL, programs, host interface, tests,
illustration generator and explanatory text, building on Erik Newsham’s
UART milestone and the Tiny Tapeout template. Parallel agents developed
program generators, peer models, formal observers and physical-flow
integration. These agents shared specifications and are not independent
third-party auditors. Executable checks, documented assumptions and actual
physical reports are the evidence for the design.

## Replay an exchange through the gates

[The vector recorder](../test/vectors.py) runs two black-box tests with
the actual peer code. It saves the reset, input and expected output levels
at each rising edge, including every transfer on the loader port. One
experiment combines SPI, I²C stretching, a chip-select observer and UART.
The second is the six-byte bridge under trace overflow. An [Icarus
testbench](../test/replay_tb.v) drives those same inputs into the gate
netlist and compares all 24 output bits, including output enables. An
unknown value fails the comparison. The first mismatch reports its clock
number. The fixed stimulus is valid up to that first mismatch because
all earlier observed states agree.

After setting the CMOS5L PDK root and obtaining the Tiny Tapeout netlist,
run the following from the repository root.

```sh
make gate-replay NETLIST=tt_submission/tt_um_plssubscribe_pinrelay.v
```

This optional test requires the same Verilator, Icarus and C++ toolchain
as the regular suite. The standard shuttle gate job uses cocotb and
does not depend on these extra vectors.
