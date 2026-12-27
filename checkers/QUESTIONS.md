# Questions about SPEC.md

Each one has the assumption that the shells and checkers used until it was answered. The first eight were answered on 2026-12-24.

The shells, the benches and the checkers are written from SPEC.md and the standards, not from the source of the chip or of the compiler. On 2026-12-25 their
author read some of that source: all of `origami/pad.v` and `test/compiler/pads.v`, the head of `origami/pads.py`, and the lines of `origami/pads.py` and
`origami/front.py` that raise errors. The bench of i2c_master_chance189 was written after that, from UM10204 and the comment in its shell.
Of our own cores the author reads only the comment at the top. On 2026-12-26 the author also printed the first 30 lines of `cores/own/spi_target.v`, to see
how that core takes its parameter `MODE`: the port list and about six lines of code. Nothing of it went into a bench.

1. **Starting state (section 5, `rst`).** For how many clocks is `rst` high when the starting state is worked out, and what
   about a register that `rst` does not touch? Many open cores have registers with an `initial` value and no reset, some have
   neither. Assumed: registers start at their `initial` value, then `rst` is high for some clocks and falls. A
   register with neither may start at any value.
   **Answer:** Registers start at their `initial` value, or at 0 if they have none. Then `rst` is 1 for two clocks and stays 0.
2. **A byte that nobody takes (section 5, `out_ready`).** Some cores give a one clock pulse with the byte and cannot wait. If
   `out_ready` is 0 in that clock the byte is lost. Assumed: this is allowed, and `out_valid` may fall without a transfer. Such
   cores say so in `notes` in the pool.
   **Answer:** Yes. A byte moves only when valid and ready are both 1, otherwise it is lost, as in Verilog.
3. **Delay from the tick to the pins (sections 1 and 5).** It is fixed, but how large may it be? It counts against protocol limits
   such as the I2C data valid time. Assumed: up to one whole virtual clock.
   **Answer:** It is fixed and never more than one virtual clock. The protocol limits have to include it.
4. **Own outputs on `uio_in` (section 5).** Does `uio_in` show the level of the pin while the design drives it? An I2C controller
   needs this to see clock stretching. Assumed: yes, always the level of the pin, late by the synchroniser.
   **Answer:** Yes, always the level of the pin, two chip clocks late.
5. **A clock that is a pin (sections 3 and 5).** The shell has one `clk`. For a core that runs on SCK or TCK, is the pin edge
   wired to `clk` by the host setting, so that the pin is not visible in the shell at all? Assumed: yes. The pool then
   has `virtual_clock: "pin"` and the shell uses `clk` as SCK or TCK.
   **Answer:** Yes. The pin edge is `clk`, and the pin is not visible in any other way.
6. **Select in a design that runs on a pin edge (section 3).** An SPI target must notice that select ended, but SCK has stopped by
   then, so no tick comes. How does such a design see the end of select? Assumed: it cannot, so SPI targets in the pool use
   a free running clock and sample SCK.
   **Answer:** Right. A design that must see the end of select uses a free running clock and samples the pins.
7. **Two clocks in one core (section 7).** Is it the shell or the compiler that turns the second clock into data? Assumed: the
   compiler, the core is instantiated with its real clock pin wired to a pin of the chip.
   **Answer:** The compiler, but it cannot do it yet. Such cores stay in the pool with "needs two-clock support" in their status.
8. **Cores with `inout` pins (section 5).** The shell has separate in, out and enable signals. An unchanged core that has `inout`
   ports cannot be wrapped in it in plain Verilog. Will the compiler split such pins, for example with the `tribuf` pass of Yosys?
   Assumed: no. Such cores are in the pool with `"shell": null`.
   **Answer:** No. Such cores keep `"shell": null`.
   **Answer (2026-12-25), instead of that one:** Yes. The shell joins each such port to an `origami_pad`, a cell with the input, the value and the enable of
   the pin, and the compiler takes the drivers of the wire apart (`origami/pad.v`, `origami/pads.py`). The core stays as it is. In a simulator `pad.v` finds the
   enable by the strength of the level, so a bench has to give the pad the level of the real wire, also while the core drives it. `cores/fetch.py` adds that
   file for a shell that needs it. All cores of the pool have a shell now.
9. **Two sheets that empty the same link (section 5, setting 10).** Both sheets can name the link out of the same sheet as the source of their
   link in. Who gets a byte then, one of them, both, or is it not promised? Assumed: not promised, so the test of the chip did not set it.
   **Answer (2026-12-25):** Now in SPEC.md, setting 10: the byte leaves as soon as one of them has room and goes to each one that has room in that clock.
   The test `one_link_for_two` holds the chip to it.
10. **A strobe in the clock of another tick (section 5, setting 11, bit 0).** Does a strobe do anything while the sheet runs, and what if it falls in the
   same clock as a tick of the free-running clock or an edge? This was not asked before a planted fault showed the gap.
   **Answer (2026-12-25):** Now in SPEC.md, "Passes and ticks": the strobe is a tick too, and ticks in the same clock make one pass. The test `strobes`
   holds the chip to it.
11. **The longest period with a fraction (section 5, settings 1 to 3).** A period of 65535 and a fraction would be 65,537 clocks from one pass to the next, when the
   fractions carry. The chip gave 2 clocks, with a program of one word and the end mark. Found by the test `far_ticks`.
   **Answer (2026-12-25):** Now in SPEC.md, setting 3: the fraction must be 0 if the period is set to 65535. The test leaves this one combination out.
12. **Settings 10 and 12 with a sheet that the chip does not have (section 5).** Bits 1 to 0 of both name a sheet, 0 to 3, and this chip has two. "Sheets that
   the chip does not have ... do nothing" stands with the command byte. Does it hold for a link source and a neighbour too? Assumed: not promised, so the tests
   never set bit 1 of either.
   **Answer (2026-12-25):** Right. Now in SPEC.md, "Transfers": settings 10 and 12 may only name a sheet that the chip has.
13. **Inputs for flip-flops on a divided clock (section 5).** In Verilog a flip-flop on a clock that the design divides from `clk` acts a moment after the
   edge of `clk`. If `in_valid` and `in_data` change right at that edge, it can see them as they are after it. "Exactly as in the source" could mean that too. On
   the chip, which inputs does it see? Assumed: those at the edge, I(k), like every other flip-flop, so a byte that moves at an edge is there for all of them.
   The shell of i2c_master_chance189 needs this, and the links in `cores/bench/planted.py` hold their outputs for 1 ps to show it.
   **Answer (2026-12-25):** Right. Every flip-flop sees the inputs of the edge, I(k), also one on a clock that the design makes. The inputs do not change within a
   pass, only registers do: a register on a divided clock sees the pins and the link as they were at the edge, and the registers on `clk` as they are after it.
