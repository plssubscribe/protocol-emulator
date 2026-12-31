"""Single-clock Python driver for the Verilator DUT, including the real SPI loader."""
import ctypes as c
from pathlib import Path
from tools.host import PinRelay

_lib = c.CDLL(str(Path(__file__).resolve().parents[1] / "build/libpinrelay.so"))
_lib.create.restype = c.c_void_p
_lib.tick.argtypes = [c.c_void_p, c.c_uint, c.c_uint, c.c_uint]
_lib.tick.restype = c.c_uint
_lib.destroy.argtypes = [c.c_void_p]
_lib.destroy.restype = None


class Rig(PinRelay):
    def __init__(self):
        # A plain callable avoids keeping this design alive through a reference cycle.
        self.dut = _lib.create()
        self.pins = 255
        self.cycles = 0
        self.reset()

    def __del__(self):
        if getattr(self, 'dut', None):
            _lib.destroy(self.dut)

    def raw(self, ui, rst_n=1):
        v = _lib.tick(self.dut, ui, self.pins, rst_n)
        self.out, self.oe, self.status = v & 255, v >> 8 & 255, v >> 16
        self.cycles = (self.cycles + 1) if rst_n else 0

    def reset(self):
        for _ in range(4):
            self.raw(1, 0)
        for _ in range(4):
            self.raw(1)

    def tick(self, pins=255, triggers=0):
        self.pins = pins
        self.raw(1 | triggers << 3)

    def transfer(self, request, bits=None, half=4):
        # End exactly on the frame commit edge, before the next instruction.
        count = len(request)*8 if bits is None else bits
        rx = 0
        for _ in range(half):
            self.raw(1)
        for n in range(count):
            bit = ((request[n//8] >> (7-n%8)) & 1) << 2
            for _ in range(half):
                self.raw(bit)
            rx = rx << 1 | (self.status & 1)
            for _ in range(half):
                self.raw(bit | 2)
        for _ in range(half):
            self.raw(0)
        for _ in range(3):
            self.raw(1)
        return rx.to_bytes(len(request), 'big')
