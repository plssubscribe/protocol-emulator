"""USB low-speed token generator for a 30 MHz PinRelay clock. No host line coding."""
from tools.asm import assemble

# Lane 0. Forward the first three bytes, then the low three bits of the last.
# OUT also leaves a diagnostic copy of the input bit on UIO0.
SOURCE = """
next:   pull
        setx 7
        br txready bit
        setx 2
bit:    br tx0 one
        send 0
        jmp shift
one:    send 1
shift:  out 0 lsb pp
        loop bit
        br txready next
        halt
"""

# Lane 1. Each incoming bit is sent to lane 2. Pin UIO2, held low, provides
# zero-fill for a right shift. UIO3 displays outgoing check bits.
CHECK = """
        drive 1 0
        setx 15
head:   recv
        tx2rx
        send
        loop head
        ldrx 31
        setx 10
data:   recv
        br tx0 one
        send 0
        br rx0 tap
        jmp shift
one:    send 1
        brn rx0 tap
shift:  in 0 lsb
        jmp done
tap:    in 0 lsb
        xor_rx 0x14
done:   loop data
        xor_rx 31
        push
        rx2tx
        setx 4
crc:    br tx0 high
        send 0
        jmp shifted
high:   send 1
shifted: out 1 lsb pp
        loop crc
        send 128
        halt
"""

# Lane 2. Pin 6 is D-, pin 7 is D+ in the logic trace. A received 128
# requests EOP. The sixth consecutive one takes the internal feedback path
# through LDI, injecting a zero without consuming another mailbox bit.
ENCODE = """
        drive 12 4
        setx 5
get:    recv
        br tx7 eop
bit:    br tx0 one
        xor_rx 1
        setx 5
        jmp emit
one:    delay 3
emit:   br rx0 k
        delay 1
        drive 12 4 6
        jmp tail
k:      delay 1
        drive 12 8 7
tail:   brn tx0 zero
        loop more
        ldi 0
        delay 2
        jmp bit
zero:   delay 1
more:   delay 1
        jmp get
eop:    delay 6
        drive 12 0 15
        delay 24
        drive 12 4 15
        delay 4
        halt
"""

# Lane 3 sees the bus through the same two-stage input synchronizers.
# It timestamps start, single-ended zero and return to J. Poll J every
# two ticks. The end-of-packet release is observed on every tick.
WATCH = """
        wait p1 0
        wait p0 1
        wait p1 1
        push 1
again:  br p0 again
        br p1 again
        push 2
        wait p0 1
        push 3
        halt
"""


def images():
    return [assemble(source) for source in (SOURCE, CHECK, ENCODE, WATCH)]


def token(pid, address, endpoint):
    """Return the input bytes. No check bits, NRZI symbols or stuffing supplied."""
    pids = {"OUT": 0xe1, "IN": 0x69, "SETUP": 0x2d}
    if pid not in pids or not 0 <= address < 128 or not 0 <= endpoint < 16:
        raise ValueError("use OUT, IN or SETUP with 7-bit address and 4-bit endpoint")
    return [0x80, pids[pid], address | ((endpoint & 1) << 7), endpoint >> 1]
