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
    chip.receive(1)                 # what the CAN node has heard, 15 bytes at most
    chip.status(0)                  # (sheets that were too slow, bytes waiting, room)

`test/test_board.py` runs this same script against the chip's RTL. Two things are different on a real board and not tested: the board's own SPI (`machine.SoftSPI`), and its speed.
A link holds 16 bytes in each direction. If a protocol gives bytes faster than the board reads them, bytes are lost, unless the protocol lets the chip wait.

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
| `uart_rx_ben_marshall` and `uart_tx_ben_marshall`, 9,600 baud, 8N1 | ben-marshall | rxd `ui[3]`; txd `uo[2]` | none; sent | received; none |
| `simpleuart_picorv32`, 115,200 baud, 8N1 | YosysHQ | rxd `ui[3]`, txd `uo[2]` | sent on txd | received on rxd |
| `i2c_master_alexforencich`, I2C controller, 40 kHz, for a target at 0x50 | alexforencich | scl `uio[0]`, sda `uio[1]`, read `ui[3]` | one message each: with read at 0 the byte is written, with read at 1 a byte is read | the bytes read |
| `spi_master_cs_nandland`, SPI controller, mode 0, 500 kHz | nandland | as `spi_master_nandland` | the same | the same |
| `spireg_opensatellite`, SPI target with registers, mode 0, 250 kHz, uses both sheets | opensatellite | sck `ui[3]`, mosi `ui[4]`, cs_n `ui[5]`, miso `uo[2]` | the byte for the next read. A read does not consume it | bytes written |
| `jtaglet_chrispville`, JTAG target with IDCODE, TCK up to 125 kHz | ChrisPVille | tck `ui[5]`, tms `ui[3]`, tdi `ui[4]`, tdo `uo[2]` | the byte for the next read of the data register. A read does not consume it | bytes written to the operation register |
| `mdio_master_alexforencich`, controller for Ethernet transceivers, MDC 250 kHz | alexforencich | mdc `uo[2]`, mdio `uio[0]` | four for each command: operation and address, register, data high, data low. [The shell](../cores/shells/mdio_master_alexforencich.v) has the bits | two for each read, high byte first |
| `tm1637_alangarf`, controller for TM1637 displays | alangarf | clk `uio[0]`, dio `uio[1]`, stop `ui[3]` | sent. With stop at 1 a STOP follows | none |
| `ws2812_sequence_splinedrive`, driver for one WS2812 LED, uses both sheets | splinedrive | dout `uo[2]` | three for each colour: green, red, blue. Then nothing for 50 us or more, or the LED does not take them | none |
| `ir_remote_matthewpoh`, infrared remote control, NEC code, 38 kHz carrier | matthewpoh-ops | ir `uo[2]`, busy `uo[3]`, set address `ui[3]` | with set address at 1 the address, with 0 a command, which is sent | none |
| `servo_pwm_ch_ghlhub`, one hobby servo, 0 to 2,040 us every 20 ms | GhlHub | pwm `uo[2]` | the length of the pulse in steps of 8 us | none |
| `quad_decoder_swaathir`, quadrature encoder | swaathir0105 | a `ui[3]`, b `ui[4]` | any byte clears the fault flag | one for each step: bit 0 direction, bit 1 fault |
| `ps2_controller_jku`, keyboard or mouse, receive only | jku | clk `ui[3]`, data `ui[4]` | none | the bytes of the device |

**CAN needs a careful host.** The chip does not count errors, the host has to, and must stop the sheet at 128. `CanHost.stop` says when. Without that a node with a broken wire can block the whole bus.

More programs are proved and pass, but their cores have copyleft licences (GPL, LGPL), so the compiled files are not in this repository. Make them with `python cores/fetch.py NAME` and
`python programs/build.py NAME`; the result is `programs/build/NAME.json`.

| Program | Pins | Bytes |
|---|---|---|
| `rxuartlite_zipcpu` and `txuartlite_zipcpu`, UART, 115,200 baud, GPL-3.0 | rxd `ui[3]`; txd `uo[2]` | received; sent |
| `uart_rx_wangxuan` and `uart_tx_wangxuan`, UART, 9,600 baud, GPL-3.0 | rxd `ui[3]`; txd `uo[2]` | received; sent |
| `diff_manchester_encoder_alxlcv` and `diff_manchester_decoder_alxlcv`, 62.5 kbit/s, GPL-3.0 | see [their shells](../cores/shells) | see there |
| `spi_module_janschiefer`, SPI controller, 500 kHz, LGPL-2.1. **Only for bytes without a pause between them**: after a pause its select can fall together with the first clock edge, in every simulator too | as `spi_master_nandland` | as `spi_master_nandland` |
| `sockit_owm_freecores`, 1-Wire controller, LGPL-3.0, uses both sheets | dq `uio[0]` | to the chip: 0x0A reset pulse, 0x08 write 0, 0x09 write 1 or read. Back: bit 0 is the level that was sampled |
| `i2s_top_tx_matejgomboc` and `i2s_top_rx_matejgomboc`, 8 bit stereo, GPL-3.0 | transmit: sck `ui[3]`, ws `ui[4]`, sd `uo[2]`. Receive: sck `uo[2]`, ws `uo[3]`, sd `ui[3]` | samples, left and right in turn |

I2C, 1-Wire, PS/2, MDIO, TM1637 and SWDIO need pull-up resistors. So do `cs_n` of an SPI controller and `txd` of the CAN node, because a `uio` pin is not driven until its program runs.

## Your own protocol

An example that is on no list above: the pulse dialling of rotary telephones. The Verilog is [docs/example/dial.v](example/dial.v), 20 lines of ordinary code with a clock of 1 kHz.
Its ports have the names of the shell in [SPEC.md, section 5](../SPEC.md), and that is all it knows about the chip. These commands compile it, prove it, and count its pulses on the chip's RTL:

    python -m origami build --top dial docs/example/dial.v --clock 1000 --search -o build/dial.json
    (cd test && make COCOTB_TEST_MODULES=test_example PROGRAM=../build/dial.json)

To run it on a board, pack `build/dial.json` as above. The `quick_start` job of the `prove` workflow runs these commands on every push.

- **`--clock`** is the clock that the design needs, in Hz. The compiler says how many clocks a second the chip can give it. The exit code is 1 if that is not enough.
- **`--search`** goes through five fixed steps until the program is fast enough: more seeds, pages, the CRC operation, two sheets, two sheets with pages. Then it proves the program. A small design
  takes minutes, a large one can take hours. Without `--search` you choose yourself: `--prove`, `--seed N`, `--page` with the name of a state register, `--sheets 2`.
- **`--ticks`** is for a target on somebody else's bus, with the pins of the bus: `--ticks 'ui_in[0],ui_in[2]'`. The design then runs once at every edge of them, and answers in the same pass.

An open core goes unchanged into such a module, with its settings tied to constants. If it has an `inout` port, put an `origami_pad` between that port and the pin, as shown at the top of [origami/pad.v](../origami/pad.v). If it uses both edges of its clock,
give it a clock from a register in the shell, as [SPEC.md, section 5](../SPEC.md) says. The files in [cores/shells](../cores/shells) are examples of that.

## Word by word

Verilog is not a must. The compiler has an assembler next to it, for a program written by hand and for a look at what the compiler made. Its language is described at the top of
[origami/asm.py](../origami/asm.py), and the instruction set in [SPEC.md, section 4](../SPEC.md).

    python -m origami list programs/uart_alexforencich.json                       # the words of a program
    python -m origami asm docs/example/uart_tx.s -o build/uart_tx.json            # a UART transmitter in six words
    (cd test && make COCOTB_TEST_MODULES=test_asm)                                # it sends on the chip's RTL, and a UART model listens

This is the whole of [docs/example/uart_tx.s](example/uart_tx.s) without its names and comments. One line is one clock of the chip, with a bit operation on one side and a byte operation on the other:

```
idle = (left == 0)              | commit
first = idle & ready            | if !idle left = left add -1
txd = !first & (idle | b2.0)    | if !idle data = data shr fill 1
pop = first                     | if first data = B26
if first left = 9
end
```

One pass sends one bit, so it also runs at 6 Mbaud. What is lost is the proof: there is no Verilog to compare with, so this program is only tested.
