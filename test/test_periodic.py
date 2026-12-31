# SPDX-License-Identifier: Apache-2.0
"""Separate pin observations, compiler checks and counterexamples."""
import unittest

from examples.periodic import probe
from examples.replace import fixture, race
from tools import periodic
from tools.asm import assemble
from tools.certify import compare
from tools.identify import Pulse


class PeriodicTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = fixture(count=256)
        cls.model, cls.runs, cls.ticks = probe(cls.reference)
        cls.program = assemble(periodic.compile_lane(cls.model))

    def test_real_spi_probe_and_all_transitions(self):
        self.assertEqual(self.runs, (256, 768))
        self.assertGreater(self.ticks, 1_000_000)
        self.assertEqual(self.model, periodic.Periodic(256, Pulse(6, 5), Pulse(13, 14)))
        self.assertNotEqual(self.reference, self.program)
        self.assertEqual(len(self.program), 12)
        proof = compare(self.reference, self.program)
        self.assertEqual(proof.left.setup, (None, 0, 0, 0, 0))
        self.assertEqual(proof.left.setup, proof.right.setup)
        self.assertTrue(proof.equivalent)
        self.assertEqual(len(proof.pairs), 256)
        for i, j in proof.pairs:
            for bit in (0, 1):
                edge = proof.right.transitions[j][bit]
                self.assertEqual(edge, proof.left.transitions[i][bit])
                self.assertEqual(edge.successor, (i+1) % 256 if bit else 0)
                expected = (13, 14) if i == 255 and bit else (6, 5)
                self.assertEqual(edge[:2], expected)

    def test_late_boundary_on_rtl(self):
        sequence = (0,) + (1,) * 257 + (0,) + (1,) * 255 + (0,) + (1,) * 256
        pulses, clocks = race(self.reference, self.program, sequence)
        self.assertEqual(pulses, self.model.run(sequence))
        self.assertEqual([i+1 for i, p in enumerate(pulses) if p == Pulse(13, 14)], [257, 771])
        self.assertEqual(clocks, 16224)

    def test_wrong_period_shortest_witness(self):
        other = fixture(count=255)
        witness = compare(other, self.program).witness
        self.assertEqual(witness, (1,) * 255)
        race(other, self.program, witness[:-1])
        with self.assertRaisesRegex(AssertionError, "response mismatch"):
            race(other, self.program, witness)

    def test_different_timing_on_pins(self):
        target = fixture(count=17, late=4, long_width=10)
        model, lengths, _ = probe(target)
        self.assertEqual(lengths, (256, 51))
        self.assertEqual(model, periodic.Periodic(17, Pulse(6, 5), Pulse(10, 10)))
        self.assertTrue(compare(target, assemble(periodic.compile_lane(model))).equivalent)

    def test_all_supported_periods_in_binary_checker(self):
        for n in range(2, 257):
            with self.subTest(period=n):
                # Faster independent observation oracle for the family sweep.
                def oracle(word):
                    count, pulses = 0, []
                    for bit in word:
                        count = (count + 1) % n if bit else 0
                        pulses.append(Pulse(7, 18) if bit and not count else Pulse(6, 5))
                    return pulses

                model = periodic.learn(oracle)
                self.assertEqual(model.period, n)
                binary = assemble(periodic.compile_lane(model))
                proof = compare(fixture(n, late=1, long_width=18), binary)
                self.assertEqual(proof.left.setup, proof.right.setup)
                self.assertTrue(proof.equivalent)
                self.assertEqual(len(proof.pairs), n)

    def test_cancellation_and_bad_evidence(self):
        regular, special = Pulse(6, 5), Pulse(13, 14)
        # This device counts *all* requests irrespective of symbol.
        def ignores_zero(word):
            return [special if i % 256 == 255 else regular for i, _ in enumerate(word)]

        for ask, why in (
            (lambda word: (), "positive timed pulse"),
            (lambda word: (regular,) * len(word), "no distinguishable period"),
            (lambda word: (regular, special) + (regular,) * (len(word)-2), "first scan"),
            (ignores_zero, "cancellation"),
        ):
            with self.assertRaisesRegex(ValueError, why):
                periodic.learn(ask)
        for n in (1, 257):
            with self.assertRaises(ValueError):
                periodic.Periodic(n, regular, special)
        with self.assertRaisesRegex(ValueError, "timing"):
            periodic.compile_lane(periodic.Periodic(5, regular, Pulse(13, 19)))
