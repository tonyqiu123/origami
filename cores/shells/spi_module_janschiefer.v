// Shell for the spi_module core of github.com/janschiefer/verilog_spi (LGPL-2.1), core unchanged. SPI controller, mode 0, one
// byte for each select. The core wants a running SCK as an input: it comes from the clock_divider module of the same
// repository, as in its test bench. SCK = clk / 4, 500 kHz at clk = 2 MHz.
// The core uses the byte while it sends, so in_ready comes at the end of the transfer, with the received byte.
// The core sends straight from in_data. That byte is only promised while in_valid is 1, which holds for the whole transfer, so mosi is
// masked with in_valid. Without the mask the proof rejects the program: it cannot know that in_valid stays.
// Pins: sck = uo_out[0], mosi = uo_out[1], cs_n = uio[0], miso = ui_in[0].
// cs_n is always driven once the program runs. It needs a pull-up: from chip reset until then a uio pin is not driven, and a uo pin
// would be 0, which selects the other side.
`default_nettype none

module spi_module_janschiefer (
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
    wire sck_free, sck, mosi, cs_n, busy, done;
    reg  busy_was;

    always @(posedge clk) busy_was <= rst ? 1'b0 : busy;
    assign done = busy_was & ~busy;

    clock_divider #(
        .DIV_N(2)
    ) divider (
        .clk_in  (clk),
        .clk_out (sck_free),
        .do_reset(rst),
        .is_ready()
    );

    spi_module #(
        .CPOL             (1'b0),
        .CPHA             (1'b0),
        .INVERT_DATA_ORDER(1'b0),
        .SPI_MASTER       (1'b1),
        .SPI_WORD_LEN     (8)
    ) core (
        .master_clock     (clk),
        .SCLK_OUT         (sck),
        .SCLK_IN          (sck_free),
        .SS_OUT           (cs_n),
        .SS_IN            (1'b1),
        .OUTPUT_SIGNAL    (mosi),
        .processing_word  (busy),
        .process_next_word(in_valid & ~done),
        .data_word_send   (in_data),
        .INPUT_SIGNAL     (ui_in[0]),
        .data_word_recv   (out_data),
        .do_reset         (rst),
        .is_ready         ()
    );

    assign in_ready  = done;
    assign out_valid = done;
    assign uo_out    = {4'b0000, mosi & in_valid, sck};
    assign uio_out   = {7'b0000000, cs_n};
    assign uio_oe    = 8'h01;
endmodule

`default_nettype wire
