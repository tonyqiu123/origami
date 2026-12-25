// A board for the chip: its clock, the wires of its 24 pins, and nothing else. Used by run.py.
`default_nettype none
`timescale 1ps / 1ps
module board;
    parameter HALF = 8333;              // half a chip clock in ps, 60 MHz
    reg        clk = 0, rst_n = 1, sck = 0, cs_n = 1, mosi = 0;       // rst_n has to fall: a reset that is there from the start has no edge
    reg  [4:0] inputs = 0;                // ui[3..7]
    reg  [7:0] other = 8'hFF;           // what the other side, or a pull-up, puts on a uio pin that the chip does not drive
    wire [7:0] uo, out, oe;
    wire [7:0] pin = (out & oe) | (other & ~oe);
    wire       miso = uo[0], irq = uo[1];
    wire [21:0] seen = {uo[7:2], oe, pin & oe};         // the protocol pins, as far as the chip drives them
    always #(HALF) clk = ~clk;
    tt_um_tonyqiu123_origami chip (
        .ui_in({inputs, mosi, cs_n, sck}), .uo_out(uo), .uio_in(pin), .uio_out(out), .uio_oe(oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
endmodule
