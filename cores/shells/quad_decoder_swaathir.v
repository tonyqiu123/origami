// Shell for the quad_decoder core of github.com/swaathir0105/quadrature-encoder-fpga (MIT), core unchanged. Quadrature decoder: one byte for
// each step, direction in bit 0 and the fault flag in bit 1. Any byte on in_* clears the fault flag.
// valid is a one clock pulse with no backpressure. Up to one step a clock, so any clk above the fastest step rate will do.
// Pins: a = ui_in[0], b = ui_in[1].
`default_nettype none

module quad_decoder_swaathir (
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
    wire direction, fault;

    quad_decoder core (
        .clk        (clk),
        .rst_n      (~rst),
        .A          (ui_in[0]),
        .B          (ui_in[1]),
        .fault_clear(in_valid),
        .Y          (direction),
        .valid      (out_valid),
        .fault_flag (fault)
    );

    assign in_ready = 1'b1;
    assign out_data = {6'b000000, fault, direction};
    assign uo_out   = 6'b000000;
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
