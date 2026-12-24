// Shell for the i2s_top_tx core of github.com/MatejGomboc/Verilog-I2S-Transciever (GPL-3.0), core unchanged. I2S transmitter that
// gets SCK and WS from the other side. 8 bit samples, left and right in turn. SCK is sampled, so it must be slower than about clk / 8.
// If in_valid is 0 when a sample is due, zero is sent.
// Pins: sck = ui_in[0], ws = ui_in[1], sd = uo_out[0].
`default_nettype none

module i2s_top_tx_matejgomboc (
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
    wire sd;

    i2s_top_tx #(
        .WORD_WIDTH(8)
    ) core (
        .clk_i    (clk),
        .rst_i    (rst),
        .data_i   (in_valid ? in_data : 8'h00),
        .lr_chnl_o(),
        .write_o  (in_ready),
        .sclk_i   (ui_in[0]),
        .wsel_i   (ui_in[1]),
        .sdat_o   (sd)
    );

    assign uo_out = {5'b00000, sd};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
endmodule

`default_nettype wire
