// Shell for the SPI_Slave core of github.com/nandland/spi-slave (MIT), core unchanged. SPI target, mode 0.
// An awkward one: part of the core runs on SCK, with select as an asynchronous reset, and part on clk. Its MISO output has
// a high impedance state inside the core, so the shell drives the enable of the pin from select.
// o_RX_DV is a one clock pulse with no backpressure. A byte from in_* is loaded at once and sent in the next select.
// Pins: sck = ui_in[0], mosi = ui_in[1], cs_n = ui_in[2], miso = uio[0].
`default_nettype none

module spi_slave_nandland (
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

    SPI_Slave #(
        .SPI_MODE(0)
    ) core (
        .i_Rst_L   (~rst),
        .i_Clk     (clk),
        .o_RX_DV   (out_valid),
        .o_RX_Byte (out_data),
        .i_TX_DV   (in_valid),
        .i_TX_Byte (in_data),
        .i_SPI_Clk (ui_in[0]),
        .o_SPI_MISO(miso),
        .i_SPI_MOSI(ui_in[1]),
        .i_SPI_CS_n(ui_in[2])
    );

    assign in_ready = 1'b1;
    assign uio_out  = {7'b0000000, miso};
    assign uio_oe   = {7'b0000000, ~ui_in[2]};
    assign uo_out   = 6'b000000;
endmodule

`default_nettype wire
