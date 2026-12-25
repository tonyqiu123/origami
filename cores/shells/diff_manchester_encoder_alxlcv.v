// Shell for the encoder core of github.com/alxlcv/differential_manchester (GPL-3.0), core unchanged, with the brg module of the same
// repository as its bit clock, as in its test bench. Differential Manchester line coder.
// 16 clocks a bit: 62.5 kbit/s at clk = 1 MHz. Each byte on in_* is one bit, in bit 0. With no byte it sends zeros.
// The core gives a 1 the polarity change at the start of the bit. In the standards that is a 0 (ECMA-89 1.3.3 and 6.1, the code of IEEE 802.5),
// so the bit is inverted here.
// Pins: txd = uo_out[0].
`default_nettype none

module diff_manchester_encoder_alxlcv (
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
    wire twice, txd;

    brg #(
        .COUNTER_WIDTH(4)
    ) bit_clock (
        .clk (clk),
        .rst (rst),
        .slew(1'b0),
        .div (4'd7),
        .ce  (twice)
    );

    encoder core (
        .clk     (clk),
        .rst     (rst),
        .tx_ce2x (twice),
        .tx_sdata(!(in_valid & in_data[0])),
        .tx_ce   (in_ready),
        .txd     (txd),
        .carrier ()
    );

    assign uo_out = {5'b00000, txd};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
endmodule

`default_nettype wire
