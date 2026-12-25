// A second CAN node with the interface of own/can_node.v, for planted.py only. It was written from the comment at the top of that file and
// from the CAN Specification 2.0 part B of Bosch, without its code. Clause numbers are those of part B.
// FAULT 0 is right, the others are mistakes that the bench has to find.
module can_node_inside (
    input clk, input rst, input [7:0] uio_in, output [7:0] uio_out, output [7:0] uio_oe, input [4:0] ui_in, output [5:0] uo_out,
    input [7:0] in_data, input in_valid, output in_ready, output reg [7:0] out_data, output reg out_valid, input out_ready
);
parameter FAULT = 0;
localparam JOIN = 0, IDLE = 1, BODY = 2, TAIL = 3, FLAG = 4, OVER = 5, SPACE = 6;
localparam BIT = 1, STUFF = 2, FORM = 3, CRC = 4, ACK = 5, SLOW = 6;

reg [2:0] phase;
reg [3:0] n;                    // bits of this phase so far
reg txd, mine, lost;            // mine: this node is the sender now
reg last;                       // the last bit on the bus, and how many of that kind came in a row
reg [2:0] row;
reg [6:0] pos, body, whole;     // the next bit without stuffing, the first bit of the check sum, the end of the check sum
reg ext, remote;
reg [3:0] dlc;
reg [14:0] crc;
reg [6:0] seven;                // bits for the host
reg [2:0] filled;
reg [7:0] hold;                 // the next byte of the host
reg held, drop;                 // drop: throw away the rest of a frame
reg [6:0] out;                  // the bits that go out next
reg [2:0] left;
reg ended;                      // there is no byte after these
reg own;                        // the last frame was one of this node

reg room;                       // in_ready. A register of its own, so that it changes after the clock edge and not in it

reg b, tx, bad, stuffed, taken; // only within one clock
reg [2:0] why;
wire waiting = held && !drop;
wire arbitration = pos < 12 || (pos == 12 && row != 5) || (ext && pos < 32);

assign uio_out = {7'd0, txd}, uio_oe = 8'd1, uo_out = 6'd0;
assign in_ready = room;

function [14:0] next_crc(input [14:0] c, input bit_in);         // 3.2.1
    next_crc = {c[13:0], 1'b0} ^ ({15{c[14] ^ bit_in}} & 15'h4599);
endfunction

task start(input send);
    begin
        phase = BODY; n = 0; pos = 0; body = 127; whole = 127; ext = 0; remote = 0; dlc = 0;
        crc = 0; last = 0; row = 1; seven = 0; filled = 0; left = 0; ended = 0; lost = 0; mine = send; own = 0;
        if (send) next_bit;
    end
endtask

task next_bit;                  // of the host's frame, into tx
    begin
        if (left == 0 && held) begin
            out = hold[6:0]; ended = hold[7]; left = 7; held = 0;
        end else if (left == 0 && !ended) begin
            bad = 1; why = SLOW;
        end
        tx = out[0];
        out = out >> 1;
        if (left != 0) left = left - 1;
    end
endtask

task leave;                     // the frame is over for its sender, or it has lost
    begin
        if (FAULT != 9) drop = !ended;
        mine = 0;
    end
endtask

always @(posedge clk) begin
    b = ui_in[0];
    taken = in_valid && in_ready;
    tx = 1;
    bad = 0;
    why = 0;
    out_valid <= 0;
    if (rst) begin
        phase = FAULT == 1 ? IDLE : JOIN;
        n = 0; held = 0; drop = 0; mine = 0; lost = 0; left = 0; ended = 0; filled = 0; own = 0; txd <= 1;
    end else begin
        case (phase)
            JOIN: begin         // eleven recessive bits before anything else, section 2 and 8 rule 12
                if (FAULT == 19 && n == 10 && !b) start(0);
                else begin
                    n = b ? n + 1 : 0;
                    if (n == 11) phase = IDLE;
                end
            end
            IDLE:
                if (!b) start(!txd);
                else if (!txd) begin bad = 1; why = BIT; lost = 0; mine = 1; end
                else if (waiting) tx = 0;
            BODY: begin
                stuffed = row == 5;
                if (mine && b != txd) begin
                    if (txd && (arbitration || FAULT == 10)) begin
                        lost = 1;
                        if (FAULT != 8) leave;
                    end else begin bad = 1; why = BIT; end
                end
                if (!bad && stuffed) begin
                    if (b == last) begin bad = 1; why = STUFF; end
                    row = 1;
                    last = b;
                end else if (!bad) begin
                    row = b == last ? row + 1 : 1;
                    last = b;
                    if (pos < whole - 15 || FAULT == 14) begin
                        seven = {b, seven[6:1]};
                        filled = filled + 1;
                        if (filled == 7) begin out_valid <= 1; out_data <= {seven, 1'b1}; filled = 0; end
                    end else if (filled != 0) begin         // fill the last byte up
                        seven = {b, seven[6:1]};
                        filled = filled + 1;
                        if (filled == 7) begin out_valid <= 1; out_data <= {seven, 1'b1}; filled = 0; end
                    end
                    crc = next_crc(crc, b);
                    if (pos == 12) ext = b;
                    if (pos == 11 || (ext && pos == 31)) remote = b;
                    if ((!ext && pos >= 14 && pos <= 17 && body == 127) || (ext && pos >= 34 && pos <= 37)) dlc = {dlc[2:0], b};
                    if ((!ext && pos == 17) || (ext && pos == 37)) begin
                        body = pos + 1 + (remote && FAULT != 5 ? 0 : dlc > 8 && FAULT != 4 ? 64 : 8 * dlc);
                        whole = body + 15;
                    end
                    pos = pos + 1;
                end
                if (!bad && pos == whole && (row != 5 || FAULT == 3)) begin phase = TAIL; n = 0; end
                else if (!bad && mine) begin
                    if (row == 5) tx = !last;
                    else if (pos < body || (FAULT == 18 && pos == body && (body == 18 || (ext && body == 38)))) next_bit;
                    else tx = crc[14];
                end
            end
            TAIL: begin         // 0 the CRC delimiter, 1 and 2 the acknowledge, 3 to 9 the end of the frame
                if (n == 0) begin
                    if (!b) begin bad = 1; why = FORM; end
                    tx = !(!mine && FAULT != 6 && (crc == 0 || FAULT == 7));
                    if (FAULT == 11 && crc != 0) begin bad = 1; why = CRC; end
                end else if (n == 1) begin
                    if (mine && b) begin bad = 1; why = ACK; end
                end else if (!b && !(n == 9 && !mine && FAULT != 12)) begin bad = 1; why = FORM; end
                else if (n == 2 && crc != 0) begin bad = 1; why = CRC; end          // 7.2
                if (!bad && n == 9) begin
                    out_valid <= 1;
                    out_data <= {3'd0, lost, mine, 3'b100};
                    own = mine;
                    if (mine) leave;
                    phase = SPACE;
                    n = 0;
                    if (!b) phase = OVER;       // others send an overload flag now, 3.2.4. This node sends none
                end else n = n + 1;
            end
            FLAG: begin
                n = n + 1;
                if (n == (FAULT == 13 ? 5 : 6)) begin phase = OVER; n = 0; end
                else tx = 0;
            end
            OVER:               // recessive once, and seven times more. 3.2.3
                if (b) begin
                    n = n + 1;
                    if (n == 8) begin phase = SPACE; n = 0; end
                end else n = 0;
            SPACE: begin        // 3.2.5
                n = n + 1;
                if (!b && n < 3) begin phase = OVER; n = 0; end                     // an overload flag of others
                else if (!b && FAULT != 15 && !(FAULT == 20 && remote)) start(0);                               // the third bit is a start of frame
                else if (n == 3 || (FAULT == 2 && n == 2)) begin
                    phase = IDLE;
                    if (waiting && !(FAULT == 21 && remote) && !(FAULT == 22 && own)) tx = 0;
                end
            end
        endcase
        if (bad) begin
            out_valid <= 1;
            out_data <= {FAULT == 16 ? 3'd0 : why, lost, mine, 3'b000};
            if (mine) leave;
            phase = FLAG;
            n = 0;
            tx = FAULT == 17;
        end
        if (held && drop) begin drop = !hold[7]; held = 0; end
        else if (taken) begin hold = in_data; held = 1; end
        txd <= tx;
    end
    room <= !held;
end
endmodule
