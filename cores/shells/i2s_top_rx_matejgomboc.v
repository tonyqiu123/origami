// Shell for the i2s_top_rx core of github.com/MatejGomboc/Verilog-I2S-Transciever (GPL-3.0), core unchanged. I2S receiver that makes SCK
// and WS. 8 bit samples, left and right in turn.
// An awkward one: the core uses both edges of its clock and also sends that clock out as SCK. The shell divides clk by two for it,
// so SCK = clk / 2: 128 kHz, or 8,000 stereo samples a second, at clk = 256 kHz.
// out_valid is a one clock pulse with no backpressure.
// Pins: sck = uo_out[0], ws = uo_out[1], sd = ui_in[0].
`default_nettype none

module i2s_top_rx_matejgomboc (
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
    wire sck, ws, write;
    reg  half;

    always @(posedge clk) half <= rst ? 1'b0 : ~half;

    i2s_top_rx #(
        .WORD_WIDTH(8)
    ) core (
        .clk_i    (half),
        .rst_i    (rst),
        .data_o   (out_data),
        .lr_chnl_o(),
        .write_o  (write),
        .sclk_o   (sck),
        .wsel_o   (ws),
        .sdat_i   (ui_in[0])
    );

    assign out_valid = write & half;
    assign in_ready  = 1'b0;
    assign uo_out    = {4'b0000, ws, sck};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
