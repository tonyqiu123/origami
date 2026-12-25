// Shell for the tm1637 core of github.com/alangarf/tm1637-verilog (Apache-2.0), core unchanged. Controller for the two wire bus of the
// TM1637 display driver, which looks like I2C but sends the low bit first and has no address.
// The core has a fixed wait of 256 clocks between line changes, meant for 12 MHz. At clk = 1 MHz SCL is about 1.3 kHz.
// The data sheet has no lower limit for it.
// With ui_in[0] at 1 a STOP follows the byte. Bytes come from in_*.
// Pins: clk line = uio[0], dio = uio[1], both open drain. stop = ui_in[0].
`default_nettype none

module tm1637_alangarf (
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
    wire busy, scl_en, scl_out, sda_en, sda_out;

    tm1637 core (
        .clk          (clk),
        .rst          (rst),
        .data_latch   (in_valid & ~busy),
        .data_in      (in_data),
        .data_stop_bit(ui_in[0]),
        .busy         (busy),
        .scl_en       (scl_en),
        .scl_out      (scl_out),
        .sda_en       (sda_en),
        .sda_out      (sda_out),
        .sda_in       (uio_in[1])
    );

    assign in_ready = ~busy;
    assign uio_out  = {6'b000000, sda_out, scl_out};
    assign uio_oe   = {6'b000000, sda_en, scl_en};
    assign uo_out   = 6'b000000;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
endmodule

`default_nettype wire
