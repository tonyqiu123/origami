// Shell for the can_top core of github.com/WangXuan95/FPGA-CAN (GPL-3.0), core unchanged. A whole CAN 2.0 controller.
// An awkward one: it has a memory of 1024 words of 32 bits and several hundred flip-flops, so it is not expected to fit.
// 10 clocks a bit: 1 + 5 + 2 + 2. 125 kbit/s at clk = 1.25 MHz.
// Four bytes on in_* make the data of one frame. Bytes are in the order of the bus on both links: the first one on in_* is sent first.
// Pins: can_rx = ui_in[0], can_tx = uo_out[0].
`default_nettype none

module can_top_wangxuan (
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
    wire        can_tx, word_ready;
    reg  [23:0] word;
    reg  [1:0]  count;

    always @(posedge clk)
        if (rst) begin
            word  <= 24'h000000;
            count <= 2'd0;
        end else if (in_valid & in_ready) begin
            word  <= {word[15:0], in_data};
            count <= count + 2'd1;
        end

    can_top #(
        .default_c_PTS (16'd5),
        .default_c_PBS1(16'd2),
        .default_c_PBS2(16'd2)
    ) core (
        .rstn    (~rst),
        .clk     (clk),
        .can_rx  (ui_in[0]),
        .can_tx  (can_tx),
        .tx_valid(in_valid & (count == 2'd3)),
        .tx_ready(word_ready),
        .tx_data ({word, in_data}),
        .rx_valid(out_valid),
        .rx_last (),
        .rx_data (out_data),
        .rx_id   (),
        .rx_ide  ()
    );

    assign in_ready = (count != 2'd3) | word_ready;
    assign uo_out   = {5'b00000, can_tx};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
