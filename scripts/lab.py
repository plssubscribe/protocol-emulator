# SPDX-License-Identifier: Apache-2.0
"""Package the Yosys-derived model and live experiments into one offline document."""
import hashlib
import json
from pathlib import Path
import sys
import subprocess

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from examples.replace import probe, fixture
from tools import asm, ethernet, scope, identify, certify


def programs():
    counter = fixture()
    observed = probe(counter)
    source = identify.compile_lane(observed.machine)
    clone = certify.align_startup(counter, asm.assemble(source))
    source = '  delay 1\n' + source
    if asm.assemble(source) != clone or counter[0] != 0x5004:
        raise ValueError('review the browser firmware')
    sampler = scope.Recorder()
    samples = sampler.images()
    # Find the one literal per payload octet by perturbing each one in turn.
    # This fails the build if a change to the compiler changes that property.
    packet = ethernet.frame(bytes(46))
    base = ethernet.images(packet)
    slots = []
    for i in range(46):
        other = ethernet.images(ethernet.frame(bytes(i) + b'\xff' + bytes(45-i)))
        delta = [(k,j) for k,l in enumerate(other) for j,w in enumerate(l) if w != base[k][j]]
        if len(delta) != 1 or base[delta[0][0]][delta[0][1]] != 0xB100:
            raise ValueError('payload layout changed')
        slots.append(delta[0])
    if len(set(slots)) != 46:
        raise ValueError('overlapping literal locations')
    return dict(counter=counter, clone=clone, fault=clone.index(0x2006), assembly=source,
                states=len(observed.cover), probes=len(observed.experiments),
                samplers=[samples[i] for i in range(4)], lanes=sampler.lanes,
                schedule=scope._SCHEDULE, ether=base, slots=slots, header=list(packet[:14]),
                digest=hashlib.sha256((root/'src/project.v').read_bytes()).hexdigest())


if __name__ == '__main__':
    payload = programs()
    build = root/'build'
    (build/'programs.json').write_text(json.dumps(payload))
    if '--data' in sys.argv:
        sys.exit(0)
    if '--reuse' not in sys.argv:
        subprocess.run([sys.executable,'scripts/browser_core.py'], cwd=root, check=True)
    core = (build/'core.js').read_text()
    if '// RTL SHA-256 ' + payload['digest'] not in core.splitlines()[:4]:
        raise ValueError('stale model, regenerate without --reuse')
    js = core + '\nconst FW=' + json.dumps(payload) + ';\n' + (root/'lab/learn.js').read_text() + '\n' + (root/'lab/bench.js').read_text()
    html = (root/'lab/index.html').read_text().replace('/*__BENCH__*/', js).replace('/*__UI__*/', (root/'lab/ui.js').read_text())
    target = build/'PinRelay-lab.html'
    target.write_text(html)
    print(target, target.stat().st_size, 'bytes')
