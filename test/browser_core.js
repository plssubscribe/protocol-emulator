// SPDX-License-Identifier: Apache-2.0
// Compare Verilator package-pin traces, including every SPI half-cycle.
'use strict';
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const vectors = process.argv[2] || 'build/pins.hex';
const js = fs.readFileSync(process.argv[3] || 'build/core.js', 'utf8');
const createCore = vm.runInNewContext(js + '\ncreateCore');
const dut = createCore();
const delayed = createCore();
assert.deepEqual(WebAssembly.Module.imports(createCore.module), []);

function compare(chip, word, clock) {
    // All 48 bits of a hex record fit exactly in a JavaScript Number.
    const inputs = Math.floor(word / 2**24);
    const actual = chip.tick((inputs >>> 8) & 255, inputs & 255, inputs >>> 16);
    const expected = word & 0xffffff;
    if (actual !== expected) {
        throw Error(`clock ${clock}: got 0x${actual.toString(16)}, expected 0x${expected.toString(16)}`);
    }
}

const rows = fs.readFileSync(vectors, 'utf8').trim().split(/\s+/);
let previous;
for (let i = 0; i < rows.length; i++) {
    assert.match(rows[i], /^0[01][a-f0-9]{10}$/i);
    const word = Number.parseInt(rows[i], 16);
    compare(dut, word, i);
    // Interleave another instance one clock behind to catch shared state.
    if (i > 0) compare(delayed, previous, i - 1);
    previous = word;
}
compare(delayed, previous, rows.length - 1);
console.log(`PASS: ${rows.length} clocks, all 24 output bits on two independent cores`);
