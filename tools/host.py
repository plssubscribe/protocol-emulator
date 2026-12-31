"""PinRelay control port. No third-party dependencies. Pass a 5-byte full-duplex transfer."""
class PinRelay:
    def __init__(self, transfer):
        self.transfer = transfer

    def cmd(self, op, lane=0, value=0):
        if not (0 <= op < 16 and 0 <= lane < 4 and 0 <= value < 2**32):
            raise ValueError("invalid command, lane or payload")
        request = bytes([op << 4 | lane << 2]) + value.to_bytes(4, 'big')
        reply = self.transfer(request)
        if len(reply) != 5:
            raise OSError("expected five bytes")
        return int.from_bytes(reply[1:], 'big')

    def check(self, lane=0):
        s = self.cmd(0, lane)
        if s & 127 != 5:
            raise OSError("status signature mismatch")
        return dict(running=bool(s & 1<<29), fault=bool(s & 1<<28),
                    host_error=bool(s & 1<<27), conflict=bool(s & 1<<26),
                    incoming=bool(s & 1<<25), outgoing=bool(s & 1<<24),
                    length=s>>18 & 63, pc=s>>13 & 31, tx=s>>10 & 7, rx=s>>7 & 7)

    def clear(self):
        self.cmd(10)

    def load(self, lane, program, timeout=0):
        words = list(program)
        if (not 1 <= len(words) <= 32 or not 0 <= timeout <= 65535 or
                any(not isinstance(w, int) or not 0 <= w <= 65535 for w in words)):
            raise ValueError("expected 1..32 16-bit integers and a 16-bit timeout")
        self.cmd(1, lane)
        for word in words:
            self.cmd(2, lane, word)
        if timeout:
            self.cmd(7, lane, timeout)
        if self.check(lane)['length'] != len(words):
            raise OSError("instruction count mismatch")

    def tx(self, lane, byte):
        if not 0 <= byte <= 255:
            raise ValueError("expected byte")
        if self.check(lane)['tx'] == 4:
            raise BufferError("TX full")
        self.cmd(3, lane, byte)

    def rx(self, lane):
        reply = self.cmd(4, lane)
        if reply & (1<<31):
            return reply & 255, (reply >> 8) & 65535
        return None

    def start(self, mask):
        if not 1 <= mask <= 15:
            raise ValueError("invalid lane mask")
        self.cmd(5, 0, mask)

    def stop(self, mask=15):
        if not 1 <= mask <= 15:
            raise ValueError("invalid lane mask")
        self.cmd(6, 0, mask)

    def timestamp(self):
        reply = self.cmd(8)
        if reply >> 16 != 0x4c31:
            raise OSError("PinRelay v1 ID mismatch")
        return reply & 65535
