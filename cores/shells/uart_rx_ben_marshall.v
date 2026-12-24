// Shell for the uart_rx core of github.com/ben-marshall/uart (MIT), core unchanged. Receive only, 8N1.
// At clk = 1 MHz the core counts 105 clocks a bit, which is 9,524 baud for 9,600.
// uart_rx_valid is a one clock pulse with no backpressure: a byte is lost if out_ready is 0 then.
// Pins: rxd = ui_in[0].
`default_nettype none

module uart_rx_ben_marshall (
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
        .BIT_RATE    (9600),
        .CLK_HZ      (1_000_000),
        .PAYLOAD_BITS(8),
        .STOP_BITS   (1)
    ) core (
        .clk          (clk),
        .resetn       (~rst),
        .uart_rxd     (ui_in[0]),
        .uart_rx_en   (1'b1),
        .uart_rx_break(),
        .uart_rx_valid(out_valid),
        .uart_rx_data (out_data)
    );

    assign in_ready = 1'b0;
    assign uo_out   = 6'b000000;
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
