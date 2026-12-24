// Shell for the SPI_Master core of github.com/nandland/spi-master (MIT), core unchanged.
// SPI controller, mode 0, one byte for each select. SCK = clk / (2 * CLKS_PER_HALF_BIT).
// At clk = 2 MHz this is 500 kHz.
//
// The core has no select output. Its o_TX_Ready is low exactly while a byte moves, so it is also wired
// to a pin as an active-low select. That is safe in modes 0 and 2, where the last clock edge is
// not the sampling edge. It is low for one clock after reset, with no SCK edges.
// o_RX_DV is a one clock pulse with no backpressure: a received byte is lost if out_ready is 0 then.
// Pins: sck = uo_out[0], mosi = uo_out[1], cs_n = uio[0], miso = ui_in[0].
// cs_n is always driven once the program runs. It needs a pull-up: from chip reset until then a uio pin is not driven, and a uo pin
// would be 0, which selects the other side.
`default_nettype none

module spi_master_nandland (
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
    wire tx_ready, sck, mosi;

    SPI_Master #(
        .SPI_MODE         (0),
        .CLKS_PER_HALF_BIT(2)
    ) core (
        .i_Rst_L   (~rst),
        .i_Clk     (clk),
        .i_TX_Byte (in_data),
        .i_TX_DV   (in_valid & tx_ready),
        .o_TX_Ready(tx_ready),
        .o_RX_DV   (out_valid),
        .o_RX_Byte (out_data),
        .o_SPI_Clk (sck),
        .i_SPI_MISO(ui_in[0]),
        .o_SPI_MOSI(mosi)
    );

    assign in_ready = tx_ready;
    assign uo_out   = {4'b0000, mosi, sck};
    assign uio_out  = {7'b0000000, tx_ready};
    assign uio_oe   = 8'h01;
endmodule

`default_nettype wire
