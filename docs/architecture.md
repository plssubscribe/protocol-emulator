# A clock-by-clock guide to PinRelay

A protocol engine should still meet an edge deadline while its neighbor
is waiting for a slow peripheral. PinRelay uses four instruction stores and
four execution paths on one clock. An engine can therefore change pins
on consecutive clocks, even if another engine has spent a thousand
clocks on the same WAIT. One START command selects any subset of lanes.

## Data flow

| Lane | P0 | P1 | P2 | P3 | Receives from | Sends to |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | UIO0 | UIO1 | UIO2 | UIO3 | 3 | 1 |
| 1 | UIO2 | UIO3 | UIO4 | UIO5 | 0 | 2 |
| 2 | UIO4 | UIO5 | UIO6 | UIO7 | 1 | 3 |
| 3 | UIO6 | UIO7 | UIO0 | UIO1 | 2 | 0 |

An engine can see the same wires as its neighbors. This lets a second
program timestamp the first one's work without changing the first
program. Two drivers claiming the same pin float that pin, even if the
values agree. A sticky flag reports the conflict on the next clock.
A physical connector cannot tell which side is driving. Software must
avoid external contention and leave a released interval during handoff.

Each engine has TX and RX shift registers and an eight-bit loop register X.
Four bytes of host data can wait in a TX FIFO. A second FIFO holds four
records consisting of one byte and its 16-bit PUSH time. It takes 65,536
clocks to wrap the counter, or 1.6384 ms at 40 MHz. Subtract timestamps
modulo 65,536 only when the interval is known to be shorter than a wrap.

A single-byte register connects each sender to its successor. At tick
*t*, SEND succeeds if the register is empty. The next lane can accept it
at *t* + 1 and the sender can refill it at *t* + 2. A full-to-empty change
never bypasses the register. The same occupancy rule applies to host
queues. With one slot left, a concurrent push and pop preserve the count.

A ring can deadlock. Use a watchdog for bounded failure, or have a lane
test the incoming mailbox before committing to a wait. The bridge's tap
forwards data before deciding whether to save a host copy. That gives the
application an explicit choice between preserving its trace and preserving
the live exchange. The tap cannot make a stalled downstream device faster.

## Execution

All state updates are on rising edges of clk. Synchronous active-low reset
stops all lanes and disables every bidirectional output. The host should
keep CS high, SCLK and abort low and assert reset for at least four clocks.
Power loss requires a reload. Program storage and queue payloads have no
initial value. Length and occupancy reset to zero, so old contents cannot
be executed or returned. The 8×4 Tiny Tapeout selection signal is unused.

Two input flops precede each sampled pin and trigger. With a stable input
sampled at edge 0, the first WAIT or IN using that value executes on edge 2.
Software observes outputs after the issuing edge. Real asynchronous
sources need margin for settling, routing and synchronization uncertainty.

START clears PC, TX, RX, X, delay, fault and pin state and preserves the
queues. Word 0 issues one clock later. An instruction normally takes one
clock. Extra ticks delay the **next** issue. A stalled instruction keeps
its PC and makes no transfers. The watchdog counts consecutive failed
attempts on one blocking instruction. With a nonzero limit N, failure
number N halts and floats the lane with a fault. A success on attempt N
is allowed. Delays do not consume the watchdog. A full store wraps from
word 31 to 0. A fetch beyond the loaded length of a shorter program faults.
HALT and faults hold the current PC and release the outputs.

## Binary encoding

Every instruction is a 16-bit word. The high nibble is the opcode. Numbers
below are bit positions within that word, with bit 0 least significant.
Emit zero for unused bits. The decoder ignores spare fields. F and E
suboperations 9 through F deliberately fault.

| Hex | Instruction | Argument encoding |
| --- | --- | --- |
| 0 | HALT | No operands |
| 1 | DRIVE | 11–8 extra, 7–4 enables, 3–0 data. Replace all local pins |
| 2 | DELAY | 11–0 total clocks minus one |
| 3 | WAIT | 11–4 extra on success, 3 expected level, 2–0 condition |
| 4 | BR | 9 invert, 8–5 condition, 4–0 absolute target |
| 5 | SETX | 7–0 value |
| 6 | LOOP | 4–0 target. When X is nonzero, decrement it and jump |
| 7 | PULL | Host queue into TX, blocking |
| 8 | PUSH | RX to host with timestamp. Bit 8 selects a literal in 7–0. Blocking |
| 9 | OUT | 11–4 extra, 3 open drain, 2 MSB first, 1–0 pin |
| A | IN | 11–4 extra, 2 MSB first, 1–0 pin |
| B | SEND | RX to successor. Same literal selection as PUSH. Blocking |
| C | RECV | Incoming mailbox into TX, blocking |
| D | LDI | 7–0 immediate into TX |
| E | Register or SET | 11–8 function, 7–0 argument |

OUT shifts TX with zero fill and changes one pin. In open-drain mode a 1
releases and a 0 drives low. IN shifts RX. MSB-first shifts left, placing
an incoming bit at bit 0. LSB-first shifts right, inserting at bit 7.

| Condition index | Meaning |
| --- | --- |
| 0–3 | Synchronized P0–P3 |
| 4 | Lane trigger on UI[3 + lane] |
| 5, 6, 7 | TX has data, RX has space, incoming mail present |
| 8, 9, 10, 11 | TX bit 0, TX bit 7, RX bit 0, RX bit 7 |
| 12, 13, 14, 15 | RX zero, TX zero, X zero, always |

WAIT uses indices 0 through 7. BR can use all sixteen. JMP is BR always.

| E function | Effect |
| --- | --- |
| 0, 1 | Copy TX into RX, copy RX into TX |
| 2, 3 | XOR immediate into RX or TX respectively |
| 4, 5 | Load RX or add immediate into RX modulo 256 |
| 6, 7 | Load RX with the low or high byte of current time. Separate samples can straddle rollover |
| 8 | SET one pin. 7–4 extra, 3 enable, 2 data, 1–0 pin |

See [programs](programs.md) for assembly syntax, [host transport](host.md)
for binary loading and [the RTL](../src/project.v) for implementation.
