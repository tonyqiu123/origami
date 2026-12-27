# Origami: what we built, how we checked it, and what went wrong

## Who made this

Claude Code designed and wrote this project, at tonyqiu123's request: the choice of architecture, the RTL, the compiler, the proofs, the tests and this text. Two Claude Code agents
worked on it. One wrote the RTL, the compiler and our own cores. The other wrote the protocol checkers, the device models and the benches, from the protocol standards and from the
specification, not from the source of the chip or of the compiler. There is one exception, late and small, and [checkers/QUESTIONS.md](../checkers/QUESTIONS.md) says what it read and when: the file for `inout` pins and
the error messages of the compiler. Neither changed the other's files. When they disagreed, the standard decided, and [checkers/DISPUTES.md](../checkers/DISPUTES.md) has every case with its clause.

An AI that writes a chip and its tests can be wrong in both in the same way. Most of the work here went into not having to trust it.

## The idea in one paragraph

A protocol controller does little work per clock, and it needs a slow clock: 1 or 2 MHz for most. Our chip runs at 60 MHz. So it takes ordinary synchronous Verilog, and the compiler turns
one clock of that design into a list of small operations. The chip runs the whole list once for each clock of the design, and the pins behave like those of the design. To support a new
protocol you load a different design. That design can be one that somebody else published years ago: most of the programs in our table are open cores, unchanged.

## What we can show

| Claim | Evidence | Limits |
|---|---|---|
| 17 protocols run: UART, I2C, SPI, JTAG, SWD, CAN 2.0, low-speed USB, I2S, differential Manchester, 1-Wire, PS/2, MDIO, TM1637, WS2812, NEC infrared, servo PWM and quadrature | table in [SPEC.md, section 12](../SPEC.md), with the slots of each | USB only receives: it hands every packet to the host and is not a device. PS/2 only receives. CAN stops at 500 kbit/s, and the host counts its errors. The open I2C controller uses 140 slots of 150 and the WS2812 driver 10 of 10, so they have no room to grow |
| Of 40 open cores, unchanged, 30 are fast enough and proved, and 27 of these pass on the chip | [the run](https://github.com/tonyqiu123/origami/actions/runs/51996631788), the table in [VERIFIED.md](../VERIFIED.md), and [cores/pool.json](../cores/pool.json) with the commit of each | We chose the 40 ourselves and tuned the compiler on them. The other 3 fail on the chip as they fail in an ordinary simulator. The remaining 10 are mostly too fast or too large: cores for USB and S/PDIF and two for 1-Wire need clocks of 12 to 60 MHz, and a CAN controller has more state than two sheets. For CAN, SWD, a USB receiver, and faster I2C, SPI and JTAG we wrote small cores of our own |
| Of three times 32 open cores that a script drew from GitHub, 17, 18 and 16 got a proved program that is short enough for a clock of 1 MHz. 49 of the cores were new to us, and 28 of those fit | [first](https://github.com/tonyqiu123/origami/actions/runs/51940806056), [second](https://github.com/tonyqiu123/origami/actions/runs/51955758379) and [third draw](https://github.com/tonyqiu123/origami/actions/runs/52016779576), and the section "Cores drawn by lot" in [VERIFIED.md](../VERIFIED.md) | "A bit more than half", and nothing more exact. They are cores of protocols that we knew. The script sets the clock and connects the pins, so these are no useful devices, and no bench of a protocol ran for them |
| It can do protocols that it was not designed for | a hold-out test after the RTL is frozen: five protocols that we have not looked at, drawn by a public random number, one attempt each | **Not run yet.** We knew every core above while we designed the chip, so the table above does not answer this question |
| Every program is proved equal to its Verilog, for all states and inputs | `python programs/build.py --published`, on every push | The proof starts from a netlist. Two independent readers of Verilog make the same one, which is proved for every program but the WS2812 driver: it uses real numbers, which the second reader does not take. The steps after them, for clocks, resets and memories, are the same for both, and only a simulation tests those. And a program is only as good as its source: one open SPI target is proved, and it sends its first bit twice, here and in every other simulator |
| Every program passes its protocol bench on the chip's RTL | `on_chip` jobs of the `prove` workflow | A simulation, with models of the other devices. Nothing has run on silicon or on a board |
| Two designs run at the same time | `test/test_together.py`, through the pins only | The host has to keep up with both. A design that needs two sheets has the chip for itself |
| The layout passes the Tiny Tapeout flow, and its gates are proved equal to the RTL | `gds` workflow: layout, precheck, gate-level test, viewer, netlist | Two sheets. We planned four, and three did not come out reliably either |
| The checks can fail | faults planted in the RTL, the gates, the programs and the source cores, see below | They show that a check sees the faults we thought of. In the first run of 22 protocol benches 28 of 284 planted faults got through. The repaired benches reject all of them, and the author of the faults is also the author of the benches |

Every number has its command or its run in [VERIFIED.md](../VERIFIED.md).

## Why this design

Many public entries in this competition are small processors with an instruction set for protocols. We found about 100 public entries on GitHub and read their descriptions. That is a good design, and the first one we thought of too. We chose
another one for two reasons.

The first is the question the judges ask: can the chip do a protocol it was not designed for? With an instruction set, somebody has to write that program. With ours, the answer is often already
on GitHub.

The second is trust. A program for a protocol processor can only be tested. The meaning of ours is given by Verilog, so a SAT solver can compare the two completely. That matters when an AI
wrote the compiler.

The first price is speed. The longest list decides how fast a design may run, and at 60 MHz a 1 MHz design has 60 slots. Ethernet at 10 Mbit/s and full-speed USB are out of reach. A design also has to fit into 24
bytes of state and 256 words, or twice that on both sheets.

The second price is the search for a short program. On GitHub's machines 23 of the 30 open cores that fit took under 5 minutes each, with the proof and the bench on the chip, 6 took 6 to 24 minutes, and one took 52.
A finished program is at most about 2 KB for a sheet, so loading it takes about 2 ms at an SPI clock of 8 MHz. That is a calculation, not a measurement.

## The hardware

A *sheet* runs one design. In each clock it does two things: a small truth table reads any three state bits and writes one bit, and a byte unit adds, shifts, compares or does a CRC step. It has
24 bytes of state, 256 words of program in a memory block, and its own virtual clock. That clock can run freely, follow edges on a pin, or run freely and be pulled into step by the edges of a
signal, which is how CAN and USB find their bits. There are no branches, so the time from a tick to a pin is the same in every pass.

The chip has two sheets. Each can run its own design, or both can run one design that is too slow for one: a second sheet brought an open 1-Wire controller from 74 slots to 43, with 60 allowed.
The two exchange one byte in every clock over 9 wires each way. [SPEC.md, section 3](../SPEC.md), has a drawing of a sheet.

## How it was checked

A claim goes from the Verilog to the pins in several steps, and each step has its own check. [SPEC.md, section 9](../SPEC.md) lists them.

![Between the Verilog and the drawn wires there are five steps, and each has a proof or a test](checks.svg)

In short:

1. **The program does what the netlist does.** SAT, complete, for every program.
2. **The netlist does what the Verilog does.** Two different front ends, Yosys and slang, read each core, and a proof shows that they see the same circuit. One kept core, the WS2812 driver, cannot be read by slang.
   Then a simulation of source and netlist side by side, which also covers the steps that both share. That part is a test, not a proof, and it exists because of the two faults described below.
3. **The RTL runs a program as the instruction set says.** A proof by induction for the control, and 500,000 random words against a Python model for the datapath. The program proof uses the datapath
   module of the chip itself.
4. **The chip does what its specification says.** The second agent wrote a model of the whole chip and a test that uses only the 24 pins, from SPEC.md, without opening the RTL. It runs random programs on
   both sheets with random settings, and compares every change of a pin.
5. **The whole thing speaks the protocol.** Checkers and device models by the second agent, written from the standards.
6. **The gates are the RTL.** A proof for the whole chip, for every state and input: each register, each output and each memory pin of the finished layout's netlist gets the same value as in the RTL. It runs
   after every layout. Then LVS, which compares the drawn wires with that netlist, Tiny Tapeout's precheck and its gate-level test.

**Every check has to fail when it should.** We plant faults: in programs, in program files, in the RTL, in our cores, in the power grid. A check that accepts one is broken and gets
fixed. That has happened several times, mostly with benches. For example, a CAN node that treats a 0 in the last bit of a frame as an error got through, because the fast form of the bench tested each
fifth bit and never the last one.

**Faults that nobody chose.** A list of faults only has what somebody thought of. So a script also changed 200 random places of the RTL, one at a time. The tests of the chip rejected 147, and 8 could not be run. Of the 45 that
got through, 28 change nothing, by a proof, and 14 change a value that nobody can read, by our reading. The other 3 were gaps in the tests: a setting that also changed its neighbour, a tick lost if two came in the same clock, and
periods above 32,767 clocks. Each has a test now. The test for long periods then failed on the chip as it is: SPEC.md promised a period of 65,537 clocks that a counter of 16 bits cannot give.

## What went wrong

This is the part we would want to read in somebody else's write-up.

**The proof was right about the wrong circuit.** An open I2S receiver was proved, and on the chip every byte arrived two bits off. The proof and the compiler share the step that turns Verilog into a
netlist. That step treated a clock that the design makes itself one virtual clock too late, so both agreed on the same mistake. A bench written from the I2S specification found it. Correcting this
gave one bit back. The other one was the next fault. We then added the comparison with the source.

It happened again, with an open driver for WS2812 LEDs. It gets its pulse times as real numbers, and Yosys passes such a parameter on with six decimals: 0.0000005 seconds became 0. The program was proved, and on the chip the
line stopped after the first 1. Our comparison with the source sees it within 50 clocks, but it ran only for programs that we keep, and this one was new. Now it runs for every program that the search finds, and the compiler
refuses such a parameter. Both times it was a bench on the chip that told us, written by the second agent from the specification or the data sheet.

The third time it was a latch, in an open core that a script had drawn by lot. The latch was open at the clock edge and showed what was there before it. The comparison with the source found this one, before any program ran. Our own test had a latch too,
but with a second clock next to it, and such designs took another way through the compiler. Then we asked what else the first way could miss, and found a reset that is on only between the clock and the next change of a pin. No program that we keep comes from a design with either.

**Every check passed, and the core did nothing.** To try the compiler on cores that nobody chose, a script draws them from GitHub and connects each one by fixed rules. One I2C transmitter got a program of two words. It was proved, it did what
its source did in a simulation, and two readers of Verilog saw the same circuit. All of that was true, and worthless: its reset is active when low, our script had taken the other polarity from its name, and so source, netlist and program stood still together.
We had noted it as an unfinished core without reading it. When we did read it, we found a second rule that was wrong: one byte from the host fed all buses of a core, so in one driver for a memory chip the address was always equal to the data, and it could store nothing but 0.
Both made cores smaller than they are. We do not use the counts of these first draws. A simulation now counts the registers that move, with the reset both ways round (`test/compiler/alive.py`), and each bus has bytes of its own.

**Three rules of the chip that were not true.** By then we had a proof of the sheet's control, a proof of every program and all protocol benches passing. The black-box test still found three faults in the RTL. The late
flag "is never hidden", said our text, and it was lost if the host cleared it in the very clock in which a pass was late. A sheet that had stopped following its neighbour made one pass that nobody had asked for.
And a pin given to a new program showed, until its first commit, the level that the old program had left there. That last one matters on a chip whose purpose is to be reprogrammed. No protocol bench had seen
any of them: they load their programs into a chip that was just reset, and never replace one. Our proof had not either: the author of the RTL wrote it, and it made an exception for exactly the clock in which the flag is cleared.
All three are corrected. Two of the rules are part of that proof now, and the third has its own test.

**The late answer.** Our SPI and JTAG targets passed in an ordinary simulator, and on the chip every answer was one bit late. A pass showed the pins as they were before its clock edge. If the design
makes the clock, that is a constant delay and harmless. If somebody else makes it, it is a wrong bit. Programs for targets now show the pins after the edge, in the same pass, and the proof compares
with that.

**Right, and too late.** A better compiler made a new program for our CAN node. It was proved, and it failed on the chip. The proof says what the pins show after each virtual clock, and not when in that clock they change. Here a virtual clock is a whole
CAN bit, and the new program showed its pins in word 50 of 120 where the old one did in word 35, so too little of the bit was left to look at the bus. For such a core the compiler now builds the logic of the pins first and tries the slowest page more often, and shows them in word 28.
For a host that measures time inside a virtual clock, the bench on the chip is the only one of our checks that can see this.

**The delay nobody had counted.** Our I2C controller ran at 369 kHz where 400 were asked for, because the way in through the synchroniser, through the pass and out again takes time. It is the same in
every pass, so the host can take it off. The bus then ran at 400.0 kHz.

**Four sheets, then three, then two.** We judged the fit by area: four sheets would fill 64% of the core. The router ran out of wires at 92%, with 40,000 places over capacity. Three sheets use
about half of the wiring, but hundreds of places are over capacity. We tried thirteen times. One layout drew all wires and broke the hold time, four stopped before the first wire, and eight ran for
hours with a handful of faults left, at best seven, that only moved around. Two sheets use a third of the wiring, and all nine layouts since the power grid was corrected, listed in [VERIFIED.md](../VERIFIED.md), were routed without a violation. We took two: the layout has to be made again after the last
change of the RTL, and it has to come out right then too. Area says little about a design made of wide multiplexers.

**A short that the tools did not show.** In the first layout with two memories the power grid had vias in a gap that was too narrow for them, and they joined both supplies. Our own check of the
power grid found it. Now `power_shorts.py` compares every supply shape with every ground shape in each layout, and a layout with one planted via is rejected on every push.

**A short that was none.** LibreLane 3.1.0 reports shorts between the power stripes and the memory, because the outline file of the memory blocks an area where its layout has no metal. Others found that
before us ([1](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/issues/1), [4](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/issues/4)). We did not switch the check off. A step before
it proves from the memory's own GDS that the area is empty.

**Thirteen faults of the compiler.** Two of them gave wrong programs that a test with 200 random states had accepted, and the proof rejected them. A third one, for a design on two sheets, named the wrong sheet as the
one with the link, and only the proof saw it. The proof also rejected programs that were right, for two reasons: Verilog leaves a value unknown there, or the design loads a byte from an empty link and never uses it.
Both rules are now written down and part of the proof. One fault is of the kind that a proof cannot see: for a design whose clock is a
pin, compiler and proof both let a byte move in every virtual clock, and not once in each period of the pin. On the chip an open JTAG core gave each byte four times, and its bench noticed. The table in [VERIFIED.md](../VERIFIED.md) has all thirteen.

**The limits we had written down were limits of our compiler.** In the first survey 18 of 36 open cores fitted, and this text said that many do not. A closer look at the misfits showed the same thing in most of them:
counters of 16 bits or more. The compiler used the byte unit for the lowest byte of a counter and built the others bit by bit from tables. The hardware had been able to hand the carry from one word to the next from
the start, and nothing used it. Now a chain of byte operations handles counters, shift registers and comparisons of any width. A servo controller went from 54 slots to 16, a UART transmitter from 45 to 27, and a UART receiver for which
no program had been found fits on one sheet. No line of the RTL changed. The numbers for all 40 cores are in [VERIFIED.md](../VERIFIED.md).

**Not too large, and still no program.** In the second set of cores that a script drew, one small SPI core got no program at all, however long. We had read such lines as "too large". This time we looked at what the scheduler was waiting for: it worked on
many results at once, and 63 half finished values filled every free bit of the sheet. A sheet does one table operation in each word, so there is nothing to gain from many beginnings. The scheduler now also tries to finish one result after the other, and if
there is still no place it gives a value up and computes it again later. That core now has 176 words. No count in this text changes because of it: the draws stay as they were.

**An open core that is wrong once in four times.** An open SPI controller passed its bench, in the simulator and on the chip, and stood in our table. Then the second agent read its source and predicted
a fault. The divider for its clock never stops, so a byte that comes after a pause can find it in any phase, and in one of four the select and the clock change in the same instant. The bench had always
sent all bytes in one go. With single bytes after pauses the core fails, in the simulator and in the same way on the chip. Its program is still proved: it does what the source does, and that is all a proof can say.

**A host that was too slow.** With UART, SWD and USB together, 2 of 110 USB packets were damaged. The chip was right. Our host looked at the USB link too rarely, and a link held only four bytes. The host now looks
more often. With two sheets there was room for more, so a link now holds 16 bytes.

## Work of others that this rests on

- Ken Pettit and Tiny Tapeout: the scripts that connect the power stripes to the memory blocks, used unchanged.
- The authors of the open cores, listed with their licences in [cores/pool.json](../cores/pool.json).
- [PRISM](https://github.com/kdp1965/ihp-um-janestreet-prism) by Ken Pettit is the closest entry to ours, and in two ways it is ahead. It also starts from Verilog: a compiler turns a state machine into a table, and the chip runs
  one state in each clock, next to counters, shifters and a CRC unit. So it is much faster. Its README of December 25 has USB devices and hosts at both speeds and 10 Mbit Ethernet, 29 protocols and functions in all, and more than a
  dozen of its programs have run on an FPGA board against real devices. Nothing of ours has. The difference is what goes in. For PRISM somebody writes a state machine for each protocol, for its own inputs and outputs. Ours takes cores
  that others wrote for no chip in particular, as they are, and each program is proved equal to its source.
- Folding logic in time is old: IBM's Yorktown Simulation Engine, commercial emulators, and Manticore did it for simulation.
- Yosys, SymbiYosys, Bitwuzla, Icarus Verilog, Verilator, cocotb, LibreLane, OpenROAD, KLayout, Magic, and the IHP open PDK.
