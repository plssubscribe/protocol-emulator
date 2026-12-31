# A USB token from four tiny programs

The host supplies four bytes. None contains a check bit or a precomputed
line symbol. Three engines generate the packet and a fourth watches the
two output wires. The same silicon ran the UART bridge. Only the programs
and clock rate change.

This is a low-speed **token transmitter and line monitor** at the digital
interface. It handles IN, OUT and SETUP tokens. It does not enumerate
devices, receive arbitrary packets or implement a USB host controller.
A [separate receiver image](usb-rx.md) turns another copy of PinRelay into a
token listener. The demonstration runs at **30 MHz**, giving exactly 20 system clocks per
1.5 Mbit/s symbol. Running the same image at 40 MHz would give the wrong
line rate. The board and electrical interface have not been tested.

## Connect two chips in simulation

```sh
make build/libpinrelay.so
python3 -m examples.usb_link --pid IN --address 12 --endpoint 8 --ppm 15000
```

[The virtual cable](../examples/usb_link.py) carries just two logic levels.
Two instances of the complete Verilated chip run on independent schedules.
The receiver sees neither a bit clock nor a packet-start signal. Here the
transmitter's clock period is 1.5% longer. The receiver reports IN, address
12, endpoint 8, CRC5 of 31 and one inserted bit. The [link regression](../test/test_link.py)
also checks nominal and −1.5% clock period offsets for three token patterns.
These are discrete digital samples, without an electrical channel model.

## Follow one packet

```python
from tools import usb
chip.clear()
for lane, words in enumerate(usb.images()):
    chip.load(lane, words, timeout=1000)
for byte in usb.token("IN", address=12, endpoint=8):
    chip.tx(0, byte)
chip.start(15)
```

This example deliberately exercises a stuff bit immediately before EOP.
The eleven-bit field is 1036. The high address/endpoint bit followed by
the five transmitted CRC bits forms a run of six ones. Check bit insertion
by decoding the last two transitions.

| Lane | Words | What it does |
| --- | ---: | --- |
| 0 | 12 | Shift out eight SYNC bits, eight PID bits and eleven field bits. Each mailbox byte represents one unencoded bit. UIO0 mirrors the shift. |
| 1 | 32 | Pass SYNC and PID unchanged. Calculate CRC5 over just the eleven field bits, append the complemented remainder and send a terminal marker. Log the check value. |
| 2 | 29 | Stuff a zero after every sixth one, apply NRZI and drive J, K and SE0 on UIO6 and UIO7. |
| 3 | 10 | Observe the actual line levels through the input synchronizers. Timestamp the first K, SE0 and return to J. |

The source cannot overwrite a mailbox. A stuffed bit costs 20 clocks at
the encoder while its input remains pending. Backpressure propagates up
the chain without a separate handshake wire. Keep the RX FIFOs of lanes
1 and 3 empty at launch. Wait for all four lanes to finish and drain one
record from lane 1 and three from lane 3 before repeating.

## How to shift a CRC without a CRC instruction

Lane 1 loads 31 into RX. For each data bit, two conditional branches select
the feedback path when the data bit differs from RX bit zero. IN shifts RX
right with a zero sampled on UIO2, which this lane holds low. The feedback
path XORs the shifted value with 0x14, the reflected taps for
`x^5 + x^2 + 1`. Finally XOR with 31 and serialize the five low bits.
UIO3 exposes this last shift. The testbench independently consumes the
field and CRC in wire order using a left-shifting checker with taps 0x05.
A valid token leaves residue 0x0C.

The zero-fill trick requires output readback through the I/O path. The
testbench models a digital pad loopback. Keep UIO0, UIO2 and UIO3 isolated
from external drivers. The bus signals here are logic representations,
with D− on UIO6 and D+ on UIO7. Use a digital analyzer for the demo.
Do not connect these pins directly to a USB cable. A real port needs an
appropriate PHY and direction control, pull resistors and electrical validation.

## Why the encoder stays on schedule

Use the RECV acceptance edge as tick 0. Both branches reach the J/K
decision at tick 6 and change the output at tick 8. In the zero path
the state flips and the ones budget resets. A one holds the state and
consumes one unit of budget. Both paths normally reach RECV at tick 20.
On the sixth one the lane fabricates a zero locally and branches to the
bit test at tick 22, exactly when a normal symbol would reach that test.
The terminal marker instead drives SE0 for 40 ticks and J for 20 ticks
before release. The watcher polls the two wires sequentially, so its SE0
observation can be one tick late. The decoder checks every output tick.

## Run the experiment

```sh
make build/libpinrelay.so
python3 -m unittest discover -s test -p test_usb.py
PINRELAY_USB_ALL=1 python3 -m unittest discover -s test -p test_usb.py
```

The longer run covers the full set of three PID choices and 2,048
address/endpoint patterns. The test treats these as bit patterns, including
addresses and endpoints with no assigned real device. It checks every
symbol width and transition, bit stuffing through the last bit, field
order, CRC residue, end sequence and monitor receipts. The test does
not model transceiver delay or asynchronous sampling of external traffic.

See the [four programs](../tools/usb.py), [wire decoder](../test/test_usb.py)
and the [USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification),
sections 7.1.8–7.1.10 and 8.3–8.4.
