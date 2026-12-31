# The reply that changes on command 256

A device gives exactly the same reply to each of the first 255 consecutive ones. The next one produces a different pulse. A short training sequence would make this device look like a constant responder. Expanding one code path per state would also overflow a 32-word program store.

For this experiment, we assume a particular kind of device. Once we can recognize its behavior, an eight-bit counter can hold the state. The measured period-256 example needs **12 instructions**.

```sh
make build/libpinrelay.so
python3 -m examples.periodic
python3 -m unittest discover -s test -p 'test_periodic.py' -v
```

## What the learner is allowed to assume

The target is deterministic and starts with an empty run on reset. It accepts binary commands one at a time. Every zero gives the regular reply and resets the run. A one advances the run. Every *N*th consecutive one gives a distinct reply and resets the run automatically. The unknown integer *N* lies between 2 and 256 inclusive. The two observable replies are each described by a fixed pair of clock counts, latency and high width.

This is a narrower assumption than an arbitrary finite-state machine. It makes a longer memory practical. Two different run positions are distinguishable because from one of them the next exceptional reply arrives sooner. Therefore the example really has 256 observable states.

## Two experiments over the chip's SPI interface

The [harness](../examples/periodic.py) installs a target on lane 2 of the Verilated chip. It uses the same [driver and two observers](../tools/identify.py) as the general learner. Simulated jumpers carry request, symbol and reply between package pins. They also carry signals during host transfers. Each query starts the lanes from reset execution state. Each group of at most four requests fits the timestamp FIFOs. The host drains the measurements between groups without restarting the target.

The [learner](../tools/periodic.py) can submit command sequences and read pulse pairs. It has no access to the target instructions, counter or internal signals.

| Trial | Commands | What it tests |
| --- | --- | --- |
| Find the boundary | 256 ones | The first reply is regular. The first different reply identifies *N*. Check the remaining measurements against that hypothesis. |
| Interrupt and repeat | *N* − 1 ones, a zero, then 2*N* ones | A zero exactly at the boundary must cancel. The two subsequent exceptions must be exactly *N* commands apart. |

The default run used 256 and 768 commands, or 1,024 measurements in 1,455,080 simulated clocks including configuration and SPI readback. The regular pulse first went high at sample 6 and stayed high for 5 clocks. The exceptional pulse began at sample 13 and stayed high for 14 clocks. The first high request sample is numbered 1.

## One counter, two paths

The compiler emits SETX with *N* − 1 and then drives the response low. This preserves the fixture's first five output states after START, one released clock followed by four low clocks. The request input passes through two synchronizers. On a one, LOOP decrements a nonzero X and branches to the regular pulse. At zero it falls through to the exceptional pulse. No per-state table is stored.

The original fixture has a separate cancellation pulse followed by a reset. The learned program reloads X **before** the shared regular pulse on a zero. SETX costs the same single clock as LOOP on the ordinary path. For the measured device the exceptional path needs seven more clocks before its rising edge. Its final jump and counter reload count as part of the high time.

The compiler supports regular latency 6–261 clocks, an additional 0–4,096 clocks before the exceptional reply, regular widths 2–17, and exceptional widths 3–18. The two pulses must differ. These are encoding limits. The probe's timeout and the comparison fixture's 80-clock command budget can restrict the experiment further.

## Three different kinds of evidence

1. **Observations.** The two traces identify the parameters within the stated family. A device with hidden modes could match these traces and change behavior later. Without access to the original binary the following full comparison would be unavailable.
2. **Binary comparison.** Once learning is finished, the [checker](../tools/certify.py) examines both binaries independently. It reaches 256 paired armed states and checks both commands at each one. All 512 transitions match under its handshake assumptions. The example also compares startup drive separately. The [tests](../test/test_periodic.py) sweep all 255 allowed periods with a faster software observation oracle and check the resulting binaries.
3. **RTL replay.** A fresh 771-command input places exceptional replies at commands 257 and 771. The two lanes agree at every edge across 16,224 clocks with no SPI traffic during the race. A deliberately different period of 255 gives a shortest counterexample of 255 ones. The pin test agrees for the first 254 and observes the mismatch on the next one.

The tested fixture and its replacement run in simulation. No external-device timing, analog behavior or equivalence outside the stated handshake is inferred.

## Try every period

Run these commands from the root after the usual build. The first uses
the actual WebAssembly worker from the distributed lab. The second runs
a separate compiler and decoder. They leave the complete word images,
observations per case and first wrong tick in `build/counters.csv`.

```sh
make build/libpinrelay.so
node lab/periods.js
python3 test/counters.py
```

The [worker test](../lab/periods.js) learns periods 2 to 256 inclusive.
It observes output pulses directly on the simulated pins and injects a
one-clock delay in a second run for each period. To keep the graph legible
the viewer applies up to 251 leading ones, then starts the displayed
timeline at tick zero. For period 256 the fifth visible command is the
256th request. The [cross-check](../test/counters.py) compares all 255
images against Python. Two edges per state give
2 × (2 + 3 + … + 256) = **65,790 transitions**. Startup matches on all
images. The shortest witness for each delayed program consists of exactly
as many ones as its period.
