// Shell for the one_wire_rx core of github.com/CometIsland/OneWire-Transceiver-Verilog (MIT), core unchanged. 1-Wire target that only listens:
// after a reset pulse it takes one byte, then it waits for the next reset pulse.
// By its source its presence pulse begins with the reset pulse and not after it, so a controller cannot see it. That is read, not simulated.
// Each byte leaves on out_*, and is lost if nobody takes it in that clock.
// Its times are counted in clocks of 100 MHz and cannot be set. At 30 MHz they are 3.33 times as long and still inside the limits of 1-Wire: a
// presence pulse of 200 us (60 to 240), and a bit is read 50 us after the start of its slot (15 to 60).
// Pins: dq = uio[0], open drain, needs a pull-up.
`default_nettype none

module one_wire_rx_cometisland (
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
    wire dq, dq_out, dq_oe;

    one_wire_rx core (
        .clk            (clk),
        .rst_n          (~rst),
        .enable         (1'b1),
        .one_wire_data  (dq),
        .presence_detect(),
        .rx_valid       (out_valid),
        .rx_byte        (out_data)
    );

    origami_pad dq_pad (.clk(clk), .pad(dq), .in(uio_in[0]), .out(dq_out), .oe(dq_oe));

    assign in_ready = 1'b0;
    assign uo_out   = 6'b000000;
    assign uio_out  = {7'b0000000, dq_out};
    assign uio_oe   = {7'b0000000, dq_oe};
endmodule

`default_nettype wire
