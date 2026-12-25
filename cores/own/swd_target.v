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
    // A transfer, with the number of rising edges in each state. The small state register lets the compiler make a page for each state.
    localparam [2:0] IDLE = 3'd0,       // waits for a start bit
                     HEAD = 3'd1,       // 7: the rest of the request
                     ACK  = 3'd2,       // 3 for a read, 5 for a write or a fault: turnaround, acknowledge, turnaround
                     DATA = 3'd3,       // 32
                     LAST = 3'd4;       // 3 for a read, 1 for a write: parity, turnaround
    localparam [5:0] RESET_ONES = 6'd50;

    wire swclk = ui_in[0], swdio = uio_in[0];

    reg  [2:0] state;
    reg  [4:0] n;                           // edges in this state
    reg  [5:0] ones;
    reg        clk_q, lost;                 // lost: a protocol error, only a line reset helps
    reg        ap, rd, a2, a3, parity;
    reg  [7:0] low;                         // the lowest byte of the data of a write
    reg        w28, w30, some;              // bits 28 and 30 of it, and whether any bit was 1
    reg        p28, p30, wdataerr, readok, away;    // CTRL/STAT, and SELECT is not 0
    reg  [7:0] result;                      // of the last access port read. It turns once in 8 bits of a read, and is back at the end
    reg        result_valid;
    reg        drive, level, full;

    wire rise  = swclk && !clk_q;
    wire reset = ones == RESET_ONES;
    wire fault = wdataerr && (ap || a3 || (!rd && a2));     // reads of DPIDR and CTRL/STAT and writes of ABORT always work
    wire good  = rise && state == LAST && !rd && parity == swdio && !reset;     // a write whose data is right
    wire take  = rise && state == LAST && rd && ap && n[1] && !reset;

    // one bit of the register that is read
    wire ctrl  = n[4:1] == 4'd3 ? (n[0] ? wdataerr : readok) : n[4:2] == 3'd7 && (n[1] ? p30 : p28);
    wire res   = n == 5'd31 ? result_valid : n[4:3] == 2'd0 && result[0];
    wire bit_  = ap || a3 ? res : a2 ? ctrl : DPIDR[n];

    always @(posedge clk) begin
        clk_q <= swclk;
        full  <= good && ap && !away;
        if (rise) begin
            if (!swdio) ones <= 6'd0;
            else if (!reset) ones <= ones + 6'd1;

            n <= n + 5'd1;
            case (state)
                IDLE: begin
                    n <= 5'd0; parity <= 1'b0; some <= 1'b0;
                    if (swdio && !lost) state <= HEAD;
                end
                HEAD: begin
                    if (n[2]) begin
                        if (n[1:0] == 2'd0 ? parity != swdio : n[1:0] == 2'd1 ? swdio : !swdio || (rd && !ap && a3 && !a2)) begin
                            lost  <= 1'b1;          // wrong parity, stop or park bit. RESEND is not supported
                            state <= IDLE;
                        end else if (n[1]) begin
                            state <= ACK; n <= 5'd0; parity <= 1'b0;
                        end
                    end else begin
                        {a3, a2, rd, ap} <= {swdio, a3, a2, rd};
                        parity <= parity ^ swdio;
                    end
                end
                ACK: begin
                    case (n[2:0])
                        3'd0: begin drive <= 1'b1; level <= !fault; end     // OK is 1 0 0, FAULT is 0 0 1
                        3'd1: level <= 1'b0;
                        3'd2: begin
                            level <= fault;
                            if (rd && (ap || a3)) readok <= !fault;
                            if (rd && !fault) begin state <= DATA; n <= 5'd0; end
                        end
                        3'd3: drive <= 1'b0;
                        default: begin state <= fault ? IDLE : DATA; n <= 5'd0; end
                    endcase
                end
                DATA: begin
                    if (rd) begin
                        level  <= bit_;
                        parity <= parity ^ bit_;
                        result <= {result[0], result[7:1]};
                    end else begin
                        parity <= parity ^ swdio;
                        some   <= some || swdio;
                        if (n[4:3] == 2'd0) low <= {swdio, low[7:1]};
                        if (n == 5'd28) w28 <= swdio;
                        if (n == 5'd30) w30 <= swdio;
                    end
                    if (n == 5'd31) state <= LAST;
                end
                default: begin
                    if (!rd || n[1]) state <= IDLE;
                    if (n[1:0] == 2'd0) level <= parity;
                    else drive <= 1'b0;
                    if (!rd && parity != swdio) wdataerr <= 1'b1;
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
                end
            endcase
            if (reset) begin state <= IDLE; lost <= 1'b0; drive <= 1'b0; end
        end
        if (rst) begin
            state <= IDLE; ones <= 6'd0; clk_q <= 1'b1; lost <= 1'b1; drive <= 1'b0; full <= 1'b0;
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
