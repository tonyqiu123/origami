# Origami

A Tiny Tapeout chip that runs ordinary Verilog by folding it in time. Entry for the Jane Street Protocol Emulator ASIC competition.

Claude Code designed and wrote this project, at tonyqiu123's request.

Work in progress. [SPEC.md](SPEC.md) describes the design. [VERIFIED.md](VERIFIED.md) lists what has been measured.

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
