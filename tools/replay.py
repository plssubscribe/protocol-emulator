# SPDX-License-Identifier: Apache-2.0
"""Capture one digital wire on PinRelay, then compile its edge intervals to a new program."""
from dataclasses import dataclass

from tools.asm import assemble

WATCHDOG = 60_000
# PUSH ties up the instruction after WAIT. The next WAIT can succeed two ticks
# after the first or fail WATCHDOG-1 times before its final chance to succeed.
MAX_GAP = WATCHDOG + 1


def _check(value, lo, hi, name):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"{name} must be an integer in {lo}..{hi}")


def intervals(events):
    """Validate (level, timestamp) pairs from a bounded capture and unwrap each gap."""
    _check(len(events), 2, 8, "edge count")
    gaps = []
    for i, (level, stamp) in enumerate(events):
        _check(level, 0, 1, "level")
        _check(stamp, 0, 65535, "timestamp")
        if i:
            if level == events[i - 1][0]:
                raise ValueError("levels must alternate")
            gap = (stamp - events[i - 1][1]) & 65535
            if not 2 <= gap <= MAX_GAP:
                raise ValueError(f"gap {i} is outside the monitored range")
            gaps.append(gap)
    return gaps


@dataclass(frozen=True)
class Probe:
    """One or two synchronized listeners. Configure before starting the source."""

    wire: int = 0
    idle: int = 1
    edges: int = 4

    def __post_init__(self):
        _check(self.wire, 0, 7, "UIO index")
        _check(self.idle, 0, 1, "idle")
        _check(self.edges, 2, 8, "edges")

    @property
    def lanes(self):
        main = self.wire // 2
        return (main,) if self.edges <= 4 else (main, (main - 1) % 4)

    @property
    def mask(self):
        return sum(1 << lane for lane in self.lanes)

    def images(self):
        """Both observers wait for every edge. Only one pushes each event."""
        programs = {}
        for role, lane in enumerate(self.lanes):
            pin = (self.wire - 2 * lane) % 8
            lines = [f"wait p{pin} {self.idle}"]
            for i in range(self.edges):
                level = self.idle ^ ((i + 1) & 1)
                lines.append(f"wait p{pin} {level}")
                if i % len(self.lanes) == role:
                    # Include the ordinal to catch dropped, reordered or stale records.
                    lines.append(f"push {2*i + level}")
            programs[lane] = assemble("\n".join(lines + ["halt"]))
        return programs

    def load(self, chip):
        """Replace the programs and clear the queues on the selected observer lanes."""
        for lane, image in self.images().items():
            chip.load(lane, image, timeout=WATCHDOG)

    def read(self, chip):
        """Read once after capture. Reject incomplete or faulted captures before draining."""
        for role, lane in enumerate(self.lanes):
            s = chip.check(lane)
            if s["fault"] or s["host_error"] or s["conflict"]:
                raise RuntimeError(f"lane {lane} fault, host error or pin conflict")
            if s["running"]:
                raise BlockingIOError("capture still active")
            if s["rx"] != len(range(role, self.edges, len(self.lanes))):
                raise RuntimeError(f"incomplete capture on lane {lane}")
        events = []
        for i in range(self.edges):
            item = chip.rx(self.lanes[i % len(self.lanes)])
            level = self.idle ^ ((i + 1) & 1)
            if item is None or item[0] != 2*i + level:
                raise RuntimeError(f"unexpected record at edge {i}")
            events.append((level, item[1]))
        intervals(events)
        return events


def playback(events, pin=0, lead=8, tail=8):
    """Emit a single push-pull burst on a local pin. HALT floats the pin afterward."""
    _check(pin, 0, 3, "local pin")
    _check(lead, 1, 16, "lead")
    _check(tail, 1, 16, "tail")
    gaps = intervals(events)
    levels = [1 - events[0][0]] + [level for level, _ in events]
    code = []
    for i, (level, ticks) in enumerate(zip(levels, [lead, *gaps, tail])):
        hold = min(16, ticks)
        code.append(f"drive {1 << pin} {level << pin} {hold - 1}")
        remaining = ticks - hold
        if remaining > 4 * 4096:
            # One SETX, then one or more passes through a 4096-tick DELAY
            # and one LOOP tick, then the short remainder. No timing drift.
            n, remaining = divmod(remaining - 1, 4097)
            code.extend([f"setx {n-1}", f"hold{i}: delay 4096", f"loop hold{i}"])
        while remaining:
            step = min(4096, remaining)
            code.append(f"delay {step}")
            remaining -= step
    return assemble("\n".join(code + ["halt"]))
