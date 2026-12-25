<!---
This file is used to generate the datasheet.
-->

## How it works

Origami runs ordinary synchronous Verilog on a small processor made for it. A compiler folds one clock of the design into a short
program. The chip runs that program once for every tick of a virtual clock, so from the outside its pins behave like the design's pins.
A new protocol is a new Verilog design, often one that somebody else has already written. The chip does not change.

One program word does two things in one chip clock. It reads any three state bits through a small truth table and writes one bit,
and it does one byte operation: add, shift, compare, load, or a CRC step. There are no branches, so a pin always changes the same number of
clocks after a tick. The virtual clock can run freely, wait for an edge on a pin, or lock on to the edges of a signal.

The chip has two sheets. Each has 24 bytes of state, 256 words of program memory and its own virtual clock. They run two designs
at once, or one design that is too slow or too large for a single sheet.

A SAT solver proves that a program does what one clock of its Verilog does, for every state and every input, with the chip's own datapath in the
proof. Ready programs for UART, I2C, SPI, JTAG, SWD, CAN and more are in the repository, with their proof reports.

## How to test

1. Connect a controller to the host port: `ui[0]` clock, `ui[1]` select (active low), `ui[2]` data in, `uo[0]` data out. SPI mode 0, up to 8 MHz.
   `uo[1]` is an interrupt line for the links, off until the host enables it.
2. Clock the chip at 60 MHz and release reset.
3. On a PC, make a set of one or two programs: `python -m origami pack programs/uart_alexforencich.json -o set.ori`.
4. Copy `set.ori` and `tools/board/origami_board.py` to the demo board. There, `chip = demo_board()` and `chip.load('set.ori')` start the design.
5. The design now drives its pins: the UART receives on `ui[3]` and sends on `uo[2]`. `chip.send(0, b'hello')` and `chip.receive(0)` move bytes to and from it.

`docs/programs.md` in the repository lists all programs with their pins, and shows how to compile a design of your own.

## External hardware

Any 3.3 V device that speaks the protocol you load. I2C, 1-Wire, PS/2, MDIO and SWD need pull-up resistors, CAN needs a transceiver.
