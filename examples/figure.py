"""Regenerate the README waveform from one real Verilator run."""
from pathlib import Path
from examples.trace import trace, LATENCY

samples = trace(b"L")
rx = next(i for i, row in enumerate(samples) if not row[0])
tx = next(i for i, row in enumerate(samples) if not row[5])
cs = [i for i, row in enumerate(samples) if not row[1]]
a, b = min(cs), max(cs)+1
assert tx-rx == LATENCY
c = []
mint, gold, blue, grey, fg = "#55e6bd", "#ffbe69", "#78baff", "#abc2d7", "#f0f7ff"
c.append('<svg xmlns="http://www.w3.org/2000/svg" width="1160" height="580" viewBox="0 0 1160 580">')
c.append('<title>PinRelay sends 0x4C through the UART and SPI loopback in 3,445 clocks</title>')


def rect(x, y, w, h, color):
    c.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}"/>')


def line(x, y, end, bottom, color, width=1):
    c.append(f'<path d="M{x} {y} L{end} {bottom}" fill="none" stroke="{color}" stroke-width="{width}"/>')


def label(x, y, value, color=fg, size=17, weight=400, anchor="start"):
    c.append(f'<text x="{x}" y="{y}" font-family="DejaVu Sans, sans-serif" font-weight="{weight}" font-size="{size}" fill="{color}" text-anchor="{anchor}">{value}</text>')


def wave(channel, y, left, right, color, name, height=22):
    def xpos(i):
        return 175+943*(i-left)/(right-left)
    label(38, y+5, name, color, 16, 600)
    path = []
    last = -1
    for i in range(left, right):
        level = samples[i][channel]
        if level != last:
            x, v = xpos(i), y + height*(0.5-level)
            path.append(f'M{x:.2f} {v}' if last < 0 else f'H{x:.2f} V{v}')
            last = level
    c.append(f'<path d="{" ".join(path)} H1118" fill="none" stroke="{color}" stroke-width="2.6" stroke-linejoin="round"/>')


rect(0, 0, 1160, 580, "#0b1726")
label(38, 42, "One byte through four programs", fg, 26, 700)
label(1118, 41, "RTL SIMULATION    /    40 MHz    /    0x4C", grey, 15, 600, "end")
line(38, 64, 1118, 64, "#2c4256")
x = lambda i: 175 + 943*i/len(samples)
rect(x(a), 105, x(b)-x(a), 131, "#624629")
line(x(rx), 104, x(tx), 104, grey)
for i in [rx, tx]:
    line(x(i), 98, x(i), 112, grey, 2)
label((x(rx)+x(tx))/2, 94, f"{tx-rx:,} clocks   /   {(tx-rx)/40:.3f} µs", fg, 17, 600, "middle")
for i in range(0, 7000, 1000):
    line(x(i), 122, x(i), 230, "#263e54")
    label(x(i), 253, f"{i//40} µs", grey, 14, 400, "middle")
wave(0, 148, 0, len(samples), mint, "UART RX")
wave(5, 202, 0, len(samples), blue, "UART TX")
line(38, 279, 1118, 279, "#2c4256")
label(38, 319, "Inside the SPI exchange", fg, 21, 700)
label(1118, 318, f"CS LOW    /    {len(cs)} clocks    /    {len(cs)/40:.3f} µs", gold, 15, 600, "end")
left, right = a-8, b+8
for i in range(8):
    edge = a+8+i*16
    assert samples[edge][2] and not samples[edge-1][2]
    xp = 175+943*(edge-left)/(right-left)
    line(xp, 354, xp, 517, "#356070")
    label(xp, 538, str(samples[edge][3]), fg, 16, 700, "middle")
wave(1, 368, left, right, gold, "CSn")
wave(2, 425, left, right, gold, "SCLK")
wave(3, 482, left, right, mint, "MOSI = MISO")
label(38, 538, "Sampled bits", grey, 16)
c.append('</svg>')
Path("docs/images/bridge.svg").write_text("\n".join(c)+"\n")
