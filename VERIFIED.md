# What has been measured, and how to repeat it

Every number here comes from a command in this repository, or from a named file of the PDK. Estimates are marked as estimates.
Tools: Yosys 0.72, Icarus Verilog 13, cocotb 2.1.0 (1.9.2 for the upstream benches), Python 3.12. Dates are 2026.
The `prove` workflow runs the same commands on every push.

## Programs proved equal to their source

The sources are the authors' own files, unchanged, at the commits in `cores/pool.json`. The proof covers every state the core can reach and every
level of the inputs (SPEC.md section 9, step 1). It is about the program words that the file holds, run by the datapath `src/exec.v` itself.

| Core | Words in the longest pass | Words in all | Fastest virtual clock at 60 MHz | Clock the core needs | Proof |
|---|---|---|---|---|---|
| uart_alexforencich, both directions | 26 | 26 | 2,307,692 Hz | 921,600 Hz, 115,200 baud | proved, 3 s |
| i2c_slave_alexforencich, 8 pages | 31 | 202 | 1,935,483 Hz | 1,200,000 Hz, 100 kHz bus | proved, 26 s |
| spi_master_nandland | 29 | 29 | 2,068,965 Hz | 2,000,000 Hz, 500 kHz clock | proved, 8 s |
| uart_rx, alone, all ports on pins | 19 | 19 | | test bench only | proved |
| uart_tx, alone, all ports on pins | 45 | 45 | | test bench only | proved |

Commands: `python cores/fetch.py NAME`, then `python programs/build.py NAME`. The build maps the tables in two ways and keeps the shorter program. The last two rows: `python test/upstream/run_uart.py --make`.

## The cores' own test benches, run on the chip

alexforencich/verilog-uart ships a cocotb bench for each direction. The files are used as they are. A module with the core's name and ports holds the
chip's RTL and the compiled program in place of the core (`origami/wrap.py`).

| Bench | On the original source | On the chip's RTL |
|---|---|---|
| test_uart_rx | 2 of 2 pass | 2 of 2 pass |
| test_uart_tx | 2 of 2 pass | 2 of 2 pass |

Commands: `python test/upstream/run_uart.py --source`, `python test/upstream/run_uart.py --bench`.

What this does not show: speed. The bench clock is 125 MHz, so the simulated chip clock is made fast enough for a whole pass to fit in it. Pins that the
bench leaves unknown get a random level in every pass, because a real pin is always 0 or 1.

## Can the proof fail?

`python test/compiler/planted.py NAME COUNT` plants faults in a compiled program: a second commit, a commit in the wrong word, a wrong next page, a page
byte put right too late, a false fact, and random one-bit faults. An accepted fault that shows a difference on random states fails the test.

| Program | Faults that must be rejected | Harmless changes | Random one-bit faults |
|---|---|---|---|
| uart_alexforencich | 5 of 5 rejected | 2 of 2 accepted | 40: 29 rejected, 11 accepted. The 11 agree with the core on random states |
| spi_master_nandland | 5 of 5 rejected | 2 of 2 accepted | 40: 26 rejected, 14 accepted. The 14 agree with the core on random states |
| i2c_slave_alexforencich | 6 of 6 rejected | 1 of 1 accepted | 40: 20 rejected, 20 accepted. The 20 agree with the core on random states |

A flipped bit can be harmless: an operand that the word does not use, or a state that cannot happen.

The proof has already found a real compiler bug. In `uart_rx`, in one idle state, a register became 128 where the source gives 0, because two updates of the
register shared a word. Random testing had passed that program. `python test/compiler/counterexamples.py` keeps the case.

## The chip

| Test | Result | Command |
|---|---|---|
| `src/exec.v` against the Python model written from SPEC.md | 500,000 random words, 0 differences | `python test/lockstep/run.py 500000 1` |
| `src/sheet.v` runs the words of a pass in order, once per tick, whatever the program and the inputs are | proved by induction | `sby -f sheet_fetch.sby` in formal/ |
| The same check on 11 planted faults in `src/sheet.v` | 11 of 11 rejected | `python formal/planted_rtl.py` |
| Whole chip through its pins: memory, state, links and clock | 3 of 3 pass | `make -B` in test/ |
| Whole chip, the proved UART loaded over the host port, 14 bytes each way at 115,200 baud | passes, measured bit 8680.4 ns | the same command |
| Lint, one, two and four sheets | no warnings | `verilator --lint-only -Wall`, full line in `.github/workflows/prove.yaml` |

### Programs on one sheet against the protocol checkers

The checkers in `checkers/` were written by a second Claude Code agent, from SPEC.md and the protocol standards. It has no part in the RTL or the compiler.
Command: `python test/pool/run.py NAME`. Pins start at the program's starting levels here, so the time from chip reset to the first commit is not covered
(SPEC.md section 5).

| Program | Result |
|---|---|
| uart_alexforencich | passes, both directions, 115,200 baud measured |
| i2c_slave_alexforencich | passes, 100 kHz bus |
| spi_master_nandland | passes, mode 0, 500 kHz clock |

The SPI controller first failed: its select was low for 0.56 us with no clock edge right after reset. The flash data sheet allows that
(`checkers/DISPUTES.md`, 1). The checker now accepts exactly that case.

## Sizes and times from the PDK

IHP-Open-PDK, sg13cmos5l.

| Number | Value | Where |
|---|---|---|
| 8x4 die | 1724.16 x 710.64 um | `DIEAREA` in tt-support-tools, tech/ihp-sg13cmos5l/def/tt_block_8x4_pgvdd.def |
| SRAM 256 x 64 | 784.48 x 118.78 um | `SIZE` in RM_IHPSG13_1P_256x64_c2_bm_bist.lef |
| SRAM clock to output, slow corner | 5.15 to 5.32 ns | `cell_rise` of A_DOUT in RM_IHPSG13_1P_256x64_c2_bm_bist_slow_1p08V_125C.lib |

## Not measured yet

- Area, timing and power of the four-sheet chip.
- The area and speed tables in SPEC.md sections 6 and 7. They come from an early prototype and a counting script that are not in this repository, so take
  them as estimates.
