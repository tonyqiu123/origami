// CAN 2.0 node: receives and acknowledges every frame, and sends frames of its host. Standard and extended identifiers.
// Ours, written for this chip in ordinary Verilog. Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
//
// clk has one edge a bit, late in the bit, and txd changes at the end of that bit. It restarts at every falling edge of rxd, and the next edge of
// clk comes one bit later, less the way from clk to txd and back to rxd. On the chip the sheet's clock does that by itself (LOCK mode).
// Pins: rxd = ui_in[0]. txd = uio[0], 0 is dominant. It needs a pull-up, like the one inside a CAN transceiver.
//
// The bits of a frame are counted without stuffed bits and without the start bit: identifier, ..., length, data. That is what the two streams carry.
// To the host, for every frame on the bus, its own ones too, the first bit lowest:
//   b6 b5 b4 b3 b2 b1 b0 1       seven bits. After the data come up to 16 more, the check sum and a 1. The host can ignore them
//   k2 k1 k0 lost mine good 0 0  the frame is over
//      good  it was right to its end, and acknowledged by this node if somebody else sent it
//      mine  this node sent it
//      lost  this node had started to send too, and somebody with a lower identifier won. The host has to send its frame again
//      k     what was wrong: 1 bit, 2 stuffing, 3 form, 4 check sum, 5 no acknowledge, 6 the next byte of the host was not there in time
// Every start bit gives one such byte. Before one with k > 0, up to six bits can be missing. A byte that the host does not take in time is lost.
// From the host, for a frame to send:
//   0 b6 b5 b4 b3 b2 b1 b0       seven bits, the first one lowest
//   1 b6 b5 b4 b3 b2 b1 b0       the same, for the last byte of a frame. Bits after the end of the data are ignored
// The start bit, stuffed bits, check sum and the rest of the frame are made here. If the frame is lost, or ends with k > 0, the node throws away
// the rest of its bytes up to the one with the top bit, and the host has to send all of it again.
//
// After reset it waits for eleven recessive bits in a row before it receives or sends. After every error it sends six dominant bits.
// THE HOST MUST COUNT ERRORS as in clause 8 of the CAN specification, and stop the sheet when a counter reaches 128. From there on a node must not send
// dominant error flags, and this one has no other kind. It does not count itself, and a node with a broken rxd line would destroy the frames of everybody else.
// Two more things are missing, and neither harms other nodes: it sends no overload frames, and when somebody else starts in the third bit of the pause, it
// receives that frame and does not compete with it.
`default_nettype none

module can_node (
    input  wire       clk,
    input  wire       rst,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire [4:0] ui_in,
    output wire [5:0] uo_out,
    input  wire [7:0] in_data,
    input  wire       in_valid,
    output wire       in_ready,
    output wire [7:0] out_data,
    output wire       out_valid,
    input  wire       out_ready
);
    // The small state register lets the compiler make a page for each state. n is the place in the frame:
    localparam [1:0] IDLE = 2'd0,           // waits for eleven recessive bits, and then for a frame
                     BODY = 2'd1,           // 0 to 10 identifier, 11 RTR or SRR, 12 IDE, 13 to 30 identifier, 31 RTR, 32 and 33 reserved, 34 to 37 length,
                                            // data up to 111, 112 to 126 check sum, 127 delimiter
                     TAIL = 2'd2,           // 128 acknowledge, 129 delimiter, 130 to 136 end of frame
                     DONE = 2'd3;           // tells the host. After an error 0 to 5: the error flag
    localparam [2:0] NONE = 3'd0, BIT = 3'd1, STUFF = 3'd2, FORM = 3'd3, SUM = 3'd4, ACK = 3'd5, SLOW = 3'd6;

    wire bus = ui_in[0];

    reg  [1:0]  state;
    reg  [7:0]  n;
    reg         last;                       // the bit before this one
    reg  [3:0]  run;                        // how many bits were equal to it, with itself. It stops at 10
    reg  [14:0] crc;
    reg  [2:0]  len;                        // the last three bits
    reg         remote;                     // no data follow. In IDLE: after reset, eleven recessive bits have not been seen yet
    reg  [7:0]  got;                        // bits for the host. The lowest 1 moves down to bit 0, then seven bits are there
    reg         full;
    reg  [7:0]  send;                       // bits to send, the next one lowest. The highest 1 is a mark: nothing is left when it is in bit 0
    reg         whole;                      // the last byte of the frame to send has been taken
    reg         mine, lost, tx;
    reg         right;                      // the check sum was right
    reg  [2:0]  kind;                       // what was wrong with the bit before this one

    wire        same  = bus == last;
    wire        five  = same && run == 4'd4;                            // the next bit is a stuffed one
    wire        extra = run == 4'd5;                                    // this bit is one
    wire        wrong = mine && tx != bus;
    wire        in_sum = state == BODY && n[6:4] == 3'd7;
    wire [14:0] sum   = {crc[13:0], in_sum} ^ (crc[14] ^ bus ? 15'h4599 : 15'd0);          // a right check sum leaves all 1, and the delimiter is a 1 too
    wire        ready = run == 4'd10 && last;

    // Place of the first bit after the length: 112 less the number of data bits
    wire [2:0]  low   = {len[1:0], bus};
    wire [3:0]  skip  = remote ? 4'd14 : len[2] ? 4'd6 : 4'd14 - {1'b0, low};

    wire        start = state == IDLE && bus && ready && !mine && whole && in_valid;
    wire        drop  = !mine && !whole && in_valid;                    // the rest of a frame that was not sent
    wire        next  = mine && !wrong && (state == BODY || (state == IDLE && !bus));       // this node decides about the next bit
    wire        by_sum = in_sum || (state == BODY && !extra && (n == 8'd111 || (n == 8'd37 && skip == 4'd14)));     // and it is a bit of the check sum, or the delimiter
    wire        take  = next && !five && !by_sum;
    wire        more  = take && send[7:1] == 7'd1 && !whole && in_valid;

    always @(posedge clk) begin
        last <= bus;
        if (!same) run <= 4'd1;
        else if (run != 4'd10) run <= run + 4'd1;
        full <= 1'b0;
        tx   <= 1'b1;
        kind <= NONE;

        if (start || more) send <= {1'b1, in_data[6:0]};
        else if (take) send <= {1'b0, send[7:1]};
        if (in_ready) whole <= in_data[7];

        case (state)
            IDLE: begin
                n    <= 8'd0;
                crc  <= 15'd0;
                got  <= 8'h80;
                lost <= 1'b0;
                if (start) begin mine <= 1'b1; tx <= 1'b0; end
                if (!bus) begin
                    if (ready && !remote) state <= BODY;                // ten are enough behind a frame: the third bit of the pause can be a start bit
                    if (mine) tx <= send[0];
                end else if (mine) begin state <= DONE; kind <= BIT; tx <= 1'b0; end
                if (bus && ready) remote <= 1'b0;
            end
            BODY: begin
                if (next) tx <= five ? !bus : !by_sum ? send[0] : extra ? crc[14] : sum[14];
                if (extra) begin
                    if (same) kind <= STUFF;
                end else begin
                    crc   <= sum;
                    right <= &crc;
                    got   <= got[0] ? {bus, 7'h40} : {bus, got[7:1]};
                    full  <= got[1] && !got[0];
                    len   <= {len[1:0], bus};
                    n     <= n == 8'd12 && !bus ? 8'd33 : n == 8'd37 ? {1'b0, skip, 3'd0} : n + 8'd1;
                    if (n == 8'd11 || n == 8'd31) remote <= bus;
                    if (wrong) begin
                        if (n[6:5] == 2'd0 && tx) begin mine <= 1'b0; lost <= 1'b1; end
                        else kind <= BIT;
                    end
                    if (n == 8'd127) begin
                        state <= TAIL;
                        tx    <= mine || !(&crc);
                        if (!bus) kind <= FORM;
                    end
                end
                if (take && send == 8'd1) kind <= SLOW;
                if ((extra && same) || (!extra && wrong && !(n[6:5] == 2'd0 && tx)) || (!extra && n == 8'd127 && !bus) || (take && send == 8'd1)) begin
                    state <= DONE; n <= 8'd0; tx <= 1'b0;
                end
            end
            TAIL: begin
                n <= n + 8'd1;
                if (n[3:0] == 4'd0) begin
                    if (mine && bus) kind <= ACK;
                end else if (!bus && !(n[3:0] == 4'd8 && !mine)) kind <= FORM;
                else if (n[3:0] == 4'd1 && !right) kind <= SUM;
                if (n[3:0] == 4'd0 ? mine && bus : (!bus && !(n[3:0] == 4'd8 && !mine)) || (n[3:0] == 4'd1 && !right)) begin
                    state <= DONE; n <= 8'd0; tx <= 1'b0;
                end else if (n[3:0] == 4'd8) begin
                    state <= DONE; n <= 8'd0;
                end
            end
            DONE: begin
                n    <= n + 8'd1;
                tx   <= n[2:0] == 3'd5 || (n[2:0] == 3'd0 && kind == NONE);
                got  <= {kind, lost, mine, kind == NONE, 2'd0};
                full <= n[2:0] == 3'd0;
                mine <= 1'b0;
                remote <= 1'b0;
                if (n[2:0] == 3'd5 || (n[2:0] == 3'd0 && kind == NONE)) state <= IDLE;
            end
        endcase

        if (rst) begin
            state <= IDLE; last <= 1'b0; run <= 4'd1; full <= 1'b0; send <= 8'd1; whole <= 1'b1; mine <= 1'b0; tx <= 1'b1; kind <= NONE;
            n <= 8'd0; crc <= 15'd0; got <= 8'h80; lost <= 1'b0; len <= 3'd0; remote <= 1'b1; right <= 1'b0;
        end
    end

    assign in_ready  = start || more || drop;
    assign out_valid = full;
    assign out_data  = got;
    assign uio_out   = {7'd0, tx};
    assign uio_oe    = 8'd1;
    assign uo_out    = 6'd0;
endmodule
