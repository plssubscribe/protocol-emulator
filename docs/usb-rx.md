# A low-speed token receiver in 120 words

The [transmitter](usb.md) has a complementary receiver. One PinRelay can run either set of programs. The loopback test loads two separate RTL instances and connects only the two digital line levels. The transmitter sends IN to address 12, endpoint 8. The receiver finds the start, tracks the bit clock, removes a stuffed bit immediately before end of packet, checks the token and reports the original fields and CRC5 value 31.

Both images use a **30 MHz clock** for nominal 1.5 Mbit/s signaling. D− is UIO6 and D+ is UIO7. UIO2 and UIO4 are actively driven by the receiving chip for local feedback. Leave those pins isolated. This is a digital experiment. Do not connect a USB cable directly to PinRelay. An external PHY and electrical validation would be needed for a real port.

## Follow the wire

| Lane | Words | Work done during the packet | Host records |
| --- | ---: | --- | --- |
| 3 | 32 | Detect start and transitions, track timing, decode NRZI, recognize the line ending | 1 for an accepted ending, 0 for an error |
| 0 | 31 | Check the SYNC pattern and discard each required stuffed zero | Count of discarded bits, or 255 on error |
| 1 | 32 | Check the 32-bit unstuffed length and evaluate CRC5 | Zero on a match, 1–31 for a CRC error, 255 for a length error |
| 2 | 25 | Assemble bytes and recognize the exact OUT, IN and SETUP PID encodings | PID, validity flag, low and high bytes of the field plus CRC |

### Tracking a clock that drifts

J means D− high and D+ low. K is the reverse. The receiver arms during idle and anchors its first window to K. In either state, it checks the currently high wire at offsets 14, 16, 18, 20, 22, 24 and 26 ticks from the last timing reference. When this wire falls, the opposite wire is checked one tick later. A transition to the opposite symbol emits zero and makes the detection tick the new reference. If both wires are low, the program recognizes a candidate end of packet.

When there is no transition, the program emits one. The next search begins 20 ticks after the start of the previous search. This lets the receiver coast through consecutive ones and correct its phase on the next zero. Stuffing provides recurring transitions. The tests vary the source bit period between 19.6 and 20.4 receiver clocks while keeping the receiver image and its clock fixed.

### Checking the result

The recovered bit stream travels through the ring as zero or one, with 128 as the end marker. The SYNC check requires seven zeros followed by a one. That last one counts toward the first stuffing run. Lane 1 starts with a remainder of 31 and checks the eleven payload bits followed by the five transmitted check bits. It XORs the reflected final remainder with 6, the expected residue in this orientation. The tests independently construct the check bits using an MSB-first checker.

PinRelay has no direct instruction to shift a mailbox bit into RX. Lane 2 exposes the bit on UIO4, holds it for two extra ticks, then samples the synchronized pin with IN. Lane 1 uses the same pad feedback path on UIO2 for a zero-fill right shift. The tests model ideal digital pad feedback. Actual pad timing remains unverified.

## Reproduce

```sh
make build/libpinrelay.so
python3 -m unittest discover -s test -p 'test_usb_rx.py' -v
```

The [tests](../test/test_usb_rx.py) cover two-chip loopback, 120 valid cases across three PID choices, eight fields and five source periods, all sixteen individual field or CRC bit flips, and eight malformed examples. The latter include missing or incorrect stuffing, bad SYNC, unsupported PID, short and long tokens, and short or prolonged end signaling.

With a configured host object and a controlled digital stimulus source, the [programs](../tools/usb_rx.py) load as follows.

```python
from tools import usb_rx

chip.clear()
for lane, words in enumerate(usb_rx.images()):
    chip.load(lane, words, timeout=1000)
chip.start(15)
# Present idle J followed promptly by one token. Allow all lanes to finish.
result = usb_rx.read(chip)
```

The host reads flags and splits the captured fields. All timing recovery, unstuffing, PID validity and CRC decisions run inside the four lanes. `read` raises `BlockingIOError` while a lane is still active, `ValueError` for rejected packets and `RuntimeError` for hardware faults or stranded mail. Clear and reload after errors. At this timeout the source must begin within about 33 µs of arming. Use a host deadline as well. A malformed line can stay inside an active polling loop that never reaches a blocking instruction.

## Limits

This is a one-shot token receiver. It does not enumerate, respond to transactions or receive arbitrary data packets. End detection spot-checks both-low near tick 31 and return to J near tick 47. It cannot certify exact SE0 width or rule out glitches between samples. The digital tests exercise selected phase and frequency offsets. They establish neither a universal tolerance bound nor USB electrical compliance.

See the [USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification), sections 7.1.8–7.1.10 and 8.3–8.4.
