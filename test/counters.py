# SPDX-License-Identifier: Apache-2.0
"""Check all learned browser counter images against the Python compiler and original."""
from pathlib import Path
import csv
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from examples.replace import fixture
from tools.asm import assemble
from tools.certify import compare
from tools.identify import Pulse
from tools.periodic import Periodic, compile_lane


def audit():
    results = json.loads(Path('build/periods.json').read_text())
    if len(results) != 255:
        raise ValueError('incomplete browser sweep')
    total = 0
    with open('build/counters.csv', 'w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['period','observations','transitions','prefix','first_bad_tick_in_window',
                         'shortest_witness_ones','replacement_hex'])
        for n, result in enumerate(results, 2):
            words = result['words']
            expected = Periodic(n, Pulse(6,5), Pulse(13,14))
            if result['n'] != n or words != assemble(compile_lane(expected)):
                raise AssertionError(f'compiler mismatch at period {n}')
            proof = compare(fixture(count=n), words)
            if (not proof.equivalent or proof.left.setup != proof.right.setup or len(proof.pairs) != n):
                raise AssertionError(f'binary check failed at period {n}')
            mutated = words.copy()
            mutated[9] += 1
            fault = compare(fixture(count=n), mutated)
            if fault.witness != (1,)*n or result['prelude'] != max(0, n-5):
                raise AssertionError(f'wrong witness at period {n}')
            total += 2*len(proof.pairs)
            writer.writerow([n, result['observations'], 2*n, result['prelude'], result['first_bad_tick'],
                             len(fault.witness), ' '.join(f'{v:04x}' for v in words)])
    print(f'PASS: 255 learned images equal Python, {total:,} transitions and 255 shortest witnesses match')


if __name__ == '__main__':
    audit()
