// Shell for the spireg core of github.com/opensatellite/spireg (MIT), core unchanged. SPI target, mode 0, with 8 bit registers: a
// command byte, then data. SCK is sampled, so it must be slower than about clk / 8: 250 kHz at clk = 2 MHz.
// Written bytes leave on out_* as one clock pulses. A read returns in_data as it is then, and does not consume it.
// Pins: sck = ui_in[0], mosi = ui_in[1], cs_n = ui_in[2], miso = uo_out[0].
`default_nettype none

module spireg_opensatellite (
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
    wire miso;

    spireg #(
        .ADDR_W(6),
        .REG_W (8)
    ) core (
        .clk           (clk),
        .nrst          (~rst),
        .mosi          (ui_in[1]),
        .miso          (miso),
        .sclk          (ui_in[0]),
        .nss           (ui_in[2]),
        .reg_addr      (),
        .reg_data_i    (in_data),
        .reg_data_o    (out_data),
        .reg_data_o_vld(out_valid),
        .status        (8'h00),
        .fastcmd       (),
        .fastcmd_vld   ()
    );

    assign in_ready = 1'b0;
    assign uo_out   = {5'b00000, miso};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
