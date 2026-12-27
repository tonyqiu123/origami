# Origami: a protocol chip you program in Verilog

Claude Code designed and wrote this project, at tonyqiu123's request.

Status: version 0.3, 2026-12-24. This is a design document. Numbers marked (measured) come from a run listed in
VERIFIED.md. Numbers marked (estimate) do not.

## 1. The idea

Most protocol chips give you a small processor and ask you to write its assembly. Origami runs Verilog.

You take a UART, an I2C target or a USB receiver written as ordinary synchronous Verilog, by you or by
somebody else. The compiler folds that circuit in time: it turns the logic into a short list of
operations, and the chip runs the whole list once for every clock of your design. We call that clock the
*virtual clock*. A design that needs 20 operations runs with a virtual clock of up to 3 MHz on a 60 MHz chip.

Three things follow from this.

1. **Flexibility.** The question "can it do a protocol it was not designed for?" becomes "is there Verilog
   for it that fits?". For most serial protocols there already is.
2. **Exact timing without effort.** The list has no branches. Every operation runs at the same clock after
   every virtual tick, whatever the data is. A pin written in slot 7 changes 7 clocks after slot 0, always.
3. **Every program is proved.** The compiler knows where each register of your design lives on the chip. So
   a SAT solver can check, for all states and all inputs, that one pass of the list computes the same next
   state as one clock of your Verilog. You do not have to trust the compiler, or the AI that wrote it.

### Prior work
Folding logic onto processors is old. IBM's Yorktown Simulation Engine and later commercial emulators did it
for chip verification, and Manticore (EPFL, 2023) does it for fast simulation. Time-multiplexed FPGAs share
the idea. What we have not found is this used as a protocol chip, with pins, clock recovery and a proof for
each program. PRISM, another entry in this competition, also starts from Verilog. It compiles one state
machine, written for its fixed datapath. Origami compiles the state machine and the datapath, so it can
take existing cores.

## 2. Three candidates, and why this one

Scores are 1 to 5 and are our judgement, not measurements.

| Criterion (weight) | A. Bit engines with shared CRC, line coder, clock recovery | B. Patch bay of protocol blocks | C. Folded Verilog |
|---|---|---|---|
| Flexibility (3) | 4: any protocol you can write in its assembly | 3: limited by the blocks we thought of | 5: any synchronous logic that fits |
| Protocols reached (2) | 5: USB and 10BASE-T are natural | 5: fastest of the three | 4: needs care at 10 Mbit/s. We now know that it does not reach that |
| Stands out (3) | 1: at least eight public entries already do this | 4 | 5: not found in about 100 public entries |
| Verification story (2) | 3: programs are tested | 3 | 5: programs are proved against their source |
| Fits the time we have (2) | 5 | 2: many different blocks, hard to route | 4: small regular RTL, large compiler |
| Weighted total (of 60) | 41 | 41 | 56 |

**A** was our starting point. It is a good design. It is also the common one, and several rivals have months of
work and FPGA tests behind theirs. **B** wires programmable timers, coders and shifters together like a
modular synthesiser. It is fast, but a protocol that needs a block we left out cannot be added, which is the
main thing being judged. A small **FPGA fabric** was ruled out on area: at roughly 3,000 square microns
for a 4-input LUT with its routing and configuration latches (estimate), the whole die would hold about 240 LUTs.

C moves the risk out of the silicon and into software. The chip is a few copies of one small unit. The
compiler can keep improving after the layout is frozen, and the proof finds its mistakes. Section 9 says which
step the proof does not cover, and what checks that one.

## 3. Architecture

```
 host SPI -> loader --------+-----------------------+
                            |                       |
                         SRAM 0                  SRAM 1          256 x 64 each
                            |                       |
                         sheet 0 <--- links ---> sheet 1         run 1 word a clock
                            |                       |
                            +-----------+-----------+
                                        |
                               pin owner select -> 8 two-way, 6 out, 5 in
```

### Sheet
A sheet runs one design. It has 24 bytes of state (191 flip-flops, because one bit always reads 1), a 256 word program, and its own virtual clock.
Two sheets run two designs at once and cannot disturb each other. The RTL takes the number of sheets as a setting, one to four; section 6 says why this chip has two.

Each 64 bit word does up to two things in one clock:

- **Bit slot**: any function of three bits, written to one bit. This is control logic.
- **Byte slot**: one 8 bit operation (move, add, subtract, and, or, xor, shift, compare, CRC step), done only if a
  chosen flag is set. This is counters, shift registers and data. `if (tick) count <= count - 1` is one slot.

One bit of the word commits the staged pin outputs, so several pins change on the same clock.

![A virtual clock starts a pass. Each word of the program does one bit operation and one byte operation on 32 bytes](docs/sheet.svg)

### Virtual clock
Each sheet picks its clock source:

| Source | Use | Verilog equivalent |
|---|---|---|
| Free running, 16 bit period with 8 bit fraction | UART, I2C, anything we time | `posedge clk` |
| Free running and pulled into step by edges on a pin | clock recovery for USB, CAN, Manchester | `posedge recovered_clk` |
| One edge of a pin | a core whose clock is a pin | `posedge sck` |
| Every edge of a set of pins | our SPI, JTAG and SWD targets | `@(sck or cs_n)` |

If a tick comes before the last pass is finished, a sticky error flag is set. Only the host clears it.

### Pages
A pass starts at an address held in the state and runs to an end mark. The compiler can make one page for each state of your state
machine and drop the logic that state does not use. The tick itself never depends on the page.

### Links
Each sheet has a byte in and a byte out with valid and ready, connected to the host or to another sheet. This lets a fast sheet
move bits while a slow one handles frames.

### One design over two sheets
A design that needs more slots than one sheet has time for can run on two neighbouring sheets. The compiler splits it, the Verilog does not change.

- **What is shared.** Each sheet can read one byte of its neighbour: byte 23 of one is byte 27 of the other. Those bits are flip-flops, so no path
  runs through two sheets in one clock.
- **In step.** One sheet leads. The other is set to follow: it starts its pass in the same clock. A pass has no branches, and both programs have the same
  length, so word k of one always runs in the same clock as word k of the other.
- **Latency.** What one sheet writes in word k, the other can read from word k + 1. That is the same rule as inside one sheet, so crossing over costs
  no extra clock, only the slot that puts the value into byte 23 if it does not live there already.
- **Wiring.** 8 data wires and 1 start wire in each direction, and in each sheet 3 flip-flops of settings and an 8 bit multiplexer.
- **Proof.** The proof of a program still works. It follows two chains of words side by side instead of one, and compares the end with the same
  Verilog. Nothing in it trusts the split.

### CRC
One byte operation does a CRC or LFSR step over four state bytes with a polynomial held in four more. Any width up to 32, any
polynomial. It costs one slot a bit. The compiler finds such a register in ordinary Verilog by itself, in either shift direction, and works out the polynomial. In our CAN node the
15 bit check sum takes one byte slot a bit.

### How the compiler fills the two slots
Yosys turns the Verilog into registers and logic. The compiler looks at each byte of a register and asks if an operation of the byte unit does what the logic does:
an addition of a constant, a load, a shift, a CRC step. If one does, that byte costs one byte slot. All other logic goes to the bit slot as tables of three inputs.
It searches for an order in which both slots are busy, and a proof follows at the end (section 9).

- **Registers of several bytes.** A counter of 16 bits is two additions, and the second takes the carry of the first. Shift registers work in the same way.
- **Wide comparisons.** `count == 1249` is one comparison for each byte, and all of them write the same flag.
- **Patches.** If an operation is right for most bits of a byte, the bit slot corrects the others.
- **A load hides what came before it.** For `if (a) x <= 0; else x <= x + 1;` the program adds in every pass, and then loads the 0 if `a` is 1. The addition then needs no
  condition, and can stand in a word where the logic for `a` is not ready yet. The step to the next page works in the same way.
- **Both ways.** Comparing in the byte unit is not always shorter than tables. The compiler searches both to the end and keeps the better program.

## 4. Instruction word (version 0.4)

The machine sees one space of 32 bytes. The same space can be read as 256 bits: bit n is bit n mod 8 of byte n div 8.

| Byte | Contents | Written by a program |
|---|---|---|
| 0 | flags 1 to 7. Bit 0 always reads 1 | yes, except bit 0 |
| 1 | page: the word address where the next pass starts | yes |
| 2 to 23 | general state | yes |
| 24 | uio inputs, sampled at the tick | no |
| 25 | bits 0 to 4: ui[3..7] sampled at the tick. Bits 5 and 6: link in has a byte, link out has room, both sampled just before word 0. Bit 7: carry, as it is now | no |
| 26 | the oldest byte in link in, as it is now. Without a meaning if bit 5 of byte 25 is 0 | no |
| 27 | byte 23 of the neighbour sheet, as it is in this clock | no |
| 28 | uio output values, staged | yes |
| 29 | uio output enables, staged | yes |
| 30 | bits 0 to 5: uo[2..7], staged. Bit 6: pop link in. Bit 7: push byte 31 into link out | yes |
| 31 | link out data | yes |

| Bits | Field | Meaning |
|---|---|---|
| 63 | commit | copy the staged pins to the pins this sheet owns |
| 62:55 | table | truth table of the bit slot, indexed by {c, b, a} |
| 54:47, 46:39, 38:31 | a, b, c | bit addresses read |
| 30:23 | d | bit address written |
| 22:19 | op | byte operation |
| 18 | invert | |
| 17:15 | flag | the byte slot runs if (flag xor invert) is 1. Flag 0 is always 1 |
| 14:10, 9:5, 4:0 | Y, A, B | byte addresses |

| Op | Name | Effect |
|---|---|---|
| 0 | mov | Y = B |
| 1 | ldi | Y = 8 bit constant {A[2:0], B} |
| 2, 3 | add, adc | Y = A + B (+ carry), sets carry |
| 4, 5 | sub, sbc | Y = A - B (- borrow), carry is 1 when there is no borrow |
| 6, 7 | addi, adci | Y = A + signed 5 bit constant B (+ carry), sets carry |
| 8, 9, 10 | and, or, xor | Y = A op B |
| 11 | sh | With B[4:3] = 0: Y = A shifted by one. B[0]: 0 right, 1 left. B[2:1] fills with 0, 1, carry, or the bit that falls out. Carry = the bit that falls out |
| 11 | bget | With B[4:3] = 1: flag Y[2:0] = bit k of byte A, where k is the low 3 bits of byte 2 + B[2:0]. Y[3]: use 7 - k. Y[4]: invert the result |
| 11 | bput | With B[4:3] = 2: bit k of byte Y = flag A[2:0], with the same k. A[3]: use 7 - k. A[4]: invert the flag |
| 12 | ceq | flag Y[2:0] = (A == B). Y[3]: and with the old flag. Y[4]: invert the result, after that and |
| 13 | ceqi | the same against an 8 bit constant {flag, B}, always runs |
| 14 | clti | flag Y[2:0] = A < constant {flag, B}, unsigned, always runs. Y[3]: if equal, keep the old flag (for wide compares, low byte first). Y[4] does nothing |
| 15 | crc | one left shift of bytes 4 to 7 (byte 7 is the top), then xor with bytes 8 to 11 if (top bit xor flag B[2:0]) is 1. B[3]: shift only. Carry = old top bit. With flag 0 and invert set, this code means **end of pass** |

Both slots read the state as it was before the word. If both write the same bit, the bit slot wins. There is no other hazard rule.
Every constant form keeps the bit slot free. B[4:3] = 3 of op 11 is reserved and does nothing.

- **Writes that do nothing.** Bytes 24 to 27 and bit 0 of byte 0 keep their value, whichever slot writes to them.
- **Pop and push** happen in the clock of the word that writes the 1, once, and only if bit 5 or bit 6 of byte 25 is 1. Both bits always read as 0, so a word that
  writes other bits of byte 30 does not repeat them. A push takes byte 31 as it is after this word. After a pop, the next word sees the next byte in byte 26.
  A program pops and pushes at most once in a pass, because bits 5 and 6 of byte 25 are not sampled again.
- **The last word** of a pass has no byte operation, but its bit slot and its commit work as in any other word.

`bget` and `bput` were added after compiling started: by a text search of the sources (approximate), 12 of the 30
cores in the pool read a bit of a register by index and 6 write one. Without `bget` a read of one bit in eight takes up to 7 tables.

**Pages without a table.** The next pass starts at the address in byte 1. It is read while the last word but one of
the pass runs, and a change by that word counts. A change by the last word comes too late if the next pass starts at once, so the last word must not change byte 1.
In a pass of one word, that is the only word. So the compiler can store a state machine's state as the address of the code for that state. Going to another state is one constant load.
The address counts from 255 to 0. A program without an end mark never ends, and only `rst_n` stops it.

The set will be tuned by compiling a pool of open-source cores, then frozen with the RTL (section 11).

## 5. Pins and host

| Pins | Use |
|---|---|
| ui[0..2] | host SPI: clock, select, data in |
| uo[0] | host SPI: data out |
| uo[1] | interrupt |
| uio[0..7] | 8 protocol pins, two-way, open drain by driving only the enable |
| ui[3..7] | 5 protocol inputs |
| uo[2..7] | 6 protocol outputs |

Any sheet can read any protocol input. Each output pin has one owner. The ports of the shell name the pins, and `python -m origami pack` can move them when it puts
two programs together.

### The shell
A design for one sheet is a Verilog module with any of these ports, by these names. This is the contract between a protocol and the chip.

```verilog
module my_design (
    input        clk,        // the virtual clock
    input        rst,        // used only to work out the starting state, then tied low
    input  [7:0] uio_in,     // protocol pins, sampled at the tick
    output [7:0] uio_out,    // value to drive
    output [7:0] uio_oe,     // 1 drives the pin, 0 releases it
    input  [4:0] ui_in,      // chip pins ui[3..7]
    output [5:0] uo_out,     // chip pins uo[2..7]
    input  [7:0] in_data,    // bytes from the host or from another sheet
    input        in_valid,
    output       in_ready,   // a byte moves when valid and ready are both 1 at a virtual clock edge
    output [7:0] out_data,   // bytes to the host or to another sheet
    output       out_valid,
    input        out_ready
);
```

An existing core is instantiated unchanged inside such a module. Fixed settings, such as a baud divider, are tied to constants there.

Details that a design may depend on:

- **Starting state.** Registers start at their `initial` value, or at 0 if they have none. Then `rst` is 1 for two clocks and stays 0. If registers on a clock that the design makes itself
  need more clocks to see the reset, it lasts longer, at most 64.
- **Bytes nobody takes.** If `out_valid` is 1 while `out_ready` is 0, no byte moves, as in Verilog. `out_valid` may fall again: that byte is lost.
  On the chip each link holds 16 bytes, so `out_ready` is 0 only while 16 bytes wait for the host or for the other sheet.
- **An empty link.** While `in_valid` is 0, `in_data` has no meaning, as in Verilog. It can be any byte, and each bit of it can be another one in the next clock. A design may load it, if it
  does not use it. If it loads the same bit twice in one clock, for example into two registers, the two are equal in Verilog. So the compiler reads the link once and copies.
  That needs a free byte of state in some cases. If there is none, the program reads the link in two words, and the proof fails. It compares with the first word that reads a bit, so it is stricter than Verilog: it also fails if
  the source loads two registers in different states and never both in one clock.
- **`uio_in` shows the level of the pin**, also while the design drives it, late by two chip clocks.
- **A clock that comes from a pin.** The host can make a pin edge the virtual clock. The shell then uses `clk` as that pin, and the pin
  needs no other name.
- **A clock from the edges of a bus.** The host can also start a pass at every edge, rising or falling, of a set of pins. The shell then samples
  those pins like any others and sees every edge, however slow or irregular the bus is. This is how the SPI, JTAG and SWD targets run: SCK and
  the select are watched for SPI. Two edges must be at least one pass apart. If a second edge comes earlier it is served right after the pass,
  and the late flag is set. Between edges nothing happens, so a byte that a design puts on `out_*` at one edge leaves the chip at the next one.
- **A second clock that is a pin.** It is looked at once in every virtual clock. Its flip-flops act in the first virtual clock that sees the new level, so up to one virtual clock
  later than in the source. The pin must hold each level for at least one virtual clock. `clk` itself can be such a pin, for a design that uses both of its edges. A byte then moves on a link in the virtual clock that
  sees the pin rise, so once in each period of the pin, as in Verilog.
- **A clock that the design makes itself.** Dividers, ripple counters, gated clocks, latches, and asynchronous resets, sets and loads all work, also from a pin. All that one edge of `clk` sets off happens in the
  same virtual clock, in the order in which a Verilog simulator does it: first the registers on `clk`, then the ones whose clock has changed by that, and so on. A register on a
  divided clock sees the registers on `clk` as they are after the edge, and the pins and the link as they were at the edge. If such a value comes through a wire (`assign`, or a port), Verilog leaves open if it is
  already the new one, and a simulator may take the old one. The program always takes the new one. The rules are at the top of
  [origami/clocks.py](origami/clocks.py). Refused are clocks and resets that drive each other in a circle, and loops of logic. A clock made by logic from several registers has no glitches here.
- **Both edges of `clk`, `clk` with a gate, or `clk` as a signal.** The virtual clock is one moment and not a signal with two levels, so this is refused. Give such a core a clock that a register
  makes, `reg half = 0; always @(posedge clk) half <= ~half;`, and make the virtual clock twice as fast. Then both edges are there, exactly.
- **Unknown values.** Where the source says `x`, the program uses 0. The same holds for an index past the end of a vector. Past the end of an array it gets some value,
  and we do not say which. A simulator treats an unknown value in its own way, for example in an `if`, so a design whose
  registers are never set may do something else there. After a division by zero the result has no meaning.
- **`inout` ports.** The shell has a value, an enable and a level for each pin, and a core with an `inout` port has one wire for all three. An `origami_pad` in the shell joins the two, and the core stays as it is
  ([origami/pad.v](origami/pad.v)). The compiler finds the enable in the places where the source says `z`, also behind registers. While the core drives the wire it reads the pin, like everybody else on it.
  If two places of a core drive the wire at once, 0 wins. Two pads cannot share a wire, and a wire inside the core that has two drivers and is no pin is refused. So are pull-ups, drive strengths such as
  `(strong0, highz1)`, the gate `notif0`, and switches such as `tranif1`.

What the pins do, exactly: at virtual clock edge k the design has state S(k) and sees inputs I(k). The pins then show the module's
outputs for S(k) and I(k), a fixed number of chip clocks after the edge and never more than one virtual clock later. This is what a Verilog simulation shows, plus a constant delay.

**Pins in the same pass.** S(k) is the state before edge k, so what edge k changes is seen on the pins one virtual clock later. That is too late for a
design that must answer a clock made by somebody else, such as an SPI target. A program can be compiled so that each pass shows the outputs for S(k + 1) and
I(k) instead, as soon as they are ready. The proof then compares the pins with the source in the state after this clock. We found the need for it with the
bench of our own SPI and JTAG targets: they passed in an ordinary simulator, and on the chip every answer came one bit late.
The rule: a design needs this mode if it answers a clock made by somebody else, or if it makes a clock on its pins and reads the answer only one virtual clock after the edge.
An open I2S receiver is of the second kind.
The same rule holds for the open cores of our table and for those of the hold-out test, where it is in `cores/draw.py`. Our CAN node uses the mode for a reason of its own:
it has one clock in each bit, so a pin that changes one clock later is a whole bit late.

**The same word in every state.** If the host counts on the time from the clock to the pins, as for a CAN node whose bits must all have the same length, the compiler can
make every page show its pins in the same word. For such a design it also looks for an early word, because the rest of the virtual clock is what the pins and the other side have left.

### Pins before a program runs
An output changes only when its owner commits. A commit shows the pin bytes as they are after the same word. From chip reset until the first commit of its program a `uo` pin is therefore 0 and a `uio`
pin is not driven. A line that must rest at 1 from power-up, such as a UART's TXD, looks like a break to the other side during that
time. Put such a line on a `uio` pin with a pull-up, or connect the other side after the program has started.

A `uio` pin that loses its last owner is released, and the next owner does not drive it before its own first commit. So a new program never shows a level that an old one left
there. A `uo` pin has no such state: it keeps the last level until its new owner commits.

### Host port
SPI mode 0, highest bit first, up to 8 MHz. One transfer is a command byte, an address byte and data, all while select is low. The command byte holds the operation in
bits 7 to 4 and the sheet in bits 1 to 0. `origami/host.py` makes all of these transfers.

| Operation | What it does |
|---|---|
| 1 | write the program: 8 bytes a word, highest byte first. The address counts up |
| 2 | run the words that follow at once, on a stopped sheet. This is how the host sets any state byte |
| 3 | write settings. The address counts up |
| 4 | send bytes to the sheet's link in |
| 5 | read operand A of the last word that operation 2 ran. This is how the host reads any state byte |
| 6 | receive bytes from the sheet's link out |
| 7 | read the program back: one byte to skip, then 8 bytes a word |

In each transfer the chip answers with two bytes of its own before the data: first the late flag of each sheet (bits 7 to 4) and whether its link out has data
(bits 3 to 0), then how many bytes wait in link in (bits 7 to 4) and in link out (bits 3 to 0) of the chosen sheet. 15 stands for 15 or 16. `uo[1]` is an interrupt line for links that need the host.

| Setting | Bits | Meaning |
|---|---|---|
| 0 | mode | bit 0 run, 1 free-running clock, 2 a pass at each watched edge, 3 lock the clock to watched edges, 4 rising edges count, 5 falling edges count |
| 1, 2 | period | chip clocks between two passes, less 1 |
| 3 | fraction | 1/256 of a chip clock, added to the period. It must be 0 if the period is set to 65535: the counter has 16 bits, and with the clock that the fraction adds it would start at 0, so the next tick would come at once |
| 4, 13 | lock delay D, 16 bits | after a watched edge the next pass comes D + 1 chip clocks later, and then one period apart again |
| 5 | lock window | an edge counts only if the next pass was at most this many clocks away. 255: always |
| 6, 7 | watched pins | bits 0 to 7: `uio`, bits 8 to 12: `ui[3..7]` |
| 8, 9 | owned pins | the pins this sheet drives. Bits 0 to 7: `uio`, bits 8 to 13: `uo[2..7]` |
| 10 | link source | bit 2: link in takes its bytes from the link out of the sheet in bits 1 to 0, not from the host. If both sheets take from the same link out, a byte leaves it as soon as one of them has room, and goes to each one that has room in that clock. A sheet that is full then misses it |
| 11 | strobes | bit 0 one pass now, bit 1 clear the late flag, bit 2 empty the links |
| 12 | neighbour | bits 1 to 0: the sheet whose byte 23 is read as byte 27. Bit 2: start each pass together with it |
| 16 | interrupt | for the whole chip. Bits 3 to 0: link out of the sheet has data. Bits 7 to 4: link in holds less than 15 bytes |

A pass sees the pins as they were at the clock in which it was started, after the two flip-flops of the synchroniser. An edge and a tick in the same clock make one pass, D + 1
clocks after the edge. So a design with a locked clock never sees the new level of the pin earlier than that. Our I2C controller depends on it: it is how SCL is high for a full clock
after a target has let go of it.

The way from a pin through a pass to another pin is not free. An edge takes 1 to 2 clocks to arrive: a pin that is new at a rising edge of the chip clock starts its pass one clock
later. Word k of a pass shows its pins 3 + k clocks after the tick. For the I2C controller at 100 kHz that is up to 34 clocks, and SCL ran at 94.1 kHz until the host took them off the lock delay. The delay is the same in every pass, because a pass has no branches, so
`origami/host.py` can work it out from the program file.

**Passes and ticks**

- Setting the run bit starts a free-running clock with a pass at once. The next one comes a period later.
- A tick in the middle of a pass waits for the end of it, whatever made the tick, and sets the late flag. Only one waits: a second one is lost. So a period shorter
  than the pass gives one pass right after the other, with the late flag set. A pass of n words fits a period of n clocks or more, which is a setting of n - 1.
- Clearing the run bit lets the pass that has begun run to its end, and also one that waits. That takes at most 520 clocks, and normally one pass.
- Bits 1 and 2 of the mode add up: a pass at each tick of the free-running clock and one at each watched edge. Bit 3 moves the free-running clock, so it does nothing without bit 1.
  With all three, an edge starts a pass at once, and the free-running clock goes on D + 1 clocks after the edge. Bits 4 and 5 hold for bits 2 and 3 alike.
- The strobe for one pass is a tick too, also while the sheet runs. If two or three of them, a tick of the free-running clock, an edge and the strobe, fall in the same clock, they make one pass.
- The fractions of a clock are added up, and an edge that moves the clock does not clear their sum. A tick that gives way to an edge in the same clock still adds its fraction. The sum is 0
  when the run bit is set.
- A sheet that follows its neighbour (setting 12, bit 2) needs no clock of its own. Its own ticks, and the strobe for one pass, do nothing and are not kept. Its run bit does not
  stop it: it follows with mode 0 too. To stop it, stop the neighbour or clear setting 12. Set its mode to 1 while it runs, so that operation 5 keeps its value.
- If a tick is late in the very clock in which the host clears the late flag, the flag stays set.

**Transfers**

- After `rst_n` every setting is 0, and the program memory keeps its words. Of a setting with two bytes, the lower number is the low byte.
- Select falls at least 3 chip clocks before the first rising edge of the clock, rises at least 2 after the last one, and stays high for at least 4. Data in must not change
  within one chip clock of a rising edge.
- If select rises early, the part of a word, a setting or a byte that has arrived is thrown away. What was complete has been done.
- Operation 6 takes a byte out of the link at the first rising edge of that byte. A transfer that ends in the middle of a byte loses it, one that ends between two bytes loses nothing.
  An empty link gives bytes without a meaning, so the host looks at the number in the second answer byte first and reads no more than that.
  If it does read more, a byte that comes at that moment can be taken from the link without being shown.
- A byte that is sent to a full link is lost, and taking from an empty one changes nothing.
- **Stop a sheet before operations 1, 2 and 7.** The memory has one port, and a pass goes first. A word that is written during a pass ends up at the address that the pass reads just then,
  so the program is broken and has to be loaded again. A word that is read during a pass can be a wrong one, and the pass is not disturbed. Operation 2 is lost during a pass, and
  works between two passes. Operation 5 does not follow a running sheet: it gives the value from before the start.
- Operation 2 runs a word with the inputs that the last pass sampled, or 0 after `rst_n`. Bytes 26 and 27 and the carry are as they are now. An end mark ends nothing there.
- If two sheets own the same pin, the last commit counts, and in the same clock that of the higher sheet. If nobody owns it, a `uio` pin is released and a `uo` pin keeps its level.
- Bits 3 and 2 of the command byte are ignored. Sheets that the chip does not have, operations 0 and 8 to 15, and settings 14, 15 and from 17 on do nothing, and their
  answers have no meaning. Settings 10 and 12 may only name a sheet that the chip has. Setting 16 is the same for every sheet number.

A program file lists where each register of the Verilog lives, so the host can stop a sheet and print them by name.

One clock, 60 MHz from the board. All state is reset by `rst_n`, except the program memory. The reset needs no clock: as soon as `rst_n` falls, the `uo` pins are 0, the interrupt too, and no `uio` pin is driven. It ends at the second clock edge after
`rst_n` rises. A deselected chip loses its program, so loading takes one command list of about 2 KB for each sheet.

## 6. Area

Die: 1724.16 x 710.64 um, 1,225,245 um2 (from the official 8x4 tile file). The part of it that the layout tool may use is 1,208,173 um2.

Measured by synthesis with the real cell library, before placement:

| Part of the one-sheet chip | um2 |
|---|---|
| Sheet: execute step | 35,982 |
| Sheet: state, clock, control | 26,869 |
| Sheet: link buffers, two | 6,404 |
| Pin owner select for one sheet | 5,850 |
| Host SPI, loader, configuration | 9,943 |
| Top level, synchronisers | 4,267 |
| **All logic, first version** | **88,959** |
| **All logic, with the neighbour byte and without the hold multiplexers** | **84,076** |
| SRAM 256 x 64 macro, for each sheet | 93,181 |

The rows above the totals are from the first version, each part synthesised with its borders kept, so they add up to a little more than the total. The first estimate was wrong: it had 53,176 um2 for a sheet without links, and the sheet
measured 62,851 um2.

**Four sheets do not fit.** The plan was four. The layout run failed:

| Sheets | Wiring used, of all there is | Metal2 | Metal3 | Result |
|---|---|---|---|---|
| 1 | 11.28% | | | routed, 0 violations, precheck passes |
| 2 | 30.61% to 34.67% | | | routed, 0 violations, precheck and gate-level test pass |
| 3 | 49.64% to 55.39% | | | 753 to 5,543 places with more wires than room. Of thirteen runs one drew all wires, and it broke the hold time twice. Four failed before the wires were drawn. Eight were left with 7 or more wiring faults that did not go away |
| 4 | 92.21% | 93.93% | 109.64% | routing failed, 40,090 places with more wires than room |

The cells of four sheets take about 403,000 um2 and the memories 372,722 um2. By area that is 64% of the core, which looks possible. What runs out is the
wiring: signals have only Metal2, Metal3 and Metal4 here. Three sheets fail for the same reason, only later: the router gets down to a few faults and then moves them around. We think the reason is that every bit of the state goes to wide multiplexers in the execute
step, but we have not measured that. Our mistake was to judge the fit by area alone.

The short in the two-sheet layout was ours too. The right column of memories ended 11.28 um before the edge of the core, and the power grid put
stripes 0.26 um wide into that gap, with vias of 2.1 um that touched both supplies. The column now ends at the core edge. `power_shorts.py` reads
every power shape of a layout and stops the run if a VPWR shape touches a VGND shape.

## 7. Speed

At 60 MHz a clock is 16.7 ns. SRAM clock to output is 5.2 ns at the slow corner (PDK timing file). It goes straight into a
register, so the program memory is not on the critical path. With no branches there is nothing to predict or flush.
The execute step of the prototype
is 4.6 ns at the slow corner before wires (measured), so there is room for wires and clock skew.

Before the compiler existed, a script guessed the slots of real cores from Yosys netlists. The guesses are kept here next to what the compiler reached, because they decided the design:

| Core, unchanged | Slots, guessed | Slots, measured | Clock at 60 MHz, measured | What that allows |
|---|---|---|---|---|
| UART transmit and receive (alexforencich) | 57 | 25 | 2.4 MHz | 115,200 baud at its 8 samples a bit, and twice that |
| SPI controller (nandland) | 27 | 20 | 3.0 MHz | 500 kHz SPI clock |
| I2C target (alexforencich) | 78 | 30, with pages | 2.0 MHz | 100 kHz bus |
| I2C controller (alexforencich) | 123 | 140 | 0.43 MHz | 40 kHz bus. We wrote our own for 100 and 400 kHz |

The guesses assumed that logic can move freely between the two slots, and they ignored scheduling and pages. They were wrong in both directions, and the first compiler needed 207 slots for the last one.

We tried 22 open-source modules. By size alone 19 fit one sheet and 2 do not: one has a memory and 236 flip-flops, one needs 354 slots. The
last uses a vendor output pad and did not synthesise. Of the 19, 16 have one clock and one edge. The other 3 use both clock edges or
two clocks. The rules for such clocks are in section 5.

Two lessons for the instruction set: most of the work is comparing small fields with constants, and larger state machines spend most
slots on states they are not in. The first needs a cheap compare. The second is what pages are for.

## 8. Protocols

| Protocol | Role | Source of the Verilog | Speed |
|---|---|---|---|
| UART | both directions | eight open cores, unchanged | 9,600 and 115,200 baud |
| I2C | target | open core, unchanged | 100 kHz |
| I2C | controller | open core, unchanged, and ours | 40 kHz, and 100 and 400 kHz |
| SPI | controller | open cores, unchanged | 500 kHz clock |
| SPI | target | open core, unchanged, on two sheets, and ours | 250 kHz clock, and 1 MHz in modes 0 to 3 |
| JTAG | target | open core, unchanged, and ours | 125 and 500 kHz clock |
| SWD | target | ours | 1 MHz clock |
| CAN 2.0 | node: receives, acknowledges, sends, takes part in arbitration, standard and extended | ours. The host counts the errors | 500 kbit/s |
| Low-speed USB | receiver, not a device: it listens and hands over every packet | ours. The host checks PID and check sums | 1.5 Mbit/s |
| I2S | transmit, and receive | open cores, unchanged | 8,000 samples a second, stereo, 8 bit |
| Differential Manchester | transmit, and receive | open cores, unchanged | 62.5 kbit/s |
| 1-Wire | controller | open core, unchanged, on two sheets | normal speed |
| PS/2 | host, receive only | open core, unchanged | normal speed |
| MDIO | controller | open core, unchanged | 250 kHz clock |
| TM1637 | display controller | open core, unchanged | 1.3 kHz clock |
| WS2812 | driver for one LED | open core, unchanged, on two sheets | 750 kbit/s |
| NEC infrared | sender, with its carrier | open core, unchanged | 38 kHz carrier |
| Servo PWM | sender | open core, unchanged | 0 to 2,040 us every 20 ms |
| Quadrature | decoder | open core, unchanged | 1 million steps a second |

Section 12 has the measured numbers for each of them, and says which are proved and which have run on the chip's RTL.

**Left out.** 10BASE-T has 6 chip clocks a bit, too few for a useful receiver. An open CAN controller needs 490 flip-flops and memory, more than two sheets have, so we wrote a small one.
Open cores for USB and S/PDIF look at the wire 12 to 60 million times a second, which leaves 1 to 5 slots for a pass. The open SWD target that we found has 515 flip-flops, so SWD is ours too. A USB device needs an answer within a
few bit times, and that has not been built.

**Whose cores.** Most of the Verilog is other people's, unchanged, and is listed in `cores/pool.json`. Where no open core fits, there are small cores of our
own in `cores/own/`. They are ordinary Verilog and pass the same bench in a normal simulator. Every table in this project says which are ours.

**The hold-out test.** Every core so far was known while the chip was designed, so none of them shows that it can do what it was not designed for. After the RTL and the
compiler are frozen, five open cores of five protocols that we have not tried are drawn with a public random number, from cores that we have not opened. The rules are in
`cores/draw.py`. They were committed before anybody opened a core of these protocols, and they say what we had seen of them by then. Each core is compiled, proved and run once, with the same steps for all.
One case is not in that file: if the port `clk` of a drawn core is a clock that comes from the other side, the virtual clock is four times that clock, so that each level lasts two virtual clocks. All five results go into the README, the failures with their reason.
The RTL does not change afterwards.

### What it cannot do
- A path from pin to pin faster than one pass. A second clock from a pin is looked at once in every virtual clock, so it has to be slow (section 5).
- More than 191 bits of state or 256 words in one sheet, or twice that in a pair. Larger designs must be split by hand over links. Of the 191, 8 are the address of the next pass,
  so a sheet has room for 183 bits of a design and a pair for 366. A register that drives a pin can live in the bit of that pin (bytes 28 to 30), and does not count.
- Full-speed USB (12 Mbit/s): five chip clocks a bit is too few.
- A target on a bus answers a clock edge after the synchroniser and the first slots of its pass, and its pass must end before the next edge. That limits
  the speed of the bus.

## 9. Verification

The claim to prove is: **what the pins do is what the Verilog says.** It is split in five, and each link has its own check.

| Step | Statement | Method |
|---|---|---|
| 0 | The netlist that the compiler and the proof start from does what the source does | two checks. A second front end for Verilog, slang, reads each core, and both circuits are proved equal, for every state and input (`test/compiler/reader.py`). And the source is simulated next to the netlist with random inputs (`test/compiler/source.py`), which also covers the steps that both readers share. That one is a test, not a proof |
| 1 | One pass of the program equals one clock of that netlist, for every state and input | SAT, for every program, run by the compiler itself |
| 2 | The sheet RTL does what the instruction set says, for every word and every state | SymbiYosys, plus an executable Python model run in lockstep on random programs |
| 3 | When a slot runs does not depend on data: word k of a page runs k + 2 clocks after the tick, and a page copies the pins in one known word | the first half: SymbiYosys, for every program, state and input (`formal/sheet_fetch.sv`, claim 1). The second half: part of the proof of step 1 |
| 4 | The gates of the finished layout equal the RTL | proof for the whole chip, every state and input, from reset on (`formal/netlist.py`, a job after each layout). Also gate-level simulation in the Tiny Tapeout flow |

"Every input" in step 1 has one exception. While `in_valid` is 0 a link promises no byte, and the program may see another one in every word. The source then gets the byte that the program saw, bit
by bit, in the first word that reads it. A program for which that is not enough is rejected.

One test goes over all the steps at once: a program runs on the chip's RTL next to its own Verilog source in a simulator, with random pins and bytes (`test/pool/twin.py`). A core whose clock is a pin is left out.

Then checks that share nothing with the design:
- The test benches that come with the open cores, run against the chip instead of the core.
- Device models by others (cocotbext-uart, cocotbext-i2c, cocotbext-axi) in those benches, and protocol checkers and device models by a second Claude Code agent, from the protocol
  standards and this document only.
- Planted bugs in the compiler, the model and the RTL. Every one must be caught, and we list which check caught it.

Step 1 matters most for how this was built. An AI wrote the compiler, and compilers have bugs. The proof means a bug costs us a
failed build, not a wrong chip.

**What the proof missed.** Step 0 was added after a fault. The compiler and the proof share the step that turns Verilog into a netlist. That step treated a clock made by the
design one virtual clock too late, so the proof of an open I2S receiver was right about the wrong circuit. Its bench on the chip showed it: every byte was two bits off. One bit
came from this, the other from pins shown one virtual clock late (section 5). The step is corrected, and the simulation of step 0 must reject the old version on every push. The proof with a second reader came later. It would not have
seen this fault, because both readers go through that step. A design whose flip-flops are all on the rising edge of `clk` does not go through that step. Of the 40 open
cores in our table six go through it, and of the programs that we keep only the one of an open JTAG target, whose clock is a pin. Later the simulation found the same kind of fault in the other way: for a latch that follows `clk`,
and we found one more by reading, for a reset that a pin can end between two clocks. [VERIFIED.md](VERIFIED.md) has both. No program that we keep was wrong.

**How AI is used.** Claude Code designed and wrote this project, at tonyqiu123's request. The write-up says so in its first section.

## 10. Risks

| Risk | What we do |
|---|---|
| The compiler makes programs that are too slow | First version maps everything to single bits, so it is always correct. Then improve it on a fixed pool of cores. Pages are the big lever |
| Routing around wide SRAMs, with all chip pins at the top left | Happened: four sheets do not route (section 6). The sheet count was cut |
| SRAM power on this process is unproven in silicon | Follow the official example, check layout-versus-schematic, the IR-drop report, and every power shape against every other (`power_shorts.py`) |
| A target answers too late for its bus | Happened, and only a bench on the chip showed it. Programs for targets now tick on the bus and answer in the same pass (section 5) |
| Seen as a slow FPGA | Show area for each LUT equivalent, and show cores running unchanged |
| Local compute is limited | Run synthesis, fuzzing and proofs on GitHub Actions once the repository is public |

## 11. Plan

| Date | Goal |
|---|---|
| Dec 26 | One open UART core, unchanged: compiled, proved, and passing its own test bench on the RTL. One sheet through layout and precheck on GitHub Actions |
| Dec 27 | **Go or no-go** in section 12, with measured slot counts for UART, SPI and I2C |
| Dec 28 to Jan 2 | CAN on the chip. More open cores compiled, instruction set tuned. Faults planted in every check. Loader and examples for a real board |
| Jan 3 to 4 | RTL and compiler frozen. Hold-out test drawn and run |
| Jan 5 to 6 | Final layout, gate-level tests, equivalence, planted bugs |
| Jan 7 to 8 | Write-up, datasheet, examples. **Submittable** |
| Jan 9 to 17 | Faster programs, more cores, a second reader for the write-up |

Two authors work apart. One writes the RTL, the model and the compiler. The other writes the protocol checkers, the device models and the
pool of open cores, from this document and the protocol standards only. Neither edits the other's files. A disagreement is written down in
`checkers/DISPUTES.md` and settled from the standard.

## 12. Go or no-go, with measured slot counts

The question was: does real protocol Verilog run on this chip at the speed its protocol needs, with a proof for each program?

A slot is one program word, and one word runs in each clock of the 60 MHz chip. "Allowed" is 60 MHz divided by the virtual clock that the core
needs. "On the chip" means that the compiled program passed its protocol bench on the chip's RTL. All numbers are measured, see VERIFIED.md.

| Protocol and role | Core | Sheets | Slots, longest pass | Allowed | Words in all | On the chip |
|---|---|---|---|---|---|---|
| UART, both directions, 115,200 baud | alexforencich, unchanged | 1 | 25 | 65 | 25 | passes |
| I2C target, 100 kHz | alexforencich, unchanged, 8 pages | 1 | 30 | 50 | 203 | passes |
| I2C controller, 40 kHz | alexforencich, unchanged | 1 | 140 | 150 | 140 | passes |
| I2C controller, 100 kHz | **ours** | 1 | 59 | 150 | 59 | passes, 100.0 kHz |
| I2C controller, 400 kHz | **ours**, 6 pages | 1 | 25 | 50 | 97 | passes, 400.0 kHz |
| SPI controller, 500 kHz clock | nandland, unchanged | 1 | 20 | 30 | 20 | passes |
| SPI target with registers, 250 kHz clock | opensatellite, unchanged | 2 | 27 | 30 | 54 | passes |
| SPI target, 1 MHz clock, modes 0 to 3 | **ours** | 1 | 19 | 25 | 19 | passes in all four modes |
| JTAG target, 125 kHz clock | ChrisPVille, unchanged | 1 | 84 | 120 | 84 | passes |
| JTAG target, 500 kHz clock | **ours** | 1 | 45 | 50 | 45 | passes |
| SWD target, 1 MHz clock | **ours**, 7 pages | 1 | 25 | 60 | 124 | passes, also at 500 kHz |
| CAN 2.0 node, 500 kbit/s, and 125 | **ours**, 4 pages | 1 | 82 | 120 | 169 | passes, 599 frames, with injected errors, arbitration and senders 0.5 % off |
| Low-speed USB receiver, 1.5 Mbit/s | **ours**, 4 pages | 1 | 21 | 40 | 51 | passes, 3012 packets |
| I2S transmit | matejgomboc, unchanged | 1 | 15 | 30 | 15 | passes |
| I2S receive | matejgomboc, unchanged | 1 | 10 | 234 | 10 | passes |
| 1-Wire controller | sockit_owm, unchanged | 2 | 43 | 60 | 86 | passes |
| PS/2 host, receive | jku, unchanged | 1 | 11 | 60 | 11 | passes |
| MDIO controller, 250 kHz clock | alexforencich, unchanged | 1 | 51 | 60 | 51 | passes |
| TM1637 display controller | alangarf, unchanged, 15 pages | 1 | 20 | 60 | 104 | passes |
| WS2812 LED driver, 750 kbit/s | splinedrive, unchanged, 5 pages | 2 | 10 | 10 | 84 | passes |
| NEC infrared sender | matthewpoh, unchanged, 7 pages | 1 | 24 | 30 | 152 | passes |
| Differential Manchester, encoder | alxlcv, unchanged | 1 | 5 | 60 | 5 | passes |
| Differential Manchester, decoder | alxlcv, unchanged | 1 | 14 | 60 | 14 | passes |
| Quadrature decoder | swaathir0105, unchanged | 1 | 10 | 60 | 10 | passes |
| Servo PWM | GhlHub, unchanged | 1 | 16 | 60 | 16 | passes |

All of them are proved. Of 40 open cores that went through the same fixed steps, 30 fit and are proved, and 27 of these pass on the chip. VERIFIED.md has a row for each of the 40.

**What a second sheet buys.** The same Verilog, spread over two sheets that run in step. In [the search](https://github.com/tonyqiu123/origami/actions/runs/51996631788) five of the 40 open cores fitted only that way. The shortest programs:

| Core | One sheet | Two sheets | Allowed |
|---|---|---|---|
| 1-Wire controller (sockit_owm) | 74, pages | 43 | 60 |
| CAN bit timing (wangxuan), pages | 51 | 38 | 48 |
| SPI target with registers (opensatellite) | 37, pages | 28 | 30 |
| SPI target (nandland). It fails its bench, here and in a simulator | 32, pages | 20 | 30 |
| WS2812 driver (splinedrive), pages | 12 | 10 | 10 |

- **Wiring cost.** 9 wires each way, and 3 flip-flops and an 8 bit multiplexer in each sheet. In synthesis and in the layout it is too small to see.
- **Latency.** What one sheet writes in word k, the other reads from word k + 1. That is the rule inside one sheet too.
- **The proof still works.** It follows two chains of words side by side. Of 40 random one-bit faults in a pair it rejected 20, and the other 20 do no harm.

**What is tight, and what does not work.**

- The open I2C controller uses 140 slots of 150, the WS2812 driver 10 of 10. The kept files are proved on every push without the compiler, so a change in the compiler
  cannot make them longer.
- 3 open cores fit and are proved, and fail their bench on the chip because they fail it in an ordinary simulator too: a UART that samples at the end of a bit, an SPI controller that moves select and clock at
  once after a pause, and an SPI target that sends its first bit twice. We do not count them.
- An open CAN controller has more state than two sheets hold, and none of the open cores that need a clock of 10 MHz or more fits.
- Our CAN node does not reach 1 Mbit/s: a bit has 60 slots there, and it needs 79. It leaves the counting of errors to the host, and sends no overload frames.
- USB is a receiver. It hands every packet of a bus to the host, and it is not a device.
- Ethernet is dropped: six chip clocks a bit are too few for a receiver.
- Three sheets do not fit the die with room to spare, and four do not fit at all (section 6).

**Decision: go, with two sheets.** The conditions were a passing layout with the final number of sheets, and at least six protocols proved with their slots in one table.

- The layout of the two-sheet chip passes all four jobs of the Tiny Tapeout flow: layout, precheck, gate-level test and viewer ([run](https://github.com/tonyqiu123/origami/actions/runs/51752675784)). At the same commit all 55 proof jobs pass ([run](https://github.com/tonyqiu123/origami/actions/runs/51752675904)).
- On Dec 25 ten protocols were proved and passed on the chip's RTL: UART, I2C, SPI, JTAG, SWD, USB (receive), PS/2 (receive), 1-Wire, I2S and CAN. The table above is from later, with more cores and a better compiler.
- We tried three sheets thirteen times. One layout drew all wires, and that one broke the hold time (section 6). We want a layout that comes out right every time, so the chip has two.
