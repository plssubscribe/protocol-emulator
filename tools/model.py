"""Executable PinRelay reference, starting when the loader commits START.

No SPI decoder, no circular pointers and no dependency on the assembler.
"""
from collections import deque


class Lane:
    def __init__(self, code, data=(), timeout=0):
        self.code, self.queue, self.log = tuple(code), deque(data), []
        self.pc = self.tx = self.rx = self.x = self.skip = self.blocked = 0
        self.outputs = [None] * 4
        self.active = bool(code)
        self.fault = False
        self.timeout = timeout
        self.covered = set()

    def stop(self, fault):
        self.fault, self.active = fault, False
        self.outputs = [None] * 4

    def step(self, pins, trigger, now, incoming, busy):
        """Return (take, sent). A sent byte may be zero. None means no byte."""
        if not self.active:
            return False, None
        if self.skip:
            self.skip -= 1
            return False, None
        if self.pc >= len(self.code):
            self.stop(True)
            return False, None
        word = self.code[self.pc]
        op, arg = divmod(word, 4096)
        sub, byte = divmod(arg, 256)
        pin = byte % 4
        dest = arg % 32
        self.covered.add((op, sub if op == 14 else 0))
        conditions = pins + [trigger, bool(self.queue), len(self.log) < 4,
                             incoming is not None, self.tx % 2, self.tx >> 7,
                             self.rx % 2, self.rx >> 7, self.rx == 0,
                             self.tx == 0, self.x == 0, True]
        waiting = {3: conditions[arg % 8] != (arg >> 3 & 1),
                   7: not self.queue, 8: len(self.log) == 4, 11: busy,
                   12: incoming is None}.get(op, False)
        if waiting:
            self.blocked += 1
            if self.blocked == self.timeout:
                self.stop(True)
            return False, None
        self.blocked = 0
        if op in (0, 15) or (op == 14 and sub > 8):
            self.stop(op != 0)
            return False, None
        self.pc = (self.pc + 1) % 32
        sent = None
        if op == 1:
            self.outputs = [(byte >> i) & 1 if byte & (16 << i) else None for i in range(4)]
            self.skip = sub
        elif op == 2:
            self.skip = arg
        elif op == 3:
            self.skip = arg >> 4
        elif op == 4:
            if bool(conditions[arg >> 5 & 15]) != bool(arg & 512):
                self.pc = dest
        elif op == 5:
            self.x = byte
        elif op == 6 and self.x:
            self.x -= 1
            self.pc = dest
        elif op == 7:
            self.tx = self.queue.popleft()
        elif op == 8:
            self.log.append((byte if sub & 1 else self.rx, now))
        elif op == 9:
            if arg & 4:
                bit, self.tx = divmod(2*self.tx, 256)
            else:
                self.tx, bit = divmod(self.tx, 2)
            self.outputs[pin] = None if arg & 8 and bit else bit
            self.skip = arg >> 4
        elif op == 10:
            b = pins[pin]
            self.rx = (2*self.rx + b) % 256 if arg & 4 else 128*b + self.rx//2
            self.skip = arg >> 4
        elif op == 11:
            sent = byte if sub & 1 else self.rx
        elif op == 12:
            self.tx = incoming
        elif op == 13:
            self.tx = byte
        elif op == 14:
            if sub == 0:
                self.rx = self.tx
            elif sub == 1:
                self.tx = self.rx
            elif sub == 2:
                self.rx ^= byte
            elif sub == 3:
                self.tx ^= byte
            elif sub == 4:
                self.rx = byte
            elif sub == 5:
                self.rx = (byte+self.rx) % 256
            elif sub == 6:
                self.rx = now % 256
            elif sub == 7:
                self.rx = now // 256
            elif sub == 8:
                self.outputs[pin] = (byte >> 2 & 1) if byte & 8 else None
                self.skip = byte >> 4
        return op == 12, sent


class Model:
    def __init__(self, lanes, now=0, pins=255):
        self.lanes = lanes
        self.now = now % 65536
        self.pipeline = deque([(pins, 0)] * 2)
        self.links = [None] * 4
        self.conflict = False
        self.previous = False

    def tick(self, raw_pins, triggers=0):
        self.pipeline.append((raw_pins, triggers))
        sampled, ext = self.pipeline.popleft()
        links = self.links.copy()
        claims = [[] for _ in range(8)]
        status = 0
        for i, lane in enumerate(self.lanes):
            idx = [(2*i+k) % 8 for k in range(4)]
            pins = [sampled >> p & 1 for p in idx]
            take, sent = lane.step(pins, ext >> i & 1, self.now, self.links[i-1],
                                   self.links[i] is not None)
            if take:
                links[i-1] = None
            if sent is not None:
                links[i] = sent
            for p, bit in zip(idx, lane.outputs):
                if bit is not None:
                    claims[p].append(bit)
            if lane.active:
                status |= 128
            if lane.fault:
                status |= 64
            if lane.log:
                status |= 2 << i
        self.links = links
        self.conflict |= self.previous
        self.previous = any(len(x) > 1 for x in claims)
        self.now = (self.now + 1) % 65536
        out = sum(1 << p for p, x in enumerate(claims) if any(x))
        oe = sum(1 << p for p, x in enumerate(claims) if len(x) == 1)
        return out, oe, status | self.conflict << 5
