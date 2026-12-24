// Shell for the uart_rx core of github.com/WangXuan95/FPGA-UART (GPL-3.0), core unchanged. Receive only, 9,600 baud, 8N1 at
// clk = 1 MHz. The core has 32 bit counters, so it is larger than its job.
// Pins: rxd = ui_in[0].
`default_nettype none

module uart_rx_wangxuan (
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
    uart_rx #(
        .CLK_FREQ (1000000),
        .BAUD_RATE(9600),
        .PARITY   ("NONE"),
        .FIFO_EA  (0)
    ) core (
        .rstn      (~rst),
        .clk       (clk),
        .i_uart_rx (ui_in[0]),
        .o_tready  (out_ready),
        .o_tvalid  (out_valid),
        .o_tdata   (out_data),
        .o_overflow()
    );

    assign in_ready = 1'b0;
    assign uo_out   = 6'b000000;
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
