# Do the two binaries agree after every possible command history?

For the [replacement experiment](../examples/replace.py), **yes, for response pulses under the handshake below**. The fixture counts commands in X. The learned program encodes that history in the instruction address. The [checker](../tools/certify.py) decodes both instruction images independently of the learner and compiler. It needs no guessed state bound, transition table or training trace.

The 29-word learned image has one visible difference before the first command. On the first clock after START the fixture executes SETX and leaves its response pin released. The replacement drives low immediately. Both drive low from the second clock. The optional **30-word aligned image** also matches the fixture's response-pin enable and level from START.

## Try it

Run from the root with the simulation environment configured. This builds the fixture, learns from actual pin observations, compiles the replacement and writes the original, learned and aligned images as hexadecimal words. The checker itself only needs Python.

```sh
make build/libpinrelay.so
python3 - <<'PY'
from pathlib import Path
from examples.replace import fixture, probe
from tools.asm import assemble
from tools.certify import align_startup
from tools.identify import compile_lane

original = fixture()
replacement = assemble(compile_lane(probe(original).machine))
aligned = align_startup(original, replacement)
for name, image in (("original", original), ("replacement", replacement), ("aligned", aligned)):
    Path(f"build/{name}.hex").write_text("".join(f"{word:04x}\n" for word in image))
PY
python3 -m tools.certify build/original.hex build/replacement.hex
python3 -m tools.certify build/original.hex build/aligned.hex
python3 -m unittest discover -s test -p test_certify.py -v
```

The Python API `compare(left_words, right_words)` returns both decoded machines, the discovered state pairs and a shortest distinguishing command sequence if one exists. A program outside the supported subset raises an error. The CLI uses exit codes 0 for equivalent, 1 for a separating sequence and 2 for invalid input or an unsupported program.

## One extra word for startup

The pulse experiments observe command timing. They cannot tell whether an idle low was actively driven on the first startup clock. Startup alignment therefore needs both binaries and runs separately after learning.

The function `align_startup(reference, candidate)` first checks the complete response product and decodes the first five clocks of both programs. It returns a fresh list unchanged if startup already agrees. Here the reference drives P2 one tick later. A single `DELAY 1` (0x2000) at the start of the learned program reproduces that released tick. Every absolute BR, JMP and LOOP destination moves up by one, so even a jump back to the original entry point skips the new delay.

The helper decodes the relocated image again, checks the arming deadline and requires equal startup traces and response pulses. It rejects a full store that needs a prefix, a candidate that is already late, differing pulse behavior and unsupported images. The tests compare the fixture and aligned replacement through the actual Verilated output-enable and output-data pins on every clock from launch through all ten paired transitions.

## Contract at the pins

- Start from the ordinary lane START state with watchdog disabled. Keep request P0 low for at least two clocks before START and for at least five clocks after it. Use a single owner of response P2, with no reset, abort, reprogramming or other interference during operation.
- On a request, present a binary symbol on P1 and assert P0. Keep both stable through the falling edge of P2. The request may stay high longer. Between requests keep P0 low for at least five clocks. P1 can change freely while P0 is low.
- Count the first sampled high on P0 as clock 1. The first clock with a high response **after** its rising sampling edge is the latency. The width counts consecutive high output clocks. The model uses the two input synchronizer stages and integer instruction timing.

## The finite certificate

Both binaries contain five reachable armed states. The table uses the original 29-word replacement addresses. In the aligned image these PCs are 3, 8, 13, 18 and 23. The table shows every paired transition reached from startup. A cell gives **latency / width → next pair**, in chip clocks. State names are for this table only.

| Pair | Counter PC, X | Replacement PC, X | Command 0 | Command 1 |
|---|---|---|---|---|
| A | 3, 4 | 2, 0 | 6 / 5 → A | 6 / 5 → B |
| B | 3, 3 | 7, 0 | 6 / 5 → A | 6 / 5 → C |
| C | 3, 2 | 12, 0 | 6 / 5 → A | 6 / 5 → D |
| D | 3, 1 | 17, 0 | 6 / 5 → A | 6 / 5 → E |
| E | 3, 0 | 22, 0 | 6 / 5 → A | 13 / 14 → A |

The first pair is A. For either next symbol, both sides emit the same pulse and move to another pair in the table. Induction therefore covers every finite word and every finite prefix of an infinite stream.

## Why the gaps do not need a bound

The decoder accepts only DRIVE of P2, DELAY, WAIT on P0, BR on P1 or always (including inverted conditions), SETX and LOOP. It rejects unsupported and noncanonical words even in dead code. At an instruction boundary only PC, X and the P2 drive state affect future behavior. A delay adds its exact clock cost. No supported instruction can read the free-running time, the queues or the stall counter. With timeout disabled, even wrap of the latter leaves a blocked WAIT unchanged.

1. From START, check the quiet setup clocks and require a driven-low response and a blocked WAIT for request high. More idle clocks leave this state unchanged.
2. Execute both symbols from each armed state. The synchronizer contributes two clocks before the first high request reaches WAIT. Measure the first high interval. A repeated instruction-boundary state without a completed response is a rejected cycle.
3. At the response fall, two buffered high request samples remain even if the source releases on the very next clock. Check those two clocks and require a blocked WAIT for request low. Extra high time is harmless. Then consume five low samples. Check quiet outputs, independence from idle P1 and the next blocked WAIT for request high. Additional low time is harmless too.
4. Enumerate every reachable armed state. Traverse pairs breadth-first, checking both timed outputs before adding successor pairs. An output mismatch produces a shortest witness. Equivalent implementations need not have the same number of states.

## Attempts to break it

[The tests](../test/test_certify.py) run both binaries on the Verilated chip and check all ten paired transitions at every output clock. They vary high and idle durations and include an idle interval over 65,536 clocks. Separately, shortening the long high by one clock or delaying its start by one clock gives the same shortest witness, **11111**. The first four requests agree on RTL. The fifth produces the predicted mismatch. Counter variants with periods 255 and 256 also yield a 255-command witness.

This is an exhaustive check of these decoded instruction images under the stated assumptions. The wire tests connect that decoder to concrete RTL behavior. They do not prove the RTL implements every instruction for all possible images. For a genuinely opaque external peripheral, only measurements and the learner's explicit behavioral assumptions remain available.
