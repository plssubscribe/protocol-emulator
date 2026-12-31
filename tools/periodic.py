# SPDX-License-Identifier: Apache-2.0
"""Identify a bounded run-length responder using only timed input/output words."""
from dataclasses import dataclass

from tools.identify import Pulse


@dataclass(frozen=True)
class Periodic:
    period: int
    regular: Pulse
    special: Pulse

    def __post_init__(self):
        if type(self.period) is not int or not 2 <= self.period <= 256:
            raise ValueError("period must be in 2..256")
        if self.special == self.regular:
            raise ValueError("the boundary reply must be distinct")

    def run(self, bits):
        """Independent behavioral prediction. A zero cancels any partial run."""
        count = 0
        result = []
        for bit in bits:
            if bit not in (0, 1):
                raise ValueError("binary commands required")
            count = count + 1 if bit else 0
            if count == self.period:
                result.append(self.special)
                count = 0
            else:
                result.append(self.regular)
        return tuple(result)


def learn(ask):
    """Two fresh-start experiments. ask(bits) must return one Pulse per bit."""
    def measure(word):
        observed = tuple(ask(word))
        if (len(observed) != len(word) or
                any(not isinstance(p, Pulse) or type(p.latency) is not int or
                    type(p.width) is not int or min(p.latency, p.width) < 1 for p in observed)):
            raise ValueError("expected one positive timed pulse per command")
        return observed

    scan = (1,) * 256
    result = measure(scan)
    regular = result[0]
    boundary = next((i for i, p in enumerate(result) if p != regular), None)
    if boundary is None:
        raise ValueError("no distinguishable period within 256 commands")
    n = boundary + 1
    model = Periodic(n, regular, result[boundary])
    if model.run(scan) != result:
        raise ValueError("first scan violates the periodic hypothesis")
    # The zero lands precisely where a missing cancellation would cause the
    # exceptional response. The uninterrupted suffix checks automatic restart.
    check = (1,) * (n - 1) + (0,) + (1,) * (2 * n)
    if measure(check) != model.run(check):
        raise ValueError("cancellation or repetition check failed")
    return model


def compile_lane(model):
    """Share the regular waveform. A cancelling zero reloads X before its rise."""
    normal, boundary = model.regular, model.special
    wait = normal.latency - 6
    late = boundary.latency - normal.latency
    if not (0 <= wait <= 255 and 0 <= late <= 4096 and
            2 <= normal.width <= 17 and 3 <= boundary.width <= 18):
        raise ValueError("timing outside the counter compiler's range")
    gap = f"  delay {late}\n" if late else ""
    return f"""reset: setx {model.period - 1}
arm: drive 4 0
  wait p0 0
  wait p0 1 {wait}
  br p1 count
  setx {model.period - 1}
regular: drive 4 4 {normal.width - 2}
  jmp arm
count: loop regular
{gap}  drive 4 4 {boundary.width - 3}
  jmp reset
"""
