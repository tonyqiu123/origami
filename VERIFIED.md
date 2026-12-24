# Measured numbers and the command behind each

Tools: Yosys 0.72. Cell library: IHP-Open-PDK, sg13cmos5l standard cells, main branch at e73adb4045.
`$PDK` is the folder holding the two .lib files, renamed typ.lib and slow.lib (1.20 V 25 C, 1.08 V 125 C).

| Number | Value | How |
|---|---|---|
| 8x4 die | 1724.16 x 710.64 um | `DIEAREA` in tt-support-tools, tech/ihp-sg13cmos5l/def/tt_block_8x4_pgvdd.def |
| SRAM 256 x 64 | 784.48 x 118.78 um | `SIZE` in RM_IHPSG13_1P_256x64_c2_bm_bist.lef |
| SRAM clock to output, slow corner | 5.15 to 5.32 ns | `cell_rise` table of A_DOUT in RM_IHPSG13_1P_256x64_c2_bm_bist_slow_1p08V_125C.lib |
| Prototype sheet area | 53,176 um2, 3,941 cells, 348 flip-flops | command A |
| Prototype execute step, slow corner, no wires | 4.57 ns | command B |
| Slots and flip-flops of open cores | table in SPEC.md section 7 | command C |

Not yet measured: anything after place and route. The slot counts in SPEC.md section 7 come from a cost model, not from the compiler.

## Compiled programs, 2026-12-24

**None of these is proved yet.** The compiler's own random check passes for all three (200 random states for each page). Sources are unchanged.
Tables were mapped by the Python mapper and `origami/resub.py`, without ABC.

| Program | Words in the longest pass | Words in all | Fastest virtual clock at 60 MHz | Clock needed | On the chip RTL |
|---|---|---|---|---|---|
| uart_alexforencich, both directions | 29 | 29 | 2,068,965 Hz | 921,600 Hz | passes |
| i2c_slave_alexforencich, 8 pages | 31 | 205 | 1,935,483 Hz | 1,200,000 Hz | passes |
| spi_master_nandland | 29 | 29 | 2,068,965 Hz | 2,000,000 Hz | passes, see below |

Programs: `python programs/build.py --no-prove --no-abc`. Chip column: `python test/pool/run.py` (RTL in Icarus Verilog, one sheet, bytes put
straight into the links, benches of `cores/bench`). It starts with the pins at the program's starting levels, so it does not cover the time from
chip reset to the first commit (SPEC.md section 5).

The SPI controller first failed its bench: one select of 0.56 us with no clock edge right after reset. That was settled from the flash data
sheet as allowed (checkers/DISPUTES.md, 1), the bench now accepts exactly that case, and the unchanged program passes.

**Planted faults, partly run.** One random bit of the SPI program flipped, four trials: the bench caught three. The fourth (word 14, table 44
to 54) passed the bench. Open: whether it changes anything that can happen, or the bench misses it. The same trials on the UART were stopped
before they finished.

| Test | Result | How |
|---|---|---|
| `exec.v` against the Python model | 30,000 random words, 0 differences | `python test/lockstep/run.py 30000 3` |
| Whole chip through its pins: memory, state, links and clock | 3 of 3 pass | `make -B` in test/ |
| Whole chip, the UART program loaded over the host port, 14 bytes each way at 115,200 baud | passes, measured bit 8680.4 ns | `make -B COCOTB_TEST_MODULES=test_uart PROGRAM=<repo>/programs/build/uart_alexforencich.json` in test/ |
| The upstream benches of uart_rx and uart_tx on the original source, as a baseline | pass, 2 tests each | `python test/upstream/run_uart.py --source` |

## Estimates before the compiler

A:
```
cd research/estimate
yosys -p "read_verilog -sv sheet_proto.v; synth -flatten -top sheet_proto; dfflibmap -liberty $PDK/typ.lib; abc -liberty $PDK/slow.lib -D 16000; opt_clean -purge; stat -liberty $PDK/typ.lib"
```
B:
```
yosys -p "read_verilog -sv sheet_proto.v; synth -flatten -top sheet_proto; dfflibmap -liberty $PDK/slow.lib; abc -liberty $PDK/slow.lib -D 16000 -script +strash;ifraig;scorr;dc2;dch,-f;map,-B,0.9,-D,16000;topo;buffer,-c,-N,16;upsize,-D,16000;dnsize,-D,16000;stime,-p"
```
C:
```
python3 research/estimate/est.py yosys <top module> <verilog files>
```

| Repository | Commit | Modules tried |
|---|---|---|
| alexforencich/verilog-uart | 1b867e5 | uart_tx, uart_rx, uart |
| alexforencich/verilog-i2c | a65be40 | i2c_slave, i2c_master, i2c_single_reg |
| ben-marshall/uart | 5fd2db8 | uart_tx, uart_rx |
| nandland/spi-master | 1ab5819 | SPI_Master |
| nandland/spi-slave | e12af34 | SPI_Slave (two clocks) |
| chance189/I2C_Master | 84cdaab | i2c_master (both edges) |
| vishrutsharma777/manchester-encoding | 303153e | manchester_enc, manchester_dec |
| splinedrive/fpga_neo_pixel | 97d94be | ws2812_ctl (too big), ws2812_sequence |
| Logic-Bai/fpga_i2c_slave | 9673e35 | i2c_slave |
| smartfoxdata/ps2_ascii | d729f93 | ps2_scan2ascii |
| urish/tt-usbcdc-device | 33340b5 | uart_tx, uart_rx |
| Tommydag/CAN-Bus-Controller | 8a5e52d | can_tx (too big) |
| ChrisPVille/jtaglet | 6cccf69 | jtaglet (both edges) |
| GhlHub/servo_pwm | 336b4e3 | servo_pwm_ch (vendor pad, did not synthesise) |
