# A 10 Mbit/s Ethernet frame in four clocks per bit

At 40 MHz a Manchester half-bit lasts just two instructions. One must change the pins. Can the other instruction do enough work to keep the stream going?

PinRelay transmits a complete, untagged Ethernet II frame in RTL with the host idle throughout the burst. It supports arbitrary payloads up to 46 bytes, including values with no repeating pattern. A second demonstration sends 1,500 bytes by compiling a repeating message into counted loops. The host chooses the frame and computes its CRC32. The chip generates the preamble, serializes the bytes, performs Manchester encoding and enforces the idle gap.

| RTL experiment | Frame including FCS | With preamble and SFD | Driven clocks | At 40 MHz |
| --- | ---: | ---: | ---: | ---: |
| Default example | 64 bytes | 72 bytes | 2,304 | 57.600 µs |
| Repeated payload | 1,518 bytes | 1,526 bytes | 48,832 | 1,220.800 µs |

These are digital waveforms for a logic analyzer. Keep UIO0, UIO1, UIO6 and UIO7 isolated from external drivers. **Do not connect these outputs directly to an Ethernet cable.** An actual 10BASE-T port requires a suitable physical interface, including electrical signaling and isolation. The demonstration does not implement link pulses, carrier sense, collision handling, reception or autonegotiation.

## Try it

```sh
make build/libpinrelay.so
python3 -m examples.ethernet --vcd build/ethernet.vcd --pcap build/ethernet.pcap
python3 -m examples.ethernet --long
python3 -m examples.ethernet --hex 00ff55aa
python3 -m unittest discover -s test -p 'test_ethernet.py' -v
```

Open the VCD in a waveform viewer. At 125 ns the serial source asserts valid. At 275 ns the encoded output starts its first low half-bit. At 325 ns the rising transition signals a one. Zoom in at 6.675 µs to see the first bit of the destination address.

Open the PCAP in Wireshark. Its one record comes from decoding UIO0/1 after simulation, with a relative timestamp of zero. It omits the preamble, delimiter and FCS as many capture interfaces do. The [decoder](../examples/ethernet.py) checks all three before export. The default local test uses EtherType 0x88B5 and two locally administered addresses.

On an isolated board with a 40 MHz clock and configured [host](host.md), use four idle lanes with empty queues.

```python
from tools import ethernet

packet = ethernet.frame(bytes(range(46)))
ethernet.load(chip, packet)
chip.start(15)
# After all four lanes halt, read two timestamped records from chip.rx(3).
```

The two lane 3 tags are 0x55 and 0xD5, marking launch and completion. The first is two ticks before the first Manchester output. The second follows the frame and a 384-clock idle interval. Subtract the timestamps modulo 65,536, then subtract 386 to recover the driven clock count. For the example above the timestamp difference is 2,690. To repeat with unchanged programs after draining both records, refill the four FCS bytes with `for b in packet[-4:]: chip.tx(2, b)` and issue another `chip.start(15)`. A new payload needs a new program load.

## Where the frame fits

The [compiler](../tools/ethernet.py) uses the program stores as data sources. Byte indices start at the destination address. Every payload shorter than 46 bytes is zero-padded before computing FCS.

| Lane | Words for a minimum frame | Job |
| --- | ---: | --- |
| 0 | 32 | Supply bytes 29–59 with 31 literal SENDs, then halt |
| 1 | 32 | Supply bytes 2–28 with 27 literal SENDs, then forward lane 0's stream |
| 2 | 31 | Generate seven 0x55 bytes and 0xD5, insert bytes 0 and 1, shift the mailbox stream and drain four preloaded FCS bytes |
| 3 | 22 | Read serial data and valid from UIO6/7 and drive complementary Manchester levels on UIO0/1 |

A minimum frame uses exactly 60 body bytes plus four FCS bytes. The entire body fits because the serializer itself holds two byte literals. Neither byte-source lane needs a pointer or a RAM.

For longer payloads the compiler greedily replaces repeated blocks of 1–16 bytes with SETX and LOOP. Each loop has at most 256 passes. No loop crosses a store boundary. The compiler rejects frames that cannot fit this layout. A 1,500-byte string of arbitrary data generally will not fit. The long example uses 187 copies of `PinRelay` plus `done`, consuming 2, 29, 31 and 22 words.

## Why the mailboxes never insert a gap

The first byte is waiting long before the serializer needs it. In each subsequent mailbox byte, bits 0–6 each use three OUT ticks and one LOOP tick. The last bit has a different schedule.

| Offset from bit 7 | Work |
| ---: | --- |
| 0 | OUT shifts the last bit |
| 1 | BR selects another mailbox byte if present, or switches to the FCS queue |
| 2 | RECV or PULL takes the next byte |
| 3 | SETX prepares the next seven loop passes |
| 4 | OUT begins bit 0 of the following byte |

The BR samples mailbox occupancy 29 clocks after the previous RECV. The byte producer needs only a few clocks after a slot opens. In the forwarding loop on lane 1, RECV, TX2RX and SEND precede the test for more mail. A literal sender on lane 0 can refill on the tick after consumption. Even the boundary between two compressed blocks allows time for LOOP, SETX and SEND before lane 1 checks. Only the end of the stream leaves a mailbox empty. Changing these instruction schedules requires checking that assumption again.

## Two instructions per half-bit

The serializer supplies a raw bit on UIO6 for four ticks and marks the burst on UIO7. Lane 3 sees both through the normal two input registers. The pin windows overlap, so no external jumper is required. In the RTL model a serial bit placed at tick *t* appears as a Manchester cell starting at *t* + 6.

| Half of the cell | First tick | Second tick |
| --- | --- | --- |
| First | DRIVE the inverse bit on UIO0 and its complement on UIO1 | Branch on valid to select normal or final cell handling |
| Second | DRIVE the bit on UIO0 and its complement on UIO1 | Branch on the next serial bit |

The encoder duplicates one branch path to make the fall-through destinations line up. No loop bookkeeping is needed. The last bit takes a path that holds the correct second half before floating both outputs. A 96-bit idle interval follows. The host has no timing-critical work after START.

## Checks and boundaries

The [tests](../test/test_ethernet.py) compare every output tick to the requested bits, check byte boundaries, both final polarities, repeated use, padding, the long burst and program-capacity errors. A separate observer decodes only the Manchester pair. It runs a left-shifting checker with polynomial 0x04C11DB7 over the frame and transmitted FCS, expecting residue 0xC704DD7B. Flipping a whole encoded bit preserves the Manchester shape but fails CRC. A single distorted sample fails the line-code check.

The default simulation samples a driven pad on the next clock. One extra test delays the serial path by *D* whole ticks and valid by *V* ticks. WAIT anchors the encoding schedule to valid, so the data branch sees sample number *2 + V − D* of a four-sample bit cell, numbering from zero. The test exercises all four sample positions with fixed digital delays. This is a check of instruction scheduling. Pad delays, output skew, jitter and oscillator tolerance require physical validation.

This is a one-frame transmitter with 10 Mbit/s signaling during the burst. SPI loading limits the sustained frame rate. The signal timing here assumes 40 MHz regardless of the maximum clock reached in a separate physical build.

For reference see [IEEE 802.3](https://www.ieee802.org/3/) clauses 3, 4 and 7, [Analog Devices EE-269](https://www.analog.com/media/en/technical-documentation/application-notes/EE-269.pdf) for Manchester polarity, and [RFC 9542 §3](https://www.rfc-editor.org/rfc/rfc9542.html#section-3) for local experimental EtherTypes.
