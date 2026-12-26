// A pin of the chip for a core with an inout port. The core stays as it is, and the shell has one of these for each such pin:
//
//     wire sda;
//     origami_pad sda_pad (.clk(clk), .pad(sda), .in(uio_in[1]), .out(uio_out[1]), .oe(uio_oe[1]));
//     some_core core (.clk(clk), .sda(sda), ...);
//
// The compiler never looks into it. origami/pads.py takes the drivers of the wire apart into a value and an enable, and what reads the wire reads `in`.
// What stands below is for a simulator. It finds out in another way whether the core drives the wire: by the strength of the level. The pin's own level
// is weak here, so a strong one comes from the core. That way test/compiler/source.py can compare the two.
`ifdef YOSYS
(* blackbox *)
module origami_pad (input clk, inout pad, input in, output out, output oe);
endmodule
`else
`timescale 1ns/1ps          // its own, or it takes the one of the file before it, and with `timescale 1fs/1fs there PAD_STEP is a million times shorter
module origami_pad (input wire clk, inout wire pad, input wire in, output reg out, output reg oe);
    assign (weak1, weak0) pad = in;

    // A driver that starts with the level that is there already changes the strength and not the level, and that is no event in Verilog. So this
    // also looks a few steps after each edge of clk, when the registers have changed. If an enable depends on an input in the same clock, that
    // can be half a clock late. With PAD_STEP it looks after every such time as well.
    reg step = 0;
    reg [8*8-1:0] seen;
    task look; begin
        $sformat(seen, "%v", pad);          // two letters or digits for the strength, one for the level: St0, We1, StX, HiZ
        oe = seen[23:8] == "St" || seen[23:8] == "Su" ? 1'b1 : seen[23:8] == "We" || seen[23:8] == "Hi" ? 1'b0 : 1'bx;
        if (seen[7:0] == "H" || seen[7:0] == "L") oe = 1'bx;          // driven or not, nobody knows
        out = oe === 1'b0 ? 1'b0 : oe === 1'b1 ? pad : 1'bx;
    end endtask
    initial begin #0 look; end
    always @(pad or in) begin #0 look; end
    always @(clk) begin repeat (8) begin step <= ~step; @(step); end #0 look; end
`ifdef PAD_STEP
    always #(`PAD_STEP) look;
`endif
endmodule
`endif
