// Origami: one sheet with its settings and links.
// Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
`default_nettype none

module origami_slot #(
    parameter LINK_LOG2 = 4
) (
    input  wire         clk,
    input  wire         rst_n,

    // from the host, for this sheet
    input  wire [7:0]   h_addr,
    input  wire [63:0]  h_word,
    input  wire         h_mem_wr,
    input  wire         h_mem_rd,
    input  wire         h_inj,
    input  wire         h_cfg_wr,
    input  wire         h_push,
    input  wire         h_pop,
    output wire [7:0]   levels,
    output wire [7:0]   peek,
    // program memory
    output wire         m_en,
    output wire         m_wr,
    output wire [7:0]   m_addr,
    input  wire [63:0]  mem_q,

    // pins
    input  wire [12:0]  pins,
    output wire [21:0]  staged,
    output wire         commit,
    output reg  [13:0]  own,           // {uo[7:2], uio[7:0]} driven by this sheet

    // the neighbour, for a design that is spread over two sheets
    output reg  [1:0]   peer,
    input  wire         peer_start,
    input  wire [7:0]   peer_byte,
    output wire         own_start,
    output wire [7:0]   share,

    // link in from the host or from another sheet, link out to either
    output reg  [2:0]   src,           // bit 2: from sheet src[1:0]
    input  wire         x_valid,       // the other sheet's link out
    input  wire [7:0]   x_data,
    output wire         x_take,
    output wire         o_valid,
    output wire [7:0]   o_data,
    input  wire         o_take,        // another sheet takes a byte
    output wire         late
);
    // ---- settings
    reg  [5:0]  mode;                  // {edge_fall, edge_rise, lock, event, timer, run}
    reg  [15:0] period, lock_at;
    reg  [7:0]  frac, lock_win;
    reg  [12:0] watch;
    reg         follow;
    reg         step, clear_late, clear_links;
    wire [7:0]  d = h_word[7:0];

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            mode <= 6'd0; period <= 16'd0; frac <= 8'd0; lock_at <= 16'd0; lock_win <= 8'd0; watch <= 13'd0;
            own <= 14'd0; src <= 3'd0; {follow, peer} <= 3'd0; step <= 1'b0; clear_late <= 1'b0; clear_links <= 1'b0;
        end else begin
            step <= 1'b0; clear_late <= 1'b0; clear_links <= 1'b0;
            if (h_cfg_wr) case (h_addr[3:0])
                4'd0:  mode         <= d[5:0];
                4'd1:  period[7:0]  <= d;
                4'd2:  period[15:8] <= d;
                4'd3:  frac         <= d;
                4'd4:  lock_at[7:0] <= d;
                4'd13: lock_at[15:8] <= d;
                4'd5:  lock_win     <= d;
                4'd6:  watch[7:0]   <= d;
                4'd7:  watch[12:8]  <= d[4:0];
                4'd8:  own[7:0]     <= d;
                4'd9:  own[13:8]    <= d[5:0];
                4'd10: src          <= d[2:0];
                4'd12: {follow, peer} <= d[2:0];
                4'd11: {clear_links, clear_late, step} <= d[2:0];
                default: ;
            endcase
        end

    // ---- links
    wire       pop, push, in_valid, in_valid_n, in_ready, out_valid, out_ready_n;
    wire [7:0] in_data, out_data;
    wire [LINK_LOG2:0] in_used, out_used;
    wire       unused_ready, unused_ready_n, unused_valid_n;

    assign x_take = src[2] & x_valid & in_ready;
    origami_link #(.DEPTH_LOG2(LINK_LOG2)) link_in (
        .clk(clk), .rst_n(rst_n), .clear(clear_links),
        .push(src[2] ? x_valid : h_push), .din(src[2] ? x_data : d),
        .pop(pop), .dout(in_data), .valid(in_valid), .valid_n(in_valid_n), .ready(in_ready), .ready_n(unused_ready_n), .used(in_used)
    );
    origami_link #(.DEPTH_LOG2(LINK_LOG2)) link_out (
        .clk(clk), .rst_n(rst_n), .clear(clear_links),
        .push(push), .din(out_data),
        .pop(h_pop | o_take), .dout(o_data), .valid(out_valid), .valid_n(unused_valid_n), .ready(unused_ready), .ready_n(out_ready_n), .used(out_used)
    );
    assign o_valid = out_valid;
    // four bits for each. A link of 16 says 15 when it is full, so a host that counts to 15 never sends too much and takes all in two reads
    wire [4:0] in_n  = {{(4 - LINK_LOG2){1'b0}}, in_used};
    wire [4:0] out_n = {{(4 - LINK_LOG2){1'b0}}, out_used};
    assign levels  = {{4{in_n[4]}} | in_n[3:0], {4{out_n[4]}} | out_n[3:0]};

    // ---- the sheet
    wire       mem_en, busy;
    wire [7:0] mem_addr;

    origami_sheet sheet (
        .clk(clk), .rst_n(rst_n),
        .run(mode[0]), .step(step), .clear(clear_late), .timer_en(mode[1]), .event_en(mode[2]), .lock_en(mode[3]),
        .edge_rise(mode[4]), .edge_fall(mode[5]), .period(period), .frac(frac), .lock_at(lock_at), .lock_win(lock_win), .watch(watch), .follow(follow),
        .peer_start(peer_start), .peer_byte(peer_byte), .own_start(own_start), .share(share),
        .inj(h_inj), .inj_word(h_word), .peek(peek),
        .mem_en(mem_en), .mem_addr(mem_addr), .mem_q(mem_q),
        .pins(pins), .staged(staged), .commit(commit),
        .in_data(in_data), .in_valid(in_valid_n), .pop(pop), .out_data(out_data), .push(push), .out_ready(out_ready_n),
        .busy(busy), .late(late)
    );

    assign m_en   = mem_en | h_mem_wr | h_mem_rd;
    assign m_wr   = h_mem_wr;
    assign m_addr = mem_en ? mem_addr : h_addr;

    wire _unused = &{1'b0, busy, in_valid, unused_ready, unused_ready_n, unused_valid_n, h_addr[7:4], 1'b0};
endmodule

`default_nettype wire
