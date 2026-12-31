# SPDX-License-Identifier: Apache-2.0
"""Check all four lanes by observing the pins during an Ethernet burst."""
from pathlib import Path
import random
import tempfile
import unittest

from examples.ethernet import capture, decode, write_pcap, write_vcd
from tools import ethernet
from tools.rig import Rig


class EthernetTest(unittest.TestCase):
    def assert_burst(self, packet, rows):
        wire = b"\x55" * 7 + b"\xd5" + packet
        n = len(wire) * 32
        self.assertEqual(len(rows), n + 397)
        self.assertEqual(decode(rows), packet)
        # Compare the complete timing envelope and every sample to an oracle
        # that knows the requested bits but nothing about PinRelay instructions.
        for t, (oe, out) in enumerate(rows):
            expected_oe = (192 if t < n + 13 else 0) | (3 if 11 <= t < n + 11 else 0)
            self.assertEqual(oe, expected_oe, f"driver mask at {t}")
            self.assertEqual(out >> 7, int(5 <= t < 5 + n), f"valid at {t}")
            if 5 <= t < 5 + n:
                k = t - 5
                bit = wire[k // 32] >> (k // 4 % 8) & 1
                self.assertEqual(out >> 6 & 1, bit, f"serial tap at {t}")
            if 11 <= t < 11 + n:
                k = t - 11
                bit = wire[k // 32] >> (k // 4 % 8) & 1
                positive = bit if k & 2 else bit ^ 1
                self.assertEqual(out & 3, 2 - positive, f"Manchester pair at {t}")

    def test_fixed_vector_and_export(self):
        packet = ethernet.frame(bytes(range(46)))
        self.assertEqual(packet, bytes.fromhex("020000000002 020000000001 88b5") +
                         bytes(range(46)) + bytes.fromhex("824a8fb4"))
        self.assertEqual([len(x) for x in ethernet.images(packet)], [32, 32, 31, 22])
        rows = capture(packet)
        self.assert_burst(packet, rows)
        with tempfile.TemporaryDirectory() as d:
            pcap, vcd = Path(d) / "probe.pcap", Path(d) / "probe.vcd"
            write_pcap(pcap, decode(rows))
            write_vcd(vcd, rows)
            data = pcap.read_bytes()
            self.assertEqual(data[:8], bytes.fromhex("d4c3b2a1 0200 0400"))
            self.assertEqual(data[20:24], b"\1\0\0\0")
            self.assertEqual(data[32:40], b"\x3c\0\0\0" * 2)
            self.assertEqual(data[40:], packet[:-4])
            self.assertIn("#275\n0p0\n1p1", vcd.read_text())

    def test_arbitrary_minimum_frames(self):
        rng = random.Random(48411)
        ends = set()
        for n in (0, 1, 13, 45, 46, 46, 46, 46):
            data = rng.randbytes(n)
            dest = rng.randbytes(6)
            source = bytes([2]) + rng.randbytes(5)
            packet = ethernet.frame(data, dest, source, 0x88B6)
            self.assertEqual(packet[:-4], dest + source + b"\x88\xb6" + data.ljust(46, b"\0"))
            self.assert_burst(packet, capture(packet))
            ends.add(packet[-1] >> 7)
        self.assertEqual(ends, {0, 1})

    def test_long_frames(self):
        for data in (b"\x00" * 1500, b"PinRelay" * 187 + b"done",
                     b"\xff" * 700 + b"xyz" * 111, b"\x33" * 512):
            with self.subTest(length=len(data)):
                packet = ethernet.frame(data)
                self.assert_burst(packet, capture(packet))

    def test_repeat_without_reloading_programs(self):
        packet = ethernet.frame(b"timing")
        d = Rig()
        ethernet.load(d, packet)
        for repeat in range(2):
            if repeat:
                for value in packet[-4:]:
                    d.tx(2, value)
            d.start(15)
            begin, rows = d.cycles, []
            for _ in range(2701):
                d.tick(d.out & d.oe)  # low on undriven pads, unlike capture()
                rows.append((d.oe, d.out))
                self.assertFalse(d.status & 0x60)
            self.assert_burst(packet, rows)
            self.assertFalse(d.status & 0x80)
            self.assertEqual(d.rx(3), (0x55, (begin + 9) % 65536))
            self.assertEqual(d.rx(3), (0xD5, (begin + 2699) % 65536))
            for lane in range(4):
                status = d.check(lane)
                self.assertFalse(status["tx"] or status["rx"] or status["incoming"])

    def test_fixed_feedback_delay(self):
        # Simulate different extra integral delays on UIO6/7 after pad drive.
        # The input buffers add two synchronized stages within the actual DUT.
        packet = ethernet.frame(bytes(range(46)))
        for data_delay, valid_delay in ((0, 1), (3, 3), (1, 0), (2, 0)):
            with self.subTest(data=data_delay, valid=valid_delay):
                d = Rig()
                ethernet.load(d, packet)
                d.start(15)
                past = [255] * 4
                rows = []
                for _ in range(2800):
                    past.append(d.out | (~d.oe & 255))
                    d.tick((past[-1 - data_delay] & 64) | (past[-1 - valid_delay] & 128))
                    rows.append((d.oe, d.out))
                    if not d.status & 128:
                        break
                self.assertEqual(len(rows), 2701 + valid_delay)
                self.assertEqual(decode(rows), packet)

    def test_reject_bad_frames(self):
        good = ethernet.frame(b"wire check")
        with self.assertRaisesRegex(ValueError, "does not fit"):
            ethernet.images(ethernet.frame(bytes(range(128))))
        with self.assertRaisesRegex(ValueError, "check sequence"):
            ethernet.images(good[:-1] + bytes([good[-1] ^ 1]))
        for options in ({"src": b"\xff"*6}, {"src": b"\x00"*6}, {"dst": b"x"},
                        {"ethertype": 0x5FF}, {"ethertype": 0x10000}):
            with self.assertRaises(ValueError):
                ethernet.frame(b"", **options)
        with self.assertRaises(ValueError):
            ethernet.frame(bytes(1501))

    def test_decoder_negative_controls(self):
        rows = capture(ethernet.frame(b"line code"))
        at = 11 + 32 * (8 + 14)
        # Flip a whole Manchester bit. Line code remains valid, CRC must fail.
        for t in range(at, at + 4):
            oe, out = rows[t]
            rows[t] = oe, out ^ 3
        with self.assertRaisesRegex(ValueError, "CRC"):
            decode(rows)
        oe, out = rows[at]
        rows[at] = oe, out ^ 1
        with self.assertRaisesRegex(ValueError, "Manchester"):
            decode(rows)
