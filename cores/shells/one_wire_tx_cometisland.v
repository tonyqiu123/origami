// Shell for the one_wire_tx core of github.com/CometIsland/OneWire-Transceiver-Verilog (MIT), core unchanged. 1-Wire controller that only writes.
// Each byte from in_* makes a reset pulse, a wait for the presence pulse, and eight time slots, lowest bit first. Nothing comes back: the core has no
// port that tells whether a target is there.
// Its times are counted in clocks of 100 MHz and cannot be set. At 60 MHz they are 1.67 times as long and still inside the limits of 1-Wire: a reset
// pulse of 800 us, 100 us low for a 0 (60 to 120) and 10 us low for a 1 (1 to 15).
// Pins: dq = uio[0], open drain, needs a pull-up.
`default_nettype none

module one_wire_tx_cometisland (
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

    one_wire_tx core (
        .clk          (clk),
        .rst_n        (~rst),
        .start        (in_valid),
        .tx_byte      (in_data),        // it reads this bit by bit, so the byte stays in the link until the last one is out
        .busy         (),
        .done         (in_ready),
        .one_wire_data(dq)
    );

    origami_pad dq_pad (.clk(clk), .pad(dq), .in(uio_in[0]), .out(dq_out), .oe(dq_oe));

    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
    assign uo_out    = 6'b000000;
    assign uio_out   = {7'b0000000, dq_out};
    assign uio_oe    = {7'b0000000, dq_oe};
endmodule

`default_nettype wire
