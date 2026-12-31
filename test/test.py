"""Black-box cocotb test, identical for RTL and the Tiny Tapeout gate netlist."""
import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def package_contract(dut):
    dut.ena.value = 1
    dut.rst_n.value = 0
    dut.uio_in.value = 255

    async def tick(ui=1, n=1):
        dut.ui_in.value = ui
        for _ in range(n):
            dut.clk.value = 0
            await Timer(12500, unit="ps")
            dut.clk.value = 1
            await Timer(12500, unit="ps")
        return int(dut.uo_out.value)

    async def frame(header, value=0, bits=40):
        tx = header << 32 | value
        result = 0
        await tick(1, 5)
        for i in range(39, 39-bits, -1):
            mosi = (tx >> i & 1) << 2
            result = result << 1 | (await tick(mosi, 5) & 1)
            await tick(mosi | 2, 5)
        await tick(0, 5)
        await tick(1, 3)
        return result & 0xffffffff

    def pins(oe, data):
        assert int(dut.uio_oe.value) == oe
        assert int(dut.uio_out.value) == data

    assert await tick(1, 5) == 0
    pins(0, 0)
    dut.rst_n.value = 1
    assert (await frame(0x80)) >> 16 == 0x4c31
    # Incomplete instruction append must leave the store empty and flag error.
    await frame(0x20, 0x1011, bits=39)
    assert await frame(0) == 0x08000005
    await frame(0xa0)
    # L0 shifts 0xa6 MSB first, three clocks per bit, then forwards it to L1.
    for w in [0x7000, 0xe000, 0x5007, 0x9014, 0x6003, 0xb000, 0]:
        await frame(0x20, w)
    for w in [0xc000, 0xe000, 0xe2ff, 0x8000, 0]:
        await frame(0x24, w)
    await frame(0x30, 0xa6)
    assert (await frame(0)) >> 18 & 63 == 7
    await frame(0x50, 3)
    for _ in range(3):
        assert await tick() == 0x80
        pins(0, 0)
    for i in reversed(range(8)):
        for _ in range(3):
            assert await tick() == 0x80
            pins(1, 0xa6 >> i & 1)
    assert await tick(1, 8) == 4
    pins(0, 0)
    reply = await frame(0x44)
    assert reply & 0xff0000ff == 0x80000059
    assert await frame(0x44) == 0
    # Reset during a stalled program. No previous program may be started.
    await frame(0x18)
    await frame(0x28, 0x1011)
    await frame(0x28, 0x7000)
    await frame(0x50, 4)
    assert await tick(1, 4) == 128
    pins(16, 16)
    dut.rst_n.value = 0
    assert await tick() == 0
    pins(0, 0)
    dut.rst_n.value = 1
    assert await frame(8) == 5
