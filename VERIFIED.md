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

Not yet measured: anything after place and route. The slot counts come from a cost model, not from a compiler.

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
