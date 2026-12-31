.PHONY: test integration baseline fast lint clean
test: lint fast integration
lint:
	verilator --lint-only --top-module tt_um_plssubscribe_pinrelay src/project.v
fast: build/libpinrelay.so
	python3 -m unittest discover -s test -p 'test_*.py' -v
build/libpinrelay.so: src/project.v test/rig.cpp
	mkdir -p build
	verilator --cc --build -j 4 --Mdir build --top-module tt_um_plssubscribe_pinrelay -CFLAGS '-fPIC -std=c++20' -LDFLAGS '-shared' --exe $(CURDIR)/test/rig.cpp -o libpinrelay.so src/project.v
integration:
	$(MAKE) -C test
	python3 -m cocotb_tools.check_results test/results.xml
baseline:
	$(MAKE) -C baseline test
clean:
	$(MAKE) -C test clean
	rm -rf build

# Compare every observable bit, including while the SPI host loads programs.
.PHONY: vectors gate-replay
VECTORS ?= test/vectors.py
vectors: build/libpinrelay.so
	python3 $(VECTORS)
PDK ?= ihp-sg13cmos5l
CELLS = $(PDK_ROOT)/$(PDK)/libs.ref/sg13cmos5l_stdcell/verilog
NETLIST ?= test/gate_level_netlist.v
gate-replay: vectors
	iverilog -g2012 -s replay_tb -DFUNCTIONAL -DSIM -DGL_TEST -DN_VECTORS=$$(wc -l < build/pins.hex) \
	  $(wildcard $(CELLS)/sg13cmos5l_udp.v) $(CELLS)/sg13cmos5l_stdcell.v \
	  $(NETLIST) test/replay_tb.v -o build/replay.vvp
	vvp build/replay.vvp
