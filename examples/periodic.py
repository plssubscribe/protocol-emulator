# SPDX-License-Identifier: Apache-2.0
"""Measure a rare pulse, compile a counter and check both binaries."""
from examples.replace import Jumpers, fixture, race
from tools import periodic
from tools.asm import assemble
from tools.certify import compare
from tools.identify import Bench


def probe(target):
    """Only this harness sees the target image. The learner receives a pulse oracle."""
    chip = Jumpers()
    chip.load(2, target)
    bench = Bench(chip, loopback=True)
    words = []

    def measure(bits):
        words.append(len(bits))
        return bench(bits)

    result = periodic.learn(measure)
    return result, tuple(words), chip.cycles


def main():
    target = fixture(count=256)
    learned, lengths, clocks = probe(target)
    source = periodic.compile_lane(learned)
    program = assemble(source)
    result = compare(target, program)
    if not result.equivalent or result.left.setup != result.right.setup:
        raise AssertionError("startup or response mismatch")
    if len(result.pairs) != learned.period:
        raise AssertionError("unexpected state count")
    print(f"Two reset runs of {lengths[0]} and {lengths[1]} commands, {clocks:,} clocks including SPI")
    print(f"Period {learned.period}, {learned.regular} and {learned.special}")
    print(f"Compiled {len(program)} words, startup and all {2 * len(result.pairs)} transitions agree")
    print(source)
    # A new command stream cancels twice and visits both sides of the boundary.
    n = learned.period
    fresh = (0,) + (1,) * (n + 1) + (0,) + (1,) * (n - 1) + (0,) + (1,) * n
    observed, ticks = race(target, program, fresh)
    if observed != learned.run(fresh):
        raise AssertionError("unexpected RTL response")
    print(f"Fresh RTL race matched {len(fresh)} commands and {ticks:,} host-free clocks")
    wrong = compare(target, fixture(count=255))
    if wrong.witness != (1,) * 255:
        raise AssertionError("expected the 255th one to distinguish the programs")
    print("Negative control: a period-255 device first differs on 255 consecutive ones.")


if __name__ == "__main__":
    main()
