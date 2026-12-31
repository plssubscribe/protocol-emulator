#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Derive the permissible external delays at each port, then perturb every budget."""
import argparse
import csv
import os
from pathlib import Path
import re
import runpy


HERE = Path(__file__).resolve().parent
timing = runpy.run_path(str(HERE / 'timing-frontier.py'))
corners = timing['CORNER_LIBS']
rates = (40, 60, 80, 90)


def analyze(out, lib, sdc, corner):
    return timing['analyze'](out, lib, sdc, corner, HERE / 'pins.tcl')


def windows(out, lib, base):
    slack = {}
    for mhz in rates:
        sdc = out / f'io-{mhz}.sdc'
        sdc.write_text(timing['scenario'](base, 'zero', mhz))
        for corner in corners:
            analyze(out, lib, sdc, corner)
            report = (out / f'{sdc.stem}-{corner}.rpt').read_text()
            chunks = report.split('PORT ')[1:]
            if len(chunks) != 82:
                raise ValueError(f'expected two paths per active port at {mhz} MHz, {corner}')
            for block in chunks:
                name, direction, kind = block.splitlines()[0].split()
                values = re.findall(r'^\S.+?\s+([-+]?\d+\.\d+)\s*$', block.split('RESULT ')[0], re.M)
                if len(values) != 1 or direction not in ('input', 'output'):
                    raise ValueError(block[:400])
                slack[mhz, name, direction, kind, corner] = float(values[0])

    with (out / 'windows.csv').open('w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['MHz','port','direction','minimum_external_delay_ns','min_corner',
                         'maximum_external_delay_ns','max_corner'])
        for mhz, name, direction in sorted(set(k[:3] for k in slack)):
            hold, early = min((slack[mhz,name,direction,'min',c],c) for c in corners)
            setup, late = min((slack[mhz,name,direction,'max',c],c) for c in corners)
            writer.writerow([mhz,name,direction,f'{-hold:.6f}',early,f'{5+setup:.6f}',late])


def challenge(out, lib, base):
    with (out / 'windows.csv').open() as f:
        rows = list(csv.DictReader(f))
    if len(rows) != len(rates)*41:
        raise ValueError('incomplete pin budgets')
    with (out / 'challenge.csv').open('w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['MHz','guard_ns','corner','worst_setup_ns','worst_hold_ns',
                         'setup_failures','hold_failures'])
        for mhz in rates:
            for guard in (.1, -.1):
                sdc = out / f'guard-{mhz}-{guard:.1f}.sdc'
                text = timing['scenario'](base, 'zero', mhz)
                for rec in rows:
                    if int(rec['MHz']) != mhz:
                        continue
                    command = 'set_' + rec['direction'] + '_delay'
                    limits = [('min',float(rec['minimum_external_delay_ns'])+guard),
                              ('max',float(rec['maximum_external_delay_ns'])-guard)]
                    for kind, d in limits:
                        text += f'{command} -{kind} {d:.7f} -clock clk [get_ports {{{rec["port"]}}}]\n'
                sdc.write_text(text)
                values = []
                for corner in corners:
                    result = analyze(out, lib, sdc, corner)
                    writer.writerow([mhz,guard,corner,*result])
                    values.append(result)
                worst = [min(v[i] for v in values) for i in (0,1)]
                print(mhz, guard, worst, flush=True)
                if any(abs(n-guard) >= .00005 for n in worst):
                    raise AssertionError('measured margin differs from requested guard')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('submission', type=Path)
    parser.add_argument('constraints', type=Path)
    parser.add_argument('--out', type=Path, default=Path('build/pins'))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    libdir = Path(os.environ['PDK_ROOT']).resolve() / timing['PDK'] / 'libs.ref'
    constraints, _ = timing['inputs'](args.submission, args.constraints, args.out)
    windows(args.out, libdir, constraints)
    challenge(args.out, libdir, constraints)
