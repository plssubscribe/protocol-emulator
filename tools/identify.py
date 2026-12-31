# SPDX-License-Identifier: Apache-2.0
"""Learn a resettable binary peripheral from timed replies. No target model needed."""
from collections import deque
from dataclasses import dataclass
from itertools import product, permutations

from tools.asm import assemble

BITS = ((0,), (1,))


@dataclass(frozen=True)
class Pulse:
    # Times count rising-edge samples at the connector, including output readback.
    latency: int
    width: int


@dataclass(frozen=True)
class Machine:
    # Initial state 0. For a state and a bit, return (pulse, next_state).
    table: tuple

    def run(self, word, state=0):
        result = []
        for symbol in word:
            out, state = self.table[state][symbol]
            result.append(out)
        return tuple(result)


def distinguish(left, right, pair=(0, 0)):
    """Shortest separating word, or None after closing the reachable state product."""
    work, seen = deque([(pair, ())]), {pair}
    while work:
        (a, b), prefix = work.popleft()
        for bit in (0, 1):
            x, u = left.table[a][bit]
            y, v = right.table[b][bit]
            word = prefix + (bit,)
            if x != y:
                return word
            if (u, v) not in seen:
                work.append(((u, v), word))
                seen.add((u, v))
    return None


def conformance(machine, cover, bound):
    """W-method suite. A suffix separating each pair, plus the empty suffix."""
    n = len(cover)
    suffixes = {()}
    for i in range(n):
        for j in range(i):
            witness = distinguish(machine, machine, (i, j))
            if witness is None:
                raise ValueError("hypothesis has indistinguishable states")
            suffixes.add(witness)
    cases = set()
    for k in range(bound - n + 2):
        for mid in product((0, 1), repeat=k):
            for start in cover:
                for tail in suffixes:
                    cases.add(start + mid + tail)
    return sorted(cases, key=lambda x: (len(x), x))


@dataclass(frozen=True)
class Result:
    machine: Machine
    experiments: tuple
    refinements: tuple
    suite: tuple
    cover: tuple


def learn(ask, bound=5):
    """ask(bits) must reset and return one Pulse per input. The learner sees no pins."""
    if type(bound) is not int or not 1 <= bound <= 10:
        raise ValueError("state bound must be in 1..10")
    cache, probes, refinements = {(): ()}, [], []

    def observe(word):
        if word not in cache:
            outputs = tuple(ask(word))
            probes.append(word)
            if len(outputs) != len(word) or any(not isinstance(p, Pulse) for p in outputs):
                raise ValueError("one timed pulse per command required")
            for i in range(1, len(word) + 1):
                if cache.setdefault(word[:i], outputs[:i]) != outputs[:i]:
                    raise ValueError("inconsistent prefix, check reset, jitter or target state")
        return cache[word]

    # Suffix closure ensures that rows distinguished by a suffix in E also
    # differ when the hypothesis itself runs that experiment.
    tests = set(BITS)
    while True:
        ordered = sorted(tests, key=lambda x: (len(x), x))

        def row(access):
            return tuple(observe(access + t)[-len(t):] for t in ordered)

        cover, states, table = [()], {row(()): 0}, []
        for s in cover:
            edges = []
            for b in BITS:
                key = row(s + b)
                if key not in states:
                    if len(states) >= bound:
                        raise ValueError("state bound exceeded")
                    states[key] = len(cover)
                    cover.append(s + b)
                edges.append((observe(s + b)[-1], states[key]))
            table.append(tuple(edges))
        model = Machine(tuple(table))
        suite = conformance(model, cover, bound)
        witness = next((w for w in suite if model.run(w) != observe(w)), None)
        if witness is None:
            return Result(model, tuple(probes), tuple(refinements), tuple(suite), tuple(cover))
        refinements.append((len(table), witness))
        before = len(tests)
        tests.update(witness[i:] for i in range(len(witness)))
        if before == len(tests):
            raise ValueError("cannot refine inconsistent target")


def compile_lane(model):
    """Factor common replies and align fall-through edges. Return assembly, not RTL."""
    n = len(model.table)
    if not 1 <= n <= 6:
        raise ValueError("state graph too large for this single-lane compiler")
    # WAIT observes a request after two flops, BR takes one issue, DRIVE
    # takes one, and an external listener sees the result on its next sample.
    choices = []
    for edges in model.table:
        base = min(out.latency for out, _ in edges)
        for out, dest in edges:
            if not (0 <= dest < n and 5 <= base <= 260 and
                    2 <= out.width <= 16 and out.latency - base <= 4096):
                raise ValueError("unrepresentable timing or transition")
        choices.append((base - 5, tuple((o.latency-base, o.width, d) for o,d in edges)))
    # An action may be entered from many states. Its label is on the delay or
    # the rising edge, never on a state entry. A jump counts as one high tick.
    best = None
    for inline in product((0, 1), repeat=n):
        local = [edges[i] for i, (_, edges) in zip(inline, choices)]
        extras = sorted({edge for _, pair in choices for edge in pair} - set(local))
        cost = 4*n + sum(2 + bool(d) for d,_,_ in local + extras)
        if cost - n + 1 > 32:
            continue
        for perm in permutations(range(1, n)):
            order = (0,) + perm
            length = cost - sum(local[a][2] == b for a,b in zip(order, order[1:]))
            if best is None or length < best[0]:
                best = length, order, local, inline, extras
    if best is None or best[0] > 32:
        raise ValueError("program does not fit 32 words")
    length, order, local, inline, extras = best
    labels, lines = {}, []
    for edge in local + extras:
        if edge not in labels:
            labels[edge] = 'a' + str(len(labels))

    def action(edge, successor=None):
        delay, width, dest = edge
        target = labels[edge]
        if target not in marked:
            lines.append(target + ':')
            marked.add(target)
        if delay:
            lines.append(f'  delay {delay}')
        jump = dest != successor
        lines.append(f'  drive 4 4 {width - 1 - int(jump)}')
        if jump:
            lines.append(f'  jmp s{dest}')

    marked = set()
    for index, state in enumerate(order):
        wait, pair = choices[state]
        which = inline[state]
        branch = 'brn' if which else 'br'
        lines.extend([f's{state}: drive 4 0', '  wait p0 0', f'  wait p0 1 {wait}',
                      f'  {branch} p1 {labels[pair[1-which]]}'])
        action(local[state], order[index+1] if index+1 < n else None)
    for edge in extras:
        action(edge)
    src = '\n'.join(lines) + '\n'
    if len(assemble(src)) != length:
        raise ValueError("inconsistent instruction budget")
    return src


# Connect UIO0 to UIO4, 1 to 5 and 6 to 2 on a loopback board. UIO3
# provides an active-high reset for an external target, ignored in loopback.
DRIVER = '''
  drive 11 8 7
  drive 11 0 3
again: pull
  out 1 lsb pp 1
  set 0 1 1
  wait p2 1
  wait p2 0
  push 3
  set 0 1 0 4
  jmp again
'''


def observer(pin, tag):
    return assemble(f'''
again: wait p{pin} 1
  push {tag}
  wait p{pin} 0
  jmp again
''')


class Bench:
    """Three measurement programs. Lane 2 can stand in for an external device."""
    def __init__(self, chip, loopback=False):
        self.chip = chip
        self.mask = 15 if loopback else 11
        chip.load(0, assemble(DRIVER))
        chip.load(1, observer(0, 2))
        chip.load(3, observer(2, 1))

    def __call__(self, word):
        word = tuple(word)
        if not word or any(b not in (0, 1) for b in word):
            raise ValueError("nonempty binary command sequence required")
        c = self.chip
        c.start(self.mask)
        result = []
        try:
            # Four records per observer. Idle on PULL between batches.
            for off in range(0, len(word), 4):
                chunk = word[off:off+4]
                for b in chunk:
                    c.cmd(3, 0, b)
                for _ in range(8):
                    state = c.check(0)
                    if state['fault'] or state['host_error'] or state['conflict']:
                        raise RuntimeError("probe fault, reset before retry")
                    if state['rx'] == len(chunk):
                        break
                else:
                    raise TimeoutError("no complete response, clear and reload before retry")
                for _ in chunk:
                    records = [c.rx(i) for i in (3, 1, 0)]
                    if [r and r[0] for r in records] != [1, 2, 3]:
                        raise ValueError("missing timestamp, clear and reload before retry")
                    a, b, d = (r[1] for r in records)
                    result.append(Pulse((b-a) & 65535, (d-b) & 65535))
        finally:
            c.stop(self.mask)
        return tuple(result)
