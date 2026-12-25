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
| Protocols reached (2) | 5: USB and 10BASE-T are natural | 5: fastest of the three | 4: needs care at 10 Mbit/s |
| Stands out (3) | 1: at least eight public entries already do this | 4 | 5: not found in about 100 public entries |
| Verification story (2) | 3: programs are tested | 3 | 5: programs are proved against their source |
| Fits the time we have (2) | 5 | 2: many different blocks, hard to route | 4: small regular RTL, large compiler |
| Weighted total (of 60) | 41 | 41 | 56 |

**A** was our starting point. It is a good design. It is also the common one, and several rivals have months of
work and FPGA tests behind theirs. **B** wires programmable timers, coders and shifters together like a
modular synthesiser. It is fast, but a protocol that needs a block we left out cannot be added, which is the
main thing being judged. A small **FPGA fabric** was ruled out on area: at roughly 3,000 square microns
for a 4-input LUT with its routing and configuration latches (estimate), the whole die would hold about 240 LUTs.

C moves the risk out of the silicon and into software. The chip is four copies of one small unit. The
compiler can keep improving after the layout is frozen, and a compiler mistake cannot pass silently because the
proof fails.

## 3. Architecture

```
 host SPI -> loader --------+-----------+-----------+-----------+
                            |           |           |           |
                         SRAM 0      SRAM 1      SRAM 2      SRAM 3      256 x 64 each
                            |           |           |           |
                         sheet 0     sheet 1     sheet 2     sheet 3     run 1 word a clock
                            |  \________|_links_____|___________|
                            +-----------+-----------+-----------+
                                             |
                                    pin owner select -> 8 two-way, 6 out, 5 in
```

### Sheet
A sheet runs one design. It has 24 bytes of state (192 flip-flops), a 256 word program, and its own virtual clock.
Four sheets run four designs at once and cannot disturb each other.

Each 64 bit word does up to two things in one clock:

- **Bit slot**: any function of three bits, written to one bit. This is control logic.
- **Byte slot**: one 8 bit operation (move, add, subtract, and, or, xor, shift, compare, CRC step), done only if a
  chosen flag is set. This is counters, shift registers and data. `if (tick) count <= count - 1` is one slot.

One bit of the word commits the staged pin outputs, so several pins change on the same clock.

### Virtual clock
Each sheet picks its clock source:

| Source | Use | Verilog equivalent |
|---|---|---|
| Free running, 16 bit period with 8 bit fraction | UART, I2C, anything we time | `posedge clk` |
| Free running and pulled into step by edges on a pin | clock recovery for USB, CAN, Manchester | `posedge recovered_clk` |
| An edge of a pin | SPI target, JTAG target | `posedge sck` |

If a tick comes before the last pass is finished, a sticky error flag is set. It is never hidden.

### Pages
A pass starts at an address held in the state and runs to an end mark. The compiler can make one page for each state of your state
machine and drop the logic that state does not use. The tick itself never depends on the page.

### Links
Each sheet has a byte in and a byte out with valid and ready, connected to the host or to another sheet. This lets a fast sheet
move bits while a slow one handles frames.

### CRC
One byte operation does a CRC or LFSR step over four state bytes with a polynomial held in four more. Any width up to 32, any
polynomial. It costs one slot a bit.

## 4. Instruction word (version 0.3)

The machine sees one space of 32 bytes. The same space can be read as 256 bits: bit n is bit n mod 8 of byte n div 8.

| Byte | Contents | Written by a program |
|---|---|---|
| 0 | flags 1 to 7. Bit 0 always reads 1 | yes, except bit 0 |
| 1 | page: the word address where the next pass starts | yes |
| 2 to 23 | general state | yes |
| 24 | uio inputs, sampled at the tick | no |
| 25 | bits 0 to 4: ui[3..7] sampled at the tick. Bit 5: link in valid. Bit 6: link out ready. Bit 7: carry | no |
| 26 | link in data | no |
| 27 | uio inputs, live | no |
| 28 | uio output values, staged | yes |
| 29 | uio output enables, staged | yes |
| 30 | bits 0 to 5: uo[2..7], staged. Bit 6: pop link in. Bit 7: push link out | yes |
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
| 12 | ceq | flag Y[2:0] = (A == B). Y[3]: and with the old flag. Y[4]: invert the result |
| 13 | ceqi | the same against an 8 bit constant {flag, B}, always runs |
| 14 | clti | flag Y[2:0] = A < constant {flag, B}, unsigned, always runs. Y[3]: if equal, keep the old flag (for wide compares, low byte first) |
| 15 | crc | one left shift of bytes 4 to 7 (byte 7 is the top), then xor with bytes 8 to 11 if (top bit xor flag B[2:0]) is 1. B[3]: shift only. Carry = old top bit. With flag 0 and invert set, this code means **end of pass** |

Both slots read the state as it was before the word. If both write the same bit, the bit slot wins. There is no other hazard rule.
Every constant form keeps the bit slot free. B[4:3] = 3 of op 11 is reserved and does nothing.

`bget` and `bput` were added after compiling started: by a text search of the sources (approximate), 12 of the 30
cores in the pool read a bit of a register by index and 6 write one. Without `bget` a read of one bit in eight takes up to 7 tables.

**Pages without a table.** The next pass starts at the address in byte 1. It is read while the last word but one of
the pass runs, so the last word must not change byte 1. So the compiler can store a state machine's state as the
address of the code for that state. Going to another state is one constant load.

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

Any sheet can read any protocol input. Each output pin has one owner. Pin names are set in a small constraints file, as for an FPGA.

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

- **Starting state.** Registers start at their `initial` value, or at 0 if they have none. Then `rst` is 1 for two clocks and stays 0.
- **Bytes nobody takes.** If `out_valid` is 1 while `out_ready` is 0, no byte moves, as in Verilog. `out_valid` may fall again: that byte is lost.
- **`uio_in` shows the level of the pin**, also while the design drives it, late by two chip clocks.
- **A clock that comes from a pin.** The host can make a pin edge the virtual clock. The shell then uses `clk` as that pin, and the pin
  needs no other name. A design that must notice something while that pin is still, such as an SPI target at the end of select, uses a
  free-running clock and samples the pin.
- **Unknown values.** Where the source says `x`, the program uses 0.
- **`inout` ports** are not supported. The shell has a value and an enable for each pin.

What the pins do, exactly: at virtual clock edge k the design has state S(k) and sees inputs I(k). The pins then show the module's
outputs for S(k) and I(k), a fixed number of chip clocks after the edge and never more than one virtual clock later. This is what a Verilog simulation shows, plus a constant delay.

### Pins before a program runs
An output changes only when its owner commits. From chip reset until the first commit of its program a `uo` pin is therefore 0 and a `uio`
pin is not driven. A line that must rest at 1 from power-up, such as a UART's TXD, looks like a break to the other side during that
time. Put such a line on a `uio` pin with a pull-up, or connect the other side after the program has started.

### Host
Host commands: load a program, set the clock source, start, stop, step one virtual clock, read or write any state byte, move
link data. The compiler writes a symbol file, so the host can stop a sheet and print the registers of your Verilog by name.

One clock, 60 MHz from the board. Inputs pass two flip-flops. All state is reset by `rst_n`. A deselected chip loses its program,
so loading takes one command list of about 8 KB.

## 6. Area budget

Die: 1724.16 x 710.64 um, 1,225,245 um2 (from the official 8x4 tile file).

| Block | Each, um2 | Count | Total, um2 | Basis |
|---|---|---|---|---|
| SRAM 256 x 64 macro (784.48 x 118.78 um) | 93,181 | 4 | 372,722 | PDK size |
| Sheet, without links | 53,176 | 4 | 212,705 | measured, prototype RTL |
| Link buffers | 4,000 | 4 | 16,000 | estimate |
| Host SPI, loader, configuration | 20,000 | 1 | 20,000 | estimate |
| Pin owner select and synchronisers | 8,000 | 1 | 8,000 | estimate |
| Clock tree, hold and routing buffers, 25% of logic | | | 64,176 | estimate |
| **Total** | | | **693,603** | **57% of the die** |

Outside the macros the logic fills about 38% of the free area (estimate), against the usual target of 60%. The spare area is there to close timing first. If
it is still free after the first full layout, the next use is a small data memory for USB descriptors and frames.

## 7. Speed

At 60 MHz a clock is 16.7 ns. SRAM clock to output is 5.2 ns at the slow corner (PDK timing file). It goes straight into a
register, so the program memory is not on the critical path. With no branches there is nothing to predict or flush.
The execute step of the prototype
is 4.6 ns at the slow corner before wires (measured), so there is room for wires and clock skew.

Slots needed by real cores, from a counting script of Yosys netlists. It assumes logic can move freely between the two
slots, and it ignores scheduling and pages. So the slot counts are estimates of what the compiler should reach. Flip-flop counts are from Yosys.

| Core, unchanged | Flip-flops | Slots | Virtual clock at 60 MHz | What that allows |
|---|---|---|---|---|
| UART transmit and receive (alexforencich) | 79 | 57 | 1.05 MHz | 115,200 baud at its 8 samples a bit |
| UART receive (urish) | 30 | 17 | 3.53 MHz | |
| SPI controller (nandland) | 37 | 27 | 2.22 MHz | |
| I2C target (alexforencich) | 53 | 78 | 0.77 MHz | under 8 samples a bit at 100 kHz, so it needs pages or a shorter input filter |
| I2C controller (alexforencich) | 71 | 123 | 0.49 MHz | |
| Manchester decoder (vishrutsharma777) | 5 | 5 | 12.00 MHz | |
| Our low-speed USB receiver, one clock a bit | 45 | 25 | needs 1.5 MHz, 40 slots | fits with 15 slots spare |
| Our 10BASE-T transmit bit pump | 16 | 6 | needs 10 MHz, 6 slots | fits with nothing spare |

We tried 22 open-source modules. By size alone 19 fit one sheet and 2 do not: one has a memory and 236 flip-flops, one needs 354 slots. The
last uses a vendor output pad and did not synthesise. Of the 19, 16 have one clock and one edge. The other 3 use both clock edges or
two clocks. Yosys can turn such clocks into data, at the cost of a virtual clock about 4 times faster than the design's own. That is the
second step for the compiler.

Two lessons for the instruction set: most of the work is comparing small fields with constants, and larger state machines spend most
slots on states they are not in. The first needs a cheap compare. The second is what pages are for.

## 8. Protocols

| Protocol | Source of the Verilog | Role | Target speed |
|---|---|---|---|
| UART | existing open cores, unchanged, and Jane Street's own MIT-licensed Hardcaml UART | both | 115,200 baud and up |
| SPI | existing cores, and ours | controller and target, modes 0 to 3 | 1 MHz target role, up to 15 MHz controller |
| I2C | existing cores, and ours for the faster speed | controller and target | 100 kHz existing (with pages), 400 kHz ours |
| Low-speed USB | ours: clock recovery, NRZI, bit stuffing, CRC5 and CRC16, handshakes on chip | device | 1.5 Mbit/s |
| 10BASE-T | ours: Manchester, preamble, CRC-32 on chip, two sheets for each direction | transmit, then receive | 10 Mbit/s |
| CAN | ours, plus an existing core if it fits | receive with acknowledge, transmit | 500 kbit/s |
| JTAG, SWD, PS/2, 1-Wire, WS2812, I2S | existing cores first | as found | normal speeds |

Order of work: UART, SPI, I2C, then USB, then Ethernet. The rest follow because they need no chip work.

**The flexibility test.** After the RTL is frozen we fix a public pool of open-source protocol cores and compile all of them. We
report how many fit, how many do not, and why. A few are then drawn with a public random number and run end to end.

### What it cannot do
- Latches, or asynchronous paths from pin to pin. Several clocks in one module only at low speed (section 7).
- More than 192 bits of state or 256 words in one sheet. Larger designs must be split by hand over links.
- Full-speed USB (12 Mbit/s): five chip clocks a bit is too few.
- An SPI target answers a clock edge after the synchroniser and its own slots, which limits its bus speed.

## 9. Verification

The claim to prove is: **what the pins do is what the Verilog says.** It is split in four, and each link has its own check.

| Step | Statement | Method |
|---|---|---|
| 1 | One pass of the program equals one clock of the source, for every state and input | SAT, for every program, run by the compiler itself |
| 2 | The sheet RTL does what the instruction set says, for every word and every state | SymbiYosys, plus an executable Python model run in lockstep on random programs |
| 3 | When a slot runs does not depend on data | SymbiYosys, two copies with the same program and different data |
| 4 | The gates equal the RTL | equivalence check on the final netlist, and gate-level simulation in the Tiny Tapeout flow |

Then checks that share nothing with the design:
- The test benches that come with the open cores, run against the chip instead of the core.
- Protocol decoders and device models written by others (sigrok, cocotb extensions), and by a second Claude Code agent that sees only this document.
- Planted bugs in the compiler, the model and the RTL. Every one must be caught, and we list which check caught it.

Step 1 matters most for how this was built. An AI wrote the compiler, and compilers have bugs. The proof means a bug costs us a
failed build, not a wrong chip.

**How AI is used.** Claude Code designed and wrote this project, at tonyqiu123's request. The write-up says so in its first section.

## 10. Risks

| Risk | What we do |
|---|---|
| The compiler makes programs that are too slow | First version maps everything to single bits, so it is always correct. Then improve it on a fixed pool of cores. Pages are the big lever |
| 10BASE-T has only 6 clocks a bit, and our bit pump needs all 6 (estimate) | Split bit work and frame work over two sheets. Decide by Jan 2. Without it the entry still stands |
| Routing around four wide SRAMs, with all chip pins at the top left | Harden a one-sheet version on day 2 and the full floorplan on day 4 |
| SRAM power on this process is unproven in silicon | Follow the official example, check layout-versus-schematic and the IR-drop report |
| Seen as a slow FPGA | Show area for each LUT equivalent, and show cores running unchanged |
| Local compute is limited | Run synthesis, fuzzing and proofs on GitHub Actions once the repository is public |

## 11. Plan

| Date | Goal |
|---|---|
| Dec 26 | One open UART core, unchanged: compiled, proved, and passing its own test bench on the RTL. One sheet through layout and precheck on GitHub Actions |
| Dec 27 | **Go or no-go** in section 12, with measured slot counts for UART, SPI and I2C |
| Dec 28 to 30 | Four sheets, full floorplan. Pool of open cores compiled, instruction set tuned and frozen. Proofs of the sheet |
| Dec 31 | UART, SPI and I2C in both roles, checked by outside models |
| Jan 1 to 2 | Low-speed USB device. 10BASE-T transmit, and the decision on receive |
| Jan 3 to 4 | CAN and the smaller protocols. RTL frozen. Flexibility test drawn and run |
| Jan 5 to 6 | Final layout, gate-level tests, equivalence, planted bugs |
| Jan 7 to 8 | Write-up, datasheet, examples. **Submittable** |
| Jan 9 to 17 | Faster programs, more cores, a second reader for the write-up |

Two authors work apart. One writes the RTL, the model and the compiler. The other writes the protocol checkers, the device models and the
pool of open cores, from this document and the protocol standards only. Neither edits the other's files. A disagreement is written down in
`checkers/DISPUTES.md` and settled from the standard.

## 12. Go or no-go, with measured slot counts

The question was: do real open cores, unchanged, fit in one sheet at the speed their protocol needs, with a proof for each program?

A slot is one program word, and one word runs in each clock of the 60 MHz chip. "Slots allowed" is 60 MHz divided by the virtual clock that the core
needs. All numbers are measured, see VERIFIED.md.

| Core | Slots in the longest pass | Slots allowed | Words of 256 | Proved | Passes on the chip's RTL |
|---|---|---|---|---|---|
| UART, both directions, 115,200 baud | 26 | 65 | 26 | yes | yes |
| I2C target, 100 kHz, 8 pages | 31 | 50 | 202 | yes | yes |
| SPI controller, 500 kHz clock | 29 | 30 | 29 | yes | yes |

**I2C at 100 kHz fits, with pages.** The estimate in section 7 was 78 slots without them, and 50 are allowed. No change to the hardware is needed for it.

What is tight:
- The SPI controller has one slot to spare. Its core makes two virtual clocks for each half of the SPI clock, so the serial clock is a quarter of the virtual clock.
  A faster SPI needs a leaner core, not a faster chip.
- The I2C target fills 202 of 256 words. A larger paged core may run out of words before it runs out of time.

Decision: open until the one-sheet layout and its precheck are done.
