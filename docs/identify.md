# What does the fifth request do?

A logic analyzer tells you what just happened. If you have to replace the
device, you also need to know what it will do next. Consider two devices
that answer every command with the same pulse for the first four commands.
One of them changes its reply on the fifth consecutive one. Replaying a
recording of the first four replies would fail.

We used one PinRelay to play both sides of that experiment. The device
was a handwritten program hidden behind three package wires. The learner
could reset it, send a word of binary commands and read timed replies.
It had no access to the target code, register, instruction address or
clock-by-clock waveform.

```sh
make build/libpinrelay.so
python -m examples.replace
python -m unittest discover -s test -p 'test_identify.py' -v
```

The [example](../examples/replace.py) learns five states in 84 reset
experiments. It prints a 29-word program. An independent binary check
adds a startup clock, bringing the image to 30 words. Both implementations
run side by side for 87,119 clocks with a fresh stream of 4,096 commands
and no host transfers. Every response edge and output enable agrees.

## What reaches the learner?

One command consists of a binary symbol and a rising request. Hold both
until the reply falls, then drop the request for at least five clocks.
A reply is a single pulse. Number the first high request sample 1.
The normal reply rises at sample 6 and stays high for 5 clocks.
The rare one rises at 13 and stays high for 14 clocks. These pairs
of numbers are the learner's entire output alphabet.

| Lane | Program during identification | Pin connections |
| --- | --- | --- |
| 0 | Reset the target, take bits from the host, strobe a request, record reply fall | Request UIO0, symbol UIO1, reply UIO2, external reset UIO3 |
| 1 | Timestamp each reply rise | Listens to UIO2 |
| 2 | Act as the test device | Request UIO4, symbol UIO5, reply UIO6 |
| 3 | Timestamp each request rise | Listens to UIO0 |

For this simulated loopback we connect **0 → 4, 1 → 5 and 6 → 2**.
Every tick, including host transfers, resolves the previous outputs
before the next sampling edge. Released wires default low. All observers
have the same input pipeline and issue PUSH one tick after WAIT.
The common delay cancels when subtracting timestamps modulo 65,536.
The driver keeps the symbol stable. Once the reply falls it stalls
until the next command is available. The host drains the three
four-entry queues after at most four symbols. No host timestamp enters
the calculation.

To use the Python probe with a compatible external device, remove all
three jumpers. Use UIO0, UIO1 and UIO3 as outputs, UIO2 as input and
leave lane 2 stopped. Provide idle-low bias, matching levels and a common
ground. The target must accept an active-high reset of eight clocks and
return to a repeatable state. Connect a [host](host.md) with exclusive
use of the chip. This sequence clears all lanes before measuring.

```python
from tools.asm import assemble
from tools.identify import Bench, compile_lane, learn

chip.clear()
result = learn(Bench(chip), bound=5)
replacement = assemble(compile_lane(result.machine))
```

Disconnect the device before driving its response wire. In a separate
test with the request and symbol driven externally on UIO0 and UIO1,
clear the chip, load the replacement into lane 0 and start it with
`chip.start(1)`. The response appears on UIO2. Observe the [startup
contract](certify.md#contract-at-the-pins). The Python commands are a
board bring-up plan. All results here came from simulation.

## Which questions should we ask?

The host starts with a guess that any two histories are equivalent if
they give the same next replies. It queries both one-bit continuations
and keeps a short example history for each different row of answers.
From a row and a symbol it can now predict the pulse and the row to
visit next. In this example the first guess has **one state**.

How do we check the guess? The [learner](../tools/identify.py) builds
a conformance suite using the [W method](https://user.informatik.uni-bremen.de/~clueth/lehre/ssq.ws19/lectures/slides-07.pdf).
Given a hypothesis with *n* distinguishable states and an upper bound
*m* on the target, concatenate three pieces.

1. Reach a state using its example history.
2. Walk every binary sequence of length zero through *m − n + 1*.
3. Try the empty suffix and a separating suffix for each pair of
   hypothesis states. Breadth-first search finds a shortest separator.

A reset starts every new experiment. The cache keeps all prefixes.
A contradictory repeated prefix rejects the measurement. Here the
one-state guess fails on **11111**. Its suffixes separate the histories
with zero through four trailing ones. With the new rows the final suite
has 35 distinct words, some already covered by longer experiments.
The [binary audit](certify.md) shows the resulting ten transitions.
It uses neither these words nor the learner's state bound.

## How can the graph fit?

Each state drives the reply low, waits for a low request and then a
high one, and branches on the symbol. Common waiting time fits inside
the high WAIT. Each distinct action needs a pulse and perhaps a delay
or jump. The [compiler](../tools/identify.py) tries both branch directions
at every state and every ordering of the noninitial states. It shares
identical out-of-line actions and falls through to the next state when
possible. The search is exhaustive only within that layout scheme.

Removing a jump also removes one clock from the high pulse. The compiler
puts that clock back into DRIVE. Four common paths fall through, and
all five states can use one cancellation path. The learned image uses
its program counter as memory. The original uses X.

The host then gets access to the two binaries **for the audit only**.
Pulse measurements cannot distinguish an actively driven low from a
released wire with a pull-down. The [checker](certify.md) finds a
one-clock difference at START. It can delay the replacement and relocate
the jumps to match that first clock. This extra step needs a startup
specification or reference image. It cannot infer pin impedance from
ordinary digital levels.

## How it can fail

- **An incorrect state bound.** Give the learner a bound of five and a
  six-state device that changes only on the sixth one. Every word in the
  one-state conformance suite passes. The sixth one still breaks the
  replacement. The [test](../test/test_identify.py) requires this failure.
- **An incorrect device model.** The method assumes a deterministic,
  resettable, complete binary transducer. Gaps must not change its state.
  Noise, asynchronous quantization, hidden inputs and long-term drift can
  invalidate this assumption. A prefix check can detect some violations.
- **Physical or encoding limits.** This probe expects prompt pulses,
  complete timestamps and unambiguous edges. The general compiler supports
  widths of 2–16 clocks, a minimum latency per state of 5–260 clocks and
  an extra delay up to 4,096 clocks. It rejects layouts over 32 words.
  The example's 80-clock response deadline is intentionally much shorter.
  For a known reset-on-zero device, try the [counter compiler](periodic.md).
