# Capture a wire and replay its timing

A part answers a request with two short pulses. Can a second board reproduce that reply before anyone knows the encoding? PinRelay can measure the time between transitions, compile those measurements into ordinary instructions and drive another pin with the same spacing. This example uses the standard ISA and host port throughout.

## Run the round trip

```sh
make fast
python3 -m examples.learn
```

The [fixture](../examples/learn.py) supplies eight edges to UIO0. Only the sampled levels and 16-bit timestamps reach the [compiler](../tools/replay.py). It produces 17 words for lane 2, which drives UIO4. The fixture then disconnects the original stimulus and models a jumper back to UIO0. Both observers capture again.

| Measurement | Result in clock ticks |
| --- | --- |
| First capture, raw timestamps | 65513, 0, 37, 39, 16571, 16582, 20682, 20691 |
| First capture, successive gaps | 23, 37, 2, 16532, 11, 4100, 9 |
| Replay, independently captured gaps | 23, 37, 2, 16532, 11, 4100, 9 |

The first pulse crosses zero on the hardware timer. The fourth gap needs more than four DELAY instructions. The compiler emits 16 clocks of DRIVE, one SETX, four passes of a 4,096-clock DELAY plus a LOOP clock, and a final 127-clock DELAY. The total is exactly 16,532 clocks.

## Why the timing survives

Each physical wire is visible to two neighbor lanes. For two to four edges one observer suffices. For five to eight, both observers start together and wait for every transition. One records odd-numbered transitions and the other records even-numbered ones. Each RX FIFO has four slots. Both programs halt before the host drains them, so host speed does not affect the measured intervals. The host checks a sequence number and the level in every record, then interleaves them in capture order. Sorting by timestamp would scramble the first pulse above.

Suppose the first input register samples a change on tick *t*. The second register updates on *t* + 1. WAIT sees the new level on *t* + 2. PUSH records the counter on *t* + 3. Subtraction cancels the three-tick offset. An individual timestamp can be corrected by subtracting three modulo 65,536. A change driven by another lane reaches the first input register on the next tick in the ideal loopback model.

The host subtracts successive timestamps modulo 65,536. A raw timestamp pair cannot tell whether extra full counter periods elapsed. To bound that ambiguity, [Probe.load](../tools/replay.py) configures a 60,000-clock watchdog. There is at most one intervening PUSH before the next WAIT. Therefore a successfully observed gap can be at most 60,001 ticks, safely below one wrap. A missing transition times out and invalidates the capture. Leave the watchdog enabled and start the source promptly after arming.

## Try it on an isolated logic line

Use a source with the correct logic levels and a shared ground. Hold it idle high before starting, then supply exactly eight edges. The following assumes an idle chip configured as a `tools.host.PinRelay` instance. Loading the probe replaces any programs on lanes 0 and 3. Keep the output pin UIO4 disconnected from other drivers.

```python
from tools.replay import Probe, intervals, playback

probe = Probe(wire=0, idle=1, edges=8)
probe.load(chip)
chip.start(probe.mask)

# Trigger the external burst now. Wait until both lanes have stopped.
while any(chip.check(lane)["running"] for lane in probe.lanes):
    pass
events = probe.read(chip)
print(intervals(events))
chip.load(2, playback(events, pin=0, lead=8, tail=8))
chip.start(1 << 2)
```

Playback drives push-pull idle for eight ticks, emits the measured transitions, holds the final level for eight ticks, then releases the pin. The lead and tail are chosen boundary conditions. Only intervals between captured edges are learned. Lead and tail can each be set to 1–16 clocks. Use a pull resistor if the line needs a defined state after release.

## What it can miss

- Require a minimum of two sampled ticks between transitions. A one-tick pulse can be lost or distorted while a listener issues PUSH. A completely missed pulse can leave a plausible-looking recording. No software check can recover edges absent from the samples.
- The limit is eight transitions, or seven intervals, per burst. Longer traces need another strategy. Very long gaps can exhaust the 32-word output store. The assembler rejects oversize images without clipping the timing.
- The probe is for binary, single-wire timing on a known idle level. It does not infer bus ownership, protocol meaning or analog signal properties. The output is actively driven, so avoid connecting it to a shared open-drain bus.
- The measured equality is in synchronous RTL. At 40 MHz a tick is 25 ns. Asynchronous edges are quantized by sampling and can shift by a clock near the sampling aperture. Pad delay, oscillator error and metastability are outside this model.

[Replay tests](../test/test_replay.py) compare every driven edge to the source timeline and independently recapture it. They cover all eight wires, both idle levels, timer wrap, minimum gap, the upper watchdog boundary, stalled capture, invalid records and compile-time overflow.
