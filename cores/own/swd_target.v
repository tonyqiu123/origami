// Serial wire debug port, protocol version 1. README.md in this folder says what it does.
// Ours, written for this chip in ordinary Verilog. Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
//
// Pins: swclk = ui_in[0], swdio = uio[0], needs a pull-up.
//
// Everything happens at rising edges of SWCLK. `n` says which edge of a transaction comes next:
//    0       waiting for the start bit
//    6 - 12  APnDP, RnW, A2, A3, parity, stop, park
//   13 - 15  this side puts out the three acknowledge bits, the host reads each at the next edge
//   read:  16 - 47 puts out data bit n - 16, 48 the parity, 49 lets go, 50 turnaround
//   write: 16 lets go, 17 turnaround, 18 - 49 reads the data bits, 50 the parity
`default_nettype none

module swd_target #(parameter [31:0] DPIDR = 32'h0BC1_1001) (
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
    localparam [5:0] IDLE = 6'd0, RESET_ONES = 6'd50;

    wire swclk = ui_in[0], swdio = uio_in[0];

    reg  [5:0] n, ones;
    reg        clk_q, lost;                 // lost: a protocol error, only a line reset helps
    reg        ap, rd, a2, a3, parity;
    reg  [7:0] low;                         // the lowest byte of the data of a write
    reg        w28, w30, some;              // bits 28 and 30 of it, and whether any bit was 1
    reg        p28, p30, wdataerr, readok, away;    // CTRL/STAT, and SELECT is not 0
    reg  [7:0] result;                      // of the last access port read
    reg        result_valid;
    reg        drive, level, full;

    wire rise  = swclk && !clk_q;
    wire reset = ones == RESET_ONES;
    wire fault = wdataerr && (ap || a3 || (!rd && a2));     // reads of DPIDR and CTRL/STAT and writes of ABORT always work
    wire last  = rise && n == 6'd50 && !lost;
    wire good  = last && !rd && parity == swdio;            // a write whose data is right
    wire take  = last && rd && ap;

    // one bit of the register that is read
    wire [4:0] k = {!n[4], n[3:0]};         // n - 16, for n from 16 to 47
    wire ctrl  = k[4:1] == 4'd3 ? (k[0] ? wdataerr : readok) : k[4:2] == 3'd7 && (k[1] ? p30 : p28);
    wire res   = k == 5'd31 ? result_valid : k[4:3] == 2'd0 && result[k[2:0]];
    wire bit_  = ap || a3 ? res : a2 ? ctrl : DPIDR[k];

    always @(posedge clk) begin
        clk_q <= swclk;
        full  <= good && ap && !away;
        if (rise) begin
            if (!swdio) ones <= 6'd0;
            else if (!reset) ones <= ones + 6'd1;

            if (n != IDLE) n <= n + 6'd1;
            case (n)
                IDLE: begin
                    parity <= 1'b0; some <= 1'b0;
                    if (swdio && !lost && !reset) n <= 6'd6;
                end
                6'd6:  begin ap <= swdio; parity <= parity ^ swdio; end
                6'd7:  begin rd <= swdio; parity <= parity ^ swdio; end
                6'd8:  begin a2 <= swdio; parity <= parity ^ swdio; end
                6'd9:  begin a3 <= swdio; parity <= parity ^ swdio; end
                6'd10: if (parity != swdio) lost <= 1'b1;
                6'd11: if (swdio) lost <= 1'b1;
                6'd12: begin
                    parity <= 1'b0;
                    if (!swdio || (rd && !ap && a3 && !a2)) lost <= 1'b1;   // RESEND is not supported
                end
                6'd13: begin drive <= !lost; level <= !fault; end           // OK is 1 0 0, FAULT is 0 0 1
                6'd14: level <= 1'b0;
                6'd15: level <= fault;
                6'd16: begin
                    if (!rd || fault) drive <= 1'b0;
                    if (rd && (ap || a3)) readok <= !fault;
                end
                6'd17: if (fault) n <= IDLE;
                6'd48: if (rd) level <= parity;
                6'd49: drive <= 1'b0;
                6'd50: n <= IDLE;
                default: ;
            endcase
            if (rd && !fault && n[5:4] != 2'd0 && n < 6'd48) begin          // 16 to 47
                level  <= bit_;
                parity <= parity ^ bit_;
            end
            if (!rd && n >= 6'd18 && n < 6'd50) begin
                parity <= parity ^ swdio;
                some   <= some || swdio;
                if (n < 6'd26) low <= {swdio, low[7:1]};
                if (n == 6'd46) w28 <= swdio;
                if (n == 6'd48) w30 <= swdio;
            end
            if (last && !rd && parity != swdio) wdataerr <= 1'b1;
            if (good && !ap) case ({a3, a2})
                2'b00: if (low[3]) wdataerr <= 1'b0;
                2'b01: begin p28 <= w28; p30 <= w30; end
                2'b10: away <= some;
                default: ;
            endcase
            if (take) begin
                result       <= in_valid && !away ? in_data : 8'd0;
                result_valid <= in_valid && !away;
            end
            if (lost) begin n <= IDLE; drive <= 1'b0; end
            if (reset) begin n <= IDLE; lost <= 1'b0; drive <= 1'b0; end
        end
        if (rst) begin
            n <= IDLE; ones <= 6'd0; clk_q <= 1'b1; lost <= 1'b1; drive <= 1'b0; full <= 1'b0;
            p28 <= 1'b0; p30 <= 1'b0; wdataerr <= 1'b0; readok <= 1'b0; away <= 1'b0; result_valid <= 1'b0; result <= 8'd0;
        end
    end

    assign in_ready  = take && in_valid && !away;
    assign out_valid = full;
    assign out_data  = low;
    assign uio_out   = {7'd0, level};
    assign uio_oe    = {7'd0, drive};
    assign uo_out    = 6'd0;
    wire _unused = &{1'b0, uio_in[7:1], ui_in[4:1], out_ready, 1'b0};
endmodule

`default_nettype wire
