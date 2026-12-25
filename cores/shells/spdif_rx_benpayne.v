// Shell for the spdif_rx core of github.com/benpayne/ttihp-spdif-recv (Apache-2.0), core unchanged. S/PDIF (IEC 60958) receiver.
// An awkward one: by its documentation it needs three clocks for each half bit. At 48,000 samples a second a half bit is 163 ns, so clk
// has to be 18.4 MHz or more. 20 MHz leaves three slots a clock.
// The top 8 bits of each left sample leave on out_* as a one clock pulse when the next left subframe starts.
// Pins: spdif = ui_in[0].
`default_nettype none

module spdif_rx_benpayne (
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
    wire [23:0] left;

    spdif_rx core (
        .clk         (clk),
        .rst_n       (~rst),
        .spdif_in    (ui_in[0]),
        .pre_start   (),
        .left_evt    (out_valid),
        .sync        (),
        .err         (),
        .left_sample (left),
        .right_sample(),
        .block       (),
        .v_bit       (),
        .cs_nonaudio (),
        .cs_fs       (),
        .t3_width    ()
    );

    assign out_data = left[23:16];
    assign in_ready = 1'b0;
    assign uo_out   = 6'b000000;
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
