"""Run python -m examples.bridge for the four disassembled images."""
from tools.asm import bridge, listing


if __name__ == "__main__":
    roles = ["SPI controller", "traffic recorder", "UART TX", "UART RX"]
    for lane, words in enumerate(bridge()):
        print(f"\n# Lane {lane} • {roles[lane]} • {len(words)} words")
        print(listing(words))
