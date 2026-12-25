// CAN 2.0 node: receives and acknowledges every frame, and sends frames of its host. Standard and extended identifiers.
// Ours, written for this chip in ordinary Verilog. Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
//
// clk has one edge a bit, late in the bit, and txd changes at the end of that bit. It restarts at every falling edge of rxd, and the next edge of
// clk comes one bit later, less the way from clk to txd and back to rxd. On the chip the sheet's clock does that by itself (LOCK mode).
// Pins: rxd = ui_in[0]. txd = uio[0], 0 is dominant. It needs a pull-up, like the one inside a CAN transceiver.
//
// The bits of a frame are counted without stuffed bits and without the start bit: identifier, ..., length, data. That is what the two streams carry.
// To the host, for every frame on the bus, its own ones too, the first bit lowest:
//   b6 b5 b4 b3 b2 b1 b0 1       seven bits. After the data come some bits of the check sum, which the host can ignore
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
// After reset it waits for eleven recessive bits before it touches the bus. After every error it sends six dominant bits.
// THE HOST MUST COUNT ERRORS as in clause 8 of the CAN specification, and stop the sheet when the node would be off the bus. This core does not count,
// and a node with a broken rxd line would otherwise destroy the frames of everybody else.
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
    // The small state register lets the compiler make a page for each state
    localparam [2:0] IDLE = 3'd0,           // waits for eleven recessive bits, and then for a frame
                     HEAD = 3'd1,           // n 0 to 10 identifier, 11 RTR or SRR, 12 IDE, 13 to 30 identifier, 31 RTR, 32 and 33 reserved, 34 to 37 length
                     DATA = 3'd2,           // n bits to come
                     CHECK = 3'd3,          // n 0 to 14
                     TAIL = 3'd4,           // n 0 delimiter, 1 acknowledge, 2 delimiter, 3 to 9 end of frame
                     FLAG = 3'd5;           // n 0 to 5
    localparam [2:0] NONE = 3'd0, BIT = 3'd1, STUFF = 3'd2, FORM = 3'd3, SUM = 3'd4, ACK = 3'd5, SLOW = 3'd6;

    wire bus = ui_in[0];

    reg  [2:0]  state;
    reg  [6:0]  n;
    reg         last;                       // the bit before this one
    reg  [3:0]  run;                        // how many bits were equal to it, with itself. It stops at 10
    reg  [14:0] crc;
    reg  [2:0]  len;                        // the last three bits
    reg         remote;
    reg  [7:0]  got;                        // bits for the host. The lowest 1 moves down to bit 0, then seven bits are there
    reg         full;
    reg  [7:0]  send;                       // bits to send, the next one lowest. The highest 1 is a mark: nothing is left when it is in bit 0
    reg         whole;                      // the last byte of the frame to send has been taken
    reg         mine, lost, tx;

    wire        same  = bus == last;
    wire [3:0]  now   = !same ? 4'd1 : run == 4'd10 ? run : run + 4'd1;
    wire        five  = now == 4'd5;                                    // the next bit is a stuffed one
    wire        extra = run == 4'd5;                                    // this bit is one
    wire        wrong = mine && tx != bus;
    wire [14:0] sum   = {crc[13:0], 1'b0} ^ (crc[14] ^ bus ? 15'h4599 : 15'd0);
    wire        empty = send == 8'd1;
    wire        ready = run == 4'd10 && last;
    wire        none  = remote || {len, bus} == 4'd0;                   // no data

    wire        in_idle = state == IDLE;
    wire        start   = in_idle && bus && ready && !mine && whole && in_valid;
    wire        drop    = !mine && !whole && in_valid;                  // the rest of a frame that was not sent

    // The next bit of the frame, when no stuffed bit comes
    reg         from_host, from_sum;
    always @* begin
        from_host = 1'b0; from_sum = 1'b0;
        case (state)
            IDLE:    from_host = 1'b1;
            HEAD:    if (!extra && n[5:0] == 6'd37 && none) from_sum = 1'b1; else from_host = 1'b1;
            DATA:    if (!extra && n == 7'd1) from_sum = 1'b1; else from_host = 1'b1;
            CHECK:   from_sum = extra || n[3:0] != 4'd14;
            default: ;
        endcase
    end

    wire        in_body = state == HEAD || state == DATA || state == CHECK;
    wire        next    = mine && !wrong && (in_body || (in_idle && !bus));     // this node decides about the next bit
    wire        take    = next && !five && from_host;
    wire        more    = take && send[7:1] == 7'd1 && !whole && in_valid;

    reg  [2:0] error;
    always @* begin
        error = NONE;
        case (state)
            IDLE: if (mine && bus) error = BIT;
            HEAD, DATA, CHECK: begin
                if (extra) begin if (same) error = STUFF; end
                else if (wrong && !(state == HEAD && !n[5] && tx)) error = BIT;
                else if (take && empty) error = SLOW;
            end
            TAIL:
                if (n[3:0] == 4'd0 && extra) begin if (same) error = STUFF; end
                else if (n[3:0] == 4'd1) begin if (mine && bus) error = ACK; end
                else if (!bus && !(n[3:0] == 4'd9 && !mine)) error = FORM;
                else if (n[3:0] == 4'd2 && crc != 15'd0) error = SUM;
            default: ;
        endcase
    end

    always @(posedge clk) begin
        last <= bus;
        run  <= now;
        full <= 1'b0;
        tx   <= 1'b1;

        if (start || more) send <= {1'b1, in_data[6:0]};
        else if (take) send <= {1'b0, send[7:1]};
        if (in_ready) whole <= in_data[7];

        case (state)
            IDLE: begin
                n    <= 7'd0;
                crc  <= 15'd0;
                got  <= 8'h80;
                lost <= 1'b0;
                if (start) begin mine <= 1'b1; tx <= 1'b0; end
                if (!bus && ready) state <= HEAD;
            end
            HEAD, DATA, CHECK: if (!extra) begin
                crc  <= sum;
                got  <= got[0] ? {bus, 7'h40} : {bus, got[7:1]};
                full <= got[1] && !got[0];
                case (state)
                    HEAD: begin
                        n   <= n == 7'd12 && !bus ? 7'd33 : n + 7'd1;
                        len <= {len[1:0], bus};
                        if (n[5:0] == 6'd11 || n[5:0] == 6'd31) remote <= bus;
                        if (n[5:0] == 6'd37) begin
                            state <= none ? CHECK : DATA;
                            n     <= none ? 7'd0 : len[2] ? 7'd64 : {1'b0, len[1:0], bus, 3'd0};
                        end
                        if (wrong) begin mine <= 1'b0; lost <= 1'b1; end
                    end
                    DATA: begin
                        n <= n - 7'd1;
                        if (n == 7'd1) state <= CHECK;
                    end
                    default: begin
                        n <= n + 7'd1;
                        if (n[3:0] == 4'd14) begin state <= TAIL; n <= 7'd0; end
                    end
                endcase
            end
            TAIL: if (!(n[3:0] == 4'd0 && extra)) begin
                n <= n + 7'd1;
                if (n[3:0] == 4'd0 && !mine && crc == 15'd0) tx <= 1'b0;
                if (n[3:0] == 4'd9) begin
                    state <= IDLE;
                    got   <= {NONE, lost, mine, 3'b100};
                    full  <= 1'b1;
                    mine  <= 1'b0;
                end
            end
            default: begin
                n <= n + 7'd1;
                tx <= n[2:0] == 3'd5;
                if (n[2:0] == 3'd5) state <= IDLE;
            end
        endcase

        if (next) begin
            if (five) tx <= !bus;
            else if (from_sum) tx <= extra ? crc[14] : sum[14];
            else if (from_host) tx <= send[0];
        end

        if (error != NONE) begin
            state <= FLAG;
            n     <= 7'd0;
            tx    <= 1'b0;
            got   <= {error, lost, mine, 3'b000};
            full  <= 1'b1;
            mine  <= 1'b0;
        end
        if (rst) begin
            state <= IDLE; last <= 1'b0; run <= 4'd1; full <= 1'b0; send <= 8'd1; whole <= 1'b1; mine <= 1'b0; tx <= 1'b1;
            n <= 7'd0; crc <= 15'd0; got <= 8'h80; lost <= 1'b0; len <= 3'd0; remote <= 1'b0;
        end
    end

    assign in_ready  = start || more || drop;
    assign out_valid = full;
    assign out_data  = got;
    assign uio_out   = {7'd0, tx};
    assign uio_oe    = 8'd1;
    assign uo_out    = 6'd0;
endmodule
