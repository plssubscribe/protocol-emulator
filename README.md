# PinRelay · Can you tell the replacement from the original?

A device gives the same short reply to every command you try. Then
you send five ones in a row. Its reply starts seven clocks later and
lasts nearly three times as long.

We asked a programmable chip to find that behavior, then take the
device's place. The chip made the measurements. Python learned the
states and wrote a new program. We loaded it back over SPI and stopped
the host. On **4,096 new commands**, the two simulated devices agreed on
every output edge. One counted in a register. The other remembered its
history in the addresses of its instructions.

**Try to break it.** Download [PinRelay-lab.html](docs/PinRelay-lab.html)
with GitHub's **Download raw file** button and open it locally in a
browser. Enable **Inject a one-clock error**. Try `1111`, then `11111`.
The highlighted tick below is the first wrong answer with the lab's
default input. Turn off the fault to see the corrected program.

![A deliberate fault moves the long reply one tick late. The two signals first disagree at tick 108.](docs/images/replacement.png)

## What can you change after layout?

PinRelay is our open-source [Jane Street protocol emulator ASIC](https://blog.janestreet.com/protocol-emulator-asic-competition/).
Each of four lanes runs a **32-word program**. Lanes share a clock,
overlapping pin windows and a ring of byte mailboxes. Only the SPI
control port is fixed. The following experiments all use the
[exact Verilog](src/project.v) that had already [passed Tiny Tapeout
layout, precheck and gate simulation](https://github.com/plssubscribe/protocol-emulator/actions/runs/52985993029)
before we wrote them.

| Try this in the lab | What happens | Reproduce in Python |
| --- | --- | --- |
| [Five states](docs/identify.md) | 84 reset experiments. The first guess has one state. The shortest counterexample changes the design. | `python -m examples.replace` |
| [Long counter](docs/periodic.md) | Choose a period from 2 to 256. The browser discovers it from replies and compiles **12 instructions**. This assumes a reset-on-zero counter. | `python -m examples.periodic` |
| [Sampling](docs/scope.md) | Recover two repeating pulses shorter than one 25 ns clock. Lock the source to eight clocks and watch both disappear at the default phase. | `python -m examples.scope` |
| [Ethernet](docs/ethernet.md) | Send your own message as 10 Mbit/s Manchester data. Save a PCAP decoded from the pins. The longer Python demo sends a 1,518-byte frame with a repeating payload. | `python -m examples.ethernet --long` |

The [offline lab](docs/browser-core.md) runs a WebAssembly model generated
from the chip's Verilog. It clocks every SPI transfer. In **Five states**
the Python learner ran when we built the page. In **Long counter** the
browser performs the learning on each run. Both compare fresh responses.

### What if the next command breaks it?

For the test devices we have both binaries. A [separate decoder](docs/certify.md)
checks every reachable pair of states and both commands at each pair.
If the two pulses agree and both successors are in the table, the next
command preserves agreement. This covers **all legal histories** under
the documented handshake, including arbitrarily long pauses. In the
256-state example it takes 512 transitions.

That audit caught a detail the pulse measurements missed. One program
drove its output low a clock early at startup. One extra word fixed it.
An unknown physical device gives us no binary to check. We show exactly
how a [wrong state bound can fool the learner](docs/identify.md#how-it-can-fail).

## Did the layout preserve the design?

We let the RTL and the routed gates power up with **different memory
contents**. After one synchronous reset edge, can a command expose any
of those differences? [Our equivalence proof](formal/route/README.md)
checks every routed flip-flop and all 24 output bits. The key is to
track which storage is live as instructions and FIFO entries arrive.
The two-state proof covers arbitrary input histories. Timing requires
a [separate check at each port](docs/pin-budgets.md).

We also ran the browser learner at [all 255 supported counter periods](docs/periodic.md#try-every-period).
The Python compiler produced identical words for every case. The decoder
checked 65,790 transitions and found a shortest failing input for each
deliberately delayed reply.

## What if the host stops reading?

In this example
a UART command becomes an SPI exchange and the reply travels back
over UART. A fourth program timestamps each reply. Once its trace fills,
the tap drops copies and every reply still gets through.

![Measured UART and SPI waveforms for an echo of 0x4C, including 3,445 clocks from start to start](docs/images/bridge.svg)

In a six-byte experiment, all six replies started exactly **3,445 clocks**
after their corresponding input start, including the two that no longer
fit in the trace. That is **86.125 µs at 40 MHz** in RTL simulation. The
figure uses a one-byte MOSI-to-MISO jumper. The [six-byte test](docs/protocol-tests.md)
uses a separate peer that returns different bytes.

## More programs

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
python -m examples.replace
python -m examples.periodic
python -m examples.scope
python -m examples.ethernet --pcap build/ethernet.pcap
python -m examples.trace --hex 00ff318255aa --vcd build/bridge.vcd
python -m examples.learn
python -m examples.usb_link --pid IN --address 12 --endpoint 8 --ppm 15000
python -m tools.asm i2c_read --format asm
```

Rebuild the lab with `pip install pyosys==0.72` and
`python scripts/lab.py`. Open `build/PinRelay-lab.html` or run
`node lab/check.js` to test its worker. See [the cross-checks](docs/browser-core.md)
against Verilator.

Open the VCD in a waveform viewer. Use `python -m examples.figure` to
regenerate the figure from a fresh simulation. For the [formal checks](docs/formal.md)
use Yosys or install `pyosys==0.72`, then run
`python formal/prove.py --mutations`. To test every USB token field with
each of three PIDs, run `PINRELAY_USB_ALL=1 make fast`.

## Inspect the implementation

- [Architecture and binary ISA](docs/architecture.md) · [design decision](docs/decisions/0003-pinrelay.md)
- [Host protocol](docs/host.md) · [pinout and first square wave](docs/info.md)
- [Verification and AI disclosure](docs/verification.md) · [formal proof](docs/formal.md)
- [How fast can this route run?](docs/timing-frontier.md) · [Why freeze the hardware?](docs/decisions/0004-frozen-rtl.md)
- [Physical build record](docs/flow.md) · [GitHub Actions](https://github.com/plssubscribe/protocol-emulator/actions?query=branch%3Aexplore%2Ffrontier)

The design targets an 8×4 Tiny Tapeout IHP CMOS5L block at 40 MHz.
Simulated bit rates and block timing do not include external pads, board
delays or oscillator error. No fabricated-silicon measurements are claimed.
The [older 8×2 preview](docs/physical-build.md) is a different, fixed UART,
preserved under `baseline/` and runnable with `make baseline`.

Apache-2.0. Based on Erik Newsham’s UART project and the Tiny Tapeout
IHP template. See [LICENSE](LICENSE).
