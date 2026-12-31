# Seeing two pulses shorter than one clock

Connect a repeating digital source to UIO0. At an eight-clock period the two pulses in this example fall between sample edges. The entire 128-bit capture is zero. Shorten the external period by **one sixteenth of a clock** and keep everything else fixed. The same chip and programs now recover both high intervals.

![Chronological and phase-ordered samples recorded by PinRelay in the RTL experiment](images/scope.svg)

The chip samples **once per clock**. Sub-clock spacing appears only when the host reorders observations of different repetitions. This requires an externally known repetition period and a stable waveform. It cannot resolve a unique short glitch.

## Run the experiment

From the repository root, build the existing Verilator fixture. The second command prints the observations and regenerates the figure. Omit the SVG option to print results only.

```sh
make build/libpinrelay.so
python3 -m examples.scope --svg docs/images/scope.svg
python3 -m unittest discover -s test -p test_scope.py -v
```

[The fixture](../examples/scope.py) evaluates an external binary source at each rising sample edge. Fractional times exist only in this stimulus calculation. Only a pin level reaches the Verilated chip. The [reconstruction](../tools/scope.py) receives the chip's SPI readback and the independently supplied period. It receives no pulse positions, widths or expected number of edges.

The simulated period is 127/16 clocks, or 198.4375 ns at the target 40 MHz. The fixture starts the first high 19/128 clocks into each period and the next high 376/128 clocks later. Those offsets deliberately fall between phase bins. The external source resets to the same phase at the start of the eight-clock control.

| High interval | Fixture duration | Recovered high bins | Estimated duration at 40 MHz | Ideal width bound |
|---|---:|---|---:|---:|
| First | 90/128 clocks | 3–13 | 17.1875 ns | 15.625–18.75 ns |
| Second | 62/128 clocks | 50–57 | 12.5 ns | 10.9375–14.0625 ns |

## Where the samples come from

Two neighboring lanes see the same pin. One packs eight consecutive IN instructions into a byte, then spends eight clocks moving and storing data while its neighbor samples. They trade places every eight clocks. Two input flops mean the first IN executes two clocks after the first pin sample. The recorder takes one sample on every clock for 128 clocks. The programs all halt within 144 clocks after START, before any host reads are needed.

The first 64 bits fill both local FIFOs. For bits 64 through 127 the first listener sends its byte around the ring. The second listener sends its own byte first, then forwards its neighbor's. Two other lanes provide storage. This inversion keeps both listeners on schedule. A host that sorts by timestamp would scramble the second half.

| UIO0 role | Lane | Words | Eight-bit blocks in FIFO order | PUSH offsets from first sample |
|---|---:|---:|---|---|
| First listener | 3 | 19 | 0, 2, 4, 6 | 11, 27, 43, 59 |
| Second listener | 0 | 22 | 1, 3, 5, 7 | 19, 35, 51, 67 |
| Collector and forwarder | 1 | 11 | 9, 8, 11, 10 | 86, 90, 102, 106 |
| Final collector | 2 | 6 | 13, 12, 15, 14 | 121, 125, 137, 141 |

The driver rotates the lane assignments for any of the eight UIO pins. It checks all four statuses, FIFO occupancies and all timestamp offsets modulo 65,536, then restores chronological order. Reloading is unnecessary after a successful read.

## From 128 samples to 127 phases

For a known period of *M/B* clocks, each tick advances *B* phase bins modulo *M*. Here *B* is 16 and *M* is 127. Sample *n* belongs in bin *(16n) mod 127*. The numbers are coprime, so all 127 positions occur before the first repeat. Samples 0 and 127 revisit the same phase, exactly 16 periods apart. Unknown launch phase rotates the result. Pulse widths are unchanged, including across bin zero.

In general, 128 samples visit at most the smaller of 128 and *M / gcd(M, B)* distinct bins. The eight-clock control has *M* = 128 and visits only eight. The software refuses to fill the missing bins. A wrong supplied period can still produce a plausible reconstruction. The source must be characterized separately.

## What the bounds mean

With bin spacing Δ and worst-case sample timing error ε, require ε below Δ/2 and **every high and low interval longer than Δ + 2ε**. Timing error includes accumulated period mismatch, jitter and any uncertainty at the sampling aperture. Under these assumptions adjacent samples remain ordered. A transition lies between the last old level and the first new level, expanded by ε at either end. Their midpoint has at most Δ/2 + ε error. Subtracting two edge estimates gives a width bound of ±(Δ + 2ε).

If repeated visits disagree, the driver marks that bin unknown. With nonzero uncertainty and opposite stable neighbors, the edge lies within ε of the disputed phase itself. Other conflicts are rejected. A constant record contains no measurable edge pair. Features that violate the separation assumption may disappear entirely.

[Tests](../test/test_scope.py) move a single high through all 128 raw positions, rotate through all 127 phase bins with sampled timing offsets bounded by ±3/128 clock, and exercise a source off by ±100 ppm with an additional ±1/128 clock of jitter. For that last case, the total error budget is 127 × 0.0001 + 1/128 clock across the record. The tests also check rollover, all eight pins, a deliberately late collector, repeated-phase conflicts and a different three-pulse waveform.

## Using the host driver

Use a dedicated idle chip with an empty ring and drained queues. This replaces all four programs. Supply a repetitive digital input at compatible logic levels, ideally from a source sharing a frequency reference with the chip clock. The following assumes a [host driver](host.md) called `chip` and the stated external period.

```python
from fractions import Fraction
from tools.scope import Recorder, fold

scope = Recorder(wire=0)
scope.load(chip)
chip.start(15)
while any(chip.check(i)["running"] for i in range(4)):
    pass
record = scope.read(chip)
profile = fold(record, Fraction(127, 16))
print(profile.pulses(uncertainty=Fraction(3, 128)))  # Example budget in clocks
```

The nominal 1.5625 ns grid is a property of the chosen frequency ratio. The input still traverses pads, a mux and a synchronizer. Real pulse transmission, oscillator stability, threshold behavior and metastability require board measurements. No analog waveform, silicon resolution or sub-clock output capability is inferred from this digital experiment.
