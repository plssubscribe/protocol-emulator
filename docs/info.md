## How it works

PinRelay runs four short programs at the same time. Each engine has 32 words
of writable code, two shift registers, a loop counter and a timer. A word
can drive a group of pins, wait for a level, shift a bit, take a branch or
exchange a byte. A mailbox connects each engine to the next, including
engine 3 back to engine 0. No protocol is fixed in the silicon.

Each engine sees four consecutive bidirectional pins. Start at pin 0, 2,
4 or 6 for engines 0, 1, 2 or 3 respectively and wrap after pin 7. Two
engines may observe the same wire. A double output claim disables both
drivers on that wire and raises the conflict flag. An external device
driving against the chip cannot be detected this way.

The control link is SPI mode 0, MSB first. Keep CS high between five-byte
frames. The first byte contains the command in bits 7 through 4 and engine
number in bits 3 and 2. Bits 1 and 0 are zero. The remaining four bytes
carry big-endian data in both directions. The engine executes the command
when CS returns high. Outputs 1 through 4 indicate pending timestamped
receive data. Output 5 flags conflicting claims, 6 indicates a fault or
command error and 7 indicates at least one active engine.

## How to test

Supply a 40 MHz clock. Hold input 0 high and inputs 1 through 7 low.
Assert reset low for at least four clocks, then release it. Keep the
clock running, wait at least four clocks and use a 1 MHz SPI host. The
host connects CS, SCLK and MOSI to inputs 0, 1 and 2, and reads output 0
as MISO. Send these hexadecimal frames in order, deselecting between them.

| Frame | Expected effect |
| --- | --- |
| 80 00 00 00 00 | Reply bytes two and three are 4C 31 |
| A0 00 00 00 00 | Clear all engines |
| 20 00 00 10 11 | Append drive high on pin 0 |
| 20 00 00 20 12 | Append 19 clocks of delay |
| 20 00 00 10 10 | Append drive low on pin 0 |
| 20 00 00 20 11 | Append 18 clocks of delay |
| 20 00 00 41 E0 | Append jump to word zero |
| 50 00 00 00 01 | Start engine 0 |

Check bidirectional pin 0 for a 1 MHz square wave. Raising input 7 stops
all engines after synchronization and releases the pins. Hold it low to
allow a new start. Load programs again after power loss or reset.

## External hardware

Use a digital host and a logic analyzer for the square wave test. Keep
the dedicated MISO output on a separate wire since it remains driven
when deselected. Tie unused trigger and abort inputs low. For I2C, add
external pull-ups suited to the bus voltage and capacitance. Check voltage
compatibility before attaching a device. For the bridge demo, connect
bidirectional pins 1 and 2 for SPI loopback, drive 3.3 V UART data on
pin 6 and observe the returned UART byte on pin 4. Use a logic-level
UART adapter, never a direct RS-232 connection.
