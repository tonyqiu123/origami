# Disputes

A disagreement between a design and a checker is written down here and settled from the protocol's own standard. A checker
changes only when the standard says so. Each entry names the clause.

Form of an entry:

    ## N. Short name (date, open or settled)
    Design says:
    Checker says:
    Standard says: (document, clause)
    Result:

## 1. A select with no clock edge before the first SPI transfer (2026-12-24, settled)
Design says: spi_master_nandland, run as a program on the chip, pulls select low for about one virtual clock before its first byte,
with no SCK edge. The core is the cause: its o_TX_Ready is 0 in reset, and the shell uses that signal as the select.

Bench says: cores/bench/shell_sim.py asked for exactly one byte in every select, so it failed. The checker, `spi.check`, reported no
violation. In the run of the source the same select ended before the first sample of the pins, so the bench did not see it.

Standard says:
- W25Q128JV data sheet, revision F, section 8: an instruction starts with the falling edge of /CS, "the first byte of data clocked
  into the DI input provides the instruction code", and it ends with the rising edge of /CS. With no clock edge there is no
  instruction. The same section: a write or erase that does not end on a byte boundary is ignored.
- Motorola SPI Block Guide V03.06, section 4.3: select has to be low before and during a transmission, and if it goes high the target
  is forced into its idle state. It does not ask for a clock edge in every select.

Result: allowed. It is no fault of the design. The rules for the time around a select (`spi.lead`, `spi.trail`, `spi.deselect`) still
hold for the select that follows. The bench now leaves out one select if it is the first of the trace, has no SCK edge and is followed
by another. An empty select anywhere else, or a second one, still fails (`spi.used_transfers` and its tests).

Not covered by this: the time before the program runs. The data sheet (sections 4.1 and 6.5) wants /CS to follow VCC at power-up until
the voltage is right and tVSL has passed, and names a pull-up resistor for it. A `uo` pin is 0 from chip reset until the first commit
of its program (SPEC.md section 5), so a real flash should have its select on a `uio` pin with a pull-up. The bench starts after that
time and does not judge it. The three SPI controller shells here had the select on a `uo` pin at that time. It is on `uio[0]` now, always
driven while the program runs, and their headers ask for the pull-up.

## 2. The low time after a 1 on WS2812 (2026-12-24, settled)
Design says: ws2812_sequence_splinedrive, simulated from source with its shell at 5 MHz, holds the line high through a row of ones. The
first run showed a high time of 10 us.

Checker says: `ws.high` and `ws.low_1`.

Standard says: WS2812B data sheet, page 4: a 1 is 800 ns high and 450 ns low, each +- 150 ns.

Result: the checker is right and stays. The mistake was in our shell. The core pulls the line low after a 1 only if that time is
three clocks or more, and at 5 MHz it is two. The shell runs at 60 MHz / 9 now, where the short time is three clocks or 450 ns.
The core is unchanged.

## 3. The shortest reset pulse on 1-Wire (2026-12-24, settled)
Design says: sockit_owm_freecores makes a reset pulse of 480 us and writes a 0 with 60 us low.

Checker says: `ow.write` for the 0, because the difference of two times in the trace came out a rounding error below 60 us. The model of
the thermometer did not answer the reset pulse, because it asked for more than 480 us.

Standard says: DS18B20 data sheet, AC table: tRSTL is at least 480 us and tLOW0 at least 60 us. The limits themselves are allowed.

Result: the design is right. The checker rounds differences to 1 ps, its limits are the same. The model takes a low time from 479 us on
for a reset, a slot is low for 120 us at most.

## 4. The first word on I2S (2026-12-24, settled)
Design says: i2s_top_tx_matejgomboc sends its first byte before WS has changed for the first time.

Bench says: the first byte is missing, all others are right.

Standard says: Philips, I2S bus specification, section 3.1: the MSB is sent one clock period after WS changes. Without a change of WS a
receiver can not know where a word begins.

Result: no fault of the design. The bench now gives it bytes only after WS has changed.

## 5. The order of the bytes in a CAN frame (2026-12-24, settled)
Design says: can_top_wangxuan sends the four data bytes that its shell gets in reverse order. The frame itself is right.

Bench says: the bytes should be on the bus in the order in which the shell got them.

Standard says: CAN specification 2.0, section 3.2.1: the data field has 0 to 8 bytes, each with its MSB first. How a design gets them
from its user is not part of the standard.

Result: no fault of the core, which takes a word of 32 bits and sends its high byte first. Our shell put the first byte in the low end.
It fills the word from the other side now, so that both links have the order of the bus.

## 6. A pulse before the first bit on WS2812 (2026-12-24, settled)
Design says: ws2812_sequence_splinedrive keeps its line at 0 until the first bit. The checker reads the right colours from the trace.

Model says: the first colour is shifted by one bit, there was a pulse before it.

Standard says: WS2812B data sheet, page 4: every bit starts with a rising edge of the line. There is none in the trace.

Result: the design is right. The bench told its models that every pin was at 1 before the first step. It starts with the levels that the
shell drives after reset now.

## 7. The USB host answers late, and one keep-alive is long (2026-12-24, settled)
Design says: usb_hid_host_min_nand2mario starts its ACK 8.4 bit times after the end of the report. Its first keep-alive after the bus
reset is an SE0 of 2000 ns.

Checker says: `usb.late` for both reports and `usb.eop_width` for the keep-alive.

Standard says: USB 2.0, section 7.1.18.1: a host starts its answer within 7.5 bit times of the end of the packet. Section 7.1.13.2.1
and table 7-10: a low speed EOP is 1.25 to 1.50 us long at its source.

Result: the checker stays, and the core fails its bench. The late ACK is the core's own. The long keep-alive comes from a counter of
the core (nrztxct) that has no reset value: it is unknown at the first transmission. Measured with the counter set by hand: from 0 the
keep-alive is right, from 6 it is 2000 ns. A register without a start value begins at 0 on our chip (SPEC.md section 5), so only the
late ACK is left there. The device model accepts both, and the bench gets its two keys.

## 8. Where a clock cycle of I2C begins (2026-12-24, settled)
Design says: i2c_controller (ours) lets SCL fall every 2500 ns in Fast-mode at the fastest. When another device lets go of SCL late, the
rising edge comes late and the next one on time.

Checker says: `i2c.fSCL`, 2455 ns between two rising edges, need 2500.

Standard says: UM10204, figure 38, the same in revisions 6 and 7: 1/fSCL goes from the falling edge after the START to the next falling
edge and is called the first clock cycle. Table 10 gives the highest frequency and no average, so it holds for each cycle.

Result: the checker was wrong and is corrected. It measures from falling edge to falling edge, each cycle, and the one right after a START
too. tLOW and tHIGH are as before.

## 9. An instruction scan that is too short (2026-12-24, settled)
Design says: jtag_target (ours), led through all states at random, gives a data scan that does not start with a 1.

Checker says: `jtag.idcode`, because it took IDCODE for the instruction in force.

Standard says: TI SSYA002C, Instruction Register: Capture-IR loads status bits into the shift part, and only the two lowest are fixed, to
01. Update-IR takes what is there. After a scan with fewer bits than the register, or none, a part of the instruction is what was captured.

Result: the checker was wrong and is corrected. After such a scan it does not know the instruction, and it does not judge the data scans up
to the next whole instruction or reset. The model of a port, which runs beside the core and does know, found no wrong bit.

## 10. A write to DP register Ch in SWD protocol version 1 (2026-12-24, settled)
Design says: swd_target (ours, version 1) answers a write to DP Ch with OK, and with FAULT while WDATAERR is 1.

Checker says: seven violations behind such a FAULT, because it took the write for TARGETSEL, waited for 33 bits of data that nobody sent
and read the next requests from the wrong bit on.

Standard says: IHI 0031G, table B4-3: in version 1 the register is reserved, the write is ignored and gets OK, or FAULT if a sticky flag
is set. Only version 2 has TARGETSEL there, which nobody answers.

Result: the checker was wrong and is corrected. It has an argument for the protocol version. Version 2 is judged as before.

## 11. Whose bit times the gap between packets has (2026-12-24, settled)
Design says: the device model, with a clock 1 % fast, answers after two of its own bit times.

Checker says: `usb.gap`, 1.98 bit times.

Standard says: USB 2.0, 7.1.18.1: the delay of a device is measured "with a bit time defined in terms of the response", and the bit times are
referenced to the data rate of the packet. A device may be 1.5 % off, 7.1.11.

Result: the checker was wrong and is corrected. Both limits, 2 and 7.5 bit times, allow for the clock of the sender: 1.5 % for a device, 0.05 %
for a host.

## 12. The last bit of the end of a CAN frame, for a receiver (2026-12-25, settled)
Design says: the model of a node without overload frames receives a frame whose last bit is dominant, and sends no error flag.

Checker says: `can.node_flag`, bit 1 of the error flag of the node is recessive.

Standard says: CAN 2.0 part B, 5: for a receiver the last bit of the end of frame is "don't care", a dominant value does not lead to a form
error. 7.1 says the same. For the sender it is an error.

Result: the checker was wrong and is corrected. After a dominant last bit it wants the flag of the sender only.

## 13. The start of a second own frame on CAN, behind the link (2026-12-25, settled)
Design says: can_node on the chip starts its next frame one bit late, at bit 169 of the scene "own frames" and not at 168.

Bench says: the ideal node starts it in the first bit after the pause, so the core failed.

What was measured: the host learns at bit 167.22 that its frame was sent, and gives the first byte of the next one at 167.72. With a faster clock
on the host's side, 300 or 600 ns and not 988, the same core on the same chip starts at 168 each time.

Standard says: CAN 2.0 part B, 3.2.5: a message "which is pending for transmission during the transmission of another message" is started in the first
bit after the pause. Otherwise the bus is free, and a node may start at any time.

Result: the core is right and the scene was wrong. The message was not pending yet when the pause ended. Behind the link the ideal node now gets
each message when the host gave its first byte. If that was in the last half bit before a start, that start and the next one are both allowed,
since no standard says how long the way from the host may be. The scene also runs with a host that gives the next frame ahead of time. There the
message is pending, and the start has to be in the first bit.

## 14. When a transceiver answers on MDIO (2026-12-25, settled)
Design says: mdio_master_alexforencich, with the clock of 20 MHz that its pool entry had, reads each bit one place too late.

Checker says: the transceiver of the bench answers 295 ns after MDC rises, and `mdio.valid` allows that. With 195 ns the same core reads
everything right, with 245 ns it does not: it takes MDIO four clocks after MDC rises, at 200 ns.

Standard says: IEEE 802.3, 22.3.4: a transceiver has 300 ns from the rising edge of MDC to its bit. The LAN8720A data sheet has the same number, table 5.12.

Result: the model is right. The core stays as it is, but its pool entry got a clock of 12.5 MHz. Four clocks are 320 ns then. (Later on the
same day: the core takes MDIO as many clocks after MDC rises as its prescaler says, and that was 4. With the clock of 1 MHz the shell sets it
to 1, so it is one clock, 1000 ns.)

## 15. Which bit has the change on a differential Manchester line (2026-12-25, settled)
Design says: in both cores of alxlcv/differential_manchester a 1 changes the level at the start of the bit and a 0 does not.

Checker says: it is the other way round, each bit is wrong.

Standard says: ECMA-89, 1.3.3: "A ZERO bit is represented by a polarity change at the start of the bit time. A ONE bit is represented by no
polarity change at the start of the bit time." 6.1 and figure 9 say the same. It is the code of IEEE 802.5.

Result: the checker is right. The cores stay as they are, and their two shells invert the bit. The two cores understood each other before, so a
bench that only joins them does not show this.

## 16. Who keeps the pause between two refreshes on WS2812 (2026-12-25, settled)
Design says: ws2812_sequence_splinedrive, given two words at once, sends the second right after the first. Its one LED never takes over a
second colour.

Bench says: not done after 10000 clocks. For one round it offered both words at once and waited for two refreshes.

Standard says: WS2812B data sheet, page 5, "Data transmission method": in a refresh cycle the first, second and third 24 bits follow each other,
one for each LED of the chain, and a reset code of 50 us or more comes before the next cycle. Page 4: RES, low voltage time, above 50 us. So two
words without a pause are the data of two LEDs. The sheet does not say which part of a controller makes the pause.

Result: the bench asked for something that neither the data sheet nor the shell promises, and it is corrected. The core sends one word. It works
out the length of a reset code but uses it nowhere, and its own project joins the words of a chain with it and leaves the pause to the SPI host.
The bench keeps the pause, as it did before. So it does not show that this core needs a host that waits, and the pool entry says so.

## 17. A select that falls together with the first edge of SCK (2026-12-25, settled)
Design says: spi_module_janschiefer starts a byte in the first clock in which its divider holds SCK low. SCK is low for two clocks. If the byte
comes in the second one, the select falls at the same instant as SCK rises.

Bench says: `spi.lead: first clock edge 0.0 ns after select, need 3.0`. Eight bytes come after pauses that meet each of the four phases of SCK. The
first three met three phases and were right on the wires. The fourth and the fifth met the last phase, and there the select and the edge came
together both times, at 472.5 us and at 538.5 us. The 14 bytes in a row before that were right, and the bench had only those until this day.

Standard says: SPI has no formal standard. The Motorola Block Guide, 4.4.2, asks for half a clock cycle from the select to the first edge (tL). The
flash W25Q128JV asks for 3 ns (tSLCH), and the bench asks for no more than that. Zero is too short for both. With CPHA = 0 the target puts its first
bit out when it is selected, and that same edge takes it.

Result: the bench is right, and the core stays as it is. Its README does not say that a word may only start in some of the clocks, and its own
test bench asks for the next word as soon as one is over, so it never meets a pause. The shell passes the byte on as the README describes, and it is
not changed to hide this. The pool entry says when the core is safe, and its field `fails` has the message.

## 18. A START in the ninth clock, after a refusal (2026-12-25, settled)
Design says: i2c_master_chance189 looks at SDA in the middle of the ninth pulse of SCL. If the target does not acknowledge, it lets go of both lines there and is
ready for the next message. SCL stays high from then on, so the ninth clock does not end, and no STOP comes. The next START falls into that clock.

Checker says: `i2c.byte: START after 8 bits of a byte`, at 225.87 ms and at 260.00 ms, each time in the message after a refusal: once nobody had the address,
once the target refused a byte of data. The four messages before that, which the target acknowledged, were right on the wires.

Standard says: UM10204 3.1.5, a byte has eight bits, and an acknowledge bit follows each byte. 3.1.6, a not-acknowledge is an SDA that stays high during the ninth
clock pulse, and after it the controller makes a STOP or a repeated START. Here SDA falls during that pulse. 3.1.10, note 4: a target has to start anew at each
START, even one in a wrong place.

Result: the checker is right, and the core stays as it is. The fault is a small one. A target that keeps to note 4 understands the next message, and ours
did. The replies to the host were right too. But the bus is not free after a refusal, because there was no STOP, so on a bus with a second controller that one
would wait until a later message ends with a STOP. The pool entry says that the STOP is missing, and its field `fails` has the message.
