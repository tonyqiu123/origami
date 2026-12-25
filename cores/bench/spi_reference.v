// An SPI controller with the interface of section 5 of SPEC.md, for planted.py only: mode 0, one byte for each select, SCK = clk / 4. It was
// written from the sources named in checkers/spi.py and from no other core. FAULT 0 is right, the others are mistakes that the benches have to
// find. planted.py puts it in the place of a core, and NAME is the name of that core.
module NAME_inside (
    input clk, input rst, input [7:0] uio_in, output [7:0] uio_out, output [7:0] uio_oe, input [4:0] ui_in, output [5:0] uo_out,
    input [7:0] in_data, input in_valid, output in_ready, output reg [7:0] out_data, output reg out_valid, input out_ready
);
parameter FAULT = 0;

function [7:0] turned(input [7:0] d);
    turned = {d[0], d[1], d[2], d[3], d[4], d[5], d[6], d[7]};
endfunction

// `at` counts the clocks of a select: SCK rises at 2, 6, 10 and falls at 4, 8, 12. With FAULT 17 each of these takes two clocks.
localparam [3:0] CLOCKS = FAULT == 5 ? 7 : FAULT == 6 ? 9 : 8;
localparam [5:0] END = 4 * CLOCKS + 2, RISE = FAULT == 10 ? 0 : 2;
reg busy = 0, slow = 0, open = 0, twice = 0, more = 0, sck = 0;
reg [5:0] at = 0;
reg [9:0] out = 0;
reg [8:0] got = 0;
reg [7:0] last = 0;
reg [2:0] sent = 0;             // counts to five
reg miso_was = 1;               // the level of a clock of SCK before
reg [1:0] rest = 0;             // clocks since the last byte, a divider that never stops
wire fifth = sent == 4, again = FAULT == 12 && twice;
// With FAULT 18 the select comes together with the first edge of SCK, but only if a byte comes after a pause, and then one time in four.
wire early = FAULT == 18 && open && rest == 3;
wire [5:0] n = at + 1;
wire go = busy && !(FAULT == 17 && !slow);
wire rise = go && n[1:0] == RISE[1:0] && n >= RISE && at < 4 * CLOCKS, fall = go && n[1:0] == RISE[1:0] + 2'd2 && n > RISE;
assign in_ready = !busy && !again && !rst;
wire [7:0] given = again ? last : in_data;
wire [7:0] seen = FAULT == 14 ? got[8:1] : got[7:0];
reg free = 0;                   // a clock that never stops, FAULT 16
reg [1:0] mosi_was = 0;
always @(posedge clk) begin
    out_valid <= 0;
    more <= 0;
    slow <= !slow;
    rest <= busy ? 0 : rest + 1;
    mosi_was <= {mosi_was[0], out[9]};
    if (rst) begin
        busy <= 0;
        sck <= 0;
        sent <= 0;
        twice <= 0;
        open <= 0;
    end else if (more) out_valid <= 1;                                                  // only with FAULT 15
    else if (!busy) begin
        if (in_valid && in_ready || again) begin
            twice <= !again && fifth;
            if (!again) begin
                sent <= fifth ? 0 : sent + 1;
                last <= in_data;
            end
            if (FAULT == 11 && !again && fifth) begin                                   // answers as if it had sent the byte
                out_valid <= 1;
                out_data <= 8'hFF;
            end else begin
                busy <= 1;
                open <= 1;
                at <= 0;
                slow <= 0;
                sck <= FAULT == 10 || early;
                out <= {FAULT == 1 ? turned(given) : given, 2'b00};
            end
        end
    end else if (go) begin
        at <= n;
        if (rise) begin
            sck <= 1;
            got <= {got[7:0], ui_in[0]};
        end
        if (fall) begin
            sck <= 0;
            out <= {out[8:0], 1'b0};
        end
        if (n == (FAULT == 9 ? 6'd31 : END)) begin
            busy <= 0;
            sck <= 0;
            out_valid <= !again;
            more <= FAULT == 15;
            out_data <= FAULT == 2 ? turned(seen) : FAULT == 13 ? 8'hFF : seen;
        end
    end
end
always @(posedge clk) free <= !free;
wire mosi = FAULT == 4 ? mosi_was[1] : out[9];
wire cs_n = !(busy || FAULT == 7 && open);
wire clock = FAULT == 16 && !busy ? free : sck;
assign uo_out = {4'd0, mosi, clock ^ (FAULT == 3)};
assign uio_out = {7'd0, cs_n ^ (FAULT == 8)}, uio_oe = 8'h01;
endmodule
