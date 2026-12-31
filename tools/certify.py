# SPDX-License-Identifier: Apache-2.0
"""Check all legal command histories of two PinRelay pulse-responder binaries.

Independent of the assembler, compiler and learner. See docs/certify.md for
the handshaking assumptions and the exact binary subset.
"""
from collections import deque
from dataclasses import dataclass
from typing import NamedTuple


class State(NamedTuple):
    pc: int
    x: int
    level: int | None  # P2 after the issuing edge. None means released.


class Edge(NamedTuple):
    latency: int       # Number the first high request sample as clock 1.
    width: int
    successor: int


@dataclass(frozen=True)
class Responder:
    setup: tuple[int | None, ...]
    states: tuple[State, ...]
    transitions: tuple[tuple[Edge, Edge], ...]


@dataclass(frozen=True)
class Comparison:
    left: Responder
    right: Responder
    pairs: tuple[tuple[int, int], ...]
    witness: tuple[int, ...] | None

    @property
    def equivalent(self):
        return self.witness is None


def _validate(image):
    if not 1 <= len(image) <= 32:
        raise ValueError("expected 1..32 words")
    for pc, word in enumerate(image):
        if type(word) is not int or not 0 <= word < 65536:
            raise ValueError(f"invalid 16-bit word at PC {pc}")
        op = word >> 12
        if op == 1:          # DRIVE only P2. All other pins are released.
            ok = word & 255 in (0x40, 0x44)
        elif op == 2:        # DELAY
            ok = True
        elif op == 3:        # WAIT on P0 only
            ok = word & 7 == 0
        elif op == 4:        # BR on P1 or always, with optional inversion
            ok = word & 0xC00 == 0 and (word >> 5) & 15 in (1, 15)
        elif op == 5:        # SETX
            ok = word & 0xF00 == 0
        elif op == 6:        # LOOP
            ok = word & 0xFE0 == 0
        else:
            ok = False
        if not ok:
            raise ValueError(f"unsupported word {word:04x} at PC {pc}")
        if op in (4, 6) and word & 31 >= len(image):
            raise ValueError(f"destination outside image at PC {pc}")


def _issue(image, state, request, symbol):
    """One instruction boundary. Count all occupied clocks including issue."""
    pc, x, level = state
    if pc >= len(image):
        raise ValueError("execution left the loaded image")
    w = image[pc]
    op, dest = w >> 12, w & 31
    successor = (pc + 1) & 31
    cost = 1
    if op == 1:
        level = (w >> 2) & 1
        cost += (w >> 8) & 15
    elif op == 2:
        cost += w & 4095
    elif op == 3:
        if request != ((w >> 3) & 1):
            # A disabled watchdog makes a stalled WAIT observable as a self-loop.
            return state, 1
        cost += (w >> 4) & 255
    elif op == 4:
        cond = 1 if (w >> 5) & 15 == 15 else symbol
        if cond ^ ((w >> 9) & 1):
            successor = dest
    elif op == 5:
        x = w & 255
    elif op == 6 and x:
        x -= 1
        successor = dest
    return State(successor, x, level), cost


def _settle(image, state, request, ticks, symbol=None, pending=0):
    """Check a quiet prefix and prove its endpoint waits forever at this level."""
    levels = []
    for _ in range(ticks):
        if pending:
            pending -= 1
        else:
            nxt, cost = _issue(image, state, request, symbol or 0)
            if symbol is None and (nxt, cost) != _issue(image, state, request, 1):
                raise ValueError("control flow depends on P1 during idle")
            state, pending = nxt, cost - 1
        if state.level == 1:
            raise ValueError("unexpected high outside a response")
        levels.append(state.level)

    # Insist on a blocked WAIT, not merely a quiet prefix or a long delay.
    waiting = 0x3000 | ((1 - request) << 3)
    if (pending or state.level != 0 or state.pc >= len(image)
            or image[state.pc] & 0xF00F != waiting):
        raise ValueError(f"no stable low WAIT after {ticks} clocks at request={request}")
    return state, tuple(levels)


def _command(image, state, symbol):
    # At the first *synchronized* high the pin has already been high for
    # two clocks. Extra preceding low samples leave this armed state fixed.
    elapsed = 0
    rise = None
    seen = set()
    while state not in seen:
        seen.add(state)
        state, cost = _issue(image, state, 1, symbol)
        if state.level == 1 and rise is None:
            rise = elapsed
        elif state.level == 0 and rise is not None:
            width = elapsed - rise
            # The requester may deassert on the next edge. Two buffered high
            # samples remain. Beyond them WAIT must absorb any extra high time.
            state, _ = _settle(image, state, 1, 2, symbol, cost - 1)
            state, _ = _settle(image, state, 0, 5)
            return rise + 3, width, state
        elapsed += cost
    raise ValueError("request enters a cycle without completing a pulse")


def extract(words):
    """Enumerate reachable armed states from START and close both input edges."""
    image = tuple(words)
    _validate(image)
    initial, setup = _settle(image, State(0, 0, None), 0, 5)
    states, index, transitions = [initial], {initial: 0}, []
    # Each new (PC, X) goes to the back of the work list exactly once.
    for state in states:
        outgoing = []
        for symbol in (0, 1):
            latency, width, successor = _command(image, state, symbol)
            if successor not in index:
                index[successor] = len(states)
                states.append(successor)
            outgoing.append(Edge(latency, width, index[successor]))
        transitions.append(tuple(outgoing))
    return Responder(setup, tuple(states), tuple(transitions))


def compare(reference, candidate):
    """Close the reachable product or return a shortest separating bit sequence."""
    left, right = extract(reference), extract(candidate)
    root = (0, 0)
    queue = deque([root])
    parent = {root: None}
    while queue:
        pair = queue.popleft()
        for bit in (0, 1):
            a = left.transitions[pair[0]][bit]
            b = right.transitions[pair[1]][bit]
            if (a.latency, a.width) != (b.latency, b.width):
                path = [bit]
                while parent[pair] is not None:
                    pair, incoming = parent[pair]
                    path.append(incoming)
                return Comparison(left, right, tuple(parent), tuple(reversed(path)))
            nxt = (a.successor, b.successor)
            if nxt not in parent:
                parent[nxt] = pair, bit
                queue.append(nxt)
    return Comparison(left, right, tuple(parent), None)


def align_startup(reference, candidate) -> list[int]:
    """Return a fresh image with matching startup and response pulses, or raise.

    Only an earlier first drive can be corrected by delaying entry. An existing
    loop to word zero must jump past the new prefix on all subsequent visits.
    """
    try:
        target, original = tuple(reference), tuple(candidate)
    except TypeError as exc:
        raise ValueError("two instruction images required") from exc
    result = compare(target, original)
    if not result.equivalent:
        raise ValueError("response pulses differ before startup alignment")
    expected, observed = result.left.setup, result.right.setup
    if expected == observed:
        return list(original)

    ticks = expected.index(0) - observed.index(0)
    if ticks <= 0 or (None,) * ticks + observed[:-ticks] != expected:
        raise ValueError("a delay cannot align the observed startup")
    if len(original) == 32:
        raise ValueError("no instruction slot for startup delay")

    # All BR (including JMP) and LOOP destinations were validated below 31,
    # so adding one cannot carry into their condition or opcode bits.
    fixed = [0x2000 | (ticks - 1)]
    fixed.extend(w + 1 if w >> 12 in (4, 6) else w for w in original)
    check = compare(target, fixed)
    if check.right.setup != check.left.setup or not check.equivalent:
        raise ValueError("relocated image failed startup or response check")
    return fixed


def main():
    """Compare two saved images without importing the code that generated them."""
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="one hexadecimal word per line")
    parser.add_argument("candidate", type=Path, help="one hexadecimal word per line")
    args = parser.parse_args()

    def read(path):
        return [int(line, 16) for line in path.read_text().splitlines() if line.strip()]

    try:
        result = compare(read(args.reference), read(args.candidate))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print("Reachable armed states", len(result.left.states), "and", len(result.right.states))
    if result.left.setup != result.right.setup:
        print("Startup drive differs. Equivalence concerns response pulses after setup.")
    if not result.equivalent:
        print("Shortest differing sequence", "".join(map(str, result.witness)))
        raise SystemExit(1)
    print(f"Matched {2 * len(result.pairs)} transitions across {len(result.pairs)} state pairs.")
    print("Response pulses agree for every history under the documented handshake.")


if __name__ == "__main__":
    main()
