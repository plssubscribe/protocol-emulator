# A proof across a moving SPI header

A host read can last hundreds of core clocks. The emulated protocol can produce data during that interval. If the host saw an empty FIFO at the header, popping an entry at chip-select release could silently discard a newly arrived byte. With an empty queue, an unconditional pop would also wrap the occupancy counter.

The critical invariant tracks where the two lane-selection bits go as the request shifts left. After bit eight they occupy bits 3 and 2. At bit count *n*, the lower index is *n* − 6. By bit 40 the selected lane is in bits 35 and 34. For every count from 8 through 40, a valid snapshot implies that the corresponding FIFO remains nonempty. The counter saturates at 41, which cannot commit.

[The top-level observer](../formal/top.vh) implements this invariant on the actual shift register. Reset establishes it. An induction step preserves it under arbitrary subsequent inputs, with all four real lanes attached. A separate query then proves that **every lane's actual dequeue input implies a nonempty queue**. No SPI pacing assumption is needed for this specific safety result.

That fact is the [lane proof](../formal/lane.vh)'s only environmental premise. The proof checks that a pending receive head and its timestamp stay unchanged until a dequeue or clear. The formal guarantee here covers pop safety and head stability. The serial readback bits themselves are exercised by simulation.

## Reproduce

From the repository root, run the following with Python and Yosys. On systems without a Yosys executable, the runner accepts the Python package `pyosys==0.72`.

```sh
python3 formal/prove.py --mutations
```

[The runner](../formal/prove.py) inserts read-only observers into a temporary copy of the current RTL. It maps memories to registers, flattens the real design, and invokes the built-in Yosys SAT pass. Add `--verbose` for the individual constraints and solver output. The negative controls require actual counterexamples. A tool error fails the run.

## Results

A local run with Pyosys 0.72 passed all seven SAT queries below. The base queries start with arbitrary flop and memory contents. The inductive queries start with arbitrary states satisfying the relevant invariant, with one transition checked from each such state. Together they establish the state invariants for any number of clocks after reset.

| SAT query | Result checked |
|---|---|
| Top reset | Cleared dedicated and bidirectional outputs, disabled drivers and initialized snapshot invariant after a reset edge |
| Top induction | Preserved snapshot invariant, collision report on the next clock unless reset, released outputs on synchronized abort or reset |
| Ownership and dequeue | Exactly one owner enables a pin, its selected data appears, and each RX pop is valid |
| External abort | A sampled high on UI7 leaves all lanes stopped and all bidirectional drivers disabled after three rising edges including the sampling edge |
| Lane reset | Length, queue occupancy and pointer invariants, disabled outputs when stopped, timeout bounds |
| Lane induction | Preserved bounds, legal instruction writes, FIFO slot data and pointer transitions, stable RX head, blocking and delay behavior, mailbox retention and open-drain OUT |
| Transfer guards | No push into a full FIFO, pull from an empty FIFO, send to a full mailbox, receive from an empty one or issue beyond loaded code |

A symbolic index selects an arbitrary program word and FIFO slot for the storage checks. A counterexample at any address would fail the proof. In particular a host load cannot overwrite a word on an active lane.

For an operation that stays blocked from the first attempt, a nonzero timeout *N* causes a fault and releases the outputs on attempt *N*. Each earlier attempt holds the program counter, data registers and pin configuration steady while incrementing the stall count. The proof verifies that count stays below the limit while running. This gives a finite bound on a persistent stall, assuming no intervening stop or reset. With timeout disabled a program can wait forever.

## Negative controls and scope

Both deliberate faults in temporary copies were detected. Removing the valid-snapshot gate admitted a dequeue with all queues empty. Changing the watchdog comparison by one tick allowed a blocked lane at age 7 with deadline 8 to remain running on the eighth attempt. These are counterexamples from states satisfying the induction premises, without a claim about a complete pin trace leading to those states.

The model is synchronous and two-state. The abort query spans three edges from an arbitrary state. Electrical timing, metastability, analog contention during transitions, all-program termination and protocol compliance are outside these claims. The [wire tests](protocol-tests.md) provide complementary evidence for concrete programs.
