# SPDX-License-Identifier: Apache-2.0
"""Check binary certificates against external PinRelay signals and negative controls."""
import unittest

from examples.replace import fixture, probe, race
from tools.asm import assemble
from tools.certify import align_startup, compare, extract
from tools.identify import compile_lane
from tools.rig import Rig


class LearnedResponderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = fixture()
        observed = probe(cls.reference)  # real reset experiments through the Verilated chip
        cls.candidate = assemble(compile_lane(observed.machine))
        cls.result = compare(cls.reference, cls.candidate)

    def test_product_and_setup(self):
        r = self.result
        self.assertTrue(r.equivalent)
        self.assertEqual(r.pairs, tuple((i, i) for i in range(5)))
        self.assertEqual([(s.pc, s.x) for s in r.left.states], [(3, x) for x in range(4, -1, -1)])
        self.assertEqual([(s.pc, s.x) for s in r.right.states], [(2+5*i, 0) for i in range(5)])
        self.assertEqual(r.left.setup, (None, 0, 0, 0, 0))
        self.assertEqual(r.right.setup, (0, 0, 0, 0, 0))
        for i in range(5):
            self.assertEqual(r.left.transitions[i][0], (6, 5, 0))
            self.assertEqual(r.left.transitions[i][1], (6, 5, i+1) if i < 4 else (13, 14, 0))

    def test_each_edge_against_rtl(self):
        chip = Rig()
        chip.pins = 0
        chip.load(0, self.reference)
        chip.load(2, self.candidate)
        chip.start(5)
        for outputs in zip(self.result.left.setup, self.result.right.setup):
            chip.tick(0)
            expected = sum(mask for mask, value in zip((4, 64), outputs) if value is not None)
            self.assertEqual((chip.oe, chip.out), (expected, 0))

        def check(inputs, level):
            chip.tick(inputs)
            self.assertEqual((chip.oe, chip.out, chip.status & 0x60), (0x44, level * 0x44, 0))

        word = [b for i in range(5) for b in [1]*i + [0]] + [1]*5
        state, covered = 0, set()
        for i, bit in enumerate(word):
            edge = self.result.left.transitions[state][bit]
            covered.add((state, bit))
            # Compare every output clock, including arbitrary extra hold and
            # idle intervals. One interval crosses the stalled-counter wrap.
            for tick in range(1, edge.latency + edge.width + 1 + i % 4):
                high = edge.latency <= tick < edge.latency + edge.width
                check(0x33 if bit else 0x11, high)
            for idle in range(65540 if i == 7 else 5 + i % 3):
                check(0x22 if idle % 2 else 0, 0)
            state = edge.successor
        self.assertEqual(len(covered), 10)

    def test_one_tick_mutations(self):
        for before, after in ((0x1C44, 0x1B44), (0x2006, 0x2007)):
            with self.subTest(word=before):
                changed = list(self.candidate)
                changed[changed.index(before)] = after
                r = compare(self.reference, changed)
                self.assertFalse(r.equivalent)
                self.assertEqual(r.witness, (1,) * 5)
                race(self.reference, changed, r.witness[:-1])
                with self.assertRaisesRegex(AssertionError, "response mismatch"):
                    race(self.reference, changed, r.witness)

    def test_aligned_image_on_every_clock_from_start(self):
        original = tuple(self.candidate)
        adjusted = align_startup(self.reference, self.candidate)
        self.assertEqual(tuple(self.candidate), original)
        self.assertEqual((len(original), len(adjusted), adjusted[0]), (29, 30, 0x2000))
        proof = compare(self.reference, adjusted)
        self.assertTrue(proof.equivalent)
        self.assertEqual(proof.left.setup, proof.right.setup)
        self.assertEqual([s.pc for s in proof.right.states], [3, 8, 13, 18, 23])
        self.assertEqual(proof.right.transitions, self.result.right.transitions)
        self.assertEqual(align_startup(self.reference, adjusted), adjusted)

        chip = Rig()
        chip.pins = 0
        chip.load(0, self.reference)
        chip.load(2, adjusted)
        chip.start(5)
        self.assertEqual((chip.oe, chip.out), (0, 0))
        for expected in (0, 0x44, 0x44, 0x44, 0x44):
            chip.tick(0)
            self.assertEqual((chip.oe, chip.out), (expected, 0))
        # Cover both transitions at every armed state and repeated entry at PC 1.
        word = [b for i in range(5) for b in [1]*i + [0]] + [1]*5
        state = 0
        for bit in word:
            edge = proof.left.transitions[state][bit]
            for tick in range(1, edge.latency + edge.width + 6):
                requested = tick <= edge.latency + edge.width
                chip.tick((0x33 if bit else 0x11) if requested else 0)
                high = edge.latency <= tick < edge.latency + edge.width
                self.assertEqual((chip.oe, chip.out, chip.status & 0x60),
                                 (0x44, 0x44 * high, 0))
            state = edge.successor

    def test_alignment_rejects_bad_inputs(self):
        for bad in (None, [], [True], [0x10000], [0x7000], [0x401F]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                align_startup(self.reference, bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                align_startup(bad, self.candidate)
        with self.assertRaisesRegex(ValueError, "delay cannot align"):
            align_startup(self.candidate, self.reference)
        with self.assertRaisesRegex(ValueError, "no instruction slot"):
            align_startup(self.reference, list(self.candidate) + [0x2000] * 3)
        with self.assertRaisesRegex(ValueError, "response pulses differ"):
            align_startup(fixture(late=8), self.candidate)


class DecoderTests(unittest.TestCase):
    def test_relocate_loop_and_jump(self):
        body = """
        arm: drive 4 0
             wait p0 0
             wait p0 1
             setx 1
        gap: delay 1
             loop gap
             drive 4 4
             jmp arm
        """
        reference = assemble("delay 2\n" + body)
        self.assertEqual(align_startup(reference, assemble(body)), reference)

    def test_prefix_must_preserve_arming_deadline(self):
        body = "arm: drive 4 0\nwait p0 0\nwait p0 1\ndrive 4 4\njmp arm"
        target = assemble("delay 1\n" + body)
        slow = assemble("drive 4 0\ndelay 2\n" + body)
        self.assertTrue(compare(target, slow).equivalent)
        with self.assertRaisesRegex(ValueError, "no stable low WAIT"):
            align_startup(target, slow)

    def test_long_separator(self):
        r = compare(fixture(count=256), fixture(count=255))
        self.assertEqual(len(r.left.states), 256)
        self.assertEqual(len(r.right.states), 255)
        self.assertEqual(r.witness, (1,) * 255)

    def test_extra_state_can_be_unobservable(self):
        program = assemble("""
        arm: drive 4 0
             wait p0 0
             wait p0 1
             brn p1 zero
             setx 1
             jmp high
        zero: setx 0
             delay 1
        high: drive 4 4 1
             jmp arm
        """)
        simplified = [0x5000 if w == 0x5001 else w for w in program]
        r = compare(program, simplified)
        self.assertTrue(r.equivalent)
        self.assertEqual(r.pairs, ((0, 0), (1, 0)))

    def test_delay_bound_and_pc_wrap(self):
        # A full 32-word image falls through to DRIVE low. The WAIT extra
        # ticks and the 4096-clock DELAY must both count towards the latency.
        image = [0x1040, 0x3000, 0x3FF8, 0x2FFF, 0x1044] + [0x2000] * 27
        self.assertEqual(extract(image).transitions[0][0], (4355, 28, 0))
        with self.assertRaisesRegex(ValueError, "left the loaded image"):
            extract(image[:-1])

    def test_invalid_images_including_dead_code(self):
        for bad in ([], [0] * 33, [-1], [65536], [True], [0x401F], [0x601F]):
            with self.subTest(image=bad), self.assertRaises(ValueError):
                extract(bad)
        for word in (0x0000, 0x1088, 0x3001, 0x4040, 0x4C20, 0x5100, 0x6020,
                     0x7000, 0x8000, 0x9000, 0xA000, 0xB000, 0xC000, 0xD000, 0xE000, 0xF000):
            with self.subTest(word=word), self.assertRaisesRegex(ValueError, "unsupported word"):
                extract(fixture() + [word])

    def test_handshake_rejections(self):
        arm = "drive 4 0\nwait p0 0\nwait p0 1\n"
        for text, why in (
            ("drive 4 4", "unexpected high"),
            ("drive 4 0\nbr p1 0\nwait p0 1", "depends on P1"),
            ("drive 4 0\ndelay 40\nwait p0 1", "no stable low WAIT"),
            (arm + "jmp 3", "without completing"),
            (arm + "drive 4 4\njmp 3", "without completing"),
            (arm + "drive 4 4\ndrive 4 0\ndelay 3\njmp 1", "no stable low WAIT"),
            (arm + "drive 4 4\ndrive 4 0\ndrive 4 4", "unexpected high"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, why):
                extract(assemble(text))
