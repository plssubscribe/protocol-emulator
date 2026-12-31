# SPDX-License-Identifier: Apache-2.0
"""Tests use the PinRelay chip's SPI loader, pin input and SPI readback."""
from fractions import Fraction
import random
import unittest

from examples.scope import capture, train
from tools import asm
from tools.rig import Rig
from tools.scope import Recorder, fold


PERIOD = Fraction(127, 16)


def distance(a, b):
    """Circular distance measured in chip clocks."""
    return min((a - b) % PERIOD, (b - a) % PERIOD)


class RecorderTests(unittest.TestCase):
    def test_one_hot_all_positions_and_wrap(self):
        chip = Rig()
        scope = Recorder()
        scope.load(chip)
        wraps = 0
        for position in range(128):
            before = chip.cycles
            chip.start(15)
            start_cost = chip.cycles - before
            first = chip.cycles % 65536  # External count of edges since reset
            for i in range(144):
                chip.tick(254 | int(i == position or i >= 128))
                self.assertEqual(chip.oe, 0)
            self.assertFalse(chip.status & 0xE0)
            rec = scope.read(chip)
            self.assertEqual(rec.start, first)
            self.assertEqual([i for i, b in enumerate(rec.samples) if b], [position])
            wraps += first + 141 >= 65536
            if position == 0:
                # Place the next shot across wrap.
                for _ in range((65500 - start_cost - chip.cycles) % 65536):
                    chip.tick()
        self.assertGreater(wraps, 0)

    def test_every_wire_with_unrelated_activity(self):
        rng = random.Random(0xB17)
        chip = Rig()
        for wire in range(8):
            scope = Recorder(wire)
            scope.load(chip)
            chip.start(15)
            bus = [rng.randrange(256) for _ in range(144)]
            for pins in bus:
                chip.tick(pins)
                self.assertEqual(chip.oe, 0)
            self.assertEqual(scope.read(chip).samples,
                             tuple((v >> wire) & 1 for v in bus[:128]))

    def test_late_collector_detected(self):
        chip = Rig()
        scope = Recorder()
        scope.load(chip)
        # Keep the byte values correct but shift the final sink's PUSH by one.
        chip.load(scope.lanes[-1], asm.assemble("""
            setx 3
        again:
            recv
            tx2rx
            delay 1
            push
            loop again
            halt
        """))
        chip.start(15)
        for _ in range(160):
            chip.tick()
        with self.assertRaisesRegex(RuntimeError, "incorrect timing for block 13"):
            scope.read(chip)

    def test_missing_data_and_stale_mail(self):
        chip = Rig()
        scope = Recorder()
        with self.assertRaisesRegex(RuntimeError, "incomplete record"):
            scope.read(chip)
        chip.load(1, asm.assemble("send 7\nhalt"))
        chip.start(2)
        with self.assertRaisesRegex(RuntimeError, "idle, drained"):
            scope.load(chip)
        with self.assertRaises(ValueError):
            Recorder(-1)


class EquivalentTimeTests(unittest.TestCase):
    def setUp(self):
        self.chip = Rig()
        self.scope = Recorder()
        self.scope.load(self.chip)

    def acquire(self, source):
        return capture(self.chip, self.scope, source)

    def test_two_hidden_pulses(self):
        rec = self.acquire(train())
        self.assertEqual(sum(rec.samples[:8]), 0)
        profile = fold(rec, PERIOD)
        self.assertEqual([i for i, level in enumerate(profile.levels) if level],
                         [*range(3, 14), *range(50, 58)])
        self.assertEqual([(p.width, p.error) for p in profile.pulses()],
                         [(Fraction(11, 16), Fraction(1, 16)),
                          (Fraction(8, 16), Fraction(1, 16))])

    def test_alias_and_incomplete_grid(self):
        rec = self.acquire(train(period=1024))
        self.assertFalse(any(rec.samples))
        with self.assertRaisesRegex(ValueError, "only 8 of 128"):
            fold(rec, 8)
        with self.assertRaisesRegex(ValueError, "only 128 of 129"):
            fold(rec, Fraction(129, 16))
        with self.assertRaisesRegex(ValueError, "whole number"):
            fold(rec, Fraction(125, 17))

    def test_all_rotations_with_bounded_aperture_error(self):
        rng = random.Random(0x5C0FE)
        uncertainty = Fraction(3, 128)
        for k in range(127):
            # One launch in every phase bin. Vary offset inside the bin too.
            phase = 8 * k + rng.randrange(8)
            jitter = [rng.randint(-3, 3) for _ in range(128)]
            profile = fold(self.acquire(train(phase=phase, offsets=jitter)), PERIOD)
            found = profile.pulses(uncertainty)
            self.assertEqual(len(found), 2)
            for start, width in ((phase, 90), (phase + 376, 62)):
                true_start = Fraction(start, 128)
                p = min(found, key=lambda x: distance(x.rise, true_start))
                self.assertLessEqual(distance(p.rise, true_start), Fraction(1, 32) + uncertainty)
                self.assertLessEqual(abs(p.width - Fraction(width, 128)), p.error)
                self.assertLessEqual(p.error, Fraction(1, 16) + 2 * uncertainty)

    def test_disagreeing_endpoint(self):
        # The first and last samples have the same nominal phase. Offset their
        # apertures in opposite directions at a real edge of the source.
        profile = fold(self.acquire(train(phase=0, offsets=(-1, 1))), PERIOD)
        self.assertIsNone(profile.levels[0])
        with self.assertRaisesRegex(ValueError, "repeat disagreement"):
            profile.pulses()
        p = profile.pulses(Fraction(1, 128))[0]
        self.assertEqual(p.rise, 0)
        self.assertLessEqual(abs(p.width - Fraction(90, 128)), p.error)
        with self.assertRaisesRegex(ValueError, "half a bin"):
            profile.pulses(Fraction(1, 32))

    def test_isolated_endpoint_flip_is_not_a_pulse(self):
        record = self.acquire([1] + [0] * 143)
        with self.assertRaisesRegex(ValueError, "repeat disagreement"):
            fold(record, PERIOD).pulses(Fraction(3, 128))

    def test_external_period_error_plus_jitter(self):
        # Only the simulated source knows the sign of its 100 ppm error. Over
        # 16 repetitions, even the worst accumulated drift plus the alternating
        # aperture offsets remains inside this recovery bound.
        bound = 16 * PERIOD / 10000 + Fraction(1, 128)
        for sign in (-1, 1):
            actual = 1016 * (1 + Fraction(sign, 10000))
            for phase in (0, 19, 357, 909):
                source = train(period=actual, phase=phase, offsets=(1, -1))
                found = fold(self.acquire(source), PERIOD).pulses(bound)
                self.assertEqual(len(found), 2)
                for p, width in zip(sorted(found, key=lambda x: x.width), (62, 90)):
                    self.assertLessEqual(abs(p.width - Fraction(width, 128)), p.error)

    def test_different_ratio_and_waveform(self):
        # Three high intervals, including one that straddles the phase origin.
        # Every bin gets at least two visits with this 63/8-clock period.
        truth = tuple(int(i < 4 or 17 <= i < 21 or 27 <= i < 38 or i >= 60)
                      for i in range(63))
        source = (truth[(8*i) % 63] for i in range(144))
        profile = fold(self.acquire(source), Fraction(63, 8), bins_per_tick=8)
        self.assertEqual(profile.levels, truth)
        self.assertEqual(sorted(p.width*8 for p in profile.pulses()), [4, 7, 11])
