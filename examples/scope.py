# SPDX-License-Identifier: Apache-2.0
"""Run the same four PinRelay programs on coherent and aliased pulse trains."""
import argparse
from fractions import Fraction
from pathlib import Path

from tools.rig import Rig
from tools.scope import Recorder, fold


def train(period=1016, phase=19, offsets=(0,)):
    """External test fixture. Units are 1/128 of one clock.

    Only the level at a rising sampling edge is presented to Verilator. The
    circuit never sees a fractional time, a pulse width or a phase index.
    """
    for n in range(144):
        t = (128 * n + offsets[n % len(offsets)] - phase) % period
        yield int(t < 90 or 376 <= t < 438)


def capture(chip, scope, source):
    """Feed the chosen UIO wire and observe only top-level pins and SPI results."""
    chip.start(15)
    for value in source:
        chip.tick((255 & ~(1 << scope.wire)) | (value << scope.wire))
        if chip.oe or chip.status & 0x60:
            raise RuntimeError("unexpected pin drive, conflict or fault")
    if chip.status & 0x80:
        raise RuntimeError("recorder missed its deadline")
    return scope.read(chip)


def run():
    chip = Rig()
    scope = Recorder()
    scope.load(chip)
    record = capture(chip, scope, train())
    profile = fold(record, Fraction(127, 16))
    print("RTL capture, 128 clocks on UIO0")
    print("High sample indices", [i for i, bit in enumerate(record.samples) if bit])
    print("127 phases across 16 repetitions, nominal grid 25/16 ns at 40 MHz")
    for p in profile.pulses():
        print(f"Rise near {float(25*p.rise):.3f} ns, width {float(25*p.width):.4f} ns "
              f"± {float(25*p.error):.4f} ns under ideal sampling")

    # Same wave shape, initial offset and chip. Only the source period changes.
    alias = capture(chip, scope, train(period=1024))
    print(f"Eight-clock control, {sum(alias.samples)} highs in 128 samples")
    try:
        fold(alias, 8)
    except ValueError as exc:
        print("Reconstruction refused,", exc)
    else:
        raise RuntimeError("undetected alias")
    return record, profile, alias


def figure(record, profile, alias):
    """The two sets of dots are the same RTL samples in different orders."""
    fg, sub, grid, bg = "#eff8ff", "#b4c8db", "#284053", "#0b1726"
    mint, blue, amber = "#55e6bd", "#85b8f4", "#ffbe69"
    pieces = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1240" height="660" viewBox="0 0 1240 660">',
        '<title>PinRelay reconstructs two repeating pulses from 128 binary samples</title>',
        '<desc>Ideal digital RTL. At 40 MHz, equivalent-time folding on a known '
        '127/16-clock period resolves two high intervals. An eight-clock control '
        'sees no highs and has insufficient phase coverage.</desc>',
        f'<rect width="1240" height="660" fill="{bg}"/>',
    ]

    def text(x, y, msg, color=fg, size=17, weight=400, anchor="start"):
        pieces.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" fill="{color}" '
                      f'font-family="DejaVu Sans, sans-serif" font-size="{size}" '
                      f'font-weight="{weight}">{msg}</text>')

    def line(x1, y1, x2, y2, color=grid, width=1):
        pieces.append(f'<path d="M{x1} {y1}L{x2} {y2}" stroke="{color}" stroke-width="{width}"/>')

    def x(i):
        return 84 + 8.5 * float(i)

    def dots(seq, hi, lo, phase=False):
        for i in [*range(0, 127, 16), 127]:
            line(x(i), hi - 16, x(i), lo + 13)
            msg = f"{i*25/16:g} ns" if phase else str(i)
            if i == 127 and phase:
                msg = "198.44 ns"
            text(x(i), lo+35, msg, sub, 15, anchor="middle")
        for y, desc in ((hi, "1"), (lo, "0")):
            text(48, y+5, desc, sub, 15)
            line(x(0), y, x(127), y)
        for i, bit in enumerate(seq):
            color = mint if bit else blue
            pieces.append(f'<circle cx="{x(i)}" cy="{hi if bit else lo}" r="2.9" fill="{color}"/>')

    text(40, 48, "Two pulses shorter than one clock", size=29, weight=700)
    text(1200, 46, "PINRELAY    /    40 MHz    /    IDEAL RTL", sub, 16, 600, "end")
    line(40, 71, 1200, 71)
    text(40, 111, "In capture order", size=22, weight=700)
    text(1200, 110, "128 samples   ·   One every 25 ns   ·   16 repetitions", sub, 17, 400, "end")
    dots(record.samples, 157, 202)
    line(40, 263, 1200, 263)
    text(40, 304, "In phase order", size=22, weight=700)
    text(1200, 303, "Known period of 127/16 clocks   ·   127 distinct phases", sub, 17, 400, "end")
    scale = profile.bins_per_tick
    for pulse in profile.pulses():
        left = x(pulse.rise * scale)
        right = x((pulse.rise + pulse.width) * scale)
        for edge in (left, right):
            pieces.append(f'<rect x="{edge-4.25}" y="377" width="8.5" height="87" '
                          f'fill="{amber}" fill-opacity="0.35"/>')
            line(edge, 356, edge, 369, amber)
        line(left, 362, right, 362, amber, 1.5)
        text((left+right)/2, 349, f"{float(25*pulse.width):.2f} ns", amber, 18, 600, "middle")
    dots(profile.levels, 394, 448, phase=True)
    text(40, 526, "Each amber band spans one phase bin. The ideal width uncertainty is ±1.5625 ns.",
         amber, 17)
    line(40, 550, 1200, 550)
    text(40, 589, "Control with an eight-clock period", size=20, weight=700)
    text(1200, 589, f"{sum(alias.samples)} highs   ·   Only 8 of 128 phases visited", blue, 17, 600, "end")
    text(40, 626, "The same two pulses fall between all sampling edges. Reconstruction is refused.", sub, 17)
    pieces.append("</svg>")
    return "\n".join(pieces) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--svg", type=Path, help="write the default experiment as SVG")
    cli = parser.parse_args()
    result = run()
    if cli.svg:
        cli.svg.write_text(figure(*result), encoding="utf-8")
