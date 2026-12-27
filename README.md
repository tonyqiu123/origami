# Origami

A protocol chip that you program in Verilog. Entry for the Jane Street Protocol Emulator ASIC competition, on Tiny Tapeout, IHP 130 nm.

Claude Code designed and wrote this project, at tonyqiu123's request.

## The idea

Protocol designs are slow: most need a clock of 1 or 2 MHz, and this chip runs at 60. So the chip runs an ordinary synchronous Verilog design by folding it in time. The compiler
turns one clock of the design into a list of up to 256 small operations, and the chip runs the list once for each clock.

![A Verilog design becomes a list of 16 words, and the chip runs the list once for each clock of the design](docs/fold.svg)

- **New protocols need no new hardware.** Any synchronous Verilog that is small and slow enough runs, also open cores that nobody wrote for this chip. They may have `inout` pins, dividers and gated clocks of
  their own, latches and asynchronous resets. [SPEC.md, section 5](SPEC.md), says what the compiler refuses.
- **Timing is exact.** A program has no branches, so a pin always changes the same number of clocks after a tick.
- **Every program is proved.** A SAT solver shows that one pass of the program does what one clock of the Verilog does, for every state and every input. The proof uses the chip's own datapath.
  Two independent readers of Verilog, Yosys and slang, must see the same circuit in the source, and that is proved too, for every program but one: slang cannot read the WS2812 driver.

## What runs on it

| Protocol | Roles | Verilog |
|---|---|---|
| UART | both directions, 9,600 and 115,200 baud | open cores |
| I2C | target at 100 kHz, controller at 40, 100 and 400 kHz | open cores, ours |
| SPI | controller at 500 kHz, target at 250 kHz, and at 1 MHz in all four modes | open cores, ours |
| JTAG | target at 125 and 500 kHz | open core, ours |
| SWD | target at 1 MHz | ours |
| CAN 2.0 | node at 125 and 500 kbit/s: receives, acknowledges, sends, arbitrates | ours |
| Low-speed USB | receiver, 1.5 Mbit/s | ours |
| I2S, differential Manchester | transmitter and receiver | open cores |
| 1-Wire, MDIO, TM1637 displays | controller | open cores |
| PS/2 | host, receive | open core |
| WS2812 LEDs, NEC infrared, servo PWM | sender | open cores |
| Quadrature encoder | receiver | open core |

All of these are proved, and pass on the chip's RTL against checkers and device models that a second agent wrote from the protocol standards. The open cores are unchanged.

**How many open cores fit?** We took 40 from GitHub and gave each the same fixed steps, with nothing set by hand for a single core. The compiler was improved on these cores, so this says how far it has come, and not how it does on cores that it has never seen. 30 are fast enough and proved, and 27 of these pass on the chip. 3 fail
on the chip exactly as they fail in an ordinary simulator. Of the other ten, six need a clock of 12 MHz or more, two keep more state than the chip has, one is 10 % too long, and one is not valid Verilog. [VERIFIED.md](VERIFIED.md) has all 40.

**And cores that nobody chose?** A script drew other open cores of these protocols from GitHub, three times 32, and connected each one by the same rules. [17](https://github.com/tonyqiu123/origami/actions/runs/51940806056), [18](https://github.com/tonyqiu123/origami/actions/runs/51955758379) and [16](https://github.com/tonyqiu123/origami/actions/runs/52016779576) of them got a proved program that is short enough for a virtual clock of 1 MHz, with less time
for the search than the 40 above had. 49 of the cores were new to us, and 28 of those fit. Most of the others are too large for 60 slots, and 11 sources cannot be used, eight of them because no flip-flop does what they say. 48 of the 51 programs also ran on the chip's RTL next to their source with random
inputs, without a difference. No bench of a protocol ran for them, and the script connects their pins without knowing what they are for, so these are not useful devices. [VERIFIED.md](VERIFIED.md) says why the first draws do not count.

Two designs run at the same time, one on each sheet. The slots each one needs, what is tight and what does not work are in [SPEC.md, section 12](SPEC.md).

## The hold-out test

Not run yet. We knew all the protocols above while we designed the chip, so they do not show that it can run one that it was not designed for. After the RTL and the compiler are
frozen, a public random number draws five open cores of five other protocols, from a list of 37. Each gets one attempt with the same steps, and all five results will stand here, with the
reasons for the failures. The rules are in [cores/draw.py](cores/draw.py) and do not change any more. They also name what is close to a protocol above: 15 of the 37 are.

## The layout

![The finished layout: two memory blocks at the bottom, the logic above them](docs/layout.jpg)

Two sheets on 8x4 tiles, made by the `gds` workflow ([this run](https://github.com/tonyqiu123/origami/actions/runs/51794470635)). The two blocks at the bottom are the program memories. The logic of both sheets grows together
above them, and the right and left edge stay empty. The wiring decides how much fits, and not the area: [SPEC.md, section 6](SPEC.md), says why the chip has two sheets.

## Where to look

| | |
|---|---|
| [SPEC.md](SPEC.md) | the architecture, the instruction set, the host port, the area, the verification, and what the chip cannot do |
| [docs/programs.md](docs/programs.md) | the example programs: pins, bytes, how to load them on the demo board, how to compile your own |
| [docs/WRITEUP.md](docs/WRITEUP.md) | what we built, how we checked it, and what went wrong |
| [VERIFIED.md](VERIFIED.md) | every number, with the command or the run behind it, and the faults we found |
| `src/` | the RTL |
| `origami/` | the compiler, the proof, the assembler, the packer and the host code |
| `programs/` | compiled programs, each with its proof report |
| `cores/` | the list of open cores with their shells, and our own cores |
| `checkers/` | protocol checkers and device models |
| `test/`, `formal/` | tests on the RTL and on the gates, the proof of the sheet's control, and the proof that the gates of the finished layout equal the RTL |

## Quick start

Needs Python 3.12, Yosys 0.72, and Icarus Verilog for the tests. The OSS CAD Suite has both tools, but its Icarus brings a Python of its own and stops when cocotb starts, so take
Icarus from your system.

    pip install -r origami/requirements.txt
    python cores/fetch.py                                 # downloads the open cores, about 40 MB
    python programs/build.py uart_alexforencich           # compiles the open UART and proves it
    python programs/build.py --published                  # proves the kept programs as they are
    (cd test && pip install -r requirements.txt && make)  # the whole chip, in simulation

A design of your own is one more command, see [docs/programs.md](docs/programs.md).

## The power check of the memory blocks

LibreLane 3.1.0 reports a short between each power stripe and the SRAM, because the outline file (LEF) of the SRAM blocks an area in which its real layout has
no metal. `librelane_plugin_power_check.py` proves that the area is empty, in the SRAM's own GDS, and then runs LibreLane's report without these blockages.
Only this check uses the shortened outline. The `power` workflow tests the check on a layout with the power stripes cut, which it must reject.
The false alarm was found and explained by others first: [issue 1](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/issues/1) and
[issue 4](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/issues/4) of the Tiny Tapeout example.

## Whose cores

| Where | What | Changed by us |
|---|---|---|
| `cores/pool.json` | Open cores by others: UART, SPI, I2C, PS/2, I2S, Manchester and more | No. Each has a small shell in `cores/shells/` that joins its ports to the chip's pins |
| `cores/own/` | Six small cores of ours, for what the open ones could not do on this chip: I2C controller, SPI target, JTAG target, SWD target, low-speed USB receiver, CAN node | We wrote them, in ordinary Verilog |

Our cores must pass the same benches in a normal simulator as they do on the chip. A result about "open cores" never counts them.

## Third-party files

These files are not our work.

| File | What it does | From | Licence |
|---|---|---|---|
| `odb_stripes.py`, `librelane_plugin_sram_pdn.py` | A step in the layout flow that connects the power stripes to the memory blocks | Written by Ken Pettit for [ihp-um-janestreet-prism](https://github.com/kdp1965/ihp-um-janestreet-prism), adapted by Tiny Tapeout. Copied unchanged from [TinyTapeout/ttihp-cmos5l-sram-example](https://github.com/TinyTapeout/ttihp-cmos5l-sram-example) at commit `15ac9bc8560384d1ca7b24e5df0b7b82357d98db` | Apache-2.0 |
| `src/pdn_cfg.tcl` | Power grid settings for the same step | LibreLane and Efabless, edited by Tiny Tapeout. Copied unchanged from the same commit | Apache-2.0 |
| `src/sram_bb.v` | Empty declaration of the memory block | Tiny Tapeout, same commit. Changed by us from 16 to 64 bits | Apache-2.0 |
| `test/sram_model/*.v` | Simulation model of the memory block | [IHP-Open-PDK](https://github.com/IHP-GmbH/IHP-Open-PDK) at commit `87d87d893bf6e0d61432e4ef22de8f9d616b31b0`, unchanged | Apache-2.0 |
| `.github/workflows`, `test/Makefile`, `test/tb.v`, `src/config.json`, `info.yaml` | Project frame, with our changes | [Tiny Tapeout's Verilog template](https://github.com/TinyTapeout/ttihp-verilog-template) | Apache-2.0 |

[LICENSE](LICENSE) holds the Apache-2.0 text. None of the sources ships a NOTICE file.
The open protocol cores that the chip runs are not in this repository: `cores/fetch.py` downloads them, and `cores/pool.json` names each author and licence.
