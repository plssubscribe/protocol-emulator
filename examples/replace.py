"""Measure an unknown pulse peripheral, unplug it, and run a learned replacement."""
from tools.identify import Bench, compile_lane, learn, Pulse
from tools.asm import assemble
from tools.certify import align_startup, compare
from tools.rig import Rig


class Jumpers(Rig):
    """Model the three physical jumpers even while the SPI host is active."""
    def raw(self, ui, rst_n=1):
        # The previous tick's outputs settle before the current sampling edge.
        d = getattr(self, 'out', 0) & getattr(self, 'oe', 0)
        self.pins = d | ((d & 3) << 4) | ((d & 64) >> 4)
        super().raw(ui, rst_n)


# Independent counter implementation. Its X register and literal values
# are invisible to the learner. Observe how the compiler replaces them.
def fixture(count=5, late=7, long_width=14):
    if not 2 <= count <= 256 or not 3 <= long_width <= 18:
        raise ValueError('bad fixture')
    return assemble(f'''
reset: setx {count-1}
arm: drive 4 0
  wait p0 0
  wait p0 1
  brn p1 cancel
  loop regular
  delay {late}
  drive 4 4 {long_width-3}
  jmp reset
cancel: delay 1
  drive 4 4 2
  jmp reset
regular: drive 4 4 3
  jmp arm
''')


def probe(target, bound=5):
    chip = Jumpers()
    chip.load(2, target)
    return learn(Bench(chip, loopback=True), bound)


def race(target, replacement, bits, chip=None, *, check_startup=False):
    """Connect two response programs to the same wires. No SPI once armed."""
    chip = Rig() if chip is None else chip
    chip.pins = 0
    chip.load(0, target)
    chip.load(2, replacement)
    chip.start(5)
    elapsed = 0
    widths = []

    def edge(pins):
        nonlocal elapsed
        chip.tick(pins)
        elapsed += 1
        if chip.status & 0x60 or (chip.oe & ~0x44) or (elapsed > 3 and chip.oe != 0x44):
            raise AssertionError(f'unsafe pin state at tick {elapsed}')
        if check_startup and chip.oe != (0 if elapsed == 1 else 0x44):
            raise AssertionError('unexpected output enable')
        if bool(chip.out & 4) != bool(chip.out & 64):
            raise AssertionError(f'response mismatch at tick {elapsed}')
        return bool(chip.out & 4)

    for _ in range(6):
        edge(0)
    for index, bit in enumerate(bits):
        high = []
        for i in range(80):
            if edge((3 if bit else 1)*17):
                high.append(i+1)
            elif high:
                break
        if not high or i == 79 or high != list(range(high[0],high[-1]+1)):
            raise AssertionError(f'invalid response at command {index}')
        widths.append(Pulse(high[0],len(high)))
        for _ in range(5 + (index*37 % 11)):
            if edge(0):
                raise AssertionError('spurious pulse between commands')
    return tuple(widths), elapsed


def main():
    from random import Random
    target = fixture()
    result = probe(target)
    program = compile_lane(result.machine)
    print('Counterexamples (states, input)', [(n, ''.join(map(str, w))) for n,w in result.refinements])
    print(f'{len(result.experiments)} reset experiments, {len(result.suite)} final conformance words')
    print(f'Learned {len(result.cover)} states in {len(assemble(program))} words')
    print(program)
    clone = align_startup(target, assemble(program))
    audit = compare(target, clone)
    if not audit.equivalent or audit.left.setup != audit.right.setup:
        raise AssertionError('binary audit failed')
    print(f'{len(clone)} words with startup aligned. {len(audit.pairs)} reachable pairs, '
          f'{2*len(audit.pairs)} transitions checked.')
    damaged = clone.copy()
    damaged[damaged.index(0x2006)] ^= 1
    witness = compare(target, damaged).witness
    if witness != (1,)*5:
        raise AssertionError('expected a five-command counterexample')
    print('Shortest input exposing a one-tick delay:', ''.join(map(str, witness)))
    rng = Random(82)
    fresh = tuple(rng.randrange(2) for _ in range(4096))
    outputs, ticks = race(target, clone, fresh, check_startup=True)
    if outputs != result.machine.run(fresh):
        raise AssertionError('timing model mismatch')
    print(f'{len(outputs)} new commands, {ticks:,} host-free clocks, identical pulse edges')


if __name__ == '__main__':
    main()
