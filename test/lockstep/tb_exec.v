// Applies vectors made by run.py to origami_exec and checks every output bit against the model.
`timescale 1ns/1ps
module tb_exec;
    // word, m before, m after, commit, last
    reg [63+256+256+8:0] vec [0:`N-1];
    reg [63:0]  word; reg [255:0] m, want; reg [7:0] misc;
    wire [183:0] st_n; wire [6:0] fl_n; wire c_n; wire [31:0] so_n; wire commit, last; wire [7:0] a_byte; reg valid = 1;
    origami_exec dut(.word(word), .valid(valid), .st(m[191:8]), .flags(m[7:1]), .carry(m[207]), .specin(m[223:192]), .specout(m[255:224]),
        .st_n(st_n), .flags_n(fl_n), .carry_n(c_n), .specout_n(so_n), .commit(commit), .last(last), .a_byte(a_byte));
    wire [255:0] got = {so_n, m[223:208], c_n, m[206:192], st_n, fl_n, 1'b1};
    integer i, bad;
    initial begin
        $readmemh(`VEC, vec); bad = 0;
        for (i = 0; i < `N; i = i + 1) begin
            {word, m, want, misc} = vec[i]; #1;
            if (got !== want || {last, commit} !== misc[1:0]) begin
                bad = bad + 1;
                if (bad < 6) $display("MISMATCH %0d word %h\n  in   %h\n  got  %h %b\n  want %h %b", i, word, m, got, {last, commit}, want, misc[1:0]);
            end
            // without a valid word nothing changes
            valid = 0; #1;
            if (got !== m) begin bad = bad + 1; if (bad < 6) $display("CHANGED WITHOUT A WORD %0d word %h\n  in   %h\n  got  %h", i, word, m, got); end
            valid = 1;
        end
        $display("%0d words, %0d mismatches", `N, bad);
        if (bad) $fatal(1);
        $finish;
    end
endmodule
