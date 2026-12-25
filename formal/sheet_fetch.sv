// What the per-program proof takes for granted about src/sheet.v, proved here for every program and every input:
//   1. After a tick is taken, the words at page, page + 1, ... execute in consecutive clocks, up to the end mark, and then nothing.
//   2. A tick that arrives during a pass is not lost, and `late` shows it, also if the host clears the flag in that very clock.
//   3. Inputs are those of the clock in which the pass was started, and stay so for the whole pass.
//   4. State changes only when a word executes.
//   5. A sheet that follows its neighbour takes its pass in the same clock as the neighbour, so word k of both executes in the same clock.
//      If its own pass is not over by then, `late` shows it. Its own ticks do nothing, and none of them waits until it stops following.
//   6. An edge of a locked clock sets the counter to the whole lock delay, all 16 bits, and the counter ticks at 0.
// The program memory is free. One address `a` with one content `w`, both arbitrary, stands for all of them.
//
// This is the body of a check inside origami_sheet: src/sheet.v includes it when ORIGAMI_FORMAL is defined, so it sees the sheet's own signals.
// It is never part of the chip.
    reg f_up = 0;
    always @(posedge clk) f_up <= 1;
    always @* assume (rst_n == f_up);            // one clock of reset, then none

    (* anyconst *) wire [7:0]  f_a;
    (* anyconst *) wire [63:0] f_w;

    // ---- memory: answers one clock after a read, then holds
    reg f_rd = 0; reg [7:0] f_ra = 0; reg [63:0] f_q = 0; reg f_any = 0;
    always @(posedge clk) begin
        if (mem_en) begin f_rd <= 1; f_ra <= mem_addr; f_any <= 1; end else f_rd <= 0;
        f_q <= mem_q;
    end
    always @* if (f_any && f_ra == f_a) assume (mem_q == f_w);
    always @* if (f_any && !f_rd) assume (mem_q == f_q);
    // the host runs its own words only on a stopped, idle sheet
    always @* if (inj) assume (!run && !busy && !step);

    // ---- the reference: which word should be at the memory output, and which should execute
    reg d_v = 0, x_v = 0, x_inj = 0, f_wait = 0; reg [7:0] d_a = 0, x_a = 0; reg [63:0] x_inj_word = 0;
    wire d_end   = d_v & (mem_q[22:15] == 8'hF8);
    wire f_free  = !d_v | d_end;
    wire f_own   = f_free & (tick | f_wait);
    wire f_take  = follow ? peer_start : f_own;
    always @(posedge clk) if (!rst_n) begin
        d_v <= 0; x_v <= 0; x_inj <= 0; f_wait <= 0;
    end else begin
        d_v <= f_take | !f_free;
        d_a <= f_take ? page : d_a + 8'd1;
        x_v <= d_v; x_a <= d_a;
        x_inj <= inj; x_inj_word <= inj_word;
        f_wait <= !f_take & !follow & (f_wait | tick);
    end

    reg f_past = 0; always @(posedge clk) f_past <= rst_n;
    always @(posedge clk) if (rst_n) begin
        assert (irv == (x_v | x_inj));
        if (x_v && x_a == f_a) assert (ir == f_w);
        if (x_inj) assert (ir == x_inj_word);
        assert (act == d_v);
        assert (pend == f_wait);
        assert (own_start == f_own);
        if (f_past && $past(tick) && !$past(follow) && $past(d_v) && !$past(d_end)) assert (late);
        if (f_past && $past(f_take) && $past(d_v) && !$past(d_end)) assert (late);
        if (f_past && $past(late) && !$past(clear)) assert (late);
        if (f_past && $past(clear) && ($past(!d_v) || $past(d_end))) assert (!late);
        if (f_past && !$past(late) && late) assert ($past(d_v) && !$past(d_end) && ($past(f_take) || ($past(tick) && !$past(follow))));
        if (f_past && $past(follow)) assert (!pend);
        // the page byte that counts is the one after the last word but one
        if (f_past && $past(f_take)) assert (f_ra == st[7:0]);
        // sampled inputs change only when word 0 is at the memory output
        if (f_past && !$past(first)) assert (pin_s == $past(pin_s) && inv_s == $past(inv_s) && outr_s == $past(outr_s));
        if (f_past && $past(first)) assert (pin_s == $past(pin_q) && x_v);
        if (f_past) assert (pin_q == $past(pins));
        // a clock that follows an edge never ticks in the clock of that edge
        if (lock_en && pedge && !event_en && !step) assert (!tick);
        if (f_past && $past(run && lock_en && pedge && lock_win == 8'hff)) assert (cnt == $past(lock_at));
        if (run && timer_en && cnt == 0 && !(lock_en && pedge)) assert (tick);
        if (f_past && !$past(irv)) assert (st == $past(st) && flags == $past(flags) && so == $past(so));
        assert (!(commit | pop | push) | irv);
        // the fetch and the datapath, which the program proof uses, agree on what the end mark is
        assert (last_unused == (ir[22:15] == 8'hF8));
        // needed for the induction
        if (d_v) assert (f_rd && f_ra == d_a);
        if (d_v) assert (pc == d_a + 8'd1);
        assert (!(x_v & x_inj));
    end
    always @(posedge clk) if (rst_n) begin
        cover (x_v && x_a == 8'd200 && late);
    end
