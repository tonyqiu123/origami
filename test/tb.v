`default_nettype none
`timescale 1ns/1ps
// The Tiny Tapeout test bench: only signals, test.py drives them.
// The netlist that Tiny Tapeout gives to the gate level test has no supply ports, so none are connected here.
module tb ();
`ifdef WAVES
  initial begin
    $dumpfile("tb.fst");
    $dumpvars(0, tb);
  end
`endif
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  tt_um_tonyqiu123_origami user_project (
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );
endmodule
