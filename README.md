# PinRelay · four programs, eight wires, one clock

What happens if the host stops reading in the middle of a transfer?
On PinRelay you can decide this in the protocol program. In the example
below, a UART command becomes an SPI exchange and the reply travels back
over UART. A fourth program timestamps each reply. Once its trace fills,
the tap drops copies and every reply still gets through.

![Measured UART and SPI waveforms for an echo of 0x4C, including 3,445 clocks from start to start](docs/images/bridge.svg)

In a six-byte experiment, all six replies started exactly **3,445 clocks**
after their corresponding input start, including the two that no longer
fit in the trace. That is **86.125 µs at 40 MHz** in RTL simulation. The
figure uses a one-byte MOSI-to-MISO jumper. The [six-byte test](docs/protocol-tests.md)
uses a separate peer that returns different bytes.

PinRelay is an open-source entry for the [Jane Street protocol emulator ASIC
competition](https://blog.janestreet.com/protocol-emulator-asic-competition/).
Each of four lanes executes its own 32-word program. The only fixed SPI
interface is the loader. Every waveform shown here runs on the same
[Verilog](src/project.v), including the other SPI bus.

## Three experiments to try

| Experiment | What changes | What to watch |
| --- | --- | --- |
| [Bridge a UART and SPI](docs/programs.md) | Four programs connected by one-byte mailboxes | The trace fills. The UART reply timing stays fixed. |
| [Measure and replay an unfamiliar pulse train](docs/replay.md) | Two lanes observe alternating edges. Python compiles the result for a third lane. | An interval spans timer wrap. Seven gaps survive replay exactly, down to two clocks. |
| [Exchange low-speed USB tokens](docs/usb.md) | Two copies of the chip run different images at 30 MHz. | One generates CRC5, stuffs bits and drives NRZI. [The other](docs/usb-rx.md) recovers timing, decodes and checks the token. This is a digital packet demo. |

Other programs cover UART transmit and receive, all four SPI controller
modes, a mode-0 target, 100/400 kHz I²C controller reads and writes with
clock stretching, a UART byte-match trigger and a WS2812 pixel. The
[program guide](docs/programs.md) lists the supported transactions and
limits. One [test](test/test_protocols.py) even replaces an SPI program
with an LED driver without moving a neighboring UART edge.

## Run locally

Use Python 3.11 or 3.12, Make, Icarus Verilog 13, Verilator 5 and a C++20
compiler. Only the simulator and formal checks need external packages.
The assembler itself runs with the Python standard library.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r test/requirements.txt
make test
python -m examples.trace --hex 00ff318255aa --vcd build/bridge.vcd
python -m examples.learn
python -m examples.usb_link --pid IN --address 12 --endpoint 8 --ppm 15000
python -m tools.asm i2c_read --format asm
```

Open the VCD in a waveform viewer. Use `python -m examples.figure` to
regenerate the figure from a fresh simulation. For the [formal checks](docs/formal.md)
use Yosys or install `pyosys==0.72`, then run
`python formal/prove.py --mutations`. To test every USB token field with
each of three PIDs, run `PINRELAY_USB_ALL=1 make fast`.

## Inspect the implementation

- [Architecture and binary ISA](docs/architecture.md) · [design decision](docs/decisions/0003-pinrelay.md)
- [Host protocol](docs/host.md) · [pinout and first square wave](docs/info.md)
- [Verification and AI disclosure](docs/verification.md) · [formal proof](docs/formal.md)
- [Physical build record](docs/flow.md) · [GitHub Actions](https://github.com/plssubscribe/protocol-emulator/actions?query=branch%3Amilestone%2Floom)

The design targets an 8×4 Tiny Tapeout IHP CMOS5L block at 40 MHz.
Simulated bit rates and block timing do not include external pads, board
delays or oscillator error. No fabricated-silicon measurements are claimed.
The [older 8×2 preview](docs/physical-build.md) is a different, fixed UART,
preserved under `baseline/` and runnable with `make baseline`.

Apache-2.0. Based on Erik Newsham’s UART project and the Tiny Tapeout
IHP template. See [LICENSE](LICENSE).
