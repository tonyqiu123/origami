// Shell for the rxuartlite core of github.com/ZipCPU/wbuart32 (GPL-3.0), core unchanged. Receive only, 8N1.
// 16 clocks a bit: 115,200 baud at clk = 1,843,200 Hz.
// o_wr is a one clock pulse with no backpressure: a byte is lost if out_ready is 0 then.
// Pins: rxd = ui_in[0].
`default_nettype none

module rxuartlite_zipcpu (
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
    rxuartlite #(
        .TIMER_BITS     (5),
        .CLOCKS_PER_BAUD(5'd16)
    ) core (
        .i_clk    (clk),
        .i_reset  (rst),
        .i_uart_rx(ui_in[0]),
        .o_wr     (out_valid),
        .o_data   (out_data)
    );

    assign in_ready = 1'b0;
    assign uo_out   = 6'b000000;
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
