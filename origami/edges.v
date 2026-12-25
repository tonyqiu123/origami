// Turns flip-flops on a second clock into flip-flops of the virtual clock, for Yosys' techmap. A second clock is then a signal like any
// other: it is looked at once in every virtual clock, and the flip-flop takes D when the level has just changed. An asynchronous reset
// or load acts at the next virtual clock. $ff is Yosys' flip-flop on the one global clock, which is the virtual clock here.
// What this asks of the design: the second clock must hold each level for at least one virtual clock.
// For a clock that the design makes with a register on clk, front.py connects CLK to the next value of that register, so the flip-flops
// behind it change in the same tick as the register, as they do in Verilog.

(* techmap_celltype = "$dff" *)
module _origami_dff (CLK, D, Q);
    parameter WIDTH = 1; parameter CLK_POLARITY = 1;
    input CLK; input [WIDTH-1:0] D; output [WIDTH-1:0] Q;
    wire was;
    wire now = CLK_POLARITY ? CLK & ~was : ~CLK & was;
    \$ff #(.WIDTH(1))     past  (.D(CLK), .Q(was));
    \$ff #(.WIDTH(WIDTH)) state (.D(now ? D : Q), .Q(Q));
endmodule

(* techmap_celltype = "$adff" *)
module _origami_adff (CLK, ARST, D, Q);
    parameter WIDTH = 1; parameter CLK_POLARITY = 1; parameter ARST_POLARITY = 1; parameter ARST_VALUE = 0;
    input CLK, ARST; input [WIDTH-1:0] D; output [WIDTH-1:0] Q;
    wire was;
    wire now = CLK_POLARITY ? CLK & ~was : ~CLK & was;
    \$ff #(.WIDTH(1))     past  (.D(CLK), .Q(was));
    \$ff #(.WIDTH(WIDTH)) state (.D(ARST == ARST_POLARITY ? ARST_VALUE[WIDTH-1:0] : now ? D : Q), .Q(Q));
endmodule

(* techmap_celltype = "$aldff" *)
module _origami_aldff (CLK, ALOAD, AD, D, Q);
    parameter WIDTH = 1; parameter CLK_POLARITY = 1; parameter ALOAD_POLARITY = 1;
    input CLK, ALOAD; input [WIDTH-1:0] AD, D; output [WIDTH-1:0] Q;
    wire was;
    wire now = CLK_POLARITY ? CLK & ~was : ~CLK & was;
    \$ff #(.WIDTH(1))     past  (.D(CLK), .Q(was));
    \$ff #(.WIDTH(WIDTH)) state (.D(ALOAD == ALOAD_POLARITY ? AD : now ? D : Q), .Q(Q));
endmodule
