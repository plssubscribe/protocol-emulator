# SPDX-License-Identifier: Apache-2.0
"""Record the pin contracts of three post-layout applications, including every SPI load."""
import sys
import random
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples import ethernet, replace, scope, periodic
from tools import asm, identify, periodic as counters
from tools.rig import Rig


class Trace(Rig):
    def raw(self, ui, rst_n=1):
        super().raw(ui, rst_n)
        rows.append(f'{rst_n:02x}{ui:02x}{self.pins:02x}{self.status:02x}{self.oe:02x}{self.out:02x}')


def compare():
    original = replace.fixture()
    learned = replace.probe(original)
    words = replace.align_startup(original, asm.assemble(replace.compile_lane(learned.machine)))
    rng = random.Random(82)
    stream = tuple(rng.randrange(2) for _ in range(4096))
    observed, ticks = replace.race(original, words, stream, Trace(), check_startup=True)
    if observed != learned.machine.run(stream):
        raise AssertionError('replacement differs from learned timing')
    print(f'{len(stream)} fresh commands, {ticks} active comparison clocks')


class WiredTrace(replace.Jumpers, Trace):
    """Record the jumper feedback, including while SPI is busy."""


def measure():
    chip = WiredTrace()
    chip.load(2, replace.fixture())
    ask = identify.Bench(chip, loopback=True)
    if ask([1]*5) != tuple([identify.Pulse(6,5)]*4 + [identify.Pulse(13,14)]):
        raise AssertionError('probe missed the fifth reply')


def count():
    target = replace.fixture(count=256)
    learned, _, _ = periodic.probe(target)
    words = asm.assemble(counters.compile_lane(learned))
    n = learned.period
    fresh = (0,) + (1,) * (n + 1) + (0,) + (1,) * (n - 1) + (0,) + (1,) * n
    replies, _ = replace.race(target, words, fresh, Trace(), check_startup=True)
    if n != 256 or replies != learned.run(fresh):
        raise AssertionError('missed period boundary')


def send():
    packet = ethernet.ethernet.frame(b'PinRelay' * 187 + b'done')
    with patch.object(ethernet, 'Rig', Trace):
        captured = ethernet.capture(packet)
    if ethernet.decode(captured) != packet:
        raise AssertionError('corrupt frame')


def record():
    reader = Trace()
    sampler = scope.Recorder()
    sampler.load(reader)
    data = scope.capture(reader, sampler, scope.train())
    measured = scope.fold(data, Fraction(127, 16))
    if [p.width for p in measured.pulses()] != [Fraction(11, 16), Fraction(1, 2)]:
        raise AssertionError('incorrect widths')
    alias = scope.capture(reader, sampler, scope.train(period=1024))
    if any(alias.samples):
        raise AssertionError('unexpected high in alias control')


if __name__ == '__main__':
    rows = []
    for case in (measure, compare, count, send, record):
        start = len(rows)
        case()
        print(f'{case.__name__} including configuration and reset: {len(rows)-start} clocks')
    Path('build/pins.hex').write_text('\n'.join(rows)+'\n')
    print(f'Recorded {len(rows):,} clocks')
