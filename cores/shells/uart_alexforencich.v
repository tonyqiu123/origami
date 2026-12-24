// Shell for the uart core of github.com/alexforencich/verilog-uart (MIT), core unchanged.
// Transmit and receive, 8 data bits, no parity, 1 stop bit.
// Baud = clk / (8 * PRESCALE). At clk = 921,600 Hz this is 115,200 baud.
// Pins: rxd = ui_in[0] (chip ui[3]), txd = uo_out[0] (chip uo[2]).
// txd is 0 from chip reset until the program starts, which the other side can take for a break.
`default_nettype none

module uart_alexforencich (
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
    localparam [15:0] PRESCALE = 16'd1;

    wire txd;

    uart #(
        .DATA_WIDTH(8)
    ) core (
        .clk             (clk),
        .rst             (rst),
        .s_axis_tdata    (in_data),
        .s_axis_tvalid   (in_valid),
        .s_axis_tready   (in_ready),
        .m_axis_tdata    (out_data),
        .m_axis_tvalid   (out_valid),
        .m_axis_tready   (out_ready),
        .rxd             (ui_in[0]),
        .txd             (txd),
        .tx_busy         (),
        .rx_busy         (),
        .rx_overrun_error(),
        .rx_frame_error  (),
        .prescale        (PRESCALE)
    );

    assign uo_out  = {5'b00000, txd};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
