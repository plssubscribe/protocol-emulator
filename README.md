# Loom · four programs, eight wires, one clock

Loom is a programmable protocol emulator for the
[Jane Street ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/).
Load four small programs, disconnect the host and send a byte on UART.
It becomes an SPI transaction. The SPI reply passes through a timestamped
trace tap and returns on UART. A full trace buffer drops observations while
the exchange continues. No UART, SPI or I2C peripheral is used on the data path.

## Run the design

Use Python 3.11 or 3.12, Make, Icarus Verilog 13, Verilator 5 and a C++20 compiler.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r test/requirements.txt
make test
python -m examples.bridge
python -m tools.asm i2c_read --format asm
```

The [datasheet](docs/info.md) gives a five-instruction oscilloscope test.
Read the [architecture decision](docs/decisions/0003-loom.md) and
[verification notes](docs/verification.md) for what the tests establish.
[Build the 8×4 CMOS5L layout](docs/flow.md) with the current Tiny Tapeout flow.
The [old preview](docs/physical-build.md) only covers the original fixed UART.

Licensed under Apache-2.0. AI-assisted design and testing are documented
in the verification notes. No silicon measurements are claimed.
