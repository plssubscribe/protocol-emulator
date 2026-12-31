# Verification

The public test interface is the package. `make test` runs Verilator lint,
Python checks on compiled RTL and an independent cocotb test in Icarus.
`make baseline` runs the older fixed UART unit and integration tests.
The [physical flow](flow.md) reruns the cocotb contract on the gate netlist.

The cocotb test sends a partial write, checks that the program length remains
zero, loads two lanes over SPI, measures the output bit cells of 0xA6, checks
the inverted reply from a different lane and resets during a stall. Neither
simulator is allowed to write private registers or initialize code by force.
The protocol tests model external peers and inspect pin directions as well as
levels. This is how they distinguish a released I2C high from an unsafe driven high.

## AI use

OpenAI Codex wrote the programmable RTL, programs, host interface, tests
and explanatory text, building on Erik Newsham’s UART milestone and the
Tiny Tapeout template. Parallel agents developed program generators, peer
models and physical-flow integration. These agents shared specifications
and are not independent third-party auditors. Executable checks, documented
assumptions and actual physical reports are the evidence for the design.
