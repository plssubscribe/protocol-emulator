# SPDX-License-Identifier: Apache-2.0
"""Exercise the browser core with arbitrary programs and malformed transfers."""
import argparse
from pathlib import Path
from random import Random
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.rig import Rig


class Trace(Rig):
    def __init__(self, stream):
        self.stream = stream
        self.count = 0
        super().__init__()

    def raw(self, ui, rst_n=1):
        super().raw(ui, rst_n)
        self.stream.write(f"{rst_n:02x}{ui:02x}{self.pins:02x}{self.status:02x}{self.oe:02x}{self.out:02x}\n")
        self.count += 1


def exercise(d):
    rng = Random(0x515C)
    for lane in range(4):
        # Fill all 32 addresses. Change a single pin dynamically, shift in
        # both directions, sample the bus, run an ALU op and queue the byte.
        words = [0xD000 | rng.getrandbits(8)]
        for pin in range(4):
            words.extend([0xE808 | rng.randrange(2) << 2 | pin,
                          0x9000 | rng.randrange(4) << 2 | pin,
                          0xA000 | rng.randrange(2) << 2 | pin,
                          0xE200 | rng.getrandbits(8), 0x8000])
        words += [0xE000 | i << 8 | rng.getrandbits(8) for i in range(9)]
        d.load(lane, words + [0x2003, 0x0000])
    d.start(15)
    for _ in range(96):
        d.tick(rng.getrandbits(8), rng.getrandbits(4))
    # Read full FIFOs, then perform one empty read from each lane.
    for lane in range(4):
        for i in range(5):
            if (d.rx(lane) is None) != (i == 4):
                raise AssertionError("incorrect queue depth")
    d.timestamp()

    # Arbitrary encodings, watchdog configuration, abort and malformed SPI.
    for _ in range(4):
        d.clear()
        for lane in range(4):
            d.load(lane, [rng.getrandbits(16) for _ in range(16)], timeout=11)
        d.start(15)
        for _ in range(256):
            d.tick(rng.getrandbits(8), rng.getrandbits(4))
        for _ in range(6):
            d.raw(0x81)
        for bits in (7, 39, 40, 41, 48):
            d.transfer(rng.randbytes(6), bits=bits, half=rng.randrange(3, 7))
        d.reset()
    for _ in range(4096):
        d.pins = rng.getrandbits(8)
        d.raw(rng.getrandbits(8), int(rng.randrange(97) != 0))


def check():
    from scripts.browser_core import ROOT, javascript

    command = ["node", "test/browser_core.js", "build/pins.hex"]
    subprocess.run(command, check=True)
    # Negative control. A double claim must release the disputed pin.
    # Change one gate in memory and leave the original build untouched.
    source = (ROOT / "src/project.v").read_bytes()
    site = b"uio_oe[2*i+:2] = a ^ b;"
    if source.count(site) != 1:
        raise ValueError("review the pin ownership mutation site")
    mutated = source.replace(site, site.replace(b"^", b"|"))
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "changed.js"
        path.write_text(javascript(mutated))
        bad = subprocess.run(command + [str(path)], capture_output=True, text=True)
    details = [s for s in bad.stderr.splitlines() if s.startswith("Error: clock ")]
    if bad.returncode == 0 or not details:
        raise AssertionError(f"Expected pin mismatch on changed RTL. {bad.stderr}")
    print("DETECTED modified output enable", details[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare two cores and test a deliberate fault")
    args = parser.parse_args()
    with Path("build/pins.hex").open("w") as stream:
        chip = Trace(stream)
        exercise(chip)
    print(f"Recorded {chip.count:,} clocks", flush=True)
    if args.check:
        check()
