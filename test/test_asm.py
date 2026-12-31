"""Only the standard library is required for these checks."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools import asm


ROOT = Path(__file__).resolve().parents[1]


class AssemblerTests(unittest.TestCase):
    def test_exact_words(self):
        # Independent literal vectors include end-of-range values and both jump directions.
        source = """
start:  DRIVE 0xA, 3, 15
        delay 4096
        wait trigger 1 255
        brn rxzero end
        setx 255
        loop start
        pull
        push 255
        out 2 msb od 32
        in 3 lsb 255
        send 1
        recv
        ldi 0x90
        tx2rx
        rx2tx
        xor_rx 0x30
        xor_tx 0x32
        ldrx 0x35
        add_rx 2
        time_lo
        time_hi
        set 3 1 0 15
        push
        send
        jmp start
end:    halt
"""
        words = [
            0x1FA3, 0x2FFF, 0x3FFC, 0x4399, 0x50FF, 0x6000, 0x7000, 0x81FF,
            0x920E, 0xAFF3, 0xB101, 0xC000, 0xD090, 0xE000, 0xE100, 0xE230,
            0xE332, 0xE435, 0xE502, 0xE600, 0xE700, 0xE8FB, 0x8000, 0xB000,
            0x41E0, 0,
        ]
        self.assertEqual(asm.assemble(source), words)
        self.assertEqual(asm.assemble(asm.listing(words)), words)

    def test_guardrails(self):
        for s in (
            "   # empty", "jmp missing", "jmp 1", "jmp tail\ntail:", "x:\nx: halt",
            "4bad: halt", "halt\n" * 33, "loop 32", "setx -1", "drive 1 2 16",
            "delay 0", "delay 4097", "wait tx0 1", "wait p1 2", "br 16 0", "set 4 0 0",
            "push 256", "send 0 1", "out 0 lsb open", "in 0 msb 256", "pull 2",
            "nop", "halt 2", "out 0,,lsb pp", "ldi", "add_rx 0x100",
        ):
            with self.subTest(s=s), self.assertRaises(ValueError):
                asm.assemble(s)
        self.assertEqual(asm.assemble("halt\n" * 32), [0] * 32)
        with self.assertRaisesRegex(ValueError, "line 3"):
            asm.assemble("# test\n\nsetx 256")

    def test_builtins(self):
        programs = [fn() for fn in asm.PROGRAMS.values()]
        programs += asm.bridge() + [asm.uart_rx(relay=True, match=0x5A)]
        programs += [fn(baud) for baud in (9600, 38400, 115200, 1_000_000)
                     for fn in (asm.uart_tx, asm.uart_rx)]
        programs += [asm.spi(mode, half) for mode in range(4) for half in (5, 8, 256)]
        programs += [asm.i2c_write(100000), asm.i2c_read(100000)]
        programs += [asm.pulse(1, 1)]
        for words in programs:
            self.assertTrue(1 <= len(words) <= 32)
            self.assertEqual(asm.assemble(asm.listing(words)), words)
        for fn, args in (
            (asm.spi, (4,)), (asm.spi, (1, 4)), (asm.uart_rx, (0,)),
            (asm.uart_tx, (10_000_000,)), (asm.uart_tx, (1,)),
            (asm.i2c_read, (42,)), (asm.ws2812, (256,)), (asm.pulse, (0,)),
        ):
            with self.subTest(fn=fn, args=args), self.assertRaises(ValueError):
                fn(*args)

    def test_examples(self):
        samples = {path.stem: asm.assemble(path.read_text())
                   for path in (ROOT / "examples").glob("*.prasm")}
        self.assertEqual(samples["uart_tx"], asm.uart_tx())
        self.assertEqual(samples["cs_watch"], [0x3009, 0x3001, 0x81A0, 0x3009, 0x81A1, 0])

    def test_cli(self):
        cmd = [sys.executable, "-m", "tools.asm"]
        text = subprocess.check_output(cmd + ["spi", "mode=3", "--format", "asm"],
                                       cwd=ROOT, text=True)
        self.assertEqual(asm.assemble(text), asm.spi(3))
        with tempfile.TemporaryDirectory() as d:
            output = Path(d) / "probe.bin"
            subprocess.run(cmd + ["examples/cs_watch.prasm", "--format", "bin", "-o", str(output)],
                           cwd=ROOT, check=True)
            self.assertEqual(output.read_bytes(), bytes.fromhex("3009 3001 81a0 3009 81a1 0000"))


if __name__ == "__main__":
    unittest.main()
