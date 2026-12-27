# What has been measured, and how to repeat it

Every number here comes from a command in this repository, or from a named file of the PDK. Estimates are marked as estimates.
Tools: Yosys 0.72, Icarus Verilog 13, cocotb 2.1.0 (1.9.2 for the upstream benches), Python 3.12. Dates are 2026.
The `prove` workflow runs the same commands on every push.
Some of the runs that are linked here are red or stopped. A run that shows a fault ends in red, and so does a search or an experiment if one of its many jobs fails. The number that we quote is in the job that the text names. What counts for the chip as it is now
are the last runs of [prove](https://github.com/tonyqiu123/origami/actions/workflows/prove.yaml?query=branch%3Amain) and [gds](https://github.com/tonyqiu123/origami/actions/workflows/gds.yaml?query=branch%3Amain) on `main`, and those have to be green.

## Programs proved equal to their source

The sources are the authors' own files, unchanged, at the commits in `cores/pool.json`. Rows marked "ours" are cores that we wrote, in `cores/own/`. The proof covers every state the core can reach and every
level of the inputs (SPEC.md section 9, step 1). It is about the program words that the file holds, run by the datapath `src/exec.v` itself.

| Program | Whose | Protocol | Slots, longest pass, of those allowed | Words in all | Compiled for | Proof |
|---|---|---|---|---|---|---|
| can_node | ours | CAN, node: receives, acknowledges, sends | 82 of 120, 4 pages | 169 | 500 kbit/s | proved, 5 s |
| i2c_controller | ours | I2C, controller | 25 of 50, 6 pages | 97 | 400 kHz SCL with FAST 1, 100 kHz with FAST 0 | proved, 3 s |
| i2c_controller_FAST0 | ours | I2C, controller | 59 of 150 | 59 | 400 kHz SCL with FAST 1, 100 kHz with FAST 0 | proved, 2 s |
| jtag_target | ours | JTAG, target | 45 of 50 | 45 | 500 kHz TCK | proved, 2 s |
| spi_target | ours | SPI, target | 19 of 25 | 19 | 1 MHz SCK | proved, 1 s |
| swd_target | ours | SWD, target | 25 of 60, 7 pages | 124 | 1 MHz SWCLK | proved, 3 s |
| usb_receiver | ours | USB low speed, receiver, listens only | 21 of 40, 4 pages | 51 | 1.5 Mbit/s | proved, 6 s |
| i2c_master_alexforencich | alexforencich | I2C, controller | 140 of 150 | 140 | 40 kHz SCL measured | proved, 4 s |
| i2c_slave_alexforencich | alexforencich | I2C, target | 30 of 50, 8 pages | 203 | 100 kHz Standard-mode | proved, 6 s |
| ir_remote_matthewpoh | matthewpoh-ops | infrared NEC, transmit | 24 of 30, 7 pages | 152 | NEC frame of 108 ms, 38 kHz carrier | proved, 4 s |
| jtaglet_chrispville | ChrisPVille | JTAG, target | 84 of 120 | 84 | TCK up to 125 kHz | proved, 3 s |
| mdio_master_alexforencich | alexforencich | MDIO, controller | 51 of 60 | 51 | MDC at 250 kHz | proved, 2 s |
| ps2_controller_jku | byte-me404 | PS/2, host, receive only | 11 of 60 | 11 | 10 to 16.7 kHz clock from the device | proved, 0 s |
| quad_decoder_swaathir | swaathir0105 | quadrature, receive | 10 of 60 | 10 | up to 1 million steps a second | proved, 0 s |
| servo_pwm_ch_ghlhub | GhlHub | servo PWM, transmit | 16 of 60 | 16 | 0 to 2,040 us every 20 ms | proved, 0 s |
| spi_master_cs_nandland | nandland | SPI, controller | 28 of 30 | 28 | 500 kHz SCK, mode 0 | proved, 1 s |
| spi_master_nandland | nandland | SPI, controller | 20 of 30 | 20 | 500 kHz SCK, mode 0 | proved, 0 s |
| spireg_opensatellite | opensatellite | SPI, target with registers | 27 of 30, two sheets | 54 | 250 kHz SCK, mode 0 | proved, 2 s |
| tm1637_alangarf | alangarf | TM1637, controller | 20 of 60, 15 pages | 104 | about 1.3 kHz clock line, from a fixed wait of 256 clocks | proved, 4 s |
| simpleuart_picorv32 | YosysHQ | UART, transmit and receive | 38 of 65 | 38 | 115,200 baud, 8N1 | proved, 1 s |
| uart_alexforencich | alexforencich | UART, transmit and receive | 25 of 65 | 25 | 115,200 baud, 8N1, 8 clocks a bit | proved, 1 s |
| uart_rx_ben_marshall | ben-marshall | UART, receive | 13 of 60 | 13 | 9,600 baud, 8N1 | proved, 1 s |
| uart_tx_ben_marshall | ben-marshall | UART, transmit | 13 of 60 | 13 | 9,600 baud, 8N1 | proved, 0 s |
| ws2812_sequence_splinedrive | splinedrive | WS2812, transmit | 10 of 10, two sheets, 5 pages | 84 | 750 kbit/s, one LED | proved, 10 s |

This table is made by `python programs/table.py` from the files in `programs/`. The two halves of the open UART alone, with all their ports on pins, serve the authors' own benches below: `uart_rx` 17 words, `uart_tx` 23, both proved
(`python test/upstream/run_uart.py --make`).

Commands: `python cores/fetch.py NAME`, then `python programs/build.py NAME`. The build maps the tables in two ways and keeps the shorter program. The last two rows: `python test/upstream/run_uart.py --make`.

The commands of README.md and the example of `docs/programs.md` run as they are written, taken out of the two files, in the `quick_start` job of the `prove` workflow. It is a design that the compiler had not seen:
16 words a pass, proved, and on the chip's RTL 14 pulses for the digits 3, 0 and 1. All of it takes less than ten minutes, with the open UART and the tests of the chip
([first run](https://github.com/tonyqiu123/origami/actions/runs/51815717248)).

The kept files `programs/NAME.json` are also proved as they are, without compiling: `python programs/build.py --published`. So a later change in the compiler
cannot change or break them. The same command moves pins as in `programs/together.json` and proves the moved programs. `python test/compiler/planted_file.py` damages
a kept file in 8 ways, and all 8 are rejected.

### All 40 open cores

We took 40 open cores from GitHub and gave each the same fixed steps, by `programs/sweep.py --ladder`: one sheet, then pages, then the CRC unit, then both sheets, then both sheets with pages, at most 40 minutes for each step. It stops at the first
program that is short enough. Nothing is set by hand for a single core. The compiler was improved on these cores, so this table says how far it has come, and not how it does on a core that it has never seen. That is what the hold-out test is for.
Four of them were left out of our first tables, which counted 36: they have `inout` pins of their own, and the compiler could not take them then. It takes them now, and none of the four fits: `i2c_master_chance189`, `usb_keyboard_wangxuan` and the two `cometisland` cores.

40 open cores: 30 fit and are proved, 27 of these pass on the chip, and 3 fail there with the fault that their source has in an ordinary simulator ([run](https://github.com/tonyqiu123/origami/actions/runs/51996631788), and [a later one](https://github.com/tonyqiu123/origami/actions/runs/52023141505) for `spdif_rx_benpayne`, which had not got a single try in the first: the thirteenth fault of the table below). The table is made by `python programs/survey.py`.

| Protocol | Core | Role | Slots, longest pass | Step of the ladder | Fits and proved | Bench on the chip |
|---|---|---|---|---|---|---|
| 1-Wire | one_wire_rx_cometisland | slave, receive only | 18 of 2 | 5: two sheets, pages by `core.bit_idx` | no, see below |  |
| 1-Wire | one_wire_tx_cometisland | master, transmit only | 17 of 1 | 5: two sheets, pages by `core.state` | no, see below |  |
| 1-Wire | sockit_owm_freecores | master | 43 of 60 | 4: two sheets | yes | passes |
| CAN | can_level_bit_wangxuan | bit timing | 38 of 48 | 5: two sheets, pages by `core.stat` | yes | passes |
| CAN | can_top_wangxuan | controller | none of 48 | 0 | no, see below |  |
| differential Manchester | diff_manchester_decoder_alxlcv | receive | 14 of 60 | 1 | yes | passes |
| differential Manchester | diff_manchester_encoder_alxlcv | transmit | 5 of 60 | 1 | yes | passes |
| I2C | i2c_master_alexforencich | controller | 141 of 150 | 1 | yes | passes |
| I2C | i2c_master_chance189 | controller | 181 of 150 | 5: two sheets | no, see below |  |
| I2C | i2c_slave_alexforencich | target | 32 of 50 | 2: pages by `core.state_reg` | yes | passes |
| I2S | i2s_top_rx_matejgomboc | receive, makes the clock | 10 of 234 | 1 | yes | passes |
| I2S | i2s_top_tx_matejgomboc | transmit, clock from the other side | 15 of 30 | 1 | yes | passes |
| infrared NEC | ir_remote_matthewpoh | transmit | 24 of 30 | 2: pages by `core.state` | yes | passes |
| JTAG | jtaglet_chrispville | target | 84 of 120 | 1 | yes | passes |
| MDIO | mdio_master_alexforencich | controller | 51 of 60 | 1 | yes | passes |
| PS/2 | ps2_controller_jku | host, receive only | 11 of 60 | 1 | yes | passes |
| quadrature | quad_decoder_swaathir | receive | 10 of 60 | 1 | yes | passes |
| S/PDIF | spdif_rx_benpayne | receive | 75 of 3 | 5: two sheets | no, see below |  |
| servo PWM | servo_pwm_ch_ghlhub | transmit | 17 of 60 | 1 | yes | passes |
| SPI | spi_master_cs_nandland | controller | 28 of 30 | 1 | yes | passes |
| SPI | spi_master_nandland | controller | 20 of 30 | 1 | yes | passes |
| SPI | spi_module_janschiefer | controller | 21 of 30 | 1 | yes | as its source, which fails its bench |
| SPI | spi_slave_nandland | target | 20 of 30 | 4: two sheets | yes | as its source, which fails its bench |
| SPI | spireg_opensatellite | target with registers | 28 of 30 | 4: two sheets | yes | passes |
| SWD | opendap_sw_dp_wren6991 | target | none of any | 0 | no, see below |  |
| SWD | swdcap_disdi | target with inputs and outputs | none of 6 | 5 | no, see below |  |
| TM1637 | tm1637_alangarf | controller | 46 of 60 | 1 | yes | passes |
| UART | rxuartlite_zipcpu | receive | 27 of 32 | 1 | yes | passes |
| UART | simpleuart_picorv32 | transmit and receive | 38 of 65 | 1 | yes | passes |
| UART | txuartlite_zipcpu | transmit | 21 of 65 | 1 | yes | passes |
| UART | uart8_hell03end | transmit and receive | 52 of 54 | 1 | yes | as its source, which fails its bench |
| UART | uart_alexforencich | transmit and receive | 24 of 65 | 1 | yes | passes |
| UART | uart_rx_ben_marshall | receive | 13 of 60 | 1 | yes | passes |
| UART | uart_rx_wangxuan | receive | 52 of 60 | 1 | yes | passes |
| UART | uart_tx_ben_marshall | transmit | 13 of 60 | 1 | yes | passes |
| UART | uart_tx_wangxuan | transmit | 27 of 60 | 1 | yes | passes |
| USB full speed | usb_avakar | device, up to transactions | 250 of 1 | 5: two sheets | no, see below |  |
| USB full speed | usb_keyboard_wangxuan | device, keyboard | none of 1 | 5 | no, see below |  |
| USB low speed | usb_hid_host_min_nand2mario | host | none of 5 | 5 | no, see below |  |
| WS2812 | ws2812_sequence_splinedrive | transmit | 10 of 10 | 5: two sheets, pages by `core.state` | yes | passes |

What stopped the others:

- `one_wire_rx_cometisland`, 1-Wire. The clock: its times are fixed numbers of clocks of 100 MHz, and the limits of 1-Wire allow it no less than about 25 MHz, so two words a pass. The shortest program found has 18, on two sheets, and it is proved. We have no other 1-Wire target, so that role has not been shown here. A controller has, with a clock of 1 MHz.
- `one_wire_tx_cometisland`, 1-Wire. The clock: its times are fixed numbers of clocks of 100 MHz, and the limits of 1-Wire allow it no less than about 50 MHz, so one word a pass. The shortest program found has 17, on two sheets, and it is proved. 1-Wire itself fits: another open controller, sockit_owm, runs here with a clock of 1 MHz. What stays out of reach is a slow protocol in a core that insists on a fast clock.
- `can_top_wangxuan`, CAN. State and memory: it has 490 flip-flops and a send queue of 32,768 bits, and two sheets have room for 366 bits of a design. What stays out of reach is a controller that keeps its queue on the chip, not CAN: our own smaller node runs at 500 kbit/s, and the host counts its errors.
- `i2c_master_chance189`, I2C. Its program is too long: a clock of 400 kHz allows 150 words a pass, and the shortest program found has 165, on two sheets. On one sheet none was found. Neither this one nor the only other one, of 181 words, is proved: with a byte in the link they do what the source does, but with an empty link they read one bit of it twice (SPEC.md, section 5, "An empty link"). I2C itself fits: another open controller runs here with the same clock, and so does our own with a faster one.
- `spdif_rx_benpayne`, S/PDIF. The clock: it has to look at the wire three times in each half bit of 163 ns, which leaves 3 slots for 101 flip-flops. The shortest program found has 75, on two sheets, and it is proved. S/PDIF at 48,000 samples a second gives a half bit about 10 chip clocks. We have not tried a receiver of our own, and do not claim one.
- `opendap_sw_dp_wren6991`, SWD. The source: a block and a submodule both drive the registers swdo and swdo_en. Verilog does not allow that, and our compiler refuses it as Icarus Verilog does. Whether it would fit is not known: Yosys counts 99 flip-flops, but its slots were never measured. SWD itself fits: our own target runs at 1 MHz.
- `swdcap_disdi`, SWD. State: it has 515 flip-flops, and two sheets have room for 366. Its clock of 10 MHz would also leave only 6 slots. What stays out of reach is a target that keeps so many 32 bit registers of its own, not SWD: our own target runs at 1 MHz.
- `usb_avakar`, USB full speed. The clock: a bit of full-speed USB lasts 5 chip clocks, and the core needs four of its own clocks in it, so each of them would have to be a single program word. In one clock it can move three shift registers and two check sums, and two sheets do two byte operations and two single bits in a word. The shortest program found has 250 words, on two sheets, and it is proved. We count full-speed USB as out of reach.
- `usb_keyboard_wangxuan`, USB full speed. The clock: full-speed USB has 5 chip clocks a bit, and the core asks for 60 MHz, five of its own clocks a bit, so one word a pass. In one word two sheets do two byte operations and two single bits, and the core has 351 registers. The search ran out of time without a program, so this is a reason and not a proof, but we count full-speed USB as out of reach.
- `usb_hid_host_min_nand2mario`, USB low speed. The clock and a memory: 12 MHz leaves 5 slots, and the core runs a program of its own from a ROM of 2,800 bits, which becomes logic here and costs slots. The search ran out of time, and we do not know which of the two decides. The core also fails its bench in an ordinary simulator. A low-speed USB host has not been shown here. Listening at low speed fits, with our own receiver.

Every core whose clock leaves 10 slots or more fits, except `can_top_wangxuan`, which has too much state, and `i2c_master_chance189`, which has too long a program. None of the seven with 6 slots or fewer fits. For `opendap_sw_dp_wren6991` there
is no number. So in these 40 the border lies between 6 and 10 slots, a virtual clock of 6 to 10 MHz. That is what we saw, and not a law.

On GitHub's machines 23 of the 30 cores that fit took under 5 minutes each, with the proof and the bench on the chip, six took 6 to 24 minutes, and `can_level_bit_wangxuan` took 52. The three that are refused took under a minute.
For the other seven the search went through all five steps, in 5 to 152 minutes.

In plain words, two things stay out of reach: signals that must be looked at much more often than 6 million times a second, and designs that keep more than 382 bits on the chip.

### Cores drawn by lot

The 40 cores above were picked by hand, and the compiler was improved on them. To see how it does on cores that nobody chose, `programs/rehearse.py` draws 32 open cores of the same protocols from GitHub, with the rules and
the code of the hold-out test (`cores/draw.py`), and gives each one a shell, by the same rules for all. It asks for a virtual clock of 1 MHz, so 60 slots, and the search gets 12 minutes for each step and not 40. These are no
useful devices and no bench runs. The question is only if the compiler can read the core, how short its program gets, if that is proved, and if it does what the source does.

**The first draws do not count.** We used four sets of 32 cores to find what the compiler could not do yet: `inout` pins, clocks that the design makes itself, a division, latches, a byte with a bit that is always 1. While reading the results of the last one we found that the
shells were wrong in three ways, and that two of them make a core smaller than it is.

- The script took the polarity of the reset from its name. An I2C transmitter with a reset called `RESET`, active when low, was held in reset. It "fitted" with 2 words.
- One byte from the host fed every bus of a core. In a driver for a memory chip the address was then always equal to the data, and in a simulation only one register bit of the core still moved.
- An input called `BBurstEnd` was taken for a reset, because of the letters in the middle.

So we give no number for them. The script now turns the reset round if more registers move then (`test/compiler/alive.py`), every bit of a bus has its own bit of the last bytes from the host, and a core that stands still is not counted.

**Three draws with the corrected shells** ([first](https://github.com/tonyqiu123/origami/actions/runs/51940806056), [second](https://github.com/tonyqiu123/origami/actions/runs/51955758379), [third](https://github.com/tonyqiu123/origami/actions/runs/52016779576)). Before the second and the third one started we wrote down that they count whatever they give. The compiler did not change between the first two. The third had a second order for the scheduler and four faults less,
all from what the second draw and the ladder had shown, and it did no better. The programs that fit have 13 to 60 slots.

| | First draw | Second draw | Third draw |
|---|---|---|---|
| Cores | 32 | 32 | 32 |
| Fit, and the program is proved | 17 | 18 | 16 |
| Of these, among the cores that were new to us | 9 of 15 | 10 of 16 | 9 of 18 |
| Among the cores that had been in an earlier set | 8 of 17 | 8 of 16 | 7 of 14 |
| No program of 60 slots found in the time | 10 | 10 | 9 |
| More state than two sheets have | 0 | 3 | 2 |
| The source is refused, or is no design | 5 | 1 | 5 |

So 49 cores were new to us, and 28 of them fit. This row is the fairest, because we had improved the compiler on the others. It says "a bit more than half" and nothing more exact.

- **Refused.** In six a register is written in two `always` blocks. In one a register starts with the value of another signal, one has a test bench in the file of the core, one turns a register over with its own asynchronous reset, which no flip-flop can do, and one loads a picture from a file that is not in its repository.
  The eleventh, called `i2c_master`, is a list of delays in an `initial` block, without a clock or an input. The compiler does not see the delays and made a program of two words. Slang refuses this source, the comparison with it fails, and it has no register that could move, so it does not count as one that fits.
- **No program.** Six came to 64, 91, 114, 150, 151 and 195 slots. For most of the others the compiler counted 159 to 1,798 table operations in a pass, where 120 fit in 60 slots of two sheets. Two of the second draw multiply numbers of several bits.
- **On the chip's RTL.** 48 of the 51 programs ran there next to their source, with random inputs, 360,000 values each, and none differed ([first draw](https://github.com/tonyqiu123/origami/actions/runs/51950645995), [second draw](https://github.com/tonyqiu123/origami/actions/runs/51970942934), [one of the second again](https://github.com/tonyqiu123/origami/actions/runs/51974686792) after a fault in our bench, [third draw](https://github.com/tonyqiu123/origami/actions/runs/52023483848), red because of the `i2c_master` above, which is none of the 51).
  The other three have a clock that is a pin, and this comparison does not work for them: the run of the first draw says WRONG for one, and they are skipped now. No bench of a protocol ran for any of them. How the comparison works: "Every kept program next to its source".
- **Slang** sees the same circuit in all 79 cores that it reads, apart from an enable in four of them where it keeps no `z`.
- **Source and netlist** gave the same output in 73 of the 77 that were simulated. One of the others is the `i2c_master` above. We looked at the other three, all from the first draw. In one an `always @(*)` that reads only registers had not run yet in the simulator, and the two are equal once it has
  ([run](https://github.com/tonyqiu123/origami/actions/runs/51945891922)). In the other two a clock and a value that it samples change in the same instant, and Verilog leaves open which comes first. If the reset of the one never moves together with its clock ([same run](https://github.com/tonyqiu123/origami/actions/runs/51945891922)),
  or the clock of the other comes 0.1 ns later ([run](https://github.com/tonyqiu123/origami/actions/runs/51949042692)), nothing differs.

**What the second draw taught us.** One small SPI core, with 84 bits of state, got no program at all, not even a slow one. The reason was not its size: the scheduler works on many results at once, and the values on the way filled every free bit of the sheet. It now has a
second order that finishes one result after the other, and if all places are taken it gives a value up and computes it again later. This core then fits on one sheet, with 176 slots of 256 for a slow protocol ([run](https://github.com/tonyqiu123/origami/actions/runs/51974593296)). It still does not fit into 60, so the table above stays as it is.
`python test/compiler/places.py` tests the new order with invented programs, and with a design that leaves seven places and gets no program from the first order alone.

**With 256 slots.** The 20 cores of the first two draws without a program of 60 slots are 16 different ones. Afterwards each of them got the same search again with the whole memory of 256 slots, which is a virtual clock of 234 kHz, and 40 minutes for each step ([run](https://github.com/tonyqiu123/origami/actions/runs/52003335150); one job is red because it found
the twelfth fault of the table below). Seven then have a proved program, with 104 to 248 slots, two of them on both sheets. For eight of the other nine the compiler counts 519 to 1,798 table operations, and two sheets can do 512 in a pass. For the ninth it ran out of time.
On the chip's RTL six of the seven do what their source does, 360,000 values each ([run](https://github.com/tonyqiu123/origami/actions/runs/52012459799)). In the seventh 553 values differ. It is the core named above whose own clock changes in the same instant as the values that it samples, and if that clock comes 0.1 ns later in the source,
none differs ([run](https://github.com/tonyqiu123/origami/actions/runs/52013978554)). This is an extra look at slow protocols, and it changes no count above.

### How much luck is in a program's length?

`python programs/sweep.py spi_master_nandland --seeds 1-64`, in 8 parts ([run](https://github.com/tonyqiu123/origami/actions/runs/51839840887)). 30 words are allowed.

| Words a pass | 20 | 21 | 22 |
|---|---|---|---|
| Programs out of 128 | 59 | 68 | 1 |

The best program of each of the 8 parts has 20 words, is proved, and passes the core's bench on the chip. So for this core luck hardly matters. With an earlier version of the compiler it did: the same
128 tries gave 29 to 33 words, and only 44 of them fitted into the 30.

## The cores' own test benches, run on the chip

alexforencich/verilog-uart ships a cocotb bench for each direction. The files are used as they are. A module with the core's name and ports holds the
chip's RTL and the compiled program in place of the core (`origami/wrap.py`).

| Bench | On the original source | On the chip's RTL |
|---|---|---|
| test_uart_rx | 2 of 2 pass | 2 of 2 pass |
| test_uart_tx | 2 of 2 pass | 2 of 2 pass |

Commands: `python test/upstream/run_uart.py --source`, `python test/upstream/run_uart.py --bench`.

What this does not show: speed. The bench clock is 125 MHz, so the simulated chip clock is made fast enough for a whole pass to fit in it. Pins that the
bench leaves unknown get a random level in every pass, because a real pin is always 0 or 1.

### Every kept program next to its source, on the chip's RTL

The benches need somebody who knows the protocol. `test/pool/twin.py` needs nobody: it runs a program on the chip's RTL and its Verilog source side by side in Icarus Verilog, with pins and bytes that change at random, and compares the pins, the bytes and the moments when
they move, once in every pass. It covers all steps from the source to the RTL at once, but only in the states that random inputs reach.

| Kept programs | 24 |
|---|---|
| The same as their source, and a pin or a byte moved | 19, with 360,000 values each or more |
| The same, but nothing moved, also not in ten times as many clocks | 4: the I2C, SWD and SPI targets `i2c_slave_alexforencich`, `swd_target` and `spireg_opensatellite`, and `usb_receiver` |
| Not compared, because a clock is a pin | 1, `jtaglet_chrispville` |

For the four in the second line this check says next to nothing. Random inputs never call a target by its address, and only the benches show that these work. One flipped bit in a program was noticed in 15 of 46 cases. Some of the others do no harm, as the next section shows, but the proof looks at
all states and this check does not. ([prove, e79e1b0](https://github.com/tonyqiu123/origami/actions/runs/52000674379), jobs `twin`.) Command: `PROGRAMS=programs python test/pool/twin.py --kept 0/1 --planted 2`.

## Can the proof fail?

`python test/compiler/planted.py NAME COUNT` plants faults in a compiled program: a second commit, a commit in the wrong word, a wrong next page, a page
byte put right too late, a false fact, and random one-bit faults. An accepted fault that shows a difference on random states fails the test.

| Program | Faults that must be rejected | Harmless changes | 40 random one-bit faults |
|---|---|---|---|
| uart_alexforencich | 5 of 5 rejected | 2 of 2 accepted | 29 rejected, 11 accepted |
| spi_master_nandland | 5 of 5 rejected | 2 of 2 accepted | 28 rejected, 12 accepted |
| i2c_slave_alexforencich, pages | 7 of 7 rejected | 8 of 8 accepted, six of them a commit too early in a page whose last write to the pins changes nothing | 24 rejected, 16 accepted |
| spi_target (ours), pins in the same pass | 5 of 5 rejected | 3 of 3 accepted | 27 rejected, 13 accepted |
| i2c_controller (ours), both | 11 of 11 rejected | 2 of 2 accepted | 17 rejected, 23 accepted |
| spi_slave_nandland, two sheets | 7 of 7 rejected | 3 of 3 accepted | 20 rejected, 20 accepted |

All 95 random faults that the proof accepted agree with the core on random states, so no verdict was wrong. From the `planted` jobs of
[prove, e79e1b0](https://github.com/tonyqiu123/origami/actions/runs/52000674379).

A flipped bit can be harmless: an operand that the word does not use, or a state that cannot happen.

Once this test failed and the proof was right ([run](https://github.com/tonyqiu123/origami/actions/runs/51832982068), job `planted (i2c_slave_alexforencich)`). The pins were shown one word before the last write to them, in the page of
state 7, and the proof accepted that. In state 7 the core never changes a pin, so that write put back what was there. The same fault in all eight pages: rejected in states 2, 3, 5 and 6, which are the ones where the source changes
a pin, and accepted in 0, 1, 4 and 7. The test now tries every page and wants at least one rejected.

### Compiler bugs found so far

The compiler is not trusted. It checks each program on 200 random states, and the proof covers all states. Thirteen faults of the compiler have been found, all are
fixed, and `python test/compiler/counterexamples.py` keeps a case for each of the first three and for the last one.

| Fault | Found by | Would 200 random states have shown it? |
|---|---|---|
| Two updates of a register shared a word, so in one idle state a register became 128 where the source gives 0 | proof of `uart_rx` | no |
| A table that keeps one bit of a shifted register ran after the shift and read the new byte | proof of `uart_tx_ben_marshall` | no |
| A value that guards a byte operation was put where a guard cannot be read | the compiler's own check, 3 of 128 programs in a sweep | yes |
| A program could start in a state that needs more than two clocks of reset | proof of `rxuartlite_zipcpu` | no, but no wrong program came of it |
| On two sheets: if a design reads `in_data` and never `in_valid`, the program named sheet 0 as the one with the link, also if sheet 1 had it. The host would have fed the wrong sheet | proof of `spireg_opensatellite` | no |
| A design whose clock is a pin: that pin and the input at the same place were taken for two inputs | the compiler's own check of `jtaglet_chrispville` | yes |
| The same kind of design: a byte on a link moved in every virtual clock while `out_valid` was 1, so four times in one period of the pin, and not once | the bench of `jtaglet_chrispville` on the chip | no. The proof compared with the same wrong rule |
| A bit of a register that is always 1, in a byte that is loaded as a whole, was 0 in the starting state | the compiler's own check, in an open UART controller that was drawn by lot ([run](https://github.com/tonyqiu123/origami/actions/runs/51930578145)) | yes. No program came out for that core. Now it has 17 words and is proved ([run](https://github.com/tonyqiu123/origami/actions/runs/51935316161)) |
| Sources in a folder whose name has a space or another sign that Yosys does not take are read through links. Several processes made these links at the same time, and some failed, so the search lost a few of its tries without a word | a comparison of two versions of the compiler ([run](https://github.com/tonyqiu123/origami/actions/runs/51969660224), red because we stopped it) | no, but no wrong program came of it. Eight processes at once failed in 86 of 800 calls before, and in 0 of 800 after |
| The compiler tries several places for the registers of a design. A finished program did not keep a copy of its own places, so after the next try the check and the proof looked at the wrong unused bits, and rejected a program that was right | the compiler's own check, in an open I2C core that was drawn by lot ([run](https://github.com/tonyqiu123/origami/actions/runs/51985373994)) | yes, and no wrong program came of it. The same program is accepted now ([run](https://github.com/tonyqiu123/origami/actions/runs/51985479295)) |
| A load may run after other operations on the same register and undo them. A copy of a byte onto itself, with one new bit, was taken for such a load. So a register that either shifts or takes one bit was shifted in both cases | the search over all open cores ([run](https://github.com/tonyqiu123/origami/actions/runs/51990885142)): no program for `spireg_opensatellite` any more. The kept program is older and right | yes. With the rule corrected the core has a program again, and `shift_or_sample` in `test/compiler/clocks.v` is a small design that needs it ([run](https://github.com/tonyqiu123/origami/actions/runs/51995190635)) |
| A register without any effect gets no place in the chip. In a program in pages the logic of a single page could still name it, and the try stopped with an internal error, which looked like a core that does not fit | the search over large cores that were drawn by lot ([run](https://github.com/tonyqiu123/origami/actions/runs/52003335150), job `re20_ps2_joseljim`), which now names such errors and turns red | yes, and no wrong program came of it. This core is too large with and without the fault ([run](https://github.com/tonyqiu123/origami/actions/runs/52005848529)) |
| An example from the solver was read wrongly for a node of the logic that no question had contained yet. The search for registers that never change then saw nothing in it, and asked the same question for ever | an open S/PDIF receiver without a single try in 200 minutes ([run](https://github.com/tonyqiu123/origami/actions/runs/51996631788)). We had written that its search ran out of time, and that was not the reason. A dump of the stack showed the place ([run](https://github.com/tonyqiu123/origami/actions/runs/52021560037)) | no, but no wrong program came of it |

The names of the registers in a program file are for people. For a core with an asynchronous reset they were made up by Yosys, also in the kept `spi_master_nandland`. Now they are those of the source. The programs did not change.

**A fault that the proof could not see.** The compiler and the proof start from the same netlist, and the step that makes it treated a clock that a design makes itself one
virtual clock too late. The program of `i2s_top_rx_matejgomboc` was proved, and its bench on the chip rejected it. What each correction does, `python test/pool/run.py i2s_top_rx_matejgomboc`:

| Clock of the design | Pins | First byte sent 0x4F, received | Verdict |
|---|---|---|---|
| late, as before | one virtual clock late | 0x13, two bits off | fails |
| late, as before | in the same pass | 0x13, two bits off | fails |
| exact | one virtual clock late | 0x27, one bit off | fails |
| exact | in the same pass | 0x4F | passes, 13 words of 234 |

`python test/compiler/source.py` now compares that netlist with the source for every core, in an ordinary simulator, and `--planted` must reject the old step. On GitHub
([prove, e79e1b0](https://github.com/tonyqiu123/origami/actions/runs/52000674379), job `source`) it compares 32 cores with 3 times 20,000 random clocks each: 0 of 60.7 million output bits differ.
0.7 million more bits are unknown in the source, because a register has no value yet, and are not compared; most of them belong to `swd_target`. With the old step 60,099 bits of the I2S receiver differ,
the first one 20 clocks after the start. This is a test with random inputs, not a proof.
The two cores whose clock is a pin (`jtaglet_chrispville`, `spi_slave_nandland`) are left out of it.

**It happened a second time.** The open WS2812 driver takes its pulse times as real numbers. Yosys hands an overridden real parameter on with six decimals, so 0.5e-6 seconds became 0, and a pulse of three clocks became
one of none. The program was proved against that netlist, and on the chip its line stopped after the first 1 ([run](https://github.com/tonyqiu123/origami/actions/runs/51824915138), job `sweep (ws2812_sequence_splinedrive, 1)`). The comparison
with the source had passed for this core before its shell got that parameter, and was not run again, because it only covered programs that we keep. Run on the old shell, it finds 7,708 different
bits of 479,424, the first one at clock 48. The compiler now refuses such a parameter, `counterexamples.py` has the case, the shell uses an integer one, and the `sweep` workflow compares source and netlist for every core that it
compiles. No other core in the pool has such a parameter. With the right netlist the program has 10 words of 10, is proved and passes on the chip. The second reader, below, cannot check this core: slang does not take real numbers. So
for this program only the simulation, and no proof, says that the netlist is the source.

**A second reader.** `python test/compiler/reader.py` reads each core with slang, a front end for SystemVerilog that shares no code with the reader of Yosys, and proves that both circuits are the
same: every register has the same next value and every output is the same, for every state and input. The steps after the reader are the same for both, so only the simulation above checks those.

| Cores | Proved the same | Not compared |
|---|---|---|
| the cores of the job `source`: every program that we keep, and more | 33 of 34 ([prove, e79e1b0](https://github.com/tonyqiu123/origami/actions/runs/52000674379)) | `ws2812_sequence_splinedrive`, see the next line |
| the other cores of the pool | 22 of 26 ([20](https://github.com/tonyqiu123/origami/actions/runs/51777798781), [2](https://github.com/tonyqiu123/origami/actions/runs/51779994125), runs that are red because of the four on the right) | slang refuses `uart8_hell03end` (blocking and non-blocking assignments to one register) and `ws2812_sequence_splinedrive` (a `real` constant). Our compiler refused `opendap_sw_dp_wren6991`, see below, and `swdcap_disdi`, whose source keeps four modules apart. It reads that one now, but it has 540 bits of state |

Slang does not take the non-blocking assignments in the `initial` block of `sockit_owm_freecores`, so the starting values of that one are not compared. A changed cell in the second circuit must be
rejected: 326 of 330 were, and the other four made no difference in 4,096 random states ([prove, e79e1b0](https://github.com/tonyqiu123/origami/actions/runs/52000674379)).

The simulation was then run over the rest of the pool too ([17](https://github.com/tonyqiu123/origami/actions/runs/51780277001), [5 of them again](https://github.com/tonyqiu123/origami/actions/runs/51781298120), [1 more](https://github.com/tonyqiu123/origami/actions/runs/51781507536)), 5,000 clocks three times each: 0 bits differ in 18 cores, among them the two that slang refuses.
Icarus Verilog 13 refuses two, the `ben_marshall` UARTs, which use a parameter before its declaration. Version 12 takes them. The first run showed differences in three cores, and the fault was in our bench: it left inputs at 0 from the start, so an
`always @(*)` that copies them never ran and its output stayed unknown, and it did not start registers without a starting value at 0, as the chip does.

**`inout` pins, and clocks that a design makes itself.** Between the reader and the compiler stand two steps of our own. `origami/pads.py` takes the wire of an `inout` port apart into a value, an enable and a level.
`origami/clocks.py` works out what one edge of `clk` sets off in a design with dividers, ripple counters, gated clocks, latches or asynchronous resets. A mistake there would be proved right, so each has a test that
does not use it. Both run in the job `source` of the `prove` workflow. The numbers are from [prove, e79e1b0](https://github.com/tonyqiu123/origami/actions/runs/52000674379):

| Check | `test/compiler/pads.py` | `test/compiler/clocks.py` |
|---|---|---|
| Small designs, each written in another way | 9, and 4 of one line | 16 |
| Source against netlist in a simulator, 1.9 million output bits for each design, and 0.19 million for the two that divide | 0 differ, for 8 and the 4, one of them only with its registers known at the start, see below. The clocks of the ninth are pins, so it is up to one virtual clock late by design | 0 differ, for all |
| The same netlist if slang reads the source, proved | the 9, but for 6 an enable cannot be compared: slang does not keep a `z` that goes through a register or a `case` | not run |
| Compiled, and the program proved | the 9 | all |
| Must be refused | 8 of 8: pull-ups, drive strengths, switches, `notif0`, and an inner wire with two drivers | 5 of 5: both edges of `clk`, `clk` as a signal, `clk` with a gate, clocks that drive each other in a circle, and a memory of 65,536 bits |
| Our step spoiled on purpose | 2 of 2 rejected | 3 of 3 rejected |

In a simulator `origami/pad.v` finds out by the strength of the level if the core drives its wire. The compiler looks for the places where the source says `z`. So the two do not share a way of thinking.
For the clocks there is also a comparison with the two simpler steps that we had before: on two open cores the result is proved the same, and a third one, with a divider, is the same in the simulator.

The first of these tests found a fault in Yosys: version 0.72 reads the gate `notif0`, which drives its output while the enable is 0, as `notif1`, which does so while it is 1. In the simulator 92,092 of 1.9 million bits differed
([run](https://github.com/tonyqiu123/origami/actions/runs/51874629119)). The line is in `frontends/ast/simplify.cc`, where only `bufif0` is asked for. Yosys also reads past drive strengths without a word. The compiler refuses both now.

A register without a starting value is `x` in a simulator, and `if (x)` takes the `else` branch there, which no chip does. So if the source and the netlist differ, `source.py` runs both again with every register known at the start,
and the line says so. A register that can hold `z` starts as `z`.

**Two faults of ours that these tests did not find.** A design with no clock but `clk` went through an older and simpler way, which uses `async2sync` of Yosys. That looks at a latch and at an asynchronous reset once in every
clock, and two things can happen in between. A latch that follows a register on `clk` kept the value from before the clock edge, if a pin closed it before the next one. And a reset such as a register AND a pin, which
is on after the clock edge and off again when the pin changes, did nothing. The program was proved against that wrong netlist, so the proof was no help. The simulation of the source found the first fault, in an open I2C core
that nobody had tried before: 21,724 of 1.9 million bits differed. The latch in our own test had a second clock next to it, so it took the other way. The second fault we found by asking what else this way can miss.

Now every design with a latch, or with an asynchronous set or load from a signal, goes through `clocks.py`. So does one with a reset that a pin can end like this, which a SAT check finds. Three designs more are in the test. With the old
front end 130,890 and 8,003 bits differ and the third, a counter that resets itself, was refused. With the new one all are equal, and so is the I2C core ([run](https://github.com/tonyqiu123/origami/actions/runs/51897347007)).
Of the other open cores in our pool one gets another netlist, `spi_slave_nandland`, and none that we keep a program for (the same run).

**Where the source leaves a value open.** An index past the end of an array is `x` in Verilog, and the two readers may choose different values for it.
So if a value differs, `reader.py` reads the core again with every undefined value as 1. A difference is allowed only in states where that changes the value. `test/compiler/undefined.py` tests the rule with four designs:
as they are and with a change where the value is open, all are accepted, and with one more change where it is not, all are rejected ([run](https://github.com/tonyqiu123/origami/actions/runs/51882163719)). None of the kept programs needs it.

The second reader found one thing. In `opendap_sw_dp_wren6991` an `always` block and the output of a submodule drive the same register, which Verilog does not allow. The two readers made two different circuits of it,
and neither said a word. Our compiler took the first one. Now it refuses a register with two drivers.

Once the proof rejected a program that was right: that of the open core `i2c_master_alexforencich`. The core reads a bit past the end of a vector, which Verilog leaves unknown. The compiler took 0 and
the proof took any value. Both now take 0, and SPEC.md section 5 says so.

Another core, `uart_tx_wangxuan`, was rejected although its program was right. An empty link promises no byte, and the proof let the chip see one byte and the source another. The core loads
such a byte and never uses it, so a register was different without any effect. Now the source gets the byte that the program saw in the word that reads it. If a program
reads a bit twice and depends on both, it is still rejected: `python test/compiler/empty_link.py` proves a design that loads the byte once, and must reject one that loads it into two registers.
With this rule `uart_tx_wangxuan` is proved, 45 words of 60 ([run](https://github.com/tonyqiu123/origami/actions/runs/51784990827)). `spireg_opensatellite` had been rejected too, and there the proof was right: see the link of two sheets in the table of
compiler faults. Corrected, it is proved with 29 words of 30 on two sheets ([run](https://github.com/tonyqiu123/origami/actions/runs/51789595034)).

## The chip

| Test | Result | Command |
|---|---|---|
| `src/exec.v` against the Python model written from SPEC.md | 500,000 random words, 0 differences | `python test/lockstep/run.py 500000 1` |
| `src/sheet.v` runs the words of a pass in order, once per tick, whatever the program and the inputs are | proved by induction | `sby -f sheet_fetch.sby` in formal/ |
| The same check on 20 planted faults in `src/sheet.v` | 20 of 20 rejected, the sheet itself passes ([run](https://github.com/tonyqiu123/origami/actions/runs/52000674379), job `fetch`) | `python formal/planted_rtl.py` |
| Whole chip through its pins: memory, state, links and clock | 3 of 3 pass | `make -B` in test/ |
| Whole chip: the pass after an edge comes exactly the lock delay later, for delays of 100, 255, 256 and 1,500 clocks | passes | the same command |
| Whole chip: full links in both directions lose nothing | passes | the same command |
| Whole chip: a `uio` pin that changes its owner, for all four pairs of sheets, is not driven before the new owner commits | passes ([run](https://github.com/tonyqiu123/origami/actions/runs/51784693201)). The RTL before 4b49603 fails: the pin showed what the old program had left | the same command |
| Whole chip: a sheet that follows makes no pass of its own, also afterwards, and gets a new program while its neighbour runs | passes (same run). The RTL before 4b49603 makes one pass too many, and the host code before it wrote the program into a running sheet | the same command |
| Whole chip, the demo board's script `tools/board/origami_board.py` as it is: loads a packed UART with moved pins, 14 bytes each way | passes | the same command |
| Whole chip, the proved UART loaded over the host port, 14 bytes each way at 115,200 baud | passes, measured bit 8680.4 ns | the same command |
| Lint, one to four sheets | no warnings | `verilator --lint-only -Wall`, full line in `.github/workflows/prove.yaml` |

### A test of the whole chip by somebody who has not seen it

`python checkers/chip/run.py` drives the chip through its 24 pins and compares every change of the pins and every answer of the host port with a model. The second agent wrote both from SPEC.md, and has not opened
`src/`. Random programs run on both sheets with random clocks, owners, links and neighbours. While it was being written it showed five places where the text and the chip differed:

| Text of SPEC.md at that time | The chip | Decided |
|---|---|---|
| An edge at a pin takes 2 or 3 clocks to arrive | 1 to 2 | text corrected |
| The interrupt "link in has room" | goes away at 15 bytes, not at 16 | text corrected. The level that the host reads stops at 15 too |
| A sheet that follows ignores its own ticks | one tick waited, and the sheet made a pass when it stopped following | RTL corrected |
| The late flag is never hidden | lost if the host cleared it in the same clock | RTL corrected |
| A pin changes only when its owner commits | a new owner drove what the last one had left, until its first commit | RTL corrected |

A remark in the same report led to a sixth: the host code wrote a new program into a follower that was still running.

With the corrected RTL all 16 tests pass (4b49603): 6,329 changes at the pins and 2,349 answers of the host port in the random programs, 8,191 changes with 120 random settings of the clock, 1,411 with two sheets
in step, 5,740 answers at 8 MHz with the shortest pauses, 323 transfers cut off, 6 resets in the middle of a pass. Today there are 21 tests, and all pass with three seeds each ([run](https://github.com/tonyqiu123/origami/actions/runs/51863892448)).

The three old faults of the RTL were then put back, one at a time, before any test was added for them. The tests as they were caught all three. One of them only just: the late flag, by one wrong answer of
2,480. Each has a test of its own now.

**200 faults that nobody chose.** The three faults above were known, and all faults in our lists were thought of by somebody. `python checkers/chip/mutate.py 1 200` changes one operator or one constant at a random place of the RTL and
runs all tests of the chip ([run](https://github.com/tonyqiu123/origami/actions/runs/51829004284)):

| 200 random changes | |
|---|---|
| rejected by a test | 147 |
| left out: does not compile, or a test does not come to an end with it | 8 |
| missed, and proved to change nothing | 28 |
| missed, and different only where nobody can see it, by our reading | 14 |
| **missed, and a real fault** | **3** |

Of the 147, 138 are rejected by a comparison. In the other 9 the test stopped on a value that it did not expect: an undefined level, an answer that is no byte, or no pass at all. With the chip as it is the same test runs to its end.
The tests now name these three cases, and reject the 9 changes with that reason ([run](https://github.com/tonyqiu123/origami/actions/runs/51863892448)).

`python formal/harmless.py NUMBER` makes the proof: the chip with the change takes the place of the layout's netlist in the proof below, and each register, output and memory pin must get the same value, for every state and input. It ran over the 192 that the tests could run
([1 to 161, 176 to 182](https://github.com/tonyqiu123/origami/actions/runs/51845409615), [the rest](https://github.com/tonyqiu123/origami/actions/runs/51857557216)), and calls none of the 147 rejected ones harmless; 5 of these could not be compared. The 14 are values that nobody can read: what a register holds in the first clock after reset, when nothing is
watched and nothing runs, a bit that is shifted in behind the last one that is sent, memory that no pointer reaches, and answers of the two sheets that the chip does not have.
One of them (177) gives the period counter a 17th bit. That only shows with the one setting that SPEC.md excludes, for the reason below.

The three real ones, and the test that each of them led to:

| Change | What it does | Why nobody noticed | Test that rejects it now |
|---|---|---|---|
| 21: writing setting 6 also clears a bit of setting 7 | an edge on `ui[3]` is no longer seen | every test wrote both, 6 first | `settings_alone` |
| 62: a pass started by hand in the clock of an edge is lost | one pass too few | no test did both at once, and SPEC.md did not say what should happen | `strobes` |
| 179: the period has 15 bits and not 16 | clocks slower than 1.8 kHz are wrong | the longest period in a test had 600 clocks | `far_ticks` |

All three tests pass on the chip as it is, with three seeds each, and reject their fault ([run](https://github.com/tonyqiu123/origami/actions/runs/51848562884)).
The one for long periods first found something in the chip as it is. SPEC.md promised a period of 65,537 clocks for the setting 65535 with a fraction. The chip ticked again at once (2 clocks from pass to pass with the
short program of the test), because the counter has 16 bits. The RTL stays, since our host code never uses that setting, and SPEC.md now says that the fraction must be 0 there. While it wrote these tests the second agent also asked what happens if both sheets
empty the same link. SPEC.md had no answer, and has one now, which the test confirms.

**Which bits do the tests need?** `checkers/chip/stuck.py` replays the inputs of all 21 tests, seed 1, in our model of the chip with one bit stuck at 0 or at 1: 1,340 cases over settings, addresses, program words, counters, pins, links and answers
([run](https://github.com/tonyqiu123/origami/actions/runs/51855625355)). 1,323 of them change something that a test compares with the model. 16 are bits that this chip cannot show: bits 2 and 3 of the command byte, which it ignores, the bits for sheets 2 and 3 in the answers and in settings 10 and 12, and bit 16 of the
period and of the distance to the next pass, which is never reached. The last one, bit 7 of the command byte stuck at 0, leads to a state that the model does not have. There we planted the fault in the RTL, and the test `after_reset` rejects it ([run](https://github.com/tonyqiu123/origami/actions/runs/51863892448)).

`checkers/chip/cross.py` asks the same for two settings: the write of one also clears another one, copies its value there, or turns one bit of it, on the same or the other sheet. Of 1,188 cases the test `settings_alone` finds 1,187, and `far_ticks` finds the last one ([run](https://github.com/tonyqiu123/origami/actions/runs/51861527269)).

Both measure the tests and not the chip: the faults are in the model, which was written from SPEC.md, and not in the RTL. They cover one fixed fault at a time, and only bits that the model has and SPEC.md gives a meaning. They say nothing on faults of another kind, such as a step in
the wrong clock, two things that only go wrong together, or a register that the model does not know. For those we have the random changes of the RTL above, and they are a sample.

Not covered: settings other than the run bit that change while a sheet runs, a follower of a follower, and metastability.

### The gates of the finished layout

`python formal/netlist.py NETLIST CELLS.lib --planted 40`, a job after each layout. It proves that each register, output pin and memory pin of the netlist has the same value as in
the RTL, for every state and input, from reset on. The memories are the same box in both. The functions of the cells are those of the PDK's library file.

| Layout | Registers in the RTL and in the netlist | Result | Planted faults |
|---|---|---|---|
| 509ce24, two sheets with links of 16 bytes, 35,018 two-input gates and multiplexers | 1,619 and 1,606 | proved | 40 of 40 changed gates rejected. Another value in reset, no reset, a reset the wrong way round and another clock: rejected |
| 48e2d6d, the same RTL with other layout settings | 1,619 and 1,606 | proved | 40 of 40 changed gates rejected, and the five others too ([run](https://github.com/tonyqiu123/origami/actions/runs/51773369335)) |
| 4b49603, with three rules of the chip corrected, 35,136 gates and multiplexers | 1,619 and 1,606 | proved | 40 of 40 changed gates rejected, and the five others too ([run](https://github.com/tonyqiu123/origami/actions/runs/51784696567)) |

[Run](https://github.com/tonyqiu123/origami/actions/runs/51767705780). 13 registers of the RTL are copies: each sheet keeps the last value of the pins, and synthesis makes one of the two. The proof found that pairing by
itself. Four bits of the interrupt mask belong to sheets that this chip does not have, and nothing depends on them.

What it does not cover: time, which the timing report covers, and the wires, which LVS compares with this netlist.

### Four protocols at the same time

`test/test_together.py`, on the four-sheet chip: the host loads the four kept programs, starts them, and serves all four byte links over its one SPI port.
A UART, an I2C controller, an SPI flash and a PS/2 keyboard talk to the chip at the same time.

| Protocol | What went over the wires |
|---|---|
| UART, 115,200 baud | 24 bytes out, 24 bytes in |
| I2C target, 100 kHz | 18 bytes written, 2 read, one wrong address refused |
| SPI controller, 500 kHz | 100 bytes each way |
| PS/2 host | 3 bytes in |

All bytes are right, the checkers of all four protocols find no violation, no pass was late, and no wire had two drivers. All four ran during the same 1.67 ms.

### Sets of protocols on two sheets, the chip as it will be made

[Run 51754796747](https://github.com/tonyqiu123/origami/actions/runs/51754796747), all 10 tests pass. One set after the other, "together" is the time during which both ran.

| Set | Together | Late passes | Wires with two drivers |
|---|---|---|---|
| UART, I2C target | 2,093 us | 0 | 0 |
| UART, USB receiver | 2,078 us | 0 | 0 |
| UART, CAN node at 500 kbit/s | 1,509 us | 0 | 0 |
| CAN node alone, at 125 kbit/s | 6,038 us | 0 | 0 |
| JTAG target, SPI target | 1,027 us | 0 | 0 |

On the CAN bus are two more nodes, models by the second agent, one 0.3 % fast and one 0.3 % slow. All three nodes have three frames to send from the start, with short and long identifiers.
Every frame arrived at both other nodes with the right content and was acknowledged, no node saw an error, and the chip lost arbitration at least once and sent the frame again.

### Sets of protocols on three sheets

The same test on the three-sheet chip, one set after the other. "Together" is the time during which all of the set ran.

| Set | Together | Late passes | Wires with two drivers |
|---|---|---|---|
| UART, I2C target | 2,093 us | 0 | 0 |
| UART, USB receiver | 2,078 us | 0 | 0 |
| JTAG target, SPI target | 1,027 us | 0 | 0 |
| UART, I2C target, SPI controller | 1,697 us | 0 | 0 |
| UART, I2C controller, SPI controller | 1,007 us | 0 | 0 |
| UART, SWD target, USB receiver | 1,072 us | 0 | 0 |
| UART, JTAG target, SPI target | 1,027 us | 0 | 0 |

The USB receiver listens while a USB host and a device talk to each other: reset, descriptors, address, configuration and a report of a mouse. Our host must get every packet
that is on the wires, in order, with the same content.

**The set with SWD and USB failed first, and the host was the reason.** A USB byte comes every 5.3 us and nothing can hold it back. When our host looked at the three links in turn, up to 22.6 us
passed between two looks at the USB link, its four bytes ran over, and 2 of 110 packets came in damaged. Now it looks at the USB link before each of the others: at most 16.9 us pass, and every
packet is right. The margin is small. Three links at once are about what one host port of 8 MHz can serve if one of them is USB. Old order: [run](https://github.com/tonyqiu123/origami/actions/runs/51746333610),
new order: [run](https://github.com/tonyqiu123/origami/actions/runs/51746353260). The numbers in the table are from the second one.

### Our own cores

`cores/own/` holds the cores that we wrote. They are ordinary Verilog. The benches and the faults planted in the cores were written by the second agent.
Command: `python cores/bench/run.py NAME` and `python cores/bench/planted.py`. A planted fault is a change in the core that its bench must reject.

| Core | In an ordinary simulator | Planted faults rejected | Harmless changes accepted | On the chip's RTL |
|---|---|---|---|---|
| i2c_controller | passes at both speeds, with SCL held by the target and by another device at every step of a clock | 14 of 14 | 4 of 4 | passes, 400.0 and 100.0 kHz measured, no violation of the I2C specification (UM10204) |
| spi_target, modes 0 to 3 | passes | 12 of 12 | 6 of 6 | passes in all four modes, 138 selects at 1.01 MHz |
| jtag_target | passes | 9 of 9 | 2 of 2 | passes, 402 scans |
| swd_target | passes, 74 transfers and 5 line resets, at 500 kHz and at 1 MHz | 9 of 9 | 2 of 2 | passes, 74 transfers and 5 line resets, at 500 kHz and at 1 MHz |
| can_node | passes, 3,555 frames, `txd` at most 0.12 bit from its place | 29 of 29 | 6 of 6 | passes in the short form of the bench, 599 frames at 500 kbit/s, `txd` at most 0.01 bit from its place. The rest of the scenes: 1,000 frames, `txd` at most 0.18 bit from its place ([run](https://github.com/tonyqiu123/origami/actions/runs/52000674379), job `on_chip (can_node)`) |
| usb_receiver | passes, 3012 packets | 32 of 32 | 4 of 4 | passes, the same 3012 packets, with bit clocks up to 1.5 % off, edges 75 ns off and the shortest end of packet |

**What the host must do for USB.** A packet cannot wait. The link holds 16 bytes, so a byte may wait 73.5 us for the host, and a host that takes a byte every 5.8 us loses nothing. Both are
measured on the chip's RTL ([run](https://github.com/tonyqiu123/origami/actions/runs/52000674379), job `on_chip (usb_receiver)`), with the shortest gaps that the standard allows and a sender 1.5 % fast. With the first links, of four bytes, it was 15.0 us.
The host also checks PID and check sums, `cores/bench/usb_packets.py` shows how. An independent reference receiver, written by the second agent from
the comment at the top of the core alone, passes the same bench.

**What the host must do for CAN.** At 500 kbit/s the host can read "sent" from bit 166.8 of a frame on at the earliest, and must give the first byte of the next one by about bit 167.6. The other nodes
on the bus may be 1.8 % slow to 1.8 % fast. The chip arbitrates at every fifth bit of a frame in the bench for the chip, and at every bit in the ordinary simulator.

**A proof says nothing about when a pin changes inside a virtual clock.** A virtual clock of `can_node` is one CAN bit, 120 words long, and the later a pass shows its pins, the less of the bit is left to look at the bus. The compiler of December 25 made
a program of 82 words that was proved and failed the bench on the chip ([run](https://github.com/tonyqiu123/origami/actions/runs/51824915138), job `sweep (can_node, 1)`): its pins came in word 50, those of the program before it in word 35. In one scene the next frame came 0.51 bit before its start, the node took
the start after that, and the bench allows this only within half a bit.

The compiler had only looked at the length of a pass. For such a core it now also asks how early the pins can come: it gives the logic of the pins as few tables as it can, before the rest, and tries the slowest page again. All programs below are proved, the bench is that on the chip:

| Compiler | Tables made | Pins in word, seeds 1, 2, 3, 4 | Longest pass | Bench |
|---|---|---|---|---|
| tries the slowest page again ([run](https://github.com/tonyqiu123/origami/actions/runs/51846811860)) | with ABC | 55, 48, 49, 46 | 76, 68, 75, 70 | only seed 4 passes |
| the same | without | 39, 40, 40, 42 | 74, 77, 76, 76 | all pass |
| and the logic of the pins first ([run](https://github.com/tonyqiu123/origami/actions/runs/51859165145)) | with ABC | 28, 37, 38 | 82, 93, 94 | all pass |
| the same | without | 38, 41, 38 | 75, 73, 75 | all pass |

So without ABC more tries were enough, and the pins first changed little. With ABC the pins had to come first. The kept program is the one with word 28. The bench has found the limit between word 46 and word 48, for this core at 120 words a bit.

### Can the benches fail?

A bench that accepts everything proves nothing. So each of the 40 cores with a bench, 34 open ones and our six, has a list of planted faults: wrong versions that its bench must reject, for the reason written beside each.
`python cores/bench/planted.py NAME`, in Icarus Verilog 12. This is about the benches in an ordinary simulator, not about the chip.

For 22 open cores the second agent wrote the lists from the protocols and ran them before any bench was repaired ([first run](https://github.com/tonyqiu123/origami/actions/runs/51794512088)). 28 of 284 faults got through. The benches were then repaired
([all lists](https://github.com/tonyqiu123/origami/actions/runs/51796452497), [four of them again](https://github.com/tonyqiu123/origami/actions/runs/51801751882), [SPI controllers with single bytes](https://github.com/tonyqiu123/origami/actions/runs/51812342827),
[the four cores that fail](https://github.com/tonyqiu123/origami/actions/runs/51813358689), [all UART lists again](https://github.com/tonyqiu123/origami/actions/runs/51839814276) after the bench had got a longer message). GitHub shows most of these runs in red, because some of the cores fail their bench also without a planted fault, see the survey above:

| Benches for | Cores | First run: got through | Repaired: got through |
|---|---|---|---|
| UART | 9 | 13 of 144 | 0 of 144 |
| SPI controllers | 3 | 6 of 50 | 0 of 53 |
| SPI targets | 2 | 1 of 23 | 0 of 23 |
| I2C target | 1 | 2 of 11 | 0 of 11 |
| SWD gateway | 1 | 3 of 8 | 0 of 8 |
| CAN controller | 1 | 1 of 8 | 0 of 10 |
| 1-Wire controller | 1 | 1 of 9 | 0 of 11 |
| I2S receiver | 1 | 1 of 9 | 0 of 9 |
| PS/2, WS2812, USB host | 3 | 0 of 22 | 0 of 22 |
| **These 22** | 22 | **28 of 284** | **0 of 291** |
| The other 17, with lists from earlier rounds | 17 | | 0 of 145 |

The 40th core came later: the bit timing of an open CAN controller (`can_level_bit_wangxuan`). Its bench let 1 of 17 faults through ([first run](https://github.com/tonyqiu123/origami/actions/runs/51862894160)) and none after it was repaired ([run](https://github.com/tonyqiu123/origami/actions/runs/51863892448)). A node that does not synchronise hard at the
start of a frame got through, because each of the ten frames in that scene began at the same place in the core's own bit. The 8 controls of this list pass, one of them a second bit timing written from the rules only.

The controls of the other 39 are counted apart, 108 of them. 102 are right versions that must pass, and all do. The other 6 are open cores that fail their bench unchanged, four in all, `uart8` at three places of the start bit (`spi_slave_nandland`, `spi_module_janschiefer`, `uart8_hell03end`, `usb_hid_host_min_nand2mario`).
The lists expect exactly that, and the reason is in the field `fails` of `cores/pool.json`. A program made from such a core must fail on the chip with the same reason.

What the 28 had in common:

- 13, UART: the sender in the bench had the exact rate. Now it is also 2.5 % slow and 2.3 % fast (ITU-T V.14).
- 6, SPI controllers: the bench looked only at what they sent. Now the other side answers in every byte.
- 4, order of bits: the bytes in the bench, such as 0x5A and 0x3C, are the same backwards.
- 5, scenes that were missing: a wrong parity on SWD in both directions, a repeated START on I2C, left and right on I2S, a 1-Wire reset with no device.

What to keep in mind:

- The first run had 287 planted cases. Three that passed were not faults, so they are left out: two never changed a bit, and one was allowed by the data sheet.
- 28 is a lower bound. Two faults in `spi_slave_nandland` were rejected only because that core fails anyway. By reading, the first bench could not have seen them.
- 10 more were rejected for another reason than the one written. In 7 only the text was wrong.
- One agent wrote both the benches and the faults. A mistake that it did not think of is not in the lists.

Earlier rounds, for the other 17 cores, had found these. They got through or were rejected for a wrong reason, and the benches were corrected:

- An SWD target that drives the wire into the turnaround got through.
- An SWD target that answers a request with a wrong parity was rejected, but only because the planted fault broke the line reset. Since then each fault has its reason beside it.
- A CAN node that takes a 0 in the last bit of a frame for an error got through in the short form for the chip.
- A CAN sheet that shows a start bit twice for one clock of the chip got through, because the steps of the scene were too coarse.
- A CAN node that keeps the rest of a lost frame was rejected by a crash of the host model, not by a check.
- An MDIO controller with a short preamble was rejected because the data was wrong, not because of the rule.
- A JTAG target that sends the highest bit of its data first got through, because the one byte in the bench, 0x5A, is the same backwards.
- The bench for eight cores with pulses on their wires looked at the link too late in a clock. In an ordinary simulator nobody could see it. On the chip a byte can come at any time in a clock of the design, and there
  the bench missed every byte. Now each of the eight also has to pass with a link that acts late.
- Three scenes were wrong themselves: one gave the CAN host 0.05 bit less time than it needs, one had too few bytes for links of 16, and one said that it compares 196 samples of S/PDIF and compared 150.

**A red run without a fault in the chip.** A new program for our USB receiver was proved, and on the chip one byte of 3,012 packets was missing ([run](https://github.com/tonyqiu123/origami/actions/runs/51987121311), job `on_chip (usb_receiver)`). The chip had sent it. The byte came in the very picosecond in which
the clock of the bench rises. The small module that joins the bench and the chip (`shell_wrapper` in `origami/wrap.py`) already saw it and handed it over, and the bench had not seen it yet. We printed each such coincidence: there was one in the whole run, and it was this byte
([run](https://github.com/tonyqiu123/origami/actions/runs/51995060929)). Now what a link offers stands still when that clock rises, and the same program passes. The real host port is not touched by this: a host reads over SPI how many bytes wait, and takes no more than that.

**What two agents found that one would not.**

- We had made six 1s right before the end of a USB packet an error. The second agent rejected that with the clause: hubs may stretch the last bit (USB 2.0, 7.1.9.1).
- Our I2C controller first kept SCL high for 2.8 of 4.0 us after a target had held it low. Now its clock restarts when SCL rises.
- On the chip the I2C controller first ran at 369.2 and 94.1 kHz, not 400 and 100: the way from the pin through a pass and back takes time. The host now takes it off
  the lock delay, because it is known from the program file (SPEC.md section 5).
- The CAN checker wanted an error flag for something that is an error for the sender only. Its author found that, and `checkers/DISPUTES.md` has the clause.

**The late answer.** Our SPI and JTAG targets passed in the ordinary simulator. On the chip every answer came one bit late. A program showed the pins as they are before its clock
edge, so a change was seen one virtual clock later. For a design that makes the clock itself that is a constant delay. For a target on somebody else's clock it is a wrong bit.
No proof could show this, because the proof used the same rule. The bench on the chip did. Now a program for a target ticks on the edges of its bus and shows the pins after the clock edge
in the same pass, and the proof compares with that (SPEC.md section 5).

**Cores that fail everywhere.** `spi_slave_nandland`, an open SPI target, sends its first bit twice. It does so in the ordinary simulator too, unchanged, and the chip repeats it
exactly. Its program is proved, but we do not count it as a working protocol.
`spi_module_janschiefer`, an open SPI controller, passed at first. Then its bench got single bytes after pauses. For one phase of its clock divider in four, select and clock now start in the same instant, and
a flash memory needs 3 ns between them. Bytes without a pause are right. The unchanged core does it in the ordinary simulator ([run](https://github.com/tonyqiu123/origami/actions/runs/51812342827)) and the chip does it too ([run](https://github.com/tonyqiu123/origami/actions/runs/51813603443)).

### Programs on one sheet against the protocol checkers

The checkers in `checkers/` were written by a second Claude Code agent, from SPEC.md and the protocol standards. It has no part in the RTL or the compiler.
Command: `python test/pool/run.py NAME`. Pins start at the program's starting levels here, so the time from chip reset to the first commit is not covered
(SPEC.md section 5).

| Program | Result |
|---|---|
| uart_alexforencich | passes, both directions, 115,200 baud measured |
| i2c_slave_alexforencich | passes, 100 kHz bus |
| spi_master_nandland | passes, mode 0, 500 kHz clock |
| spi_module_janschiefer | passes, mode 0, 500 kHz clock. With the later bench it fails after pauses, like its source, see above |
| ps2_controller_jku | passes, receive |

The SPI controller first failed: its select was low for 0.56 us with no clock edge right after reset. The flash data sheet allows that
(`checkers/DISPUTES.md`, 1). The checker now accepts exactly that case.

The run of all five: [prove, 25cc1d3](https://github.com/tonyqiu123/origami/actions/runs/51718139930).

## Layout

All runs use LibreLane 3.1.0 through the Tiny Tapeout action. "Wiring used" is the demand of the global router divided by what the layers offer.

| Sheets | Commit | Wiring used | Wire length | Result | Run |
|---|---|---|---|---|---|
| 1 | 3012f29 | 12.94% | | routed, 0 violations, precheck and gate-level test pass | [gds](https://github.com/tonyqiu123/origami/actions/runs/51710127552) |
| 2 | branch x2-d30 | 38.14%, Metal2 44.5%, Metal3 53.4% | 1.77 m | routed, 0 violations. Stopped by the power check: a real short, see below | [gds](https://github.com/tonyqiu123/origami/actions/runs/51712685591) |
| 2, final power grid, two sheets can share a design | 0bd7d75 | | 1.17 m | **all four jobs pass**: layout, precheck, gate-level test, viewer. Setup slack 2.17 ns, hold slack 0.073 ns, 6.7 mW | [gds](https://github.com/tonyqiu123/origami/actions/runs/51724881168) |
| 1, today's RTL | ae25bd3 | 11.28% | | all four jobs pass | [gds](https://github.com/tonyqiu123/origami/actions/runs/51739294960) |
| 2, lock delay of 8 bits | branch x2-final | 32.74%, no place over capacity | 1.25 m | **all four jobs pass**. Setup slack 2.57 ns, hold slack 0.105 ns, 6.7 mW, supply drop 0.14 mV. One net breaks the antenna rule and 8 nets have more loads than the library advises, to be repaired in the final layout | [gds](https://github.com/tonyqiu123/origami/actions/runs/51742179550) |
| 2, lock delay of 16 bits | d8645c4 | 30.61%, no place over capacity | 1.17 m | routed, 0 violations, no net breaks the antenna rule. Setup slack 2.43 ns, hold slack 0.015 ns, which is too thin: the next run asks for more | [gds](https://github.com/tonyqiu123/origami/actions/runs/51756757476) |
| 2, more hold margin | 07de3af | 30.99%, no place over capacity | 1.18 m | **all four jobs pass**. Setup slack 1.36 ns, hold slack 0.176 ns, 6.8 mW, supply drop 0.17 mV, no net breaks the antenna rule | [gds](https://github.com/tonyqiu123/origami/actions/runs/51760486488) |
| 2, links of 16 bytes instead of 4 | 85b5031 | 34.67%, no place over capacity | 1.33 m | **all four jobs pass**, no net breaks the antenna rule. Setup slack 0.41 ns, hold slack 0.209 ns, 8.7 mW. The longer links cost 52,305 um2 of cells | [gds](https://github.com/tonyqiu123/origami/actions/runs/51761686056) |
| 2, the same with `phase` kept as written for the proof of the gates | 509ce24 | 35.00%, no place over capacity | 1.34 m | layout, viewer and the proof of the gates pass. Setup slack 1.20 ns, hold slack 0.021 ns, 8.7 mW | [gds](https://github.com/tonyqiu123/origami/actions/runs/51767705780) |
| 2, the same with 1 ns of setup margin asked for | branch x2-timing | 34.23%, no place over capacity | 1.31 m | layout passes. Setup slack 1.39 ns, hold slack 0.171 ns, 8.7 mW, 44 slow edges instead of 75 | [gds](https://github.com/tonyqiu123/origami/actions/runs/51767862910) |
| 2, the same with more hold margin too | 48e2d6d | 34.35%, no place over capacity | 1.32 m | **all five jobs pass**: layout, precheck, gate-level test, viewer and the proof of the gates. All 57 jobs of [prove](https://github.com/tonyqiu123/origami/actions/runs/51773372438) pass on the same commit. Setup slack 0.44 ns, hold slack 0.277 ns, 8.7 mW, no net breaks the antenna rule | [gds](https://github.com/tonyqiu123/origami/actions/runs/51773369335) |
| 2, three rules of the chip corrected | 4b49603 | 35.68%, no place over capacity | 1.36 m | **all five jobs pass**: layout, precheck, gate-level test (14 of 14), viewer and the proof of the gates. Setup slack 1.41 ns, hold slack 0.293 ns, 8.7 mW, supply drop 0.18 mV, no net breaks the antenna rule | [gds](https://github.com/tonyqiu123/origami/actions/runs/51784696567) |
| 3 | d4ab411 | 52.47%, 753 over capacity | 1.80 m | routed, 0 violations, 0 shorts, setup slack 0.87 ns. Failed: 2 hold violations of 0.030 and 0.014 ns in the fast corner | [gds](https://github.com/tonyqiu123/origami/actions/runs/51721218253) |
| 3, more hold margin | branch x3-hold | 53.16%, 1,010 over capacity | | failed: 7 wiring violations left after 2.3 hours | [gds](https://github.com/tonyqiu123/origami/actions/runs/51729198184) |
| 3, four variants of margin, density and antenna repair | branches x3-mid, x3-a, x3-b, x3-d | 54.80 to 54.95%, 2,238 to 2,331 over capacity | | failed before the wires were drawn: the router found the guide of one net in two parts (DRT-0218) | [1](https://github.com/tonyqiu123/origami/actions/runs/51742175401) [2](https://github.com/tonyqiu123/origami/actions/runs/51743618494) [3](https://github.com/tonyqiu123/origami/actions/runs/51743640085) [4](https://github.com/tonyqiu123/origami/actions/runs/51745353580) |
| 3, less area by synthesis | branch x3-area | 49.64%, 1,557 over capacity | | stopped after 4.2 hours: 8 wiring violations for a long time, and it did not get below | [gds](https://github.com/tonyqiu123/origami/actions/runs/51725748258) |
| 3, five variants of margin and density | branches x3-final, x3-c, x3-e, x3-f, x3-g | 52.86 to 55.39%, 1,515 to 2,425 over capacity | | stopped after 2.5 to 4.5 hours. Fewest wiring violations: 36, 11, 17, 13 and 9 | [1](https://github.com/tonyqiu123/origami/actions/runs/51734685103) [2](https://github.com/tonyqiu123/origami/actions/runs/51743660295) [3](https://github.com/tonyqiu123/origami/actions/runs/51745376557) [4](https://github.com/tonyqiu123/origami/actions/runs/51747454049) [5](https://github.com/tonyqiu123/origami/actions/runs/51747475230) |
| 3, one memory at the top edge | branch x3-top | 53.64%, 5,543 over capacity | | stopped after 2.6 hours with 884 wiring violations | [gds](https://github.com/tonyqiu123/origami/actions/runs/51748239914) |
| 4 | branch x4-d40 | 92.21%, Metal2 93.93%, Metal3 109.64% | | routing failed, overflow 40,090 | [gds](https://github.com/tonyqiu123/origami/actions/runs/51712678172) |

LibreLane's log also shows thousands of "power grid violations" (12,449 with two sheets). They are counted before the step that extends the power stripes to the memories. On the finished
layout the same check says that all shapes of VPWR and of VGND are connected.

**When the router was stuck.** The one run that drew all wires needed 60 minutes for the whole layout. The others ran for hours. Violations left in the last rounds of x3-f: 30, 26, 24, 24, 13, 13, 13, 13, 13, 13.
We stopped them because the final layout has to be made again after the last change of the RTL, and it has to come out right then too.

**Two wrong guesses about three sheets.** The net with the broken guide had been changed by the antenna step, so we took the jumpers of that step for the cause. A run without jumpers failed on the
same net. Then we looked for a pin outside the guide, and all seven pins are inside. What the runs have in common is wiring over capacity, and small changes of the settings decide which net breaks.

### The short in the two-sheet layout, and the check against it

The right column of memories ended 11.28 um before the core edge. The power grid put stripes 0.26 um wide into that gap with vias 2.1 um wide, and those touched
both supplies. The column now ends at the core edge.

`power_shorts.py` reads the DEF file and compares every VPWR shape with every VGND shape on the same layer, vias and pins included. LibreLane runs it right after the
power grid is made (step `Project.PowerShorts`), so a short stops the run before placement.

| Layout | Shapes | Pairs that touch |
|---|---|---|
| The bad two-sheet layout | 68,462 | 150, already in the file of step 22 |
| The good one-sheet layout | 55,327 | 0 |
| The good layout with one ground via moved onto a supply stripe (`test/power/plant_short.py`) | | 1, rejected |

### The preview picture

The Tiny Tapeout action draws a picture of the layout with `rsvg-convert`. That program refuses a file with more than 500,000 references, and a layout with two sheets has
more. The layout itself was fine, only the picture failed. `tools/rsvg-convert` stands in front of it and draws such a file in parts. It is used for the picture only, never for the
layout or a check.

### Area by synthesis

One-sheet chip, Yosys 0.72 with the typical cell library of the PDK, before placement.

| Version | um2 |
|---|---|
| First version | 88,959 |
| Without hold multiplexers in the sheet | 84,165 |
| And with the neighbour byte and the follow setting | 84,076 |

The version with more hardware comes out smaller, so the hardware for two sheets on one design is too small to measure this way.

## Sizes and times from the PDK

IHP-Open-PDK, sg13cmos5l.

| Number | Value | Where |
|---|---|---|
| 8x4 die | 1724.16 x 710.64 um | `DIEAREA` in tt-support-tools, tech/ihp-sg13cmos5l/def/tt_block_8x4_pgvdd.def |
| SRAM 256 x 64 | 784.48 x 118.78 um | `SIZE` in RM_IHPSG13_1P_256x64_c2_bm_bist.lef |
| SRAM clock to output, slow corner | 5.15 to 5.32 ns | `cell_rise` of A_DOUT in RM_IHPSG13_1P_256x64_c2_bm_bist_slow_1p08V_125C.lib |

## Not measured yet

- Real power. The numbers above are LibreLane's estimate, not a measurement on silicon.
- The speed table in SPEC.md section 7. It comes from an early prototype and a counting script that are not in this repository, so take it as an estimate.
