// A UART with the interface of section 5 of SPEC.md, for planted.py only: 8N1, both ways at the same time. It was written from the sources named
// in checkers/uart.py and from no other core. FAULT 0 is right, the others are mistakes that the benches have to find. planted.py puts it in
// the place of a core, and NAME is the name of that core.
module NAME_inside (
    input clk, input rst, input [7:0] uio_in, output [7:0] uio_out, output [7:0] uio_oe, input [4:0] ui_in, output [5:0] uo_out,
    input [7:0] in_data, input in_valid, output in_ready, output reg [7:0] out_data, output reg out_valid, input out_ready
);
parameter FAULT = 0, HZ = 921600, BAUD = 115200;
// A bit is over when RATE, added up in every clock, comes to HZ.
localparam integer RATE = FAULT == 10 ? BAUD / 50 * 47 : FAULT == 11 ? BAUD / 50 * 53 : BAUD;
assign uio_out = 0, uio_oe = 0;

function [7:0] turned(input [7:0] d);
    turned = {d[0], d[1], d[2], d[3], d[4], d[5], d[6], d[7]};
endfunction

// The sender
localparam [3:0] ELEMENTS = FAULT == 2 ? 11 : FAULT == 3 || FAULT == 4 ? 9 : 10;        // with the start and the stop element
integer spent = 0;
reg [9:0] behind = 0;           // the elements behind the present one, the next one is the lowest
reg [3:0] todo = 0;             // how many are left, with the present one
reg line = 1, twice = 0, extra = 1;
reg [2:0] sent = 0;             // counts to five
reg [7:0] last = 0;
wire over = spent + RATE >= HZ, half = 2 * (spent + RATE) >= HZ;
wire next = FAULT == 5 && todo == 1 || FAULT == 6 && todo == ELEMENTS ? half : over;
wire fifth = sent == 4;
wire again = FAULT == 13 && twice, nobody = FAULT == 14 && extra;
assign in_ready = todo == 0 && !again && !nobody && !rst;
wire take = in_valid && in_ready;
wire [7:0] given = again ? last : nobody ? 8'd0 : in_data;
wire [7:0] data = FAULT == 1 ? turned(given) : given;
wire middle = 2 * spent >= HZ && 2 * spent < HZ + 2 * RATE;                             // one clock in each element
wire level = todo == 0 ? FAULT != 7 : line ^ (FAULT == 9 && todo == 6 && middle);
assign uo_out = {5'd0, level ^ (FAULT == 8)};
always @(posedge clk) begin
    spent <= next ? 0 : spent + RATE;
    if (next && FAULT != 5 && FAULT != 6) spent <= spent + RATE - HZ;
    if (rst) begin
        todo <= 0;
        line <= 1;
        sent <= 0;
        twice <= 0;
        extra <= 1;
    end else if (todo == 0) begin
        if (take || again || nobody) begin
            if (take) begin
                sent <= fifth ? 0 : sent + 1;
                twice <= fifth;
                last <= in_data;
            end else begin
                twice <= 0;
                extra <= 0;
            end
            if (!(FAULT == 12 && fifth)) begin
                line <= 0;
                todo <= ELEMENTS;
                spent <= 0;
                behind <= FAULT == 2 ? {1'b1, ^data, data} : FAULT == 3 ? {3'b111, data[6:0]} : {2'b11, data};
            end
        end
    end else if (next) begin
        todo <= todo - 1;
        line <= todo == 1 ? 1'b1 : behind[0];
        behind <= {1'b1, behind[9:1]};
    end
end

// The receiver. It looks at the middle of each element, FAULT 24 and 25 at an eighth of it before the end and behind the beginning.
localparam [3:0] CELLS = FAULT == 22 ? 10 : FAULT == 23 ? 8 : 9;                        // behind the start element, with the stop element
localparam integer FIRST = FAULT == 24 ? HZ / 8 : FAULT == 25 ? HZ / 8 * 7 : HZ / 2;
reg [1:0] way = 3;
integer passed = 0;
reg [3:0] cell_ = 0;            // 0: the start element
reg busy = 0, rest = 0, more = 0;
reg [7:0] held = 0;
reg [2:0] heard = 0;
wire pin = way[1] ^ (FAULT == 29);
wire look = passed + RATE >= HZ;
wire [7:0] value = FAULT == 21 ? turned(held) : FAULT == 23 ? {1'b0, held[7:1]} : held;
always @(posedge clk) begin
    way <= {way[0], ui_in[0]};
    out_valid <= 0;
    more <= 0;
    passed <= look ? passed + RATE - HZ : passed + RATE;
    if (rst) begin
        busy <= 0;
        rest <= 0;
        heard <= 0;
    end else if (more) out_valid <= 1;                                                  // only with FAULT 28
    else if (rest) rest <= !look;                                                       // only with FAULT 26
    else if (!busy) begin
        if (!pin) begin
            busy <= 1;
            cell_ <= 0;
            passed <= FIRST;
        end
    end else if (look) begin
        cell_ <= cell_ + 1;
        if (cell_ == 0) busy <= !pin;
        else if (cell_ == CELLS) begin
            busy <= 0;
            rest <= FAULT == 26;
            if (pin) begin
                heard <= heard == 4 ? 0 : heard + 1;
                out_valid <= !(FAULT == 27 && heard == 4);
                more <= FAULT == 28;
                out_data <= value;
            end
        end else if (cell_ < 9) held <= {pin, held[7:1]};
    end
end
endmodule
