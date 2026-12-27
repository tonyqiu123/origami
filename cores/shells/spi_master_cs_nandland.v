// Shell for the SPI_Master_With_Single_CS core of github.com/nandland/spi-master (MIT), core unchanged.
// SPI controller with its own select, one byte for each select. MODE is the SPI mode, 0 to 3. SCK = clk / 4, 500 kHz at clk = 2 MHz.
// o_RX_DV is a one clock pulse with no backpressure: a received byte is lost if out_ready is 0 then.
// Pins: sck = uo_out[0], mosi = uo_out[1], cs_n = uio[0], miso = ui_in[0].
// cs_n is always driven once the program runs. It needs a pull-up: from chip reset until then a uio pin is not driven, and a uo pin
// would be 0, which selects the other side. With MODE 2 and 3 sck rests at 1, so it rises once when the program starts, while cs_n is 1.
`default_nettype none

module spi_master_cs_nandland #(parameter MODE = 0) (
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
    wire core_ready, start, sck, mosi, cs_n;

    // The ready output of the core falls while its start input is high, so it cannot be in_ready as it is:
    // that would be a loop. A byte is taken in the clock after the core says it is ready.
    reg idle;
    always @(posedge clk) idle <= rst ? 1'b0 : core_ready & ~start;
    assign start    = in_valid & idle;
    assign in_ready = idle;

    SPI_Master_With_Single_CS #(
        .SPI_MODE         (MODE),
        .CLKS_PER_HALF_BIT(2),
        .MAX_BYTES_PER_CS (1),
        .CS_INACTIVE_CLKS (2)
    ) core (
        .i_Rst_L   (~rst),
        .i_Clk     (clk),
        .i_TX_Count(1'b1),
        .i_TX_Byte (in_data),
        .i_TX_DV   (start),
        .o_TX_Ready(core_ready),
        .o_RX_Count(),
        .o_RX_DV   (out_valid),
        .o_RX_Byte (out_data),
        .o_SPI_Clk (sck),
        .i_SPI_MISO(ui_in[0]),
        .o_SPI_MOSI(mosi),
        .o_SPI_CS_n(cs_n)
    );

    assign uo_out  = {4'b0000, mosi, sck};
    assign uio_out = {7'b0000000, cs_n};
    assign uio_oe  = 8'h01;
endmodule

`default_nettype wire
