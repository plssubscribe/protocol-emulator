# Five bytes to the control port

Use a dedicated mode-0 SPI bus with active-low CS on UI0, SCLK on UI1,
MOSI on UI2, and MISO on UO0. This SPI link loads and inspects the chip.
The emulated SPI example is a separate program on bidirectional pins.
MISO is driven low while deselected. Do not share it with another output.

Start with a 1 MHz host clock and 40 MHz chip clock. For digital timing
budget at least five chip periods per SCLK half, between CS assertion and
the first rising edge, after the last falling edge and with CS high between
frames. Change MOSI on falling edges and sample MISO on rising edges.
Clock each five-byte frame without deasserting CS in the middle. These
are conservative starting settings for a synchronous model. Check signal
quality and margins on the actual board.

The first byte is `(command << 4) | (lane << 2)`. Set the low two bits to
zero. Follow with four big-endian bytes of payload, filling spare bits
with zero. Ignore the first response byte. The remaining four bytes are
the reply, most significant first. The response is a snapshot at the
eighth rising SCLK sample. The command commits on synchronized CS release.
An incomplete or overlong frame, reserved header bits or an unknown command
sets the sticky host error and commits no data. There is no link checksum.

| Command | Action on commit | Reply |
| --- | --- | --- |
| 0 | No operation | Status |
| 1 | Wipe one lane, including program length, watchdog and both host queues. Mailboxes survive | Status |
| 2 | Append low 16 bits to stopped lane. Full or active store rejects the write | Status |
| 3 | Enqueue low byte in host TX. Full queue rejects the write | Status |
| 4 | Pop the captured RX head if it was valid | Bit 31 valid, 23–8 time, 7–0 data. Empty reads return zero |
| 5 | Launch lanes in low four-bit mask together. Running or empty lanes reject their own start | Status |
| 6 | Stop lanes in low four-bit mask, release pins, clear execution registers and lane faults, preserve code, queues and mail | Status |
| 7 | Set low 16 bits as stall limit on stopped lane. Zero disables the limit | Status |
| 8 | No operation | Upper half 0x4C31 and lower half 16-bit counter |
| 9 | Clear global host error and conflict flags. Persistent conflicts reassert | Status |
| A | Global reset, including code lengths, timers, queues and mail | Status |

The selected lane sets the status response even for a global operation.
A rejected operation raises the global host error. An exception is the
defined empty read, which is a polling operation. If data arrives after
an empty snapshot it remains queued for the next read. Check the subsequent
status for confirmation. A successful host command cannot clear a lane
fault except by wiping, stopping, relaunching or resetting that lane.

| Status bits | Meaning |
| --- | --- |
| 31, 30 | RX nonempty, TX full |
| 29, 28 | This lane running, this lane faulted |
| 27, 26 | Global host error, pin conflict |
| 25, 24 | Incoming mailbox valid, outgoing mailbox full |
| 23–18, 17–13 | Loaded word count, program counter |
| 12–10, 9–7 | TX count, RX count |
| 6–0 | Signature 5 |

On UI3–UI6 the four trigger inputs feed the matching lane. Holding UI7 high
stops all lanes and inhibits launch after synchronization. Program lengths,
mail and queues survive. For a clean start after a failed transaction
use global reset and reload. Outputs UO1–UO4 expose RX pending, UO5 reports
a sticky pin conflict, UO6 combines host and lane faults and UO7 is the OR
of all run flags. UO5 is separate from UO6.

## Host example

[The driver](../tools/host.py) accepts any function that transfers five
bytes in both directions. The following adapter illustrates a dedicated
Linux SPI controller on bus 0, select 0. Use the actual controller number
and a common ground. Verify CS timing on the controller, especially the
delay from the last clock to deselection. The adapter has not been tested
on hardware. Supply a separate chip clock and release reset as described
in the [datasheet](info.md).

```python
import spidev
from tools import asm
from tools.host import PinRelay

port = spidev.SpiDev()
port.open(0, 0)
port.mode = 0
port.max_speed_hz = 1_000_000
chip = PinRelay(lambda frame: bytes(port.xfer2(list(frame))))
chip.clear()
print(chip.timestamp())
chip.load(0, asm.uart_tx())
chip.tx(0, 0x55)
chip.start(1)
print(chip.check(0))
port.close()
```

For simulation substitute `from tools.rig import Rig` and `chip = Rig()`.
Call `chip.tick()` for additional free-running clocks. The rig implements
the same control API by driving the real loader pins on Verilated RTL.
