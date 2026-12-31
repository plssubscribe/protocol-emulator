# What happens when the host stops reading?

In the bridge experiment, a UART command on pin 6 causes a complete SPI exchange on pins 0–3. The reply returns on pin 4. A fourth program records replies and timestamps in its four-entry FIFO. The host writes the programs, starts all four lanes on one edge and remains silent for six commands.

The test compares every reply bit with the expected level on every clock. It also checks the SPI command on each sample edge. Six commands yield six replies. The trace retains the first four, then drops copies while passing the next two bytes onward. The software chooses that behavior with a conditional branch around PUSH. A blocking PUSH before SEND would stall the bridge when the trace filled.

| UART command | SPI response | First reply start, ticks from corresponding input start | Trace |
|---|---|---:|---|
| 05 | F5 | 3,445 | F5 |
| 7C | 00 | 3,445 | 00 |
| 80 | 9C | 3,445 | 9C |
| B9 | 13 | 3,445 | 13 |
| 01 | EA | 3,445 | Full |
| 33 | 41 | 3,445 | Full |

The test presents a new input level before the rising edge numbered zero and observes outputs after each edge. At the default 347 clocks per bit, 8N1 frames take 3,470 clocks each. The SPI peer first observes chip select low before edge 3,303. It sees chip select high again 17 half-periods later, before edge 3,439. The transmit lane drives the reply start bit on edge 3,445. The first four trace timestamps differ by exactly 3,470 clocks modulo 65,536. At the target clock of 40 MHz, 3,445 ticks are 86.125 μs.

## Reproduce the checks

From the repository root, with Verilator, a C++ compiler, Make and Python available, run the focused suite.

```sh
make build/libpinrelay.so
python3 -m unittest discover -s test -p test_protocols.py -v
```

[The tests](../test/test_protocols.py) interact with the [Verilator fixture](../tools/rig.py) through external pins. The host uses the serial loader for all writes and reads. The test code builds expected frames and bus transitions independently of the program generator. The table above is checked in `test_bridge_with_full_trace_fifo`.

## Where else could timing fail?

- **One lane interferes with another.** One test starts a mode 3 SPI transaction, a passive chip-select timer, a stretched I²C write and a UART receiver on the same clock. The timer's timestamp difference must match the peer's measured chip-select width. Another test reloads an active SPI lane as a WS2812 source while checking every tick of a neighboring UART waveform, including during host transfers.
- **Two wrong endpoints agree.** The loopback test sends all 256 byte values at 40 clocks per bit, four at a time. It checks the transmitter against an independent 8N1 frame generator as well as reading the receiver FIFO. Separate tests use 4,167, 347 and 40 clocks per bit, reproduce the older 434-clock UART cadence with its extra idle clock, and exercise a 347-clock receiver with 340-, 347- and 354-clock inputs, a false start and a bad stop.
- **An edge is one cycle late.** An SPI peer checks all four controller modes at half-periods of 5, 8, 15 and 256 clocks. The peer changes MISO on shifting edges and samples MOSI on sampling edges. Another test drives a mode 0 target for exactly eight clocks. A pixel test checks the 24 successive pulse widths and the low interval of the WS2812 example.
- **Released lines are mistaken for driven ones.** The I²C peer resolves open-drain wires with pull-ups. It checks drive ownership, 12 ticks of SDA hold, START and STOP, ACK and NACK, the final controller NACK on reads, and low times extended by 117, 31 or 76 ticks. Both 100 kHz and 400 kHz programs run with successful transfers and address or data rejection.
- **A spurious match fires.** A receiver forwards only 5A to a pulse generator. DA and 58 must leave the output low. Each 5A causes exactly eight high ticks beginning on edge 3,319, followed by a timestamped receipt. A separate relay test forwards two complete UART frames without host intervention.

The negative controls flip one firmware bit per run. Shortening an SPI delay by one tick, reversing its bit order and replacing open-drain SDA with push-pull must each trigger the corresponding assertion. A test failure for an unrelated reason fails the negative control too.

These are digital RTL simulations with ideal pull-ups and clock-aligned stimulus. They establish the stated relationships in clock ticks. Board delay, finite rise times, metastability, post-route timing and electrical compliance require separate evaluation.
