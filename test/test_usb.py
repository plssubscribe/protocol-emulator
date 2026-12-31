"""A separate pin decoder for low-speed USB tokens, including CRC residue."""
import os
import unittest
from tools import usb
from tools.rig import Rig


class TokenTest(unittest.TestCase):
    def test_tokens(self):
        chip = Rig()
        for lane, code in enumerate(usb.images()):
            chip.load(lane, code, timeout=1000)
        counts = set()
        final_stuff = False
        # Run the entire 11-bit field space on request. Default sample keeps
        # routine CI short and includes an insertion just before EOP.
        exhaustive = os.getenv('PINRELAY_USB_ALL') == '1'
        fields = range(2048) if exhaustive else [0,1,2,5,11,15,31,63,64,127,
                                               255,511,1023,1036,1575,1984,2046,2047]
        for field in fields:
            for pid, octet in [('OUT', 0xe1), ('IN', 0x69), ('SETUP', 0x2d)]:
                with self.subTest(field=field, pid=pid):
                    for value in usb.token(pid, field & 127, field >> 7):
                        chip.cmd(3, 0, value)
                    chip.start(15)
                    begin = chip.cycles
                    levels = []
                    for _ in range(900):
                        # Idle is J. Drive input pins from actual package outputs
                        # including the grounded zero-fill pin on UIO2.
                        chip.tick((chip.out & chip.oe) | (64 & ~chip.oe))
                        if chip.status & 0x60:
                            self.fail(f"unexpected fault at {len(levels)}")
                        if not chip.oe:
                            break
                        self.assertEqual(chip.oe & 192, 192)
                        levels.append(chip.out >> 6)
                    else:
                        self.fail("no bus release")
                    start = levels.index(2)
                    self.assertEqual(levels[:start], [1]*start)
                    cells = levels[start:]
                    self.assertEqual(len(cells) % 20, 0)
                    symbols = cells[::20]
                    self.assertEqual(cells, [s for s in symbols for _ in range(20)])
                    self.assertEqual(symbols[:8], [2,1,2,1,2,1,2,2])
                    self.assertEqual(symbols[-3:], [0,0,1])
                    before = 1
                    decoded = []
                    ones = inserted = 0
                    for i, symbol in enumerate(symbols[:-3]):
                        self.assertIn(symbol, (1, 2))
                        bit = int(symbol == before)
                        before = symbol
                        if ones == 6:
                            self.assertEqual(bit, 0)
                            inserted += 1
                            final_stuff |= i == len(symbols)-4
                        else:
                            decoded.append(bit)
                        ones = ones+1 if bit else 0
                    self.assertLess(ones, 6)
                    counts.add(inserted)
                    self.assertEqual(len(decoded), 32)
                    packet = sum(b << i for i, b in enumerate(decoded))
                    self.assertEqual(packet & ((1<<27)-1), 0x80 | octet<<8 | field<<16)
                    # MSB-oriented checker, generator x^5+x^2+1. Cover just
                    # ADDR, ENDP and the five transmitted check bits.
                    remainder = 31
                    for bit in decoded[16:]:
                        feedback = (remainder >> 4) ^ bit
                        remainder = (remainder << 1) & 31
                        if feedback:
                            remainder ^= 0x05
                    self.assertEqual(remainder, 0x0c)
                    self.assertEqual(chip.rx(1)[0], packet >> 27)
                    events = [chip.rx(3) for _ in range(3)]
                    self.assertEqual([x[0] for x in events], [1,2,3])
                    self.assertEqual(events[0][1], (begin+start+4) % 65536)
                    self.assertIn((events[1][1]-events[0][1]) % 65536,
                                  [(32+inserted)*20+k for k in (0,1)])
                    self.assertEqual((events[2][1]-events[0][1]) % 65536, (34+inserted)*20)
        self.assertTrue({0,1,2} <= counts, counts)
        self.assertTrue(final_stuff, "exercise a stuffed zero immediately before EOP")
