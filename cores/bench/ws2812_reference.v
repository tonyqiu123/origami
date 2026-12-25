// A sender for one WS2812B with the interface of section 5 of SPEC.md, for planted.py only, at clk = 6 MHz. It was written from the data sheet named
// in checkers/ws2812.py and from no other core. FAULT 0 is right. planted.py puts it in the place of a core, and NAME is the name of that core.
module NAME_inside (
    input clk, input rst, input [7:0] uio_in, output [7:0] uio_out, output [7:0] uio_oe, input [4:0] ui_in, output [5:0] uo_out,
    input [7:0] in_data, input in_valid, output in_ready, output [7:0] out_data, output out_valid, input out_ready
);
parameter FAULT = 0;
localparam [8:0] PAUSE = FAULT == 1 ? 1 : FAULT == 2 ? 180 : 330;       // clocks after a word. RES is above 50 us, which are 300
reg [23:0] held = 0, word = 0;
reg [1:0] count = 0;            // bytes of the next word
reg [4:0] todo = 0;             // bits left
reg [2:0] at = 0;               // a bit lasts eight clocks: a 0 is high for three of them, 500 ns, and a 1 for five, 833 ns
reg [8:0] pause = 0;
assign in_ready = count != 3 && !rst;
assign uo_out = {5'd0, todo != 0 && at < (word[23] ? 5 : 3)};
assign uio_out = 0, uio_oe = 0, out_data = 0, out_valid = 0;
always @(posedge clk)
    if (rst) begin
        count <= 0;
        todo <= 0;
        pause <= 0;
    end else begin
        if (in_valid && in_ready) begin
            held <= {held[15:0], in_data};
            count <= count + 1;
        end
        if (todo != 0) begin
            at <= at + 1;
            if (at == 7) begin
                word <= {word[22:0], 1'b0};
                todo <= todo - 1;
                pause <= PAUSE;
            end
        end else if (pause != 0) pause <= pause - 1;
        else if (count == 3) begin
            word <= held;
            todo <= 24;
            at <= 0;
            count <= 0;
        end
    end
endmodule
