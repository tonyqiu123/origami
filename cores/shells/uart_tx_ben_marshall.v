// Shell for the uart_tx core of github.com/ben-marshall/uart (MIT), core unchanged. Transmit only, 8N1.
// At clk = 1 MHz the core counts 105 clocks a bit, which is 9,524 baud for 9,600.
// Pins: txd = uo_out[0].
// txd is 0 from chip reset until the program starts, which the other side can take for a break.
`default_nettype none

module uart_tx_ben_marshall (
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

    uart_tx #(
        .BIT_RATE    (9600),
        .CLK_HZ      (1_000_000),
        .PAYLOAD_BITS(8),
        .STOP_BITS   (1)
    ) core (
        .clk         (clk),
        .resetn      (~rst),
        .uart_txd    (txd),
        .uart_tx_busy(busy),
        .uart_tx_en  (in_valid),
        .uart_tx_data(in_data)
    );

    assign in_ready = ~busy;
    assign uo_out   = {5'b00000, txd};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
endmodule

`default_nettype wire
