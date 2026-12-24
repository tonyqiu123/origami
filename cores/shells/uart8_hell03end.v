// Shell for the Uart8 core of github.com/hell03end/verilog-uart (MIT), core unchanged. Transmit and receive, 8N1, 1,200 baud
// at clk = 1,111,111 Hz (60 MHz / 54). The dividers of the core stop working when a count is a power of two, this clock avoids it.
// An awkward one: the core makes two slower clocks with registers and runs its receiver and transmitter on them. It has no
// reset and relies on initial values.
// in_data must stay steady until in_ready: the transmitter takes it at an edge of its own slow clock.
// Pins: rxd = ui_in[0], txd = uo_out[0].
// txd is 0 from chip reset until the program starts, which the other side can take for a break.
`default_nettype none

module uart8_hell03end (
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
    wire tx_busy, rx_done, txd;
    reg  tx_busy_was, rx_done_was;

    always @(posedge clk) begin
        tx_busy_was <= rst ? 1'b0 : tx_busy;
        rx_done_was <= rst ? 1'b0 : rx_done;
    end

    Uart8 #(
        .CLOCK_RATE(1111111),
        .BAUD_RATE (1200)
    ) core (
        .clk    (clk),
        .rx     (ui_in[0]),
        .rxEn   (1'b1),
        .out    (out_data),
        .rxDone (rx_done),
        .rxBusy (),
        .rxErr  (),
        .tx     (txd),
        .txEn   (1'b1),
        .txStart(in_valid),
        .in     (in_data),
        .txDone (),
        .txBusy (tx_busy)
    );

    assign in_ready  = tx_busy & ~tx_busy_was;
    assign out_valid = rx_done & ~rx_done_was;
    assign uo_out    = {5'b00000, txd};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
