# The Verilog behind the wire lab

Every simulation starts with empty lanes. The [lab host](../lab/bench.js)
loads their programs over the five-byte SPI link, one clock at a time.
The engine that receives those bits is compiled from
[`src/project.v`](../src/project.v). Changing one program word can change
a trace without rebuilding the engine.

## Try the lab

Download [PinRelay-lab.html](PinRelay-lab.html) as a raw file and open it
locally. It has no network dependencies. The [builder](../scripts/lab.py)
uses the Python [learner](identify.md) before packaging the five-state
demo. The **Long counter** setting runs a separate [learner](../lab/learn.js)
in the browser. Type a period from 2 to 256. The harness writes that number
into the target program. The learner receives only a function that drives
commands and returns pulse pairs. It infers the period and emits 12 words.
The simulator compares both devices on enough leading ones to put the
exceptional reply within five commands of the displayed window.

In this mode an external simulated jig observes the pins directly. In the
[Python counterpart](periodic.md) three programs measure the exchanges and
the host retrieves their timestamps over SPI. Both simulations start the
two responders together, verify output enables and then leave SPI idle.

For a fresh build, install the dependencies in the [README](../README.md)
and Pyosys below. Run `make build/libpinrelay.so`, `python scripts/lab.py`
and `node lab/check.js`. The output is `build/PinRelay-lab.html`.

## Try a different program

From the repository root, use Python 3.11 or 3.12 and Node.js. The
first command installs the Yosys version used for this test. Building
the core itself needs no simulator, browser library or external assembler.

```sh
python3 -m pip install pyosys==0.72
python3 scripts/browser_core.py
node - <<'JS'
const fs = require("node:fs");
const vm = require("node:vm");
const script = ["build/core.js", "lab/bench.js"].map(p => fs.readFileSync(p, "utf8")).join("\n");
const Host = vm.runInNewContext(script + "\nHost", {self: {}});
const chip = new Host();
chip.load(0, [0x1011, 0x2012, 0x1010, 0x2011, 0x41e0]);
chip.cmd(5, 0, 1);
const bit = () => {
  chip.sample(255);
  if (!(chip.oe & 1)) throw Error("Pin 0 released");
  return chip.out & 1;
};
console.log(Array.from({length: 40}, bit).join(""));
JS
```

The [datasheet program](info.md) drives 20 ones followed by 20 zeros.
Change the first delay from `0x2012` to `0x2008` for ten high clocks.
The low interval stays at 20 clocks. The [word encoding](architecture.md)
and [loader commands](host.md) apply to any program you supply.

## One call, one rising edge

`createCore()` returns an independent chip. Its `tick(ui, pins, reset_n)`
method takes the eight dedicated inputs, the eight sampled bidirectional
levels and active-low reset. `ena` is high. Reset with `tick(1, 255, 0)`
for four clocks, then `tick(1, 255, 1)` for four. The return value follows
[the Verilator rig](../test/rig.cpp) immediately after the edge.

| Bits | Bus | Meaning |
| --- | --- | --- |
| 23–16 | `uo_out` | Host MISO and status |
| 15–8 | `uio_oe` | One enables each output driver |
| 7–0 | `uio_out` | Driven data |

The caller resolves external signals. For instance, model a loopback
with pull-ups by passing `(out & oe) | (255 & ~oe)` on the next tick.
A clock is a simulation step. Its wall time depends on the computer.

## How it is generated

The [compiler](../scripts/browser_core.py) runs Yosys through process
lowering, hierarchy flattening, optimization and memory collection.
It reads the resulting RTLIL cells from JSON and generates a WebAssembly
function using integer operations, including the logic for SPI, queues,
instruction fetch and execution. There is one function export, `tick`,
and no imports. The module bytes are embedded in `build/core.js`, so
the offline page needs only a browser supporting WebAssembly and workers.
The header records the RTL SHA-256.

The compiler packs adjacent bits into 32-bit words. A 40-bit shift
register spans two words. Each lane keeps its program, TX queue and RX
queue in private instance memory. A tick evaluates the logic driving
registers and memory writes against the old state, commits the writes
and register updates, then recomputes the outputs from the new state.
The compiler checks for the supported clock and memory structure.

This is a two-state simulation. Storage starts at zero and Yosys
don't-care literals resolve to zero. Reset and load each program before
use. The model omits propagation delays, contention voltages, metastability
and pad behavior. See [the routed timing measurements](timing-frontier.md)
for a separate check on the physical design.

## Compare every package output

With Verilator and the [build dependencies](../README.md) installed,
run the following after generating the core. Each vector command
replaces `build/pins.hex`. Run its comparison before the next command.

```sh
make vectors
node test/browser_core.js
make vectors VECTORS=test/frontier_vectors.py
node test/browser_core.js
python3 test/browser_vectors.py --check
```

The [Node test](../test/browser_core.js) drives two independent instances
one cycle apart. Each must match all 24 output bits on every clock,
including frames used to load programs. These are counts of distinct
trace positions, with each position checked twice.

| Verilator inputs | Clocks checked |
| --- | ---: |
| [Concurrent protocols and a full trace queue](../test/vectors.py) | 74,623 |
| [Replacement, long Ethernet transmission and sampling](../test/frontier_vectors.py) | 275,039 |
| [Full stores, dynamic pin assignments, arbitrary words, malformed SPI and reset](../test/browser_vectors.py) | 167,054 |
| **Total** | **516,716** |

The last command also recompiles a deliberately altered copy of the
RTL in a temporary directory. Replacing XOR by OR in the output enable
logic drives a disputed wire. The comparison detected the first
difference at zero-based clock 45,366, with output enable `0xff`
instead of `0xab`. The real design files and generated core stay intact.
These traces exercise specific executions. They cannot establish
equivalence for every possible input stream.
