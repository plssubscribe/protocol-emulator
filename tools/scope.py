# SPDX-License-Identifier: Apache-2.0
"""A 128-clock one-bit recorder and coherent equivalent-time reconstruction."""
from dataclasses import dataclass
from fractions import Fraction
from math import gcd

from tools.asm import assemble


def _sampler(pin, second):
    # Alternate eight INs with eight housekeeping clocks. After the local
    # FIFO fills, the second listener also forwards the first listener's byte.
    wait = 9 if second else 1
    shift = (f"in {pin} msb\n" * 8).strip()
    forward = "recv\ntx2rx\nsend\ndelay 2" if second else "delay 5"
    return assemble(f"""
        delay {wait}
        setx 7
    record:
        {shift}
        brn rxspace overflow
        push
        delay 5
        loop record
        halt
    overflow:
        send
        {forward}
        loop record
        halt
    """)


def _collector(forward):
    code = """
        setx 3
    store:
        recv
        tx2rx
        push
        loop store
    """
    if forward:
        code += """
        setx 3
    route:
        recv
        tx2rx
        send
        loop route
        """
    return assemble(code + "halt")


# Each row represents one lane, in ring order. Each pair is a block number
# and a PUSH timestamp relative to the first physical sample (two input FFs).
_SCHEDULE = (
    ((0, 11), (2, 27), (4, 43), (6, 59)),
    ((1, 19), (3, 35), (5, 51), (7, 67)),
    ((9, 86), (8, 90), (11, 102), (10, 106)),
    ((13, 121), (12, 125), (15, 137), (14, 141)),
)


@dataclass(frozen=True)
class Record:
    """Time of first pin sample modulo 65536, and 128 samples in time order."""

    start: int
    samples: tuple[int, ...]


@dataclass(frozen=True)
class Recorder:
    """Occupies all four lanes. Arm a loaded, drained recorder with start(15)."""

    wire: int = 0

    def __post_init__(self):
        if type(self.wire) is not int or not 0 <= self.wire <= 7:
            raise ValueError("wire must be a UIO index in 0..7")

    @property
    def lanes(self):
        return tuple((self.wire // 2 - 1 + i) % 4 for i in range(4))

    def images(self):
        pin = self.wire % 2
        return dict(zip(self.lanes, (
            _sampler(pin + 2, False), _sampler(pin, True),
            _collector(True), _collector(False),
        )))

    def load(self, chip):
        """Install on an idle chip. A successful read allows reuse without reloading."""
        for lane in self.lanes:
            s = chip.check(lane)
            if any(s[k] for k in ("running", "incoming", "fault", "host_error", "conflict", "rx", "tx")):
                raise RuntimeError("scope needs four idle, drained lanes and a clean status")
        for lane, image in self.images().items():
            chip.load(lane, image, timeout=256)

    def read(self, chip):
        """Drain exactly four records per lane after all four programs halt."""
        for lane in self.lanes:
            s = chip.check(lane)
            if s["fault"] or s["host_error"] or s["conflict"]:
                raise RuntimeError(f"capture fault on lane {lane}")
            if s["running"]:
                raise BlockingIOError("scope still active")
            if s["rx"] != 4 or s["incoming"]:
                raise RuntimeError(f"incomplete record on lane {lane}")

        start = None
        blocks = [0] * 16
        for lane, plan in zip(self.lanes, _SCHEDULE):
            for block, offset in plan:
                item = chip.rx(lane)
                if item is None:
                    raise RuntimeError(f"missing block {block}")
                value, stamp = item
                if start is None:
                    start = (stamp - offset) & 65535
                if (stamp - start) & 65535 != offset:
                    raise RuntimeError(f"incorrect timing for block {block}")
                blocks[block] = value
        samples = tuple((b >> i) & 1 for b in blocks for i in range(7, -1, -1))
        return Record(start, samples)


@dataclass(frozen=True)
class Pulse:
    """Circular rising phase, high duration and duration error bound, in clocks."""

    rise: Fraction
    width: Fraction
    error: Fraction


@dataclass(frozen=True)
class Profile:
    """One reconstructed period. A None entry means repeat visits disagreed."""

    bins_per_tick: int
    levels: tuple[int | None, ...]

    def pulses(self, uncertainty=0):
        """Estimate widths assuming separated edges and bounded per-sample timing error.

        All units at the interface are chip clocks. Require every high and low
        interval to exceed one bin plus twice the uncertainty. See docs/scope.md.
        """
        scale = self.bins_per_tick
        margin = Fraction(uncertainty) * scale
        if not 0 <= margin < Fraction(1, 2):
            raise ValueError("timing uncertainty must be nonnegative and below half a bin")
        edges = []
        size = len(self.levels)
        for i, level in enumerate(self.levels):
            prev, nxt = self.levels[i - 1], self.levels[(i + 1) % size]
            if level is None:
                # The same nominal phase caught both levels. Under the timing
                # contract, the edge itself must be inside this aperture.
                if not margin or prev is None or nxt is None or prev == nxt:
                    raise ValueError("repeat disagreement incompatible with timing assumptions")
                edges.append((nxt, Fraction(i), margin))
            elif prev is not None and level != prev:
                edges.append((level, Fraction(2*i - 1, 2), Fraction(1, 2) + margin))

        result = []
        for i, (new_level, start, radius) in enumerate(edges):
            if new_level:
                _, end, end_radius = edges[(i + 1) % len(edges)]
                result.append(Pulse((start % size) / scale, ((end - start) % size) / scale,
                                    (radius + end_radius) / scale))
        return sorted(result, key=lambda p: p.rise)


def fold(record, period, bins_per_tick=16):
    """Fold only recorded levels given an externally known period in chip clocks.

    Reject incomplete coverage rather than synthesizing the missing phases.
    Phase zero is the first captured sample. No source waveform is an input.
    """
    if type(bins_per_tick) is not int or bins_per_tick < 1:
        raise ValueError("bins per tick must be a positive integer")
    size = Fraction(period) * bins_per_tick
    if size.denominator != 1 or size < 2:
        raise ValueError("period must contain a whole number of bins, at least two")
    size = int(size)
    if len(record.samples) != 128 or any(v not in (0, 1) for v in record.samples):
        raise ValueError("expected 128 binary samples")
    count = min(len(record.samples), size // gcd(bins_per_tick, size))
    if count != size:
        raise ValueError(f"sampling covers only {count} of {size} phase bins")

    # OR together the set of observed levels per bin. Keep conflicts visible.
    seen = [0] * size
    for n, bit in enumerate(record.samples):
        seen[n * bins_per_tick % size] |= 1 << bit
    return Profile(bins_per_tick, tuple({1: 0, 2: 1, 3: None}[v] for v in seen))
