// Shell for the can_level_bit core of github.com/WangXuan95/FPGA-CAN (GPL-3.0), core unchanged. The bit level of a CAN controller: bit
// timing, synchronisation and sampling. No frames.
// 10 clocks a bit: 1 + 5 + 2 + 2. 125 kbit/s at clk = 1.25 MHz.
// Each byte is one bit, in bit 0. Bits seen on the bus leave on out_*, bits to send come from in_*, recessive if there is none.
// Pins: can_rx = ui_in[0], can_tx = uo_out[0].
`default_nettype none

module can_level_bit_wangxuan (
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
    wire can_tx, req, seen;
    reg  next;

    always @(posedge clk)
        if (rst) next <= 1'b1;
        else if (req) next <= in_valid ? in_data[0] : 1'b1;

    can_level_bit #(
        .default_c_PTS (16'd5),
        .default_c_PBS1(16'd2),
        .default_c_PBS2(16'd2)
    ) core (
        .rstn  (~rst),
        .clk   (clk),
        .can_rx(ui_in[0]),
        .can_tx(can_tx),
        .req   (req),
        .rbit  (seen),
        .tbit  (next)
    );

    assign in_ready  = req;
    assign out_valid = req;
    assign out_data  = {7'b0000000, seen};
    assign uo_out    = {5'b00000, can_tx};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
