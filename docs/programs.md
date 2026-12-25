# The example programs, and how to run them

Each program is a compiled Verilog design. "Ours" means that we wrote the Verilog, in [cores/own](../cores/own). The others are open cores of other people, unchanged, and
[cores/shells](../cores/shells) joins their ports to the pins. All of them are proved equal to their Verilog. All were run on the chip's RTL in simulation. No chip has been made yet, so
nothing here has run on silicon.

## On the Tiny Tapeout demo board

On a PC, put one or two programs into a file. The first one goes to sheet 0, the next one to sheet 1. Two programs cannot drive the same pin, so move one:

    python -m origami pack programs/uart_alexforencich.json 'programs/can_node.json@ui_in[0]=ui_in[1]' -o set.ori

It prints which chip pins each program drives and which pins have moved. Copy `set.ori` and [tools/board/origami_board.py](../tools/board/origami_board.py) to the board, then on its console:

    from origami_board import demo_board
    chip = demo_board()             # selects the project, 60 MHz clock, reset
    chip.load('set.ori')            # both designs run from here on
    chip.send(0, b'hello')          # the UART sends it
    chip.receive(1)                 # what the CAN node has heard, four bytes at most
    chip.status(0)                  # (sheets that were too slow, bytes waiting, room)

`test/test_board.py` runs this same script against the chip's RTL. Two things are different on a real board and not tested: the board's own SPI (`machine.SoftSPI`), and its speed.
A link holds four bytes in each direction. If a protocol gives bytes faster than the board reads them, bytes are lost, unless the protocol lets the chip wait.

## The programs

Pins are chip pins, before any move. Inputs are `ui[3]` to `ui[7]`, outputs `uo[2]` to `uo[7]`, and `uio[0]` to `uio[7]` go both ways.

| Program | Whose | Pins | Bytes to the chip | Bytes from the chip |
|---|---|---|---|---|
| `uart_alexforencich`, 115,200 baud, 8N1 | alexforencich | rxd `ui[3]`, txd `uo[2]` | sent on txd | received on rxd |
| `i2c_slave_alexforencich`, I2C target at address 0x50 | alexforencich | scl `uio[0]`, sda `uio[1]` | what a controller reads. SCL is held low until there is one | what a controller wrote |
| `i2c_controller`, 400 kHz, and `i2c_controller_FAST0`, 100 kHz | ours | scl `uio[0]`, sda `uio[1]` | a command, and after a write command the byte: bit 0 START, bit 1 read, bit 2 STOP, bit 3 do not acknowledge | one for each command: the byte read, or 0 if a write was acknowledged and 1 if not |
| `spi_master_nandland`, SPI controller, mode 0, 500 kHz | nandland | sck `uo[2]`, mosi `uo[3]`, cs_n `uio[0]`, miso `ui[3]` | sent on mosi, one byte for each select | what came back |
| `spi_target`, modes 0 to 3, up to 1 MHz | ours | sck `ui[3]`, mosi `ui[4]`, cs_n `ui[5]`, miso `uio[0]` | goes back on miso | received on mosi |
| `jtag_target`, up to 500 kHz | ours | tck `ui[3]`, tms `ui[4]`, tdi `ui[5]`, tdo `uio[0]` | next value of the 8 bit data register | what a debugger wrote to it |
| `swd_target`, up to 1 MHz | ours | swclk `ui[3]`, swdio `uio[0]` | see [cores/own](../cores/own) | see there |
| `usb_receiver`, low speed, listens only | ours | D- `ui[3]`, D+ `ui[4]` | none | the bits of every packet. `cores/bench/usb_packets.py` turns them into packets |
| `can_node`, CAN 2.0, 500 kbit/s | ours | rxd `ui[3]`, txd `uio[0]`, both to a CAN transceiver | frames to send. `frame_bytes` in `cores/bench/can_frames.py` makes them | every frame on the bus. `CanHost` in the same file reads them |
| `ps2_controller_jku`, keyboard or mouse, receive only | jku | clk `ui[3]`, data `ui[4]` | none | the bytes of the device |

**CAN needs a careful host.** The chip does not count errors, the host has to, and must stop the sheet at 128. `CanHost.stop` says when. Without that a node with a broken wire can block the whole bus.

Three more programs are proved and pass, but their cores have copyleft licences (GPL, LGPL), so the compiled files are not in this repository. Make them with `python cores/fetch.py NAME` and
`python programs/build.py NAME`; the result is `programs/build/NAME.json`.

| Program | Pins | Bytes |
|---|---|---|
| `spi_module_janschiefer`, SPI controller, 500 kHz, LGPL-2.1 | as `spi_master_nandland` | as `spi_master_nandland` |
| `sockit_owm_freecores`, 1-Wire controller, LGPL-3.0, uses both sheets | dq `uio[0]` | to the chip: 0x0A reset pulse, 0x08 write 0, 0x09 write 1 or read. Back: bit 0 is the level that was sampled |
| `i2s_top_tx_matejgomboc` and `i2s_top_rx_matejgomboc`, 8 bit stereo, GPL-3.0 | transmit: sck `ui[3]`, ws `ui[4]`, sd `uo[2]`. Receive: sck `uo[2]`, ws `uo[3]`, sd `ui[3]` | samples, left and right in turn |

I2C, 1-Wire, PS/2 and SWDIO need pull-up resistors. So do `cs_n` of an SPI controller and `txd` of the CAN node, because a `uio` pin is not driven until its program runs.

## Your own protocol

Write a module with the ports of the shell in [SPEC.md, section 5](../SPEC.md), and compile it:

    python -m origami build --top my_design my_design.v --clock 1000000 --prove -o my_design.json

`--clock` is the clock that the design needs, in Hz. The compiler says how many clocks a second the chip can give it, and the exit code is 1 if that is not enough. For a target on somebody else's bus
use `--ticks` with the pins of the bus: the design then runs once at every edge of them, and answers in the same pass. If a design is too slow, try `--page` with the name of its state register, or
`--sheets 2`.
