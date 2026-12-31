# Building the CMOS5L layout

Loom uses the [Tiny Tapeout IHP Verilog template](https://github.com/TinyTapeout/ttihp-verilog-template/tree/3b87b05b738e62103995470f655c4d218d6407fb)
and its Apache-2.0 license. The [UART build record](physical-build.md) describes the
earlier fixed transmitter. The current [size table](https://github.com/TinyTapeout/tt-support-tools/blob/c32fff6af67e5c959a4ffdd608e95bfa8bf3b199/tech/ihp-sg13cmos5l/tile_sizes.yaml)
and [floorplan](https://github.com/TinyTapeout/tt-support-tools/blob/c32fff6af67e5c959a4ffdd608e95bfa8bf3b199/tech/ihp-sg13cmos5l/def/tt_block_8x4_pgvdd.def)
supply the missing CMOS5L 8×4 entry. The actual outline measures
1,724.16 × 710.64 µm. Use the template's rows and margins when estimating
utilization. Multiplying the 1×1 area by 32 misses the space between tiles.

| Input | Setting |
| --- | --- |
| Shuttle action and PDK | `ttihp27a`, `ihp-sg13cmos5l` |
| Design and files | `tt_um_loom` in `src/project.v`, listed in `info.yaml` and `test/Makefile` |
| Clock target | 40 MHz on `clk`, 25 ns in `src/config.json` |
| Constraints | Template fallback SDC. No extra clocks or false paths |
| Routing | Through Metal4. The shuttle reserves TopMetal1 |
| Memory | Standard cells, no SRAM macros |

## Reproduce the build

Push the project root, including `.github/workflows`, to an Actions-enabled GitHub
repository. Every push, including one to `milestone/loom`, triggers three
workflows. They can also be started manually. The optional Pages viewer is omitted
so that a development branch cannot replace a published page.

1. `test` installs Icarus and the pinned cocotb dependencies. It runs the
   testbench from `test/` and checks the JUnit results.
2. `docs` builds the datasheet using `info.yaml` and `docs/info.md`.
3. `gds` builds the physical layout. Two further jobs consume its artifact.
   `precheck` runs the shuttle checks, including the CMOS5L KLayout rules.
   `gl_test` tests the synthesized, routed design with the PDK cell models.
   The template skips a duplicate KLayout DRC inside LibreLane. The separate
   precheck still has to pass.

For a local build in a Git clone, follow the
[Tiny Tapeout local instructions](https://tinytapeout.com/guides/local-hardening/).
With Git, Docker and the Python prerequisites available, the core commands are

```sh
git clone https://github.com/TinyTapeout/tt-support-tools.git tt
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r tt/requirements.txt
python -m pip install librelane==3.1.0
export PDK=ihp-sg13cmos5l
./tt/tt_tool.py --create-user-config --pdk "$PDK"
./tt/tt_tool.py --harden --pdk "$PDK"
./tt/tt_tool.py --create-tt-submission --pdk "$PDK"
```

With a native LibreLane toolchain, add `--no-docker` to the hardening
command. To run precheck and functional gate simulation locally, provide the
precheck dependencies, batch KLayout and Magic, Icarus and the test dependencies.
Set `PDK_ROOT` to the directory containing the matching `ihp-sg13cmos5l`
installation. In the project root run

```sh
export PDK=ihp-sg13cmos5l
layout="$PWD/tt_submission/tt_um_loom.gds"
(cd tt/precheck && python precheck.py --gds "$layout" --tech "$PDK")
cp tt_submission/tt_um_loom.v test/gate_level_netlist.v
(cd test && make clean && GATES=yes make && python -m cocotb_tools.check_results results.xml)
```

## Reading a run

Record the source commit, resolved action and support-tools revisions,
`tt_submission/pdk.json`, `GDS_logs`, `tt_submission`, `precheck_reports` and
`gatelevel_test_results` from the same revision. Inspect the final timing
summary for setup and hold slack at every reported corner. Review routing
violations, antenna checks, LVS and power connectivity. Check the reset,
program load and first pin transition in simulation if the netlist diverges.
A functional gate test lacks extracted delays. Even clean block timing excludes
the demo board, pad and top-level mux delays.

The [competition rules](https://blog.janestreet.com/protocol-emulator-asic-competition/)
require the public repository and a clean Tiny Tapeout GDS and precheck run.
Keep the build link accessible to judges. If a hosted hardening job times out,
use the [official custom GDS workflow](https://github.com/TinyTapeout/tt-gds-action/tree/ttihp27a)
with the locally built artifact and repeat precheck.

## Local build on 2026-12-31

The input RTL had SHA-256
`226fa203eff7fd08d7728254f6632b4871fab0893bd80ff3385f99703f41bd8c`.
This run used the upstream `tt_tool.py` with `--no-docker`,
[tt-support-tools c32fff6a](https://github.com/TinyTapeout/tt-support-tools/tree/c32fff6af67e5c959a4ffdd608e95bfa8bf3b199),
LibreLane 3.1.0, Pyosys 0.72, OpenROAD 815563c764 and the
CMOS5L PDK at `e73adb4045731ddec21634146d536380057f6a26`.

| Stage | Observation |
| --- | --- |
| Interface | Tiny Tapeout generated the user configuration and checked all ports |
| Lint | Verilator 5.054 completed with no reported errors or warnings |
| Synthesis | 16,738 mapped cells including 3,175 flip-flops |
| Area | 323,184.86 µm² of mapped cells, including 155,539.44 µm² of sequential logic |
| Floorplan | 186 rows of 3,580 sites, 1,208,172.67 µm² core area, 26.75% initial utilization |
| Power distribution | OpenROAD reported all VPWR and VGND shapes connected at PDN generation |

The initial timing analysis showed 2,820 hold violations with an ideal clock
in the fast corner. This is a useful diagnostic before clock-tree insertion.
Only the final extracted timing reports can establish whether repair worked.
The template applied 5 ns input and output delays and 0.25 ns clock uncertainty.
