.PHONY: test integration baseline fast lint clean
test: lint fast integration
lint:
	verilator --lint-only --top-module tt_um_loom src/project.v
fast: build/libloom.so
	python3 -m unittest discover -s test -p 'test_*.py' -v
build/libloom.so: src/project.v test/rig.cpp
	mkdir -p build
	verilator --cc --build -j 4 --Mdir build --top-module tt_um_loom -CFLAGS '-fPIC -std=c++20' -LDFLAGS '-shared' --exe $(CURDIR)/test/rig.cpp -o libloom.so src/project.v
integration:
	$(MAKE) -C test
	python3 -m cocotb_tools.check_results test/results.xml
baseline:
	$(MAKE) -C baseline test
clean:
	$(MAKE) -C test clean
	rm -rf build
