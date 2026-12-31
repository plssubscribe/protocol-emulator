# SPDX-License-Identifier: Apache-2.0
"""The state bound matters. Exercise a false bound, jitter and hostile program layouts."""
from itertools import product
from random import Random
import unittest

from examples.replace import Jumpers, fixture, probe, race
from tools.asm import assemble
from tools.identify import Bench, Machine, Pulse, compile_lane, distinguish, learn


class IdentificationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.teacher = fixture()
        cls.learned = probe(cls.teacher)
        cls.words = assemble(compile_lane(cls.learned.machine))

    def test_silent_fifth_command(self):
        r = self.learned
        self.assertEqual(len(r.cover), 5)
        self.assertEqual(r.refinements, ((1, (1,)*5),))
        self.assertEqual(len(self.words), 29)
        self.assertNotEqual(self.words, self.teacher)
        for word in r.suite:
            self.assertTrue(any(query[:len(word)] == word for query in r.experiments))
        # This oracle counts accepted symbols. It knows neither instruction set nor labels.
        for size in range(12):
            for word in product((0, 1), repeat=size):
                expected, count = [], 0
                for bit in word:
                    count = count+1 if bit else 0
                    expected.append(Pulse(13,14) if count == 5 else Pulse(6,5))
                    count %= 5
                self.assertEqual(r.machine.run(word), tuple(expected))

    def test_fresh_trace_and_single_clock_mutation(self):
        bits = tuple(map(int, '1110111101111111111011111001001'))
        reply, _ = race(self.teacher, self.words, bits)
        self.assertEqual(reply, self.learned.machine.run(bits))
        damaged = self.words.copy()
        damaged[damaged.index(0x2006)] ^= 1
        with self.assertRaisesRegex(AssertionError, 'response mismatch'):
            race(self.teacher, damaged, bits)

    def test_previously_unseen_peripheral(self):
        target = fixture(3, late=4, long_width=10)
        r = probe(target, 3)
        self.assertEqual(len(r.cover), 3)
        self.assertEqual(distinguish(self.learned.machine, r.machine), (1,1,1))
        bits = tuple(map(int, '0111101111110100'))
        self.assertEqual(race(target, assemble(compile_lane(r.machine)), bits)[0],
                         r.machine.run(bits))

    def test_the_explicit_bound_can_be_wrong(self):
        # A six-state real device masquerades as a single state on all tests
        # through length five. Any guarantee outside the bound would be false.
        target = fixture(6)
        fitted = probe(target, 5)
        self.assertEqual(len(fitted.cover), 1)
        with self.assertRaisesRegex(AssertionError, 'response mismatch'):
            race(target, assemble(compile_lane(fitted.machine)), [1]*6)

    def test_generated_graphs(self):
        rng = Random(1138)
        sizes = set()
        for n in range(1, 6):
            for _ in range(16):
                graph = Machine(tuple(tuple((Pulse(rng.randrange(5,10), rng.randrange(2,8)),
                                            rng.randrange(n)) for b in (0, 1)) for s in range(n)))
                r = learn(graph.run, bound=n)
                self.assertIsNone(distinguish(graph, r.machine))
                try:
                    words = assemble(compile_lane(r.machine))
                except ValueError as exc:
                    self.assertIn('fit 32', str(exc))
                    continue
                sizes.add(len(r.cover))
                # Test the compiler against the recovered graph on actual RTL.
                seq = tuple(rng.randrange(2) for _ in range(36))
                observed, _ = race(words, words, seq)
                self.assertEqual(observed, graph.run(seq))
        self.assertTrue({1, 2, 3} <= sizes)

    def test_bad_evidence(self):
        with self.assertRaisesRegex(ValueError, 'inconsistent prefix'):
            learn(lambda w: [Pulse(len(w)+5, 6)] * len(w))
        with self.assertRaisesRegex(ValueError, 'one timed pulse'):
            learn(lambda w: ())
        for bound in (0, 11, True):
            with self.assertRaises(ValueError):
                learn(None, bound)
        with self.assertRaisesRegex(ValueError, 'timing'):
            compile_lane(Machine((((Pulse(4,4),0),(Pulse(5,4),0)),)))
        with self.assertRaisesRegex(ValueError, 'fit 32'):
            compile_lane(Machine(tuple(((Pulse(5,2+i),i),(Pulse(6,5+i),i)) for i in range(5))))
        with self.assertRaises(TimeoutError):
            Bench(Jumpers())([1])
