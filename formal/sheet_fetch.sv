// What the per-program proof takes for granted about src/sheet.v, proved here for every program and every input:
//   1. After a tick is taken, the words at page, page + 1, ... execute in consecutive clocks, up to the end mark, and then nothing.
//   2. A tick that arrives during a pass is not lost, and `late` shows it.
//   3. Inputs stay as sampled for the whole pass.
//   4. State changes only when a word executes.
// The program memory is free. One address `a` with one content `w`, both arbitrary, stands for all of them.
`default_nettype none
module sheet_fetch (
    input wire clk,
    input wire run, step, clear, timer_en, event_en, edge_rise, edge_fall, lock_en,
    input wire [15:0] period, input wire [7:0] frac, lock_at, lock_win, input wire [12:0] watch,
    input wire inj, input wire [63:0] inj_word, input wire [63:0] mem_q, input wire [12:0] pins,
    input wire [7:0] in_data, input wire in_valid, out_ready
);
    reg rst_n = 0;
    always @(posedge clk) rst_n <= 1;

    wire mem_en, commit, pop, push, busy, late; wire [7:0] mem_addr, peek, out_data; wire [21:0] staged;
    origami_sheet dut (.*);

    (* anyconst *) wire [7:0]  a;
    (* anyconst *) wire [63:0] w;

    // ---- memory: answers one clock after a read, then holds
    reg rd = 0; reg [7:0] ra = 0; reg [63:0] q_old = 0; reg any = 0;
    always @(posedge clk) begin
        if (mem_en) begin rd <= 1; ra <= mem_addr; any <= 1; end else rd <= 0;
        q_old <= mem_q;
    end
    always @* if (any && ra == a) assume (mem_q == w);
    always @* if (any && !rd) assume (mem_q == q_old);
    // the host runs its own words only on a stopped, idle sheet
    always @* if (inj) assume (!run && !busy && !step);

    // ---- the reference: which word should be at the memory output, and which should execute
    reg d_v = 0, x_v = 0, x_inj = 0, waiting = 0; reg [7:0] d_a = 0, x_a = 0; reg [63:0] x_inj_word = 0;
    wire tick    = dut.tick;
    wire d_end   = d_v & (mem_q[22:15] == 8'hF8);
    wire free    = !d_v | d_end;
    wire take    = free & (tick | waiting);
    always @(posedge clk) if (!rst_n) begin
        d_v <= 0; x_v <= 0; x_inj <= 0; waiting <= 0;
    end else begin
        d_v <= take | !free;
        d_a <= take ? dut.page : d_a + 8'd1;
        x_v <= d_v; x_a <= d_a;
        x_inj <= inj; x_inj_word <= inj_word;
        waiting <= !take & (waiting | tick);
    end

    reg past = 0; always @(posedge clk) past <= rst_n;
    reg [12:0] pin_was; reg first_was = 0;
    always @(posedge clk) if (rst_n) begin
        assert (dut.irv == (x_v | x_inj));
        if (x_v && x_a == a) assert (dut.ir == w);
        if (x_inj) assert (dut.ir == x_inj_word);
        assert (dut.act == d_v);
        assert (dut.pend == waiting);
        if (past && $past(tick) && $past(d_v) && !$past(d_end) && !$past(clear)) assert (late);
        // sampled inputs change only when word 0 is at the memory output
        if (past && !$past(dut.first)) assert (dut.pin_s == $past(dut.pin_s) && dut.inv_s == $past(dut.inv_s) && dut.outr_s == $past(dut.outr_s));
        if (past && $past(dut.first)) assert (dut.pin_s == $past(pins) && x_v);
        if (past && !$past(dut.irv)) assert (dut.st == $past(dut.st) && dut.flags == $past(dut.flags) && dut.so == $past(dut.so));
        assert (!(commit | pop | push) | dut.irv);
        // the fetch and the datapath, which the program proof uses, agree on what the end mark is
        assert (dut.last_unused == (dut.ir[22:15] == 8'hF8));
        // needed for the induction
        if (d_v) assert (rd && ra == d_a);
        if (d_v) assert (dut.pc == d_a + 8'd1);
        assert (!(x_v & x_inj));
    end
    always @(posedge clk) if (rst_n) begin
        cover (x_v && x_a == 8'd200 && late);
    end
endmodule
`default_nettype wire
