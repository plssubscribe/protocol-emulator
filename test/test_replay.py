"""Measure arbitrary wire edges and check replay through the actual Verilated chip."""
import random
import unittest

from tools.replay import MAX_GAP, WATCHDOG, Probe, intervals, playback
from tools.rig import Rig


class ReplayTests(unittest.TestCase):
    def exercise(self, wire, idle, gaps, wrap=False):
        chip = Rig()
        source = Probe(wire, idle, len(gaps) + 1)
        source.load(chip)
        chip.start(source.mask)
        pad = (65510 - chip.cycles) % 65536 if wrap else 16
        self.assertLess(pad, WATCHDOG)
        for _ in range(pad):
            chip.tick(idle << wire)
        level, expected = idle, []
        for duration in [*gaps, 12]:
            level ^= 1
            # At tick t the first input flop samples the level. WAIT sees it at
            # t+2 and the following PUSH records t+3. This includes timer wrap.
            expected.append((level, (chip.cycles + 3) & 65535))
            for _ in range(duration):
                chip.tick(level << wire)
                self.assertEqual(chip.oe, 0)
        observed = source.read(chip)
        self.assertEqual(observed, expected)
        self.assertEqual(intervals(observed), gaps)

        # Replay on lane 2, local 3 (UIO7). A physical jumper is modeled by
        # routing the driven level back to the input of an independent probe.
        monitor = Probe(0, idle, len(observed))
        monitor.load(chip)
        chip.load(2, playback(observed, pin=3))
        chip.start(monitor.mask | 4)
        sampled = []
        sample = idle
        for t in range(8 + sum(gaps) + 8):
            chip.tick(sample | (sample << 7))
            self.assertEqual(chip.oe, 128)
            current = (chip.out >> 7) & 1
            if current != sample:
                sampled.append((current, t))
            sample = current
        chip.tick(sample)
        self.assertEqual(chip.oe, 0)
        # Compare absolute pin-edge positions as well as a fresh timestamp capture.
        self.assertEqual(sampled, [(v, 8 + sum(gaps[:i])) for i, (v, _) in enumerate(expected)])
        self.assertEqual(intervals(monitor.read(chip)), gaps)

    def test_unknown_bursts_on_all_wires(self):
        rng = random.Random(42071)
        for wire in range(8):
            with self.subTest(wire=wire):
                self.exercise(wire, wire & 1, [rng.randrange(2, 200) for _ in range(1 + wire % 7)])

    def test_wrap_and_delay_boundaries(self):
        self.exercise(0, 1, [23, 2, 16, 17, 4112, 4113, 16532], wrap=True)

    def test_watchdog_boundary(self):
        self.exercise(3, 0, [MAX_GAP, 2, 2])

    def test_incomplete_capture(self):
        chip = Rig()
        probe = Probe()
        probe.load(chip)
        chip.start(probe.mask)
        with self.assertRaises(BlockingIOError):
            probe.read(chip)
        for _ in range(WATCHDOG):
            chip.tick()
        with self.assertRaisesRegex(RuntimeError, "fault"):
            probe.read(chip)

    def test_bad_records_and_image_overflow(self):
        for events in (
            [(0, 7)], [(0, 1), (0, 8)], [(0, 3), (1, 3)], [(0, 5), (1, 6)],
            [(1, 0), (0, MAX_GAP + 1)], [(1, 10), (0, 65536)],
        ):
            with self.subTest(events=events), self.assertRaises(ValueError):
                playback(events)
        with self.assertRaisesRegex(ValueError, "exceeds 32 words"):
            playback([(i & 1, (i * 50000) & 65535) for i in range(8)])
        with self.assertRaises(ValueError):
            Probe(edges=9)
