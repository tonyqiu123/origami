# Tests of the chip

They run on the RTL, and most of them on the gates of the finished layout too. They use only the chip's 24 pins, clock and reset.

    pip install -r requirements.txt     # and Icarus Verilog
    make                                # the RTL
    make GATES=yes                      # the gates: needs PDK_ROOT and the netlist of a layout as gate_level_netlist.v. The gds workflow does it after each layout

| File | What it tests |
|---|---|
| `test.py` | program memory, state, links, virtual clock, lock delay, pins that change their owner, two sheets that follow each other |
| `test_uart.py` | an open UART, compiled, loaded over the host port, both directions against a model |
| `test_speed.py` | the same program at ten speeds from 1,200 to 300,000 baud, two at a time |
| `test_board.py` | the script for the demo board, `tools/board/origami_board.py`, as it is |
| `test_together.py` | two protocols at the same time, one on each sheet. The sets are in `programs/together.json` |
| `test_asm.py`, `test_example.py` | the examples of [docs/programs.md](../docs/programs.md). `make COCOTB_TEST_MODULES=...` runs them |

Other folders:

| Folder | What it tests |
|---|---|
| `lockstep/` | random programs on the datapath and on a Python model of it |
| `compiler/` | the compiler and its proofs: `source.py` and `reader.py` compare source and netlist, `planted.py` and `planted_file.py` plant faults, `counterexamples.py` keeps old faults |
| `pool/` | `run.py`: a program on the RTL against the protocol bench of its core. `twin.py`: a program on the RTL next to its own Verilog source |
| `power/` | the checks of the power grid must reject a layout with cut stripes and one with a via that shorts both supplies |

A second test of the whole chip, written from [SPEC.md](../SPEC.md) without a look at the RTL, is in `checkers/chip/`. The benches of the protocols are in `cores/bench/`, their checkers in `checkers/`.
The numbers are in [VERIFIED.md](../VERIFIED.md).
