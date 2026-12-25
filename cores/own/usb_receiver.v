// Low-speed USB receiver, 1.5 Mbit/s. It listens to a bus and hands the bits of every packet to the host, without SYNC and without stuffed bits.
// Ours, written for this chip in ordinary Verilog. Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
//
// clk is the recovered bit clock: one edge in the middle of each bit. On the chip a sheet makes it from the edges of D-.
// Pins: dm = ui_in[0], dp = ui_in[1]. At low speed J, the resting level, is D- high and D+ low. K is the reverse, SE0 is both low.
//
// The bits of a packet, from the first bit of its PID to the last bit before SE0, leave on out_* seven at a time. The top bit marks the end:
//   0 b6 b5 b4 b3 b2 b1 b0    seven bits, b0 came first
//   1 then the n bits that were left over (0 to 6), the last one highest, then a 1, then only 0s. For example 1 r2 r1 r0 1 0 0 0 for n = 3
//   1 0 0 0 0 0 0 0           the packet had seven 1s in a row, which bit stuffing never lets happen: it is broken
// So the host knows the exact number of bits. Checking the PID and the check sum is its work.
// Hubs may stretch the last bit of a packet, so that it is seen twice (USB 2.0, 7.1.9.1): one bit more than whole bytes is allowed,
// and so are six 1s right before SE0.
// in_* and the outputs on pins are not used.
// The core never waits: out_valid is 1 for one clock a byte, whatever out_ready is, because a packet cannot be stopped. The time to spare
// comes from the chip, whose link holds four bytes until the host takes them.
`default_nettype none

module usb_receiver (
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
    localparam [1:0] WAIT = 2'd0, BODY = 2'd1, END = 2'd2;
    localparam [7:0] EMPTY = 8'b1000_0000;      // no bits yet, only the mark below them

    wire dm = ui_in[0], dp = ui_in[1];
    wire se0 = !dm && !dp;

    reg  [1:0] state;
    reg        last;            // D- one bit ago
    reg  [2:0] ones;            // 1 bits in a row, 0 to 6 as 000 001 011 110 101 010 100
    reg  [7:0] data;            // BODY: the bits so far, the last one highest, and the mark below them. WAIT: the last eight bits
    reg        bad;

    wire one   = dm == last;    // NRZI: no change is a 1
    wire stuff = ones == 3'b100;                // this bit is a stuffed 0 and carries nothing
    wire full  = data[0];                       // seven bits and the mark: they leave now
    wire take  = !stuff && !se0;

    always @(posedge clk) begin
        last <= dm;
        ones <= one ? {ones[1:0], ones[2] == ones[1]} : 3'b000;
        case (state)
            BODY: begin
                if (take) data <= {one, full ? EMPTY[7:1] : data[7:1]};
                if (stuff && one && !se0) bad <= 1'b1;
                if (se0) state <= END;
            end
            END: begin                          // twice if there are seven bits left
                data <= full ? EMPTY : 8'hFF;
                if (!full) state <= WAIT;
            end
            default: begin
                bad  <= 1'b0;
                data <= {one || se0, data[7:1]};
                if (one && !se0 && data[7:4] == 4'd0) begin     // the last bit of SYNC. It counts as the first of a row of ones
                    data  <= EMPTY;
                    state <= BODY;
                end
            end
        endcase
        if (rst) begin
            state <= WAIT; last <= 1'b1; ones <= 3'b000; data <= 8'hFF; bad <= 1'b0;
        end
    end

    assign in_ready  = 1'b0;
    assign out_valid = state == END || (state == BODY && full && take);
    assign out_data  = state == END ? {!full, bad && !full ? 7'd0 : data[7:1]} : {1'b0, data[7:1]};
    assign uio_out   = 8'd0;
    assign uio_oe    = 8'd0;
    assign uo_out    = 6'd0;
    wire _unused = &{1'b0, uio_in, ui_in[4:2], in_data, in_valid, out_ready, 1'b0};
endmodule

`default_nettype wire
