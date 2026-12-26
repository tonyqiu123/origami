// Shell for the usb_keyboard_top core of github.com/WangXuan95/FPGA-USB-Device (LGPL-2.1), core unchanged. USB keyboard at full speed, 12 Mbit/s,
// with its descriptors.
// clk = 60 MHz, which the core asks for, 5 clocks a bit. It connects itself 2 s after the reset.
// Each byte from in_* is the code of a key that is pressed once, HID Usage Tables 1.21, section 10, without shift or control. The core does not say when it
// is ready for the next key: a byte that comes while one is still under way is lost.
// Pins: dp = uio[0], dm = uio[1], pull = uo_out[0], which feeds the pull-up of 1.5 kOhm on dp. uo_out[1] is 1 while the host has it connected.
`default_nettype none

module usb_keyboard_wangxuan (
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
    wire dp, dm, dp_out, dp_oe, dm_out, dm_oe, pull, connected;

    usb_keyboard_top #(
        .DEBUG("FALSE")
    ) core (
        .rstn         (~rst),
        .clk          (clk),
        .usb_dp_pull  (pull),
        .usb_dp       (dp),
        .usb_dn       (dm),
        .usb_rstn     (connected),
        .key_value    ({8'h00, in_data}),
        .key_request  (in_valid & connected),
        .debug_en     (),
        .debug_data   (),
        .debug_uart_tx()
    );

    origami_pad dp_pad (.clk(clk), .pad(dp), .in(uio_in[0]), .out(dp_out), .oe(dp_oe));
    origami_pad dm_pad (.clk(clk), .pad(dm), .in(uio_in[1]), .out(dm_out), .oe(dm_oe));

    assign in_ready  = connected;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
    assign uo_out    = {4'b0000, connected, pull};
    assign uio_out   = {6'b000000, dm_out, dp_out};
    assign uio_oe    = {6'b000000, dm_oe, dp_oe};
endmodule

`default_nettype wire
