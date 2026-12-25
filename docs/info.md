<!---
This file is used to generate the datasheet.
-->

## How it works

Origami runs ordinary synchronous Verilog on a small processor made for it. A compiler folds one clock of the design into a short
program. The chip runs that program once for every tick of a virtual clock, so from the outside its pins behave like the design's pins.

One program word does two things in one chip clock: it reads any three state bits through a small truth table and writes one bit,
and it does one byte operation (add, shift, compare, load). A sheet has 24 bytes of state, 32 bytes of address space in all, and
256 words of program memory. The chip has two sheets. They run two designs at once, or one design that is too slow or too large for a single sheet. The virtual clock can run freely, wait for an edge on a pin, or lock on to the edges of a signal.

A program can be proved equal to its source Verilog, using the chip's own datapath module in the proof. VERIFIED.md lists the programs
for which this has been done.

## How to test

1. Connect a controller to the host port: `ui[0]` clock, `ui[1]` select (active low), `ui[2]` data in, `uo[0]` data out. SPI mode 0, up to 8 MHz.
2. Clock the chip at 60 MHz and release reset.
3. Build a program with `python -m origami build --top my_design my_design.v --prove -o my_design.json`.
4. Send the transfers that `origami/host.py` makes: stop the sheet, load the program and its starting state, set the virtual clock, run.
5. The design now drives its pins. Bytes to and from it go through the host port.

## External hardware

Any 3.3 V device that speaks the protocol you load. I2C needs pull-up resistors.
