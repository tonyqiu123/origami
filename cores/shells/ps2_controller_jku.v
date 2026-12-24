// Shell for the ps2_controller core of github.com/byte-me404/jku-tt06-ps2-morse-encoder (Apache-2.0), core unchanged. PS/2 host side,
// receive only: it cannot send commands to a keyboard. It takes data at the rising clock edge and checks neither parity nor stop bit.
// clk = 1 MHz. The clock of the device has phases of 30 to 50 us, so a slower clk works too.
// Each byte is a one clock pulse on out_valid and is lost if out_ready is 0 then.
// Pins: clk = ui_in[0], data = ui_in[1]. Both wires need a pull-up.
`default_nettype none

module ps2_controller_jku (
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
    ps2_controller core (
        .clk                   (clk),
        .rst                   (rst),
        .ps2_clk               (ui_in[0]),
        .ps2_data              (ui_in[1]),
        .ps2_received_data     (out_data),
        .ps2_received_data_strb(out_valid)
    );

    assign in_ready = 1'b0;
    assign uo_out   = 6'b000000;
    assign uio_out  = 8'h00;
    assign uio_oe   = 8'h00;
endmodule

`default_nettype wire
