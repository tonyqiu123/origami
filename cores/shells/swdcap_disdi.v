// Shell for the SwdcapTop core of github.com/disdi/ttsky-swdcap (Apache-2.0), core unchanged. SWD debug port with a gateway to a second
// clock domain, where the host finds an identification window and 8 inputs and 8 outputs. The source is made by SpinalHDL.
// Two clocks: clk = 10 MHz runs all the time, SWCLK is a pin.
// The 8 inputs are in_data, the lower 6 outputs are uo_out. No byte moves on the links.
// Pins: swclk = ui_in[0], swdio = uio[0], needs a pull-up.
`default_nettype none

module swdcap_disdi (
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
    wire       swdo, drive;
    wire [7:0] eio;

    SwdcapTop core (
        .swclk   (ui_in[0]),
        .swdio_i (uio_in[0]),
        .swdio_o (swdo),
        .swdio_oe(drive),
        .eio_in  (in_data),
        .eio_out (eio),
        .reset   (rst),
        .clk     (clk)
    );

    assign in_ready  = 1'b0;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
    assign uo_out    = eio[5:0];
    assign uio_out   = {7'b0000000, swdo};
    assign uio_oe    = {7'b0000000, drive};
endmodule

`default_nettype wire
