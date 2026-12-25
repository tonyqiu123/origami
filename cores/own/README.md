# Our own cores

These cores are ours, written for this chip in ordinary Verilog (Apache-2.0). Everything in `../pool.json` is somebody else's and unmodified.
Each module has the ports of a shell (SPEC.md section 5), runs in any simulator, and is tested there first. The interfaces:

**i2c_controller**: the comment at the top of `i2c_controller.v`.

**spi_target**: the comment at the top of `spi_target.v`.

**can_node**: the comment at the top of `can_node.v`.

**usb_receiver**: the comment at the top of `usb_receiver.v`. It listens to a low-speed USB bus and hands over the bits of each packet. The host
checks PID and check sums. It never drives the bus, so it is not a USB device.

**jtag_target**: a JTAG test access port (IEEE 1149.1). `clk` samples the bus, so half a period of TCK must be longer than one clock plus the
time an output takes to appear. Pins: tck = `ui_in[0]`, tms = `ui_in[1]`, tdi = `ui_in[2]`, tdo = `uio[0]`, driven only in Shift-IR and Shift-DR.
There is no TRST: five clocks with TMS at 1 reset it, and it also starts in Test-Logic-Reset. TDO changes after the falling edge of TCK. The
instruction register has 4 bits and reads 0001 when captured. All registers shift the lowest bit first.

| Instruction | Data register |
|---|---|
| 0001 IDCODE, also after reset | 32 bits, parameter `IDCODE`, default 0x10A11001 |
| 0010 DATA | 8 bits. Capture-DR takes a byte from `in_*`, or 0 if there is none. Update-DR puts the byte that was shifted in on `out_*` |
| all others, BYPASS | 1 bit, captured as 0 |

**swd_target**: a serial wire debug port, protocol version 1 (ARM IHI 0031), without multidrop. `clk` is SWCLK, as in the debug ports of real chips.
On the chip SWCLK is on `ui_in[0]`, and the sheet makes one pass for each of its rising edges. Pin: swdio = `uio[0]`, which needs a pull-up. After a line reset (at least 50 clocks with SWDIO at 1, then at least 2 at 0) it answers
requests with good parity and stop bits. It does not answer a request with a wrong parity, stop or park bit, and then waits for a line reset.
One clock of turnaround. It never answers WAIT. A write whose data has a wrong parity bit has no effect except that WDATAERR becomes 1. While
WDATAERR is 1, every request except a read of DPIDR or CTRL/STAT and a write of ABORT gets the answer FAULT, without a data phase, and has no
effect.

| Register | Read | Write |
|---|---|---|
| DP 0x0 | DPIDR, parameter `DPIDR`, default 0x0BC11001 | ABORT: a 1 in bit 3 (WDERRCLR) sets WDATAERR to 0, the rest is ignored |
| DP 0x4 CTRL/STAT | bits 30 and 28 as written, bits 31 and 29 equal to them, bit 7 is WDATAERR, bit 6 is READOK (the last access port or RDBUFF read was answered with OK), all others 0 | bits 30 and 28 are kept |
| DP 0x8 | RESEND is not supported: a protocol error, no answer, as IHI 0031 B2.2.8 allows | SELECT: only whether it is 0 is kept |
| DP 0xC RDBUFF | the result of the last access port read | ignored |
| any access port register, SELECT is 0 | the result of the access port read before this one. The new result is bit 31: there was a byte on `in_*`, and bits 7 to 0: that byte, which is taken | the lowest byte leaves on `out_*` |
| any access port register, SELECT is not 0 | as above, but the new result is 0 and no byte is taken, so a debugger that looks for access ports finds none | no effect |

There is one access port register, whatever the address bits say. That is a limit of this small design.
Overrun detection is another: ORUNDETECT, CTRL/STAT bit 0, stays 0, so a host must not count on a data phase after FAULT.
