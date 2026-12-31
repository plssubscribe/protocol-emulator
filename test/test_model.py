"""Differential instruction and interface checks on the actual pins."""
import random
import unittest

from tools.model import Model, Lane
from tools.rig import Rig


class InterpreterTests(unittest.TestCase):
    def test_seeded_four_lane_differential(self):
        # A fresh seed per experiment makes the failure ID directly replayable.
        coverage = set()
        for seed in range(64):
            r = random.Random(0x10_00_00 + seed)
            d = Rig()
            lanes = []
            for n in range(4):
                program = [0x7000, 0x9000 | r.randrange(16), 0xA000 | r.randrange(8),
                           0xB000, 0xC000, 0xE000, 0x8000]
                while len(program) < 30:
                    i = len(program)
                    sub = r.randrange(9)
                    program.append(r.choice([
                        0x1000+r.randrange(1024), 0x2000+r.randrange(10),
                        0x3000+r.randrange(64), 0x4000+32*r.randrange(32)+i+2,
                        0x5000+r.randrange(4), 0x6000+i-1, 0x7000, 0x8000,
                        0x9000+r.randrange(64), 0xa000+r.randrange(64),
                        0xd000+r.randrange(256), 0xe000+sub*256+r.randrange(256),
                        0xe000+sub*256+r.randrange(256), 0xe800+r.randrange(64),
                    ]))
                program.extend([0x8000, r.choice([0, 0xf000, 0x2000, 0xe900])])
                data = [r.randrange(256) for _ in range(4)]
                d.load(n, program, timeout=16)
                for byte in data:
                    d.cmd(3, n, byte)
                lanes.append(Lane(program, data, timeout=16))
            d.start(15)
            reference = Model(lanes, now=d.cycles)
            for t in range(256):
                pins, triggers = r.randrange(256), r.randrange(16)
                expected = reference.tick(pins, triggers)
                d.tick(pins, triggers)
                self.assertEqual((d.out, d.oe, d.status), expected, (seed, t))
            # A generated LOOP over SETX can run forever. Freeze all four
            # engines before any additional host clocks when one is still live.
            frozen = any(lane.active for lane in lanes)
            if frozen:
                for _ in range(3):
                    d.raw(129)
                    if _ < 2:
                        reference.tick(d.pins, 0)
            for n, lane in enumerate(lanes):
                coverage.update(lane.covered)
                s = d.check(n)
                self.assertEqual((s['running'], s['fault'], s['pc'], s['rx'], s['tx']),
                                 (False, False if frozen else lane.fault, 0 if frozen else lane.pc,
                                  len(lane.log), len(lane.queue)),
                                 (seed, n))
                self.assertEqual([d.rx(n) for _ in lane.log], lane.log, (seed, n))
        self.assertEqual({op for op, sub in coverage}, set(range(16)))
        self.assertTrue(all((14, s) in coverage for s in range(10)))

    def test_frame_integrity_and_snapshot(self):
        d = Rig()
        for bits in (1, 7, 8, 39, 41, 48, 96):
            d.transfer(bytes([0x20])+bytes(11), bits)
            s = d.check()
            self.assertTrue(s["host_error"])
            self.assertEqual(s["length"], 0)
            d.cmd(9)
        for header in (0x21, 0x22, 0x23, 0xf0):
            d.transfer(bytes([header])+bytes(4))
            self.assertTrue(d.check()['host_error'])
            self.assertEqual(d.check()['length'], 0)
            d.cmd(9)
        d.load(0, [0x2063, 0x8142, 0])
        d.start(1)
        stamp = d.cycles+100
        # The read snapshot is empty. The later PUSH during the same
        # transaction must not be consumed on the trailing CS edge.
        self.assertIsNone(d.rx(0))
        self.assertEqual(d.rx(0), (0x42, stamp))
        self.assertIsNone(d.rx(0))

    def test_timeout_and_interlocks(self):
        d = Rig()
        for wait in (0x3000, 0x7000, 0xC000):
            d.load(0, [0x1011, wait], timeout=4)
            d.start(1)
            for _ in range(4):
                d.tick()
                self.assertEqual((d.oe, d.out, d.status), (1, 1, 128))
            d.tick()
            self.assertEqual((d.oe, d.out, d.status), (0, 0, 64))
        d.clear()
        d.load(3, [0x1044, 0x7000])
        d.load(0, [0x1030, 0x7000])
        d.start(9)
        d.tick()
        self.assertEqual(d.oe, 2)   # 0 floats on conflict. 1 still driven.
        d.tick()
        self.assertEqual(d.status, 160)
        d.stop(8)
        self.assertEqual(d.oe, 3)
        d.cmd(9)
        self.assertEqual(d.status, 128)
        for _ in range(3):
            d.raw(129)
        self.assertEqual((d.oe, d.status), (0, 0))
        d.tick()
        self.assertEqual(d.check()['length'], 2)

    def test_bounds_and_backpressure(self):
        d = Rig()
        d.start(1)
        self.assertEqual(d.status, 64)
        d.clear()
        d.load(0, [0x7000, 0xe000, 0x8000, 0x41e0])
        for byte in range(4):
            d.tx(0, byte)
        with self.assertRaises(BufferError):
            d.tx(0, 99)
        d.cmd(3, 0, 0xa5)
        self.assertEqual(d.status, 64)
        d.cmd(9)
        d.start(1)
        d.cmd(2, 0, 0x1011)
        self.assertEqual(d.check()['length'], 4)
        self.assertTrue(d.check()['host_error'])
        d.cmd(9)
        d.tx(0, 4)
        self.assertEqual(d.check()['pc'], 2)
        for i in range(5):
            self.assertEqual(d.rx(0)[0], i)
        self.assertIsNone(d.rx(0))
        d.load(0, [0x1011])
        d.start(1)
        d.tick()
        d.tick()
        self.assertEqual((d.status, d.oe), (64, 0))
        d.load(0, [0x2000]*32)
        d.cmd(2, 0, 0x1011)
        self.assertEqual(d.check()['length'], 32)
        self.assertTrue(d.check()['host_error'])
        d.cmd(9)
        d.start(1)
        for _ in range(70):
            d.tick()
            self.assertEqual((d.status, d.oe), (128, 0))
        d.reset()
        self.assertEqual(d.check()['length'], 0)

    def test_datasheet_square_wave(self):
        d = Rig()
        d.load(0, [0x1011, 0x2012, 0x1010, 0x2011, 0x41e0])
        d.start(1)
        for i in range(400):
            d.tick()
            self.assertEqual((d.out, d.oe), (int(i % 40 < 20), 1))
