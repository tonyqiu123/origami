// I2C controller, one byte at a time. Ours, written for this chip in ordinary Verilog. Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
//
// The host sends a command byte on in_*. A write is followed by the byte to write.
//   bit 0  START (or a repeated START) before the byte
//   bit 1  read a byte instead of writing one
//   bit 2  STOP after the byte
//   bit 3  after a read: do not acknowledge, for the last byte of a message
// One byte comes back on out_* for each command: the byte read, or after a write 0 if the target acknowledged and 1 if not. It waits until
// it is taken, and the next command waits for that. After a write that was not acknowledged the controller makes a STOP by itself, asked or
// not, so the message is over and the next command needs a START.
//
// FAST 0: a bit is 4 clocks, SCL low for 2 and high for 2. Give it 400 kHz for a 100 kHz bus.
// FAST 1: a bit is 3 clocks, SCL low for 2 and high for 1. Give it 1.2 MHz for a 400 kHz bus.
// A target may hold SCL low for as long as it likes. One controller on the bus: there is no arbitration.
// Pins: scl = uio[0], sda = uio[1], both only ever pulled low.
`default_nettype none

module i2c_controller #(parameter FAST = 1) (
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
    localparam COMMAND = 3'd0, DATA = 3'd1, START = 3'd2, BITS = 3'd3, STOP = 3'd4, REPLY = 3'd5;

    reg  [2:0] state;
    reg  [1:0] phase;
    reg        again;           // FAST 0: the second clock of a long phase
    reg  [3:0] left;            // bits still to come after this one, the acknowledge is 0
    reg  [7:0] shift;
    reg        read, stop, nack, answer;
    reg        scl_low, sda_low;

    wire scl  = uio_in[0];
    wire sda  = uio_in[1];
    wire hold = !FAST && !again;                // stay in this phase for one more clock

    always @(posedge clk) begin
        again <= 1'b0;
        case (state)
            COMMAND: begin
                phase <= 2'd0;
                left  <= 4'd8;
                if (in_valid) begin
                    {nack, stop, read} <= in_data[3:1];
                    state <= !in_data[1] ? DATA : in_data[0] ? START : BITS;
                    again <= in_data[0];        // DATA has to know if a START comes next
                end
            end
            DATA: begin
                again <= again;
                if (in_valid) begin
                    shift <= in_data;
                    state <= again ? START : BITS;
                end
            end
            REPLY: if (out_ready) state <= COMMAND;
            default: case (phase)
                2'd0: begin                     // SCL is low, or this is a START on a free bus: SDA may move
                    sda_low <= state == STOP || (state == BITS && (left == 4'd0 ? read && !nack : !read && !shift[7]));
                    phase   <= 2'd1;
                end
                2'd1: begin
                    scl_low <= 1'b0;
                    phase   <= 2'd2;
                end
                2'd2: if (scl) begin            // a target can keep SCL low
                    again <= hold;
                    if (!hold) begin
                        phase <= 2'd3;
                        case (state)
                            START:   sda_low <= 1'b1;
                            STOP:    sda_low <= 1'b0;
                            default: begin
                                if (left != 4'd0) shift <= {shift[6:0], sda};
                                else answer <= sda;
                                left    <= left - 4'd1;
                                scl_low <= 1'b1;
                                phase   <= 2'd0;
                                if (left == 4'd0) state <= stop || (!read && sda) ? STOP : REPLY;
                            end
                        endcase
                    end
                end
                2'd3: begin                     // the end of a START or a STOP
                    again <= hold;
                    if (!hold) begin
                        phase   <= 2'd0;
                        scl_low <= state == START;
                        state   <= state == START ? BITS : REPLY;
                    end
                end
            endcase
        endcase
        if (rst) begin
            state <= COMMAND; phase <= 2'd0; again <= 1'b0; scl_low <= 1'b0; sda_low <= 1'b0;
        end
    end

    assign in_ready  = state == COMMAND || state == DATA;
    assign out_valid = state == REPLY;
    assign out_data  = read ? shift : {7'd0, answer};
    assign uio_out   = 8'd0;
    assign uio_oe    = {6'd0, sda_low, scl_low};
    assign uo_out    = 6'd0;
    wire _unused = &{1'b0, ui_in, uio_in[7:2], 1'b0};
endmodule

`default_nettype wire
