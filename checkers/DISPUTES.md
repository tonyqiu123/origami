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
