// Serial wire debug port, protocol version 1. README.md in this folder says what it does.
// Ours, written for this chip in ordinary Verilog. Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
//
// clk is SWCLK: like the debug ports in real chips, this core has no other clock. On the chip a sheet makes one pass for each rising edge of
// ui_in[0]. swdio = uio[0], it needs a pull-up.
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
    // A transfer, with the number of clocks in each state. The small state register lets the compiler make a page for each state.
    localparam [2:0] IDLE      = 3'd0,      // waits for a start bit
                     HEAD      = 3'd1,      // 7: the rest of the request
                     ACK       = 3'd2,      // 3 for a read, 5 for a write or a fault: turnaround, acknowledge, turnaround
                     READ      = 3'd3,      // 32
                     READ_END  = 3'd4,      // 3: parity, turnaround
                     WRITE     = 3'd5,      // 32
                     WRITE_END = 3'd6;      // 1: parity
    localparam [5:0] RESET_ONES = 6'd50;

    wire swdio = uio_in[0];

    reg  [2:0] state;
    reg  [4:0] n;                           // clocks in this state
    reg  [5:0] ones;
    reg        lost;                        // a protocol error, only a line reset helps
    reg        ap, rd, a2, a3, parity;
    reg  [7:0] last8, low;                  // of the data of a write: the last eight bits, and the lowest byte
    reg        some;                        // whether any bit of it was 1
    reg        p28, p30, wdataerr, readok, away;    // CTRL/STAT, and SELECT is not 0
    reg  [7:0] result;                      // of the last access port read. It turns once in 8 bits of a read, and is back at the end
    reg        result_valid;
    reg        drive, level;

    wire reset = ones == RESET_ONES;
    wire fault = wdataerr && (ap || a3 || (!rd && a2));     // reads of DPIDR and CTRL/STAT and writes of ABORT always work
    wire good  = state == WRITE_END && parity == swdio && !reset;       // a write whose data is right
    wire take  = state == READ_END && n[1] && ap && !away && !reset;    // the access port reads its next byte

    // one bit of the register that is read
    wire ctrl  = n[4:1] == 4'd3 ? (n[0] ? wdataerr : readok) : n[4:2] == 3'd7 && (n[1] ? p30 : p28);
    wire res   = n == 5'd31 ? result_valid : n[4:3] == 2'd0 && result[0];
    wire bit_  = ap || a3 ? res : a2 ? ctrl : DPIDR[n];

    always @(posedge clk) begin
        if (!swdio) ones <= 6'd0;
        else if (!reset) ones <= ones + 6'd1;

        n <= n + 5'd1;
        case (state)
            HEAD: if (!n[2]) begin
                {a3, a2, rd, ap} <= {swdio, a3, a2, rd};
                parity <= parity ^ swdio;
            end else if (n[1:0] == 2'd0 ? parity != swdio : n[1:0] == 2'd1 ? swdio : !swdio || (rd && !ap && a3 && !a2)) begin
                lost  <= 1'b1;              // wrong parity, stop or park bit. RESEND is not supported
                state <= IDLE;
            end else if (n[1]) begin
                state <= ACK; n <= 5'd0; parity <= 1'b0;
            end
            ACK: case (n[2:0])
                3'd0: begin drive <= 1'b1; level <= !fault; end     // OK is 1 0 0, FAULT is 0 0 1
                3'd1: level <= 1'b0;
                3'd2: begin
                    level <= fault;
                    if (rd && (ap || a3)) readok <= !fault;
                    if (rd && !fault) begin state <= READ; n <= 5'd0; end
                end
                3'd3: drive <= 1'b0;
                default: begin state <= fault ? IDLE : WRITE; n <= 5'd0; end
            endcase
            READ: begin
                level  <= bit_;
                parity <= parity ^ bit_;
                result <= {result[0], result[7:1]};
                if (n == 5'd31) state <= READ_END;
            end
            READ_END: begin
                if (n[1:0] == 2'd0) level <= parity;
                else drive <= 1'b0;
                if (n[1]) state <= IDLE;
                if (n[1] && ap) begin
                    result       <= in_valid && !away ? in_data : 8'd0;
                    result_valid <= in_valid && !away;
                end
            end
            WRITE: begin
                parity <= parity ^ swdio;
                some   <= some || swdio;
                last8  <= {swdio, last8[7:1]};
                if (n == 5'd8) low <= last8;
                if (n == 5'd31) state <= WRITE_END;
            end
            WRITE_END: begin
                state <= IDLE;
                if (!good) wdataerr <= 1'b1;
                else if (!ap) case ({a3, a2})
                    2'b00: if (low[3]) wdataerr <= 1'b0;
                    2'b01: begin p28 <= last8[4]; p30 <= last8[6]; end
                    2'b10: away <= some;
                    default: ;
                endcase
            end
            default: begin
                n <= 5'd0; parity <= 1'b0; some <= 1'b0;
                if (swdio && !lost) state <= HEAD;
            end
        endcase
        if (reset) begin state <= IDLE; lost <= 1'b0; drive <= 1'b0; end
        if (rst) begin
            state <= IDLE; ones <= 6'd0; lost <= 1'b1; drive <= 1'b0;
            p28 <= 1'b0; p30 <= 1'b0; wdataerr <= 1'b0; readok <= 1'b0; away <= 1'b0; result_valid <= 1'b0; result <= 8'd0;
        end
    end

    assign in_ready  = take && in_valid;
    assign out_valid = good && ap && !away;
    assign out_data  = low;
    assign uio_out   = {7'd0, level};
    assign uio_oe    = {7'd0, drive};
    assign uo_out    = 6'd0;
    wire _unused = &{1'b0, uio_in[7:1], ui_in, out_ready, 1'b0};
endmodule

`default_nettype wire
