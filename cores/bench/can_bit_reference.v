// The bit level of a CAN node with the interface of section 5 of SPEC.md, for planted.py only: bit timing, synchronisation and sampling, no frames.
// It was written from the Bosch CAN Specification 2.0, part B, clause 10, and from no other core. FAULT 0 is right, the others are mistakes that the
// bench has to find. planted.py puts it in the place of a core, and NAME is the name of that core.
// A clock is a quantum. A bit has ten: SYNC_SEG 1, PROP_SEG 5, PHASE_SEG1 2, then the sample point, PHASE_SEG2 2.
// JUMP is SJW. EARLY says where a bit begins if its edge lies between two clocks: at the clock that sees the edge (0), or at the one before it (1).
module NAME_inside (
    input clk, input rst, input [7:0] uio_in, output [7:0] uio_out, output [7:0] uio_oe, input [4:0] ui_in, output [5:0] uo_out,
    input [7:0] in_data, input in_valid, output in_ready, output [7:0] out_data, output out_valid, input out_ready
);
parameter FAULT = 0, JUMP = 1, EARLY = 0;
localparam POINT = FAULT == 1 ? 5 : FAULT == 2 ? 9 : 8;
assign uio_out = 0, uio_oe = 0;

wire rx = ui_in[0];
reg was = 1;                    // the level at the last clock
reg last = 1;                   // the level at the last sample point
reg done = 0;                   // there was an edge to synchronise with since then
reg tx = 1, next = 1;           // the bit that is sent now, and the one after it
reg [3:0] place = 0;            // quanta since the bit began, at this edge of clk
reg [3:0] rest = 0;             // recessive bits in a row, up to eleven

wire idle = rest == 11;
wire fall = was && !rx && (last || FAULT == 3) && (!done || FAULT == 4);                // rules 2 and 1
wire hard = fall && idle && FAULT != 5;                                                 // rule 3
wire late = place > EARLY && place < POINT, soon = place < EARLY || place > POINT;
wire [3:0] error = late ? place - EARLY : place > POINT ? 10 + EARLY - place : EARLY - place;
wire [3:0] step = error > JUMP && FAULT != 6 ? JUMP : error;
wire follows = fall && FAULT != 7 && !(late && !tx && FAULT != 8);                      // rule 4: a sender does not follow a late edge
reg [4:0] now;                  // `place`, corrected
always @(*) begin
    now = place;
    if (hard) now = EARLY;
    else if (follows && late) now = place - step;
    else if (follows && soon) now = place + step;
end
wire sample = !hard && place == POINT;
assign in_ready = sample && !rst, out_valid = sample && !rst, out_data = {7'd0, rx};
assign uo_out = {5'd0, tx};

always @(posedge clk) begin
    was <= rx;
    place <= now >= 9 ? now - 9 : now + 1;
    if (place == 0 || now >= 10 || hard) tx <= next;
    if (fall) done <= 1;
    if (sample) begin
        done <= 0;
        last <= rx;
        rest <= !rx ? 0 : idle ? 11 : rest + 1;
        next <= in_valid ? in_data[0] : 1;
    end
    if (rst) begin
        was <= 1;
        last <= 1;
        done <= 0;
        tx <= 1;
        next <= 1;
        place <= 0;
        rest <= 0;
    end
end
endmodule
