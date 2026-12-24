// Shell for the txuartlite core of github.com/ZipCPU/wbuart32 (GPL-3.0), core unchanged. Transmit only, 8N1.
// 8 clocks a bit: 115,200 baud at clk = 921,600 Hz.
// Pins: txd = uo_out[0].
// txd is 0 from chip reset until the program starts, which the other side can take for a break.
`default_nettype none

module txuartlite_zipcpu (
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
    wire busy, txd;

    txuartlite #(
        .TIMING_BITS    (5'd5),
        .CLOCKS_PER_BAUD(5'd8)
    ) core (
        .i_clk    (clk),
        .i_reset  (rst),
        .i_wr     (in_valid),
        .i_data   (in_data),
        .o_uart_tx(txd),
        .o_busy   (busy)
    );

    assign in_ready = ~busy;
    assign uo_out   = {5'b00000, txd};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
endmodule

`default_nettype wire
