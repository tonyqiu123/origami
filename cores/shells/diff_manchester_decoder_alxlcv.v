// Shell for the decoder core of github.com/alxlcv/differential_manchester (GPL-3.0), core unchanged, with the brg module of the same
// repository as its bit clock, as in its test bench. Differential Manchester line decoder.
// 16 clocks a bit: 62.5 kbit/s at clk = 1 MHz. Each byte on out_* is one bit in bit 0, with the sync output of the core in bit 1.
// The core gives a 1 the polarity change at the start of the bit. In the standards that is a 0 (ECMA-89 1.3.3 and 6.1, the code of IEEE 802.5),
// so the bit is inverted here.
// Pins: rxd = ui_in[0].
`default_nettype none

module diff_manchester_decoder_alxlcv (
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
    wire twice, edge_seen, take, bit_now, sync;
    reg  taken;

    always @(posedge clk) taken <= rst ? 1'b0 : take;

    brg #(
        .COUNTER_WIDTH(4)
    ) bit_clock (
        .clk (clk),
        .rst (rst),
        .slew(edge_seen),
        .div (4'd7),
        .ce  (twice)
    );

    decoder core (
        .clk     (clk),
        .rst     (rst),
        .rx_ce2x (twice),
        .rx_sdata(bit_now),
        .rx_slew (edge_seen),
        .rx_sync (sync),
        .rx_ce   (take),
        .rxd     (ui_in[0]),
        .carrier ()
    );

    assign out_data  = {6'b000000, sync, !bit_now};
    assign out_valid = taken;
    assign in_ready  = 1'b0;
    assign uo_out    = 6'b000000;
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
