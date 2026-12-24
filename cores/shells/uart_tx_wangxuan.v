// Shell for the uart_tx core of github.com/WangXuan95/FPGA-UART (GPL-3.0), core unchanged. Transmit only, 9,600 baud, 8N1 at
// clk = 1 MHz.
// Pins: txd = uo_out[0].
// txd is 0 from chip reset until the program starts, which the other side can take for a break.
`default_nettype none

module uart_tx_wangxuan (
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
    wire txd;

    uart_tx #(
        .CLK_FREQ                 (1000000),
        .BAUD_RATE                (9600),
        .PARITY                   ("NONE"),
        .STOP_BITS                (1),
        .BYTE_WIDTH               (1),
        .FIFO_EA                  (0),
        .EXTRA_BYTE_AFTER_TRANSFER(""),
        .EXTRA_BYTE_AFTER_PACKET  ("")
    ) core (
        .rstn     (~rst),
        .clk      (clk),
        .i_tready (in_ready),
        .i_tvalid (in_valid),
        .i_tdata  (in_data),
        .i_tkeep  (1'b1),
        .i_tlast  (1'b0),
        .o_uart_tx(txd)
    );

    assign uo_out = {5'b00000, txd};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
endmodule

`default_nettype wire
