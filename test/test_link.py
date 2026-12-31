"""A second complete DUT listens without any start-of-packet metadata."""
import unittest
from examples.usb_link import run


class TwoChipTest(unittest.TestCase):
    def test_virtual_cable(self):
        for pid, address, endpoint, expect in (
            ("OUT", 127, 15, 2), ("IN", 12, 8, 1), ("SETUP", 0, 0, 0),
        ):
            for ppm in (-15000, 0, 15000):
                with self.subTest(pid=pid, ppm=ppm):
                    edges, decoded = run(pid, address, endpoint, ppm)
                    self.assertGreater(edges, 8)
                    self.assertEqual(decoded["stuffed"], expect)
