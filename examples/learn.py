"""Measure eight edges, replay on a different wire and measure again, all via real RTL."""
from tools.asm import listing
from tools.replay import Probe, intervals, playback
from tools.rig import Rig


def run():
    chip = Rig()
    probe = Probe(wire=0, idle=1, edges=8)
    probe.load(chip)
    chip.start(probe.mask)

    # This stimulus exists only in the external test fixture. Schedule a timer
    # wrap during the first pulse. No waveform description goes to the compiler.
    for _ in range((65510 - chip.cycles) % 65536):
        chip.tick(255)
    source = [23, 37, 2, 16532, 11, 4100, 9]
    for i, duration in enumerate(source + [12]):
        for _ in range(duration):
            chip.tick(254 | (i & 1))
            if chip.oe:
                raise RuntimeError("an observer drove the wire")
    captured = probe.read(chip)
    words = playback(captured)
    print("Capture", captured)
    print("Recompiled playback program")
    print(listing(words))

    # Reload both observers. Simulate a wire from UIO4 (lane 2) back to UIO0.
    # Start all three lanes with one command, using an idle-high pull-up.
    probe.load(chip)
    chip.load(2, words)
    chip.start(probe.mask | (1 << 2))
    for _ in range(sum(intervals(captured)) + 32):
        level = (chip.out >> 4) & 1 if chip.oe & 16 else 1
        chip.tick((239 | (level << 4)) & (254 | level))
    replayed = probe.read(chip)
    print("Recapture", replayed)
    if not (source == intervals(captured) == intervals(replayed)) or chip.oe:
        raise RuntimeError("edge spacing changed or output failed to release")
    print("Round trip verified in ticks", intervals(replayed))


if __name__ == "__main__":
    run()
