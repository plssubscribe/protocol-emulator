# Programming PinRelay

## Echo four bytes through all four lanes

Load four programs once. Each incoming UART byte becomes an eight-clock SPI exchange. The returning byte goes back to UART, and a separate lane records it with a timestamp. The host can stay idle during the transfer. With a jumper between MOSI and MISO, the reply is the original byte.

| Lane | Program | Physical pins on UIO | Data path |
| --- | --- | --- | --- |
| 3 | UART receiver | 6 in | Check the frame and send the byte to lane 0 |
| 0 | SPI controller | SCLK 0, MOSI 1, MISO 2, CSn 3 | Shift the command out and send the reply to lane 1 |
| 1 | Trace tap | No drivers | Forward the reply before checking for room to log a copy |
| 2 | UART transmitter | 4 out | Serialize the reply as 8N1 |

Run these from the repository root. The first command works with Python 3.10+ and the standard library. The trace uses the Verilated chip through its host port.

```sh
python3 -m examples.bridge
make fast
python3 -m examples.trace --vcd build/bridge.vcd
python3 -m examples.trace --hex 00ff318255aa
```

Open the VCD in GTKWave or Surfer. Zoom to 84–88 µs to see the first SPI transfer. The default echo spells `LINK`. The table uses simulation ticks since the beginning of the captured window. The final column holds the hardware's free-running 16-bit counter, which also counted host loading time. Subtract successive values modulo 65,536.

With the default 347-tick UART bit and eight-tick SPI half period, the first CSn assertion occurs 3,302 ticks after the RX start bit. The exchange occupies 17 half periods. Seven ticks later the first TX start bit appears, giving **3,445 clocks or 86.125 µs** at the 40 MHz design target. This is measured in RTL with synchronous stimulus. There is no modeled pad delay, oscillator error or analog line behavior.

The six-byte run also checks a design choice. The trace FIFO holds four bytes. `tap()` forwards the fifth and sixth even with no room to log them. A full ring mailbox still applies backpressure. Rate-match sustained traffic to the slower link, since a stalled UART receiver can miss incoming edges.

For the board, attach a compatible 3.3 V logic UART source to UIO6, a receiver to UIO4 and a shared ground. Leave the external SPI target disconnected when jumpering UIO1 to UIO2. With a target instead, remove the jumper and connect SCLK, MOSI, MISO, CSn and ground. Given a configured `tools.host.PinRelay` instance named `chip` and an idle board, start with the following.

```python
from tools import asm

chip.clear()
for lane, words in enumerate(asm.bridge()):
    chip.load(lane, words)
chip.start(0b1111)
# After the first transfer, chip.rx(1) returns a (reply, timestamp) pair.
```

## Write or change a program

```sh
python3 -m tools.asm examples/uart_tx.prasm
python3 -m tools.asm spi mode=3 half=8 --format asm
python3 -m tools.asm i2c_read hz=100000 --format bin -o read.bin
python3 -m tools.asm uart_rx relay=1 match=0x5a --format asm > match.prasm
python3 -m tools.asm match.prasm
python3 -m unittest discover -s test -p 'test_asm.py'
```

The default output is one 16-bit hex word per line. Binary files contain big-endian words, without a host command header or padding. Annotated assembly can be edited and reassembled. In Python, `asm.assemble(text)` and the single-lane generators return plain lists of integers for `chip.load(lane, words)`. The special `asm.bridge()` returns four lists in lane order.

There is one instruction per word. Write case-insensitive mnemonics, separate operands with spaces or commas, and introduce case-sensitive labels with a trailing colon. Integers accept decimal, binary and hexadecimal syntax. Use `#` or `;` for comments. Targets must name existing words within the assembled program. Include a loop or an explicit halt. Falling off a short program faults, while a full 32-word image wraps to zero.

| Source syntax | Effect |
| --- | --- |
| `drive oe values [extra]` | Replace all four enables and values, each a four-bit mask |
| `set pin oe value [extra]` | Replace one pin, using 1 to enable and 0 to float |
| `delay ticks` | Spend exactly 1–4096 clocks |
| `wait source level [extra]` | Wait for a sampled level, optionally holding after success |
| `br condition target`, `brn condition target`, `jmp target` | Branch when true, when false, or always |
| `setx byte`, `loop target` | Set the loop register, or decrement and jump if nonzero |
| `pull`, `push [byte]` | Read host data into TX or queue RX / a literal with a timestamp |
| `recv`, `send [byte]` | Same register directions, through the ring |
| `out pin lsb\|msb pp\|od [extra]` | Shift a TX bit to push-pull or open-drain output |
| `in pin lsb\|msb [extra]` | Shift a synchronized pin into RX |
| `ldi byte`, `ldrx byte`, `tx2rx`, `rx2tx` | Load a constant or copy a register |
| `xor_rx byte`, `xor_tx byte`, `add_rx byte` | XOR or add modulo 256 |
| `time_lo`, `time_hi` | Sample one byte of the running timestamp into RX |
| `halt` | Stop the lane and release its pins |

Only brackets indicate optional parameters. Omit the brackets in source. Extra clocks are 0–15 on DRIVE and SET, 0–255 on WAIT, IN and OUT. A successful instruction takes one clock plus those extra clocks unless it is DELAY. A stalled instruction retries without side effects. Load X with 7 for eight passes through a loop.

WAIT sources and branch conditions share `p0` through `p3`, `trigger`, `txready` (queued host data), `rxspace` and `mail`. Additional branch conditions are `tx0`, `tx7`, `rx0`, `rx7` (individual bits), `rxzero`, `txzero`, `xzero` and `always`. Numbers also work. Pin operands use local indices 0–3, mapped to physical UIO `(2 * lane + pin) % 8`.

## Timing and limits of the supplied programs

All rates below assume a 40 MHz clock unless stated otherwise. Test a new configuration against its intended peer. The examples describe digital timing, and are not electrical compliance claims.

- **UART.** `uart_tx(baud=115200)` and `uart_rx(baud=115200)` each use local P0. The period is the nearest integer clock count, 347 ticks at 115200 baud. TX holds idle high on starvation. RX first observes idle high, validates the start halfway through and samples the stop after eight LSB-first bits. It silently discards false starts and bad stops. Optional `relay=True` selects the ring. `uart_m1()` replays 0x55 with 434 ticks per bit and one extra idle tick, matching the original cycle counts. Its 115200 baud interpretation requires the original 50 MHz clock. No 50 MHz closure is implied.
- **Trigger.** Use `uart_rx(relay=True, match=0x5A)` on lane 3 and `pulse(delay=16, width=8)` on lane 0. Only matching bytes generate a P0 pulse and a timestamped byte in lane 0's RX queue. Delay starts at RECV. The receipt is recorded two ticks after the falling edge if the FIFO has room. A full FIFO stalls the next arm. [A shorter pulse program](../examples/trigger.prasm) folds the eight high clocks into DRIVE.
- **SPI.** `spi(mode=0, half=8)` supports modes 0–3, MSB first. P0–P3 are SCLK, MOSI, MISO and CSn. Each queued TX byte generates one CSn window and one returned byte. The SCLK rate is 40 MHz divided by twice `half`, with 5–256 ticks allowed. Mode 0 at the default setting gives 2.5 MHz. Input sampling accounts for two synchronizer registers. `spi_target()` is a mode-0 peer with the same pin order. Preload TX, provide idle-high CSn, at least eight clocks for each half cycle and for CSn setup, and exactly eight SCLK cycles per selection. Keep CSn high between selections for at least eight ticks. An interrupted frame needs a timeout or host stop and rearm. The target does not handle arbitrary chip-select aborts.
- **I²C.** Use `i2c_write(hz=400000)` or `i2c_read(hz=400000)`, also available at 100000 Hz. Local P0 is SCL, P1 is SDA. Both require external pull-ups. Start with an idle bus, one controller and empty queues. Preload the complete transaction, then start the lane. Each address and write byte gets one status in RX, 0 for ACK or 1 for NACK. Write takes `address << 1` followed by up to three payload bytes. Read takes `(address << 1) | 1`, then returns one data byte after a successful address status. The controller NACKs that byte and emits STOP. On target NACK either program stops early. Reload before retrying to clear any unsent bytes. No multi-controller arbitration, combined transactions or repeated START are implemented.
- **LED timing.** `ws2812(green=0x12, red=0x34, blue=0x56)` repeats one 24-bit pixel on P0. Each bit begins high, shifts out the data bit and ends low, giving 12 or 25 high clocks out of 50. Loop tails pay for register loads across byte boundaries. There are at least 300 µs low between pixels. This is a fixed-color example with constants in program memory. Use level conversion for a 5 V device and check the exact [Worldsemi part timing](https://datasheet.lcsc.com/lcsc/2006151006_Worldsemi-WS2812B-B-W_C114586.pdf#page=3).

### Fitting the read transaction

The [I²C timing budget](https://www.nxp.com/docs/en/user-guide/UM10204.pdf) allows asymmetric periods. At 400 kHz the ideal data clocks have 56 ticks low and 44 high. At 100 kHz those counts are 208 and 192. Each falling edge preserves the previous SDA level for 12 clocks. After releasing SCL, the program waits for the synchronized line to rise. Clock stretching and finite rise time therefore extend the transaction. ACK processing may add a few more ticks. Select a nonzero host watchdog when a stuck bus should cause a fault and release.

The 32-word read program reuses the same clock sequence for address ACK, eight input bits and final NACK. Eight zero-filled shifts leave TX at zero, so a branch identifies the first ACK without a separate flag. On ACK the program sets TX to one and X to eight. Each trip captures one bit and decrements X. When X reaches zero, the next trip releases SDA for the ninth clock and skips the sample. This keeps the received byte intact through STOP. Run `python3 -m tools.asm i2c_read --format asm` and follow words 9–24.
