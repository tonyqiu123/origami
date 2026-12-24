// Shell for the simpleuart core of github.com/YosysHQ/picorv32 (ISC), core unchanged. Transmit and receive, 8N1. A bit lasts
// DEFAULT_DIV + 2 clocks: 115,200 baud at clk = 921,600 Hz.
// The core is a bus peripheral with 32 bit counters and a 32 bit divider register. The divider is not writable here.
// The first byte waits for 15 bit times after reset.
// Pins: rxd = ui_in[0], txd = uo_out[0].
// txd is 0 from chip reset until the program starts, which the other side can take for a break.
`default_nettype none

module simpleuart_picorv32 (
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
    wire        wait_tx, txd;
    wire [31:0] read_data;

    simpleuart #(
        .DEFAULT_DIV(6)
    ) core (
        .clk         (clk),
        .resetn      (~rst),
        .ser_tx      (txd),
        .ser_rx      (ui_in[0]),
        .reg_div_we  (4'b0000),
        .reg_div_di  (32'h00000000),
        .reg_div_do  (),
        .reg_dat_we  (in_valid),
        .reg_dat_re  (out_ready),
        .reg_dat_di  ({24'h000000, in_data}),
        .reg_dat_do  (read_data),
        .reg_dat_wait(wait_tx)
    );

    assign in_ready  = in_valid & ~wait_tx;
    assign out_data  = read_data[7:0];
    assign out_valid = ~read_data[8];       // the core reads as all ones when it has no byte
    assign uo_out    = {5'b00000, txd};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
