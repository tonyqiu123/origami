// Designs with clocks of their own, written in the ways that are found in open cores, each in a shell. Made for test/compiler/clocks.py.
`default_nettype none
`define PORTS input wire clk, input wire rst, input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire [4:0] ui_in, output wire [5:0] uo_out, \
    input wire [7:0] in_data, input wire in_valid, output wire in_ready, output wire [7:0] out_data, output wire out_valid, input wire out_ready
`define REST assign uio_out = 0, uio_oe = 0, in_ready = 1, out_valid = 0;

// a divider with an asynchronous reset. The registers behind it read registers on clk, and one on clk reads them back
module divided (`PORTS);
    `REST
    reg [2:0] n; reg slow; reg [7:0] a, b, c; reg [5:0] d;
    always @(posedge clk or posedge rst) if (rst) begin n <= 0; slow <= 0; a <= 0; end
        else begin if (n == 4) begin n <= 0; slow <= ~slow; end else n <= n + 1; a <= a + in_data; end
    always @(posedge slow or posedge rst) if (rst) b <= 0; else b <= a ^ b;
    always @(negedge slow) c <= a + b;
    always @(posedge clk) d <= c[5:0] ^ {3'd0, n};
    assign out_data = b, uo_out = d;
endmodule

// a counter in which each bit is the clock of the next one
module ripple (`PORTS);
    `REST
    reg [3:0] q = 0; reg [7:0] got = 0;
    always @(posedge clk) if (ui_in[0]) q[0] <= ~q[0];
    always @(negedge q[0]) q[1] <= ~q[1];
    always @(negedge q[1]) q[2] <= ~q[2];
    always @(negedge q[2]) q[3] <= ~q[3];
    always @(posedge q[3]) got <= in_data;
    assign out_data = got, uo_out = {2'b0, q};
endmodule

// both edges of a clock, that clock on a pin, and a gate in it. This is what the shell gives to a core that uses both edges of clk
module gated_core (input wire clk, input wire rst, input wire go, input wire miso, input wire [7:0] tx, output wire sck, output reg mosi, output reg [7:0] rx);
    reg run; reg [2:0] n; reg [7:0] s;
    assign sck = clk & run;
    always @(negedge clk) if (rst) begin run <= 0; n <= 0; s <= 0; end
        else if (!run) begin if (go) begin run <= 1; s <= tx; n <= 7; end end
        else begin s <= {s[6:0], 1'b0}; n <= n - 1; if (n == 0) run <= 0; end
    always @* mosi = s[7];
    always @(posedge sck) rx <= {rx[6:0], miso};
endmodule
module gated (`PORTS);
    `REST
    reg half = 0; always @(posedge clk) half <= ~half;
    gated_core core (.clk(half), .rst(rst), .go(ui_in[0]), .miso(ui_in[1]), .tx(in_data), .sck(uo_out[0]), .mosi(uo_out[1]), .rx(out_data));
    assign uo_out[5:2] = 0;
endmodule

// a clock gate with a latch, and a latch in the data
module latches (`PORTS);
    `REST
    reg half = 0; always @(posedge clk) half <= ~half;
    reg en, hold; reg [7:0] got = 0, seen;
    always @* if (!half) en = ui_in[0];
    wire g = half & en;
    always @(posedge g) got <= got + in_data;
    always @* if (hold) seen = got ^ in_data;
    always @(posedge half) hold <= ui_in[1];
    assign out_data = seen, uo_out = {4'd0, hold, g};
endmodule

// a counter that resets itself at ten, a flag that one clock sets and another one clears, and a divided clock out of that counter
module resets (`PORTS);
    `REST
    reg [3:0] n; reg flag; reg [7:0] tens;
    wire ten = n == 10;
    always @(posedge clk or posedge ten or posedge rst) if (rst) n <= 0; else if (ten) n <= 0; else n <= n + ui_in[0];
    always @(posedge n[2] or posedge ui_in[1]) if (ui_in[1]) flag <= 0; else flag <= 1;
    always @(negedge n[3] or posedge rst) if (rst) tens <= 0; else tens <= tens + 1;
    assign out_data = tens, uo_out = {1'b0, flag, n};
endmodule

// asynchronous loads and sets from pins and from registers
module loads (`PORTS);
    `REST
    // in Verilog a load happens once, when it is asked for. So the loaded value stands still meanwhile, and a set begins when the clear ends
    reg slow = 0; reg [7:0] a, next; reg b; reg [2:0] k = 0; wire set = ui_in[2] & ~ui_in[1];
    always @(posedge clk) begin k <= k + 1; if (k == 5) slow <= ~slow; if (!ui_in[0]) next <= in_data; end
    always @(posedge slow or posedge ui_in[0]) if (ui_in[0]) a <= next; else a <= {a[6:0], a[7]};
    always @(posedge slow or posedge ui_in[1] or posedge set) if (ui_in[1]) b <= 0; else if (set) b <= 1; else b <= a[0];
    assign out_data = a, uo_out = {2'd0, k, b};
endmodule

// a bit counter that select resets, a clock out of that counter, and registers on it that select resets too
module selected (`PORTS);
    `REST
    reg slow = 0; reg [2:0] n; reg [7:0] s, got; wire cs = uio_in[0];
    always @(posedge clk) slow <= ~slow;
    always @(posedge slow or posedge cs) if (cs) n <= 0; else n <= n + 1;
    always @(posedge slow) s <= {s[6:0], uio_in[1]};
    always @(negedge n[2] or posedge cs) if (cs) got <= 0; else got <= s;
    assign out_data = got, uo_out = {3'd0, n};
endmodule

// a register on the falling edge of clk and nothing else
module falling (`PORTS);
    `REST
    reg [7:0] a;
    always @(negedge clk or posedge rst) if (rst) a <= 1; else a <= {a[6:0], a[7] ^ ui_in[0]} ^ in_data;
    assign out_data = a, uo_out = 0;
endmodule

// a divider that has no reset, and registers behind it with a synchronous one, which comes late
module slow_reset (`PORTS);
    `REST
    reg [2:0] n = 0; reg [7:0] a; reg [2:0] state;
    always @(posedge clk) n <= n + 1;
    always @(posedge n[2]) if (rst) begin a <= 8'h5a; state <= 3'b001; end else begin a <= a + in_data; state <= {state[1:0], state[2]}; end
    assign out_data = a, uo_out = {3'd0, state};
endmodule

// a latch and nothing else, that follows a register on clk
module latch_only (`PORTS);
    `REST
    reg [7:0] n, seen;
    always @(posedge clk) if (rst) n <= 0; else n <= n + in_data;
    always @* if (ui_in[0]) seen = n;
    assign out_data = seen, uo_out = 0;
endmodule

// a reset that a register starts and a pin can end before the next clock
module short_reset (`PORTS);
    `REST
    reg [2:0] n; reg [7:0] sum; wire clear = n[2] & ui_in[1] | rst;
    always @(posedge clk) if (rst) n <= 0; else n <= n + ui_in[0];
    always @(posedge clk or posedge clear) if (clear) sum <= 0; else sum <= sum + in_data;
    assign out_data = sum, uo_out = n;
endmodule

// a counter that resets itself, and no clock but clk
module self_reset (`PORTS);
    `REST
    reg [3:0] n; wire ten = n == 10;
    always @(posedge clk or posedge ten or posedge rst) if (rst) n <= 0; else if (ten) n <= 0; else n <= n + ui_in[0];
    assign out_data = 0, uo_out = n;
endmodule

// a division, which has nothing to do with clocks, but Yosys leaves it to the front end in the same way
module divides (`PORTS);
    `REST
    reg [7:0] a; reg [5:0] b;
    always @(posedge clk or posedge rst) if (rst) begin a <= 0; b <= 0; end else begin a <= in_data % 10; b <= in_data / 5'd6 + uio_in[3:0] % 3; end
    assign out_data = a, uo_out = b;
endmodule
module divides_slowly (`PORTS);             // the same on a clock of the design's own
    `REST
    reg half; reg [7:0] a; reg [5:0] b;
    always @(posedge clk or posedge rst) if (rst) half <= 0; else half <= ~half;
    always @(posedge half or posedge rst) if (rst) a <= 0; else a <= a + in_data[3:0] + 1;
    always @(negedge half or posedge rst) if (rst) b <= 0; else b <= a / 5'd6 + uio_in[3:0] % 3;
    assign out_data = a, uo_out = b;
endmodule

// These must be refused.
module both_edges (`PORTS);
    `REST
    reg [7:0] a; reg [5:0] b;
    always @(posedge clk) a <= in_data;
    always @(negedge clk) b <= a[5:0];
    assign out_data = a, uo_out = b;
endmodule
module clk_as_signal (`PORTS);
    `REST
    reg [7:0] a;
    always @(posedge clk) a <= in_data;
    assign out_data = a, uo_out = {5'd0, clk};
endmodule
module gated_clk (`PORTS);
    `REST
    reg [7:0] a; reg en;
    always @(posedge clk) en <= ui_in[0];
    wire g = clk & en;
    always @(posedge g) a <= in_data;
    assign out_data = a, uo_out = 0;
endmodule
module circle (`PORTS);
    `REST
    reg a = 0, b = 0, c = 0; reg [7:0] d;
    always @(posedge clk) c <= ~c;
    wire g = a ^ b ^ c;
    always @(posedge g) a <= ~a;
    always @(negedge g) b <= ~b;
    always @(posedge a) d <= in_data;
    assign out_data = d, uo_out = {4'd0, b, a};
endmodule
`default_nettype wire

// 8192 bytes, where two sheets hold 366 bits. It has to be refused before Yosys makes registers of them, which takes all the memory of the computer.
module large_memory (input wire clk, input wire rst, input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire [4:0] ui_in, output wire [5:0] uo_out,
    input wire [7:0] in_data, input wire in_valid, output wire in_ready, output wire [7:0] out_data, output wire out_valid, input wire out_ready);
    reg [7:0] memory [0:8191]; reg [12:0] at_write, at_read;
    always @(posedge clk or posedge rst) if (rst) begin at_write <= 0; at_read <= 0; end else begin
        if (in_valid) begin memory[at_write] <= in_data; at_write <= at_write + 1; end
        if (out_valid & out_ready) at_read <= at_read + 1;
    end
    assign out_data = memory[at_read], out_valid = at_read != at_write, in_ready = 1, uio_out = 0, uio_oe = 0, uo_out = 0;
endmodule

// Bit 7 is always 1, so the compiler gives it no table, but it stands in a byte that loads write as a whole.
module always_one (input wire clk, input wire rst, input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire [4:0] ui_in, output wire [5:0] uo_out,
    input wire [7:0] in_data, input wire in_valid, output wire in_ready, output wire [7:0] out_data, output wire out_valid, input wire out_ready);
    reg [7:0] lamps;
    always @(posedge clk)
        if (rst) lamps <= 8'h80;
        else if (ui_in[0]) lamps <= 8'h93;
        else if (ui_in[1]) lamps <= 8'he5;
        else if (ui_in[2]) lamps <= 8'haa;
    assign uo_out = lamps[5:0] ^ {6{lamps[6]}}, out_data = lamps, out_valid = ui_in[3], in_ready = 1, uio_out = 0, uio_oe = 0;
endmodule

// Bit 0 takes the pin in every clock, and the others only move with ui_in[1]. Without it the new byte is the old one with a new bit 0, so nothing may have changed it before.
module shift_or_sample (input wire clk, input wire rst, input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire [4:0] ui_in, output wire [5:0] uo_out,
    input wire [7:0] in_data, input wire in_valid, output wire in_ready, output wire [7:0] out_data, output wire out_valid, input wire out_ready);
    reg [7:0] bits; reg pin, was_on;
    always @(posedge clk)
        if (rst) begin bits <= 0; pin <= 0; was_on <= 0; end
        else begin
            pin <= ui_in[0]; was_on <= ui_in[1];
            if (ui_in[1] & ~was_on) bits <= {bits[6:0], pin};
            else bits[0] <= pin;
        end
    assign uo_out = bits[5:0], out_data = bits, out_valid = ui_in[3], in_ready = 1, uio_out = 0, uio_oe = 0;
endmodule
