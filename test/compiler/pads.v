// Ten ways to write an inout port that are found in open cores, each in a shell. Made for test/compiler/pads.py.
`default_nettype none

// open drain from two enables, and it reads the wire
module od_core (input wire clk, input wire rst, input wire [7:0] cmd, inout wire sda, inout wire scl, output reg [7:0] got);
    reg sda_oe = 0, scl_oe = 0;
    assign sda = sda_oe ? 1'b0 : 1'bz;
    assign scl = scl_oe ? 1'b0 : 1'bz;
    always @(posedge clk) if (rst) begin sda_oe <= 0; scl_oe <= 0; got <= 0; end
        else begin sda_oe <= cmd[0] ^ got[3]; scl_oe <= cmd[1]; if (scl) got <= {got[6:0], sda}; end
endmodule

// a register that holds z, with an asynchronous reset, and with more than two choices. The register is read where it is not z
module reg_core (input wire clk, input wire rst_n, input wire [7:0] cmd, inout wire dq, output reg [7:0] got);
    reg dq_r;
    assign dq = dq_r;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin dq_r <= 1'bz; got <= 0; end
        else begin
            case (cmd[1:0])
                2'd0: dq_r <= 1'bz;
                2'd1: dq_r <= cmd[2];
                2'd2: dq_r <= 1'b0;
                2'd3: ;
            endcase
            got <= {got[6:0], dq};
        end
endmodule

// a whole byte, both ways, and the core reads its own register and the wire at the same time
module bus_core (input wire clk, input wire rst, input wire [7:0] cmd, input wire put, inout wire [7:0] bus, output reg [7:0] seen, output wire [7:0] mine);
    reg [7:0] data = 8'h5a; reg oe = 1'b0;
    assign bus = oe ? data : 8'bz;
    assign mine = data;
    always @(posedge clk) begin
        oe <= put & ~rst; seen <= bus ^ data;
        if (put) data <= cmd; else data <= {data[6:0], data[7]};
    end
endmodule

// two drivers on one wire, never at the same time, one of them in a module inside
module low_side (inout wire line, input wire on); assign line = on ? 1'b0 : 1'bz; endmodule
module two_core (input wire clk, input wire rst, input wire a, input wire b, inout wire line, output reg q);
    reg up = 0, down = 0;
    low_side low (line, down);
    assign line = up ? 1'b1 : 1'bz;
    always @(posedge clk) begin up <= a & ~b & ~rst; down <= b & ~a & ~rst; q <= line; end
endmodule

// the register comes from a module inside, and that one reads its own register back. One wire is only listened to
module keeper (input wire clk, input wire rst, input wire flip, output reg level);
    initial level = 1'b1;
    always @(posedge clk) if (rst) level <= 1'b1; else if (flip) level <= ~level;
endmodule
module deep_core (input wire clk, input wire rst, input wire flip, inout wire a, inout wire b, output reg q);
    keeper k (clk, rst, flip, a);
    assign b = 1'bz;
    always @(posedge clk) q <= a ^ b;
endmodule

// an enable and a value that depend on inputs in the same clock, in an always block
module comb_core (input wire clk, input wire [2:0] sel, input wire v, inout wire p, output wire r);
    reg d;
    always @(*) case (sel) 3'd0: d = 1'b0; 3'd1: d = v; 3'd2: d = 1'b1; default: d = 1'bz; endcase
    assign p = d;
    assign r = p;
endmodule

// the wires are its clocks: a START is a falling edge of sda while scl is high, a bit is a rising edge of scl
module start_core (input wire clk, input wire rst, input wire pull, inout wire scl, inout wire sda, output reg [3:0] starts, output reg [7:0] bits);
    reg low = 0; assign sda = low ? 1'b0 : 1'bz; assign scl = 1'bz;
    always @(posedge clk) low <= pull & ~rst;
    always @(negedge sda or posedge rst) if (rst) starts <= 0; else if (scl) starts <= starts + 1;
    always @(posedge scl) bits <= {bits[6:0], sda};
endmodule

// it writes at one edge of its clock and reads at the other, so the shell makes that clock with a register (see clocks.v)
module edge_core (input wire clk, input wire rst, input wire [1:0] cmd, inout wire sda, output reg [3:0] got);
    reg low, high;
    assign sda = low ? 1'b0 : high ? 1'b1 : 1'bz;
    always @(negedge clk or posedge rst) if (rst) begin low <= 0; high <= 0; end else begin low <= cmd[0]; high <= cmd[1]; end
    always @(posedge clk) got <= {got[2:0], sda};
endmodule

// nothing sets its registers at the start. In a simulator they stay unknown, on the chip they are 0 and the pin is let go
module late_core (input wire clk, input wire go, inout wire dq, output reg seen);
    reg [3:0] n; reg b;
    always @(posedge clk) begin n <= n + 1; seen <= dq; if (n == 12) b <= 1'bz; else if (n == 2 && go) b <= 1'b0; end
    assign dq = b;
endmodule

`define PORTS input wire clk, input wire rst, input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire [4:0] ui_in, output wire [5:0] uo_out, \
    input wire [7:0] in_data, input wire in_valid, output wire in_ready, output wire [7:0] out_data, output wire out_valid, input wire out_ready
`define PAD(N, W) origami_pad pad``N (.clk(clk), .pad(W), .in(uio_in[N]), .out(uio_out[N]), .oe(uio_oe[N]));
`define NONE(H, L) assign uio_out[H:L] = 0, uio_oe[H:L] = 0;

module open_drain (`PORTS);
    wire sda, scl; `PAD(0, scl) `PAD(1, sda) `NONE(7, 2)
    od_core c (clk, rst, in_data, sda, scl, out_data);
    assign uo_out = 0, in_ready = 1, out_valid = 0;
endmodule
module z_register (`PORTS);
    wire dq; `PAD(3, dq) `NONE(7, 4) `NONE(2, 0)
    reg_core c (clk, ~rst, in_data, dq, out_data);
    assign uo_out = 0, in_ready = 1, out_valid = 0;
endmodule
module byte_bus (`PORTS);
    wire [7:0] bus; `PAD(0, bus[0]) `PAD(1, bus[1]) `PAD(2, bus[2]) `PAD(3, bus[3]) `PAD(4, bus[4]) `PAD(5, bus[5]) `PAD(6, bus[6]) `PAD(7, bus[7])
    wire [7:0] mine;
    bus_core c (clk, rst, in_data, in_valid, bus, out_data, mine);
    assign uo_out = mine[5:0], in_ready = 1, out_valid = mine[7];
endmodule
module two_drivers (`PORTS);
    wire l; `PAD(5, l) `NONE(7, 6) `NONE(4, 0)
    two_core c (clk, rst, ui_in[0], ui_in[1], l, uo_out[0]);
    assign uo_out[5:1] = 0, in_ready = 1, out_valid = 0, out_data = 0;
endmodule
module inner_register (`PORTS);
    wire a, b; `PAD(6, a) `PAD(7, b) `NONE(5, 0)
    deep_core c (clk, rst, ui_in[0], a, b, uo_out[0]);
    assign uo_out[5:1] = 0, in_ready = 1, out_valid = 0, out_data = 0;
endmodule
module same_clock (`PORTS);
    wire p; `PAD(2, p) `NONE(7, 3) `NONE(1, 0)
    comb_core c (clk, ui_in[2:0], ui_in[3], p, uo_out[0]);
    assign uo_out[5:1] = 0, in_ready = 1, out_valid = 0, out_data = 0;
endmodule

module never_set (`PORTS);
    wire dq; `PAD(2, dq) `NONE(7, 3) `NONE(1, 0)
    late_core c (clk, ui_in[0], dq, uo_out[0]);
    assign uo_out[5:1] = 0, in_ready = 1, out_valid = 0, out_data = 0;
endmodule
module two_edges (`PORTS);
    reg half = 0; always @(posedge clk) half <= ~half;
    wire sda; `PAD(1, sda) `NONE(7, 2) `NONE(0, 0)
    edge_core c (half, rst, ui_in[1:0], sda, uo_out[3:0]);
    assign uo_out[5:4] = 0, in_ready = 1, out_valid = 0, out_data = 0;
endmodule
module pin_clocks (`PORTS);
    wire scl, sda; `PAD(0, scl) `PAD(1, sda) `NONE(7, 2)
    start_core c (clk, rst, ui_in[0], scl, sda, uo_out[3:0], out_data);
    assign uo_out[5:4] = 0, in_ready = 1, out_valid = 0;
endmodule

// must be refused: a wire between two modules that is no pin
module no_pin (`PORTS);
    wire l, m; `PAD(5, l) `NONE(7, 6) `NONE(4, 0)
    low_side x (m, ui_in[0]), y (m, ui_in[1]), z (l, m);
    assign uo_out = 0, in_ready = 1, out_valid = 0, out_data = 0;
endmodule
`default_nettype wire
