// Shell for the usb_hid_host_min core of github.com/nand2mario/usb_hid_host (Apache-2.0), core unchanged. USB host for one low speed
// keyboard, mouse or game pad, 1.5 Mbit/s. It enumerates the device by a small program in a ROM.
// clk = 12 MHz, 8 clocks a bit.
// The core reads its ROM from rtl/usb_hid_host_min_rom.hex, a path from the root of the repository: compile and simulate there.
// Each report gives one byte, a one clock pulse on out_valid: the first key of a keyboard, else the buttons of a mouse.
// Pins: dp = uio[0], dm = uio[1]. A host has a pull-down of 15 kOhm on both.
`default_nettype none

module usb_hid_host_min_nand2mario (
    input  wire       clk,
    input  wire       rst,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire [4:0] ui_in,
    output wire [5:0] uo_out,
    input  wire [7:0] in_data,
    input  wire       in_valid,
    output wire       in_ready,
    output wire [7:0] out_data,
    output wire       out_valid,
    input  wire       out_ready
);
    wire       dp, dm, drive, report;
    wire [1:0] kind;
    wire [7:0] key, buttons;

    usb_hid_host_min core (
        .usbclk        (clk),
        .usbrst_n      (~rst),
        .usb_dp_i      (uio_in[0]),
        .usb_dm_i      (uio_in[1]),
        .usb_dp_o      (dp),
        .usb_dm_o      (dm),
        .usb_oe        (drive),
        .connected     (uo_out[0]),
        .typ           (kind),
        .report        (report),
        .conerr        (uo_out[1]),
        .key_modifiers (),
        .key1          (key),
        .key2          (),
        .key3          (),
        .key4          (),
        .mouse_btn     (buttons),
        .mouse_dx      (),
        .mouse_dy      (),
        .game_l        (),
        .game_r        (),
        .game_u        (),
        .game_d        (),
        .game_a        (),
        .game_b        (),
        .game_x        (),
        .game_y        (),
        .game_sel      (),
        .game_sta      (),
        .dbg_hid_report()
    );

    assign in_ready    = 1'b0;
    assign out_data    = kind == 2'd1 ? key : buttons;
    assign out_valid   = report;
    assign uo_out[5:2] = {2'b00, kind};
    assign uio_out     = {6'b000000, dm, dp};
    assign uio_oe      = {6'b000000, drive, drive};
endmodule

`default_nettype wire
