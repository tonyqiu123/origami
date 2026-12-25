// Low-speed USB receiver, 1.5 Mbit/s. It listens to a bus and hands every packet to the host, with its check sum tested.
// Ours, written for this chip in ordinary Verilog. Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
//
// clk is the recovered bit clock: one edge in the middle of each bit. On the chip a sheet makes it from the edges of D-.
// Pins: dm = ui_in[0], dp = ui_in[1]. At low speed J, the resting level, is D- high and D+ low. K is the reverse, SE0 is both low.
//
// The bits of a packet, from the first bit of its PID to the last bit of its check sum, without SYNC and without stuffed bits, leave on
// out_* seven at a time, so that the top bit can mark the end:
//   0 b6 b5 b4 b3 b2 b1 b0    seven bits, b0 came first
//   1 ok r5 r4 r3 r2 r1 r0    the end of the packet, with the bits that were left over, the first one lowest. Unused places are 0
// A packet has whole bytes, so the host knows how many bits are left over: after k bytes of the first kind it is k modulo 8.
// ok is 1 if the packet is good: the PID agrees with its inverted copy, the check sum is right (CRC5 for a token, CRC16 for data, none for a
// handshake), and no seventh 1 came in a row. The length is not tested, the host sees it. A PRE or another special PID is never ok.
// Hubs may stretch the last bit of a packet, so that it is seen twice (USB 2.0, 7.1.9.1). ok is therefore judged at the last whole byte, and
// one bit more does not change it. That bit is a 1 in the next free place, and the host leaves it out. If it fills a byte of the first kind,
// k modulo 8 is 7, which no packet of whole bytes can give.
// uo_out[0] is 1 during a packet. in_* is not used.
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
    wire dm = ui_in[0], dp = ui_in[1];
    wire se0 = !dm && !dp;

    // The state chooses the page of the program on the chip
    localparam [1:0] WAIT = 2'd0, PID = 2'd1, BODY = 2'd2;
    localparam [15:0] POLY5 = 16'h2800, POLY16 = 16'h8005, GOOD5 = 16'h6000, GOOD16 = 16'h800D;    // CRC5 sits in the top 5 bits

    reg  [1:0]  state;
    reg         last;               // D- one bit ago
    reg  [2:0]  ones;               // 1 bits in a row
    reg  [2:0]  place;              // WAIT: 0 bits in a row, stops at 4, enough to know a SYNC. Later: bits since the last whole byte
    reg  [2:0]  count;              // bits in data
    reg  [7:0]  data;
    reg         full;
    reg  [3:0]  half;               // the last four bits of the PID. At its end they are the inverted copy of the first four
    reg         bad;
    reg         fine;               // the packet was good up to the last whole byte
    reg  [15:0] crc;

    wire bit_  = dm == last;        // NRZI: no change is a 1
    wire stuff = ones == 3'd6;      // this bit is a stuffed 0 and carries nothing
    wire take  = !se0 && !stuff;
    wire whole = place == 3'd0;
    wire token = half[1:0] == 2'b10;                // the inverted copy of the first two bits of the PID: 01 token, 11 data, 10 handshake
    wire right = token ? crc == GOOD5 : half[1:0] == 2'b00 ? crc == GOOD16 : half[1:0] == 2'b01;
    wire top   = crc[15] ^ bit_;

    always @(posedge clk) begin
        last <= dm;
        full <= 1'b0;
        ones <= !bit_ || se0 ? 3'd0 : stuff ? ones : ones + 3'd1;
        if (state == WAIT) begin
            place <= bit_ || se0 ? 3'd0 : place[2] ? place : place + 3'd1;
            count <= 3'd0; bad <= 1'b0;
            if (place[2] && bit_ && !se0) begin     // the last bit of SYNC. It counts as the first of a row of ones
                state <= PID;
                ones  <= 3'd1;
            end
        end else begin
            if (stuff && bit_ && !se0) bad <= 1'b1;
            if (take) begin
                place <= place + 3'd1;
                count <= count == 3'd6 ? 3'd0 : count + 3'd1;
                if (count == 3'd0) data <= {7'd0, bit_};
                else data[count] <= bit_;
                full  <= count == 3'd6;
            end
            if (se0) begin                          // the end of the packet
                state <= WAIT; place <= 3'd0;
                full  <= 1'b1;
                data[7:6] <= {1'b1, state == BODY && !bad && (whole ? right : fine && place == 3'd1)};
                if (count == 3'd0) data[5:0] <= 6'd0;
            end
        end
        if (state == PID && take) begin
            half <= {bit_, half[3:1]};
            if (place[2] && bit_ == half[0]) bad <= 1'b1;
            if (place == 3'd7) begin
                state <= BODY;
                crc   <= half[2:1] == 2'b10 ? 16'hF800 : 16'hFFFF;                  // these two are half[1:0] after this bit
            end
        end
        if (state == BODY && take) begin
            if (whole) fine <= right;
            crc <= {crc[14:0], 1'b0} ^ (!top ? 16'd0 : token ? POLY5 : POLY16);
        end
        if (rst) begin
            state <= WAIT; full <= 1'b0; last <= 1'b1; ones <= 3'd0; place <= 3'd0;
        end
    end

    assign in_ready  = 1'b0;
    assign out_valid = full;
    assign out_data  = data;
    assign uio_out   = 8'd0;
    assign uio_oe    = 8'd0;
    assign uo_out    = {5'd0, state != WAIT};
    wire _unused = &{1'b0, uio_in, ui_in[4:2], in_data, in_valid, out_ready, 1'b0};
endmodule

`default_nettype wire
