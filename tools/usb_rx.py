# SPDX-License-Identifier: Apache-2.0
"""One-shot low-speed USB token receiver. Four programs, 30 MHz clock."""
from tools.asm import assemble

# Lane 3. J is D- high on UIO6, K is D+ high on UIO7. Every detected
# transition restarts the sampling schedule. A missing edge emits a one.
RECOVER = """
        wait p0 1
        wait p1 0
        wait p1 1
        br p0 error
to_k:   send 0
        delay 10
k:      setx 6
k_scan: brn p1 leave_k
        loop k_scan
        send 1
        delay 3
        jmp k
leave_k: brn p0 eop
        send 0
        delay 10
j:      setx 6
j_scan: brn p0 leave_j
        loop j_scan
        send 1
        delay 3
        jmp j
leave_j: br p1 to_k
eop:    send 128
        delay 28
        br p0 error
        br p1 error
        delay 14
        brn p0 error
        br p1 error
        ldrx 1
error:  push
        halt
"""

# Lane 0. Check the entire SYNC pattern. The final SYNC one counts toward
# the first run. Consume and count each mandatory zero, even just before EOP.
UNSTUFF = """
        setx 6
sync:   recv
        br tx7 missing
        br tx0 invalid
        send 0
        loop sync
        recv
        br tx7 missing
        brn tx0 invalid
        send 1
        setx 4
        jmp get
clear:  setx 5
get:    recv
        br tx7 eop
        br tx0 one
        send 0
        jmp clear
one:    send 1
        loop get
        recv
        br tx7 missing
        br tx0 invalid
        add_rx 1
        jmp clear
invalid: recv
        brn tx7 invalid
missing: ldrx 255
eop:    send 128
        push
        halt
"""

# Lane 1. Forward header bits. Run CRC over exactly sixteen field/check bits.
# RX XOR 6 is the syndrome in reflected order. 255 denotes a length error.
CHECK = """
        drive 1 0
        setx 15
head:   recv
        br tx7 bad
        tx2rx
        send
        loop head
        ldrx 31
        setx 15
data:   recv
        br tx7 bad
        br tx0 one
        send 0
        br rx0 tap
        jmp shift
one:    send 1
        brn rx0 tap
shift:  in 0 lsb
        jmp step
tap:    in 0 lsb
        xor_rx 0x14
step:   loop data
        recv
        brn tx7 extra
        xor_rx 6
report: push
        send 128
        halt
extra:  recv
        brn tx7 extra
bad:    ldrx 255
        jmp report
"""

# Lane 2. UIO4 is a bit mirror. OUT, two hold ticks and IN allow the
# synchronized pin to feed each bit into RX. The second header byte replaces
# the first. XOR differences check OUT, IN and SETUP with one accumulator.
ASSEMBLE = """
        setx 15
head:   recv
        br tx7 stop
        out 0 lsb pp 2
        in 0 lsb
        loop head
        push
        xor_rx 0xe1
        br rxzero good
        xor_rx 0x88
        br rxzero good
        xor_rx 0x44
        br rxzero good
        push 0
        jmp byte
good:   push 1
byte:   setx 7
next:   recv
        br tx7 stop
        out 0 lsb pp 2
        in 0 lsb
        loop next
        push
        jmp byte
stop:   halt
"""


def images():
    """Return one program for each lane, in hardware lane order."""
    return [assemble(source) for source in (UNSTUFF, CHECK, ASSEMBLE, RECOVER)]


def read(chip):
    """Consume one completed capture. Always reset the four lanes before rearming."""
    status = [chip.check(i) for i in range(4)]
    if any(s["fault"] or s["host_error"] or s["conflict"] for s in status):
        raise RuntimeError("receiver fault, host error or pin conflict")
    if any(s["running"] for s in status):
        raise BlockingIOError("receiver is still active")
    if any(s["incoming"] or s["outgoing"] for s in status):
        raise RuntimeError("undelivered mailbox data")
    records = [[chip.rx(i)[0] for _ in range(s["rx"])] for i, s in enumerate(status)]
    stuffing, crc, payload, line = records
    if line != [1]:
        raise ValueError("invalid line ending")
    if len(stuffing) != 1 or stuffing[0] == 255:
        raise ValueError("SYNC or bit stuffing violation")
    if len(payload) != 4 or crc == [255]:
        raise ValueError("incorrect token length")
    pid, supported, lo, hi = payload
    if not supported:
        raise ValueError("invalid or unsupported PID")
    if crc != [0]:
        raise ValueError("CRC5 mismatch")
    field = lo | hi << 8
    return dict(pid={0xE1: "OUT", 0x69: "IN", 0x2D: "SETUP"}[pid],
                address=field & 127, endpoint=field >> 7 & 15, crc5=field >> 11,
                stuffed=stuffing[0])
