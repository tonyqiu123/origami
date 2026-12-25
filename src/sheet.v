// Origami: one sheet. It fetches program words, runs one per clock, and makes its own virtual clock.
//
// Timing, all fixed:
//   clock t      start: the address of word 0 goes to the program memory
//   clock t+1    word 0 comes out of the memory
//   clock t+2    word 0 executes. It sees the pins as they were in clock t
//   clock t+2+k  word k executes
//
// Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
`default_nettype none

module origami_sheet (
    input  wire         clk,
    input  wire         rst_n,

    // configuration, stable while the sheet runs
    input  wire         run,
    input  wire         step,        // one pulse: run one pass
    input  wire         clear,       // one pulse: clear the late flag
    input  wire         timer_en,    // tick from the period counter
    input  wire         event_en,    // tick on an edge of a watched pin
    input  wire         lock_en,     // an edge of a watched pin moves the period counter
    input  wire         edge_rise,   // which edges count
    input  wire         edge_fall,
    input  wire [15:0]  period,      // clocks per virtual clock, minus 1
    input  wire [7:0]   frac,        // extra 1/256 clocks
    input  wire [15:0]  lock_at,     // clocks from an edge to the next tick
    input  wire [7:0]   lock_win,    // accept an edge only when this close to the next tick. FF: always
    input  wire [12:0]  watch,       // the watched pins
    input  wire         follow,      // start a pass whenever the neighbour does, and only then

    // host access while the sheet is stopped
    input  wire         inj,         // execute inj_word once
    input  wire [63:0]  inj_word,
    output reg  [7:0]   peek,        // operand A of the last injected word

    // program memory
    output wire         mem_en,
    output wire [7:0]   mem_addr,
    input  wire [63:0]  mem_q,

    // the neighbour: another sheet that this one can work with on one design
    input  wire         peer_start,
    input  wire [7:0]   peer_byte,   // its byte 23, seen here as byte 27
    output wire         own_start,
    output wire [7:0]   share,

    // pins, already synchronised: {ui[7:3], uio[7:0]}
    input  wire [12:0]  pins,
    output wire [21:0]  staged,      // {uo[5:0], oe[7:0], out[7:0]}, valid with commit
    output wire         commit,

    // links
    input  wire [7:0]   in_data,
    input  wire         in_valid,    // as it will be after this clock
    output wire         pop,
    output wire [7:0]   out_data,
    output wire         push,
    input  wire         out_ready,   // as it will be after this clock

    output wire         busy,
    output reg          late
);
    // ---- state seen by the program
    reg  [183:0] st;
    reg  [6:0]   flags;
    reg          carry;
    reg  [29:0]  so;          // bytes 28 to 31 without the two strobes
    reg  [12:0]  pin_s;       // inputs as sampled at the tick
    reg          inv_s, outr_s;

    // ---- virtual clock
    reg  [15:0]  cnt;
    reg  [7:0]   facc;
    reg  [12:0]  pin_q;
    wire [12:0]  edges  = (pins ^ pin_q) & watch & ((pins & {13{edge_rise}}) | (~pins & {13{edge_fall}}));
    wire         pedge  = |edges;
    wire         near   = (&lock_win) | (cnt[15:8] == 8'd0 && cnt[7:0] <= lock_win);
    wire         snap   = lock_en & pedge & near;
    wire         wrap   = (cnt == 16'd0);
    wire [8:0]   fsum   = {1'b0, facc} + {1'b0, frac};
    // An edge that moves the counter also takes the place of a tick in the same clock. With inputs from clock t, a pass that sees the new level
    // of a locked pin therefore always starts lock_at + 1 clocks after the edge, or later.
    wire         tick   = (run & timer_en & wrap & ~(lock_en & pedge)) | (run & event_en & pedge) | step;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            cnt <= 16'd0; facc <= 8'd0; pin_q <= 13'd0;
        end else begin
            pin_q <= pins;
            if (!run)       cnt <= 16'd0;
            else if (snap)  cnt <= lock_at;
            else if (wrap)  cnt <= period + {15'd0, fsum[8]};
            else            cnt <= cnt - 16'd1;
            if (!run)       facc <= 8'd0;
            else if (wrap)  facc <= fsum[7:0];
        end

    // ---- fetch
    reg          act;         // the memory output holds a word of the current pass
    reg          first;       // and it is word 0
    reg          pend;        // a tick is waiting for the pass to end
    reg          irv;
    reg  [7:0]   pc;
    reg  [63:0]  ir;

    wire         ending = act & (mem_q[22:15] == 8'hF8);
    wire         idle   = ~act | ending;
    assign       own_start = idle & (tick | pend);
    wire         start  = follow ? peer_start : own_start;
    wire         issue  = start | ~idle;
    wire [7:0]   page;        // byte 1, including what the word now executing writes to it

    assign mem_en   = issue;
    assign mem_addr = start ? page : pc;
    assign busy     = act | irv;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            act <= 1'b0; first <= 1'b0; pend <= 1'b0; irv <= 1'b0; pc <= 8'd0; ir <= 64'd0; late <= 1'b0;
        end else begin
            act   <= issue;
            first <= start;
            irv   <= act | inj;
            if (issue) pc <= mem_addr + 8'd1;
            ir    <= act ? mem_q : inj_word;
            // a sheet that follows has no ticks of its own, so none of them may wait until it stops following
            pend  <= ~start & ~follow & (pend | tick);
            late  <= (late & ~clear) | (((tick & ~follow) | start) & ~idle);
        end

    // ---- execute
    wire [183:0] st_n;
    wire [6:0]   flags_n;
    wire         carry_n;
    wire [31:0]  so_n;
    wire         cmt;
    wire [7:0]   a_byte;
    wire         last_unused;

    origami_exec exec (
        .word(ir), .valid(irv), .st(st), .flags(flags), .carry(carry),
        .specin({peer_byte, in_data, 1'b0, outr_s, inv_s, pin_s[12:8], pin_s[7:0]}),
        .specout({so[29:22], 2'b00, so[21:0]}),
        .st_n(st_n), .flags_n(flags_n), .carry_n(carry_n), .specout_n(so_n),
        .commit(cmt), .last(last_unused), .a_byte(a_byte)
    );

    assign page     = st_n[7:0];
    assign share    = st[183:176];
    assign staged   = so_n[21:0];
    assign commit   = irv & cmt;
    assign pop      = irv & so_n[22] & inv_s;
    assign push     = irv & so_n[23] & outr_s;
    assign out_data = so_n[31:24];

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            st <= 184'd0; flags <= 7'd0; carry <= 1'b0; so <= 30'd0; peek <= 8'd0;
            pin_s <= 13'd0; inv_s <= 1'b0; outr_s <= 1'b0;
        end else begin
            st <= st_n; flags <= flags_n; carry <= carry_n; so <= {so_n[31:24], so_n[21:0]};
            if (irv & ~run) peek <= a_byte;
            if (first) begin
                pin_s <= pin_q; inv_s <= in_valid; outr_s <= out_ready;
            end
        end

    wire _unused = &{1'b0, last_unused, 1'b0};

`ifdef ORIGAMI_FORMAL
    `include "sheet_fetch.sv"
`endif
endmodule

`default_nettype wire
