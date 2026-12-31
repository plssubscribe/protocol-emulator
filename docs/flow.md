# Building the CMOS5L layout

PinRelay uses the [Tiny Tapeout IHP Verilog template](https://github.com/TinyTapeout/ttihp-verilog-template/tree/3b87b05b738e62103995470f655c4d218d6407fb)
and its Apache-2.0 license. The [UART build record](physical-build.md) describes the
earlier fixed transmitter. The current [size table](https://github.com/TinyTapeout/tt-support-tools/blob/c32fff6af67e5c959a4ffdd608e95bfa8bf3b199/tech/ihp-sg13cmos5l/tile_sizes.yaml)
and [floorplan](https://github.com/TinyTapeout/tt-support-tools/blob/c32fff6af67e5c959a4ffdd608e95bfa8bf3b199/tech/ihp-sg13cmos5l/def/tt_block_8x4_pgvdd.def)
supply the missing CMOS5L 8×4 entry. The actual outline measures
1,724.16 × 710.64 µm. Use the template's rows and margins when estimating
utilization. Multiplying the 1×1 area by 32 misses the space between tiles.

| Input | Setting |
| --- | --- |
| Shuttle action and PDK | `ttihp27a`, `ihp-sg13cmos5l` |
| Design and files | `tt_um_plssubscribe_pinrelay` in `src/project.v`, listed in `info.yaml` and `test/Makefile` |
| Clock target | 40 MHz on `clk`, 25 ns in `src/config.json` |
| Constraints | Template fallback SDC. No extra clocks or false paths |
| Routing | Through Metal4. The shuttle reserves TopMetal1 |
| Memory | Standard cells, no SRAM macros |

## Reproduce the build

Push the project root, including `.github/workflows`, to an Actions-enabled GitHub
repository. Every push, including one to `explore/frontier`, triggers three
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
layout="$PWD/tt_submission/tt_um_plssubscribe_pinrelay.gds"
(cd tt/precheck && python precheck.py --gds "$layout" --tech "$PDK")
cp tt_submission/tt_um_plssubscribe_pinrelay.v test/gate_level_netlist.v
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
use the [official custom GDS workflow](https://github.com/TinyTapeout/ttihp-analog-template/blob/main/.github/workflows/gds.yaml)
with the locally built GDS, matching LEF and netlist. Keep the
`custom_gds@ttihp27a` action current and repeat precheck.

## Physical build identity

The submission top is `tt_um_plssubscribe_pinrelay`. The branch name
`milestone/loom` predates the choice of a distinct design name. The RTL
and its pin assignments are unchanged apart from module identifiers and
a source comment since the [initial build](https://github.com/plssubscribe/protocol-emulator/commit/30a28081444cb763accc776911dc674f2268a8bf).
Check the [branch runs](https://github.com/plssubscribe/protocol-emulator/actions?query=branch%3Amilestone%2Floom)
for the named top. Its RTL SHA-256 is
`8f9e689cb4fa1e5efe65d79477f2c1245159a69b23e906aab312b46db18c66aa`.

## Reference build and the new experiments

[Run 52985993029](https://github.com/plssubscribe/protocol-emulator/actions/runs/52985993029)
built [7cdff457](https://github.com/plssubscribe/protocol-emulator/tree/7cdff457a827954bed73656dcaa07eedda200891)
with LibreLane 3.1.0 and IHP CMOS5L PDK
`e73adb4045731ddec21634146d536380057f6a26`. GDS, Tiny Tapeout precheck
and the gate-level package test passed. The routed netlist SHA-256 was
`2d75eb3094bca127db897c72e812fb2b590f7ed0914deeef5cbfc8e0bd08a4aa`.
Netgen matched the layout and netlist. Final routing, Magic DRC, antenna
and power connectivity checks reported zero violations. Supply drop at
the package remains unknown.

Worst setup was +13.931 ns and worst hold +0.113 ns across the three
reported corners. Three fanout warnings remained. The [timing study](timing-frontier.md)
reproduces all six slacks from the archived files and probes the limit.
The fixed I/O budget permits 80 MHz in the timing model. A zero minimum
input delay exposes hold failures even at 40 MHz. Check synchronous
reset and the external timing window at integration.

The [new branch runs](https://github.com/plssubscribe/protocol-emulator/actions?query=branch%3Aexplore%2Ffrontier)
use the same design sources, project configuration and clock.
The gate job also compares a longer set of [recorded pin transactions](verification.md#replay-an-exchange-through-the-gates).
The test workflow builds the offline simulator and runs its differential checks.

## Local development build on 2026-12-31

These numbers are for the initial build with the provisional name.
They explain the engineering decisions and are separate from sign-off on PinRelay.

The input RTL had SHA-256
`226fa203eff7fd08d7728254f6632b4871fab0893bd80ff3385f99703f41bd8c`.
This run used the upstream `tt_tool.py` with `--no-docker`,
[tt-support-tools c32fff6a](https://github.com/TinyTapeout/tt-support-tools/tree/c32fff6af67e5c959a4ffdd608e95bfa8bf3b199),
LibreLane 3.1.0, Pyosys 0.72, OpenROAD 815563c764 and the
CMOS5L PDK at `e73adb4045731ddec21634146d536380057f6a26`.

| Stage | Observation |
| --- | --- |
| Interface | Tiny Tapeout generated the user configuration and checked all ports. The documentation check also passed |
| Lint | Verilator 5.054 completed with no reported errors or warnings |
| Synthesis | 16,738 mapped cells including 3,175 flip-flops |
| Area | 323,184.86 µm² of mapped cells, including 155,539.44 µm² of sequential logic |
| Floorplan | 186 rows of 3,580 sites, 1,208,172.67 µm² core area, 26.75% initial utilization |
| Power distribution | OpenROAD reported all VPWR and VGND shapes connected at PDN generation |
| Clock tree | OpenROAD created 471 clock buffers and 398 leaf buffers within that tree |
| Hold repair | 3,351 hold buffers inserted, raising movable area to 398,890.40 µm² and utilization to 33.0% |
| Global routing | 17.15% resource usage and zero congestion in the final global routing report |

The initial timing analysis showed 2,820 hold violations with an ideal clock
in the fast corner. This is a useful diagnostic before clock-tree insertion.
After global routing, estimated slack at the typical corner improved to
+0.277 ns for hold and +16.843 ns for setup. Checking the fast corner
after detailed routing is particularly important because the memory
feedback paths are short.
The template applied 5 ns input and output delays, 0.25 ns clock uncertainty
and 5% timing derating.
