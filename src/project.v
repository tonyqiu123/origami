// Origami: runs ordinary Verilog by folding it in time. Top level for Tiny Tapeout.
// Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
`default_nettype none

`ifndef ORIGAMI_SHEETS
`define ORIGAMI_SHEETS 2
`endif
// bytes in each link: 4 for a value of 2, 16 for 4
`ifndef ORIGAMI_LINK_LOG2
`define ORIGAMI_LINK_LOG2 4
`endif

module tt_um_tonyqiu123_origami (
    input  wire [7:0] ui_in,    // [0] host clock, [1] host select, [2] host data in, [7:3] protocol inputs
    output wire [7:0] uo_out,   // [0] host data out, [1] interrupt, [7:2] protocol outputs
    input  wire [7:0] uio_in,   // protocol pins
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    localparam NS = `ORIGAMI_SHEETS;

    // ---- reset leaves on a clock edge. The second flip-flop is an asynchronous reset for the rest and an ordinary signal here, on purpose
    /* verilator lint_off SYNCASYNCNET */
    reg [1:0] rst_q;
    /* verilator lint_on SYNCASYNCNET */
    always @(posedge clk or negedge rst_n)
        if (!rst_n) rst_q <= 2'b00; else rst_q <= {rst_q[0], 1'b1};
    wire rst_i = rst_q[1];

    // ---- protocol inputs, two flip-flops each
    reg [12:0] pin_m, pins;
    always @(posedge clk or negedge rst_i)
        if (!rst_i) begin pin_m <= 13'd0; pins <= 13'd0; end
        else begin pin_m <= {ui_in[7:3], uio_in}; pins <= pin_m; end

    // ---- host
    wire [1:0]  sel;
    wire [63:0] h_word;
    wire [7:0]  h_addr;
    wire        h_mem_wr, h_mem_rd, h_inj, h_cfg_wr, h_push, h_pop;
    wire [7:0]  peek   [0:3];
    wire [63:0] mem_q  [0:3];
    wire [3:0]  m_en, m_wr;
    wire [7:0]  m_addr [0:3];
    wire [7:0]  levels [0:3];
    wire [7:0]  o_data [0:3];
    wire [3:0]  o_valid, late, x_take;
    wire [21:0] staged [0:3];
    wire [3:0]  commit;
    wire [13:0] own    [0:3];
    wire [2:0]  src    [0:3];
    wire [1:0]  peer   [0:3];
    wire [7:0]  share  [0:3];
    wire [3:0]  own_start;

    origami_host host (
        .clk(clk), .rst_n(rst_i), .sck(ui_in[0]), .cs_n(ui_in[1]), .mosi(ui_in[2]), .miso(uo_out[0]),
        .sel(sel), .word(h_word), .addr(h_addr),
        .mem_wr(h_mem_wr), .mem_rd(h_mem_rd), .inj(h_inj), .cfg_wr(h_cfg_wr), .push(h_push), .pop(h_pop),
        .status({late, o_valid}), .levels(levels[sel]), .peek(peek[sel]), .link_data(o_data[sel]), .mem_q(mem_q[sel])
    );

    // ---- interrupt: address 16 enables it per sheet, for {link in holds less than 15 bytes, link out has data}
    reg  [7:0] irq_en;
    wire [3:0] room;
    always @(posedge clk or negedge rst_i)
        if (!rst_i) irq_en <= 8'd0;
        else if (h_cfg_wr && h_addr == 8'd16) irq_en <= h_word[7:0];
    assign uo_out[1] = |(irq_en & {room, o_valid});

    // ---- sheets
    localparam [3:0] HOLDS = (`ORIGAMI_LINK_LOG2 == 4) ? 4'd15 : 4'd1 << `ORIGAMI_LINK_LOG2;    // bytes in a full link, as the host sees it
    genvar i;
    generate
        for (i = 0; i < 4; i = i + 1) begin : g
            if (i < NS) begin : s
                wire me = (sel == i[1:0]);
                wire [3:0] take;
                genvar k;
                for (k = 0; k < 4; k = k + 1) begin : t
                    assign take[k] = x_take[k] & (src[k][1:0] == i[1:0]);
                end
                origami_slot #(.LINK_LOG2(`ORIGAMI_LINK_LOG2)) slot (
                    .clk(clk), .rst_n(rst_i),
                    .h_addr(h_addr), .h_word(h_word), .h_mem_wr(h_mem_wr & me), .h_mem_rd(h_mem_rd & me), .h_inj(h_inj & me),
                    .h_cfg_wr(h_cfg_wr & me & (h_addr[7:4] == 4'd0)), .h_push(h_push & me), .h_pop(h_pop & me),
                    .peek(peek[i]), .levels(levels[i]),
                    .m_en(m_en[i]), .m_wr(m_wr[i]), .m_addr(m_addr[i]), .mem_q(mem_q[i]),
                    .pins(pins), .staged(staged[i]), .commit(commit[i]), .own(own[i]),
                    .peer(peer[i]), .peer_start(own_start[peer[i]]), .peer_byte(share[peer[i]]), .own_start(own_start[i]), .share(share[i]),
                    .src(src[i]), .x_valid(o_valid[src[i][1:0]]), .x_data(o_data[src[i][1:0]]), .x_take(x_take[i]),
                    .o_valid(o_valid[i]), .o_data(o_data[i]), .o_take(|take), .late(late[i])
                );
                assign room[i] = (levels[i][7:4] != HOLDS);
            end else begin : n
                assign peek[i] = 8'd0, m_en[i] = 1'b0, m_wr[i] = 1'b0, m_addr[i] = 8'd0, levels[i] = 8'd0, staged[i] = 22'd0, commit[i] = 1'b0, own[i] = 14'd0;
                assign src[i] = 3'd0, x_take[i] = 1'b0, o_valid[i] = 1'b0, o_data[i] = 8'd0, late[i] = 1'b0, room[i] = 1'b0;
                assign peer[i] = 2'd0, share[i] = 8'd0, own_start[i] = 1'b0;
            end
        end
    endgenerate

    // ---- program memories. Written out one by one: the layout places them by name
    generate
        if (NS > 0) begin : m0
            origami_mem mem (.clk(clk), .en(m_en[0]), .wr(m_wr[0]), .addr(m_addr[0]), .din(h_word), .dout(mem_q[0]));
        end else begin : n0 assign mem_q[0] = 64'd0; end
        if (NS > 1) begin : m1
            origami_mem mem (.clk(clk), .en(m_en[1]), .wr(m_wr[1]), .addr(m_addr[1]), .din(h_word), .dout(mem_q[1]));
        end else begin : n1 assign mem_q[1] = 64'd0; end
        if (NS > 2) begin : m2
            origami_mem mem (.clk(clk), .en(m_en[2]), .wr(m_wr[2]), .addr(m_addr[2]), .din(h_word), .dout(mem_q[2]));
        end else begin : n2 assign mem_q[2] = 64'd0; end
        if (NS > 3) begin : m3
            origami_mem mem (.clk(clk), .en(m_en[3]), .wr(m_wr[3]), .addr(m_addr[3]), .din(h_word), .dout(mem_q[3]));
        end else begin : n3 assign mem_q[3] = 64'd0; end
    endgenerate

    // ---- pins: each output keeps the value its owner last committed
    reg [21:0] pin_q;           // {uo[5:0], oe[7:0], out[7:0]}
    wire [13:0] owned = own[0] | own[1] | own[2] | own[3];
    integer b, n;
    always @(posedge clk or negedge rst_i)
        if (!rst_i) pin_q <= 22'd0;
        else begin
            // a uio pin that nobody owns is released for good: its next owner drives it from its own first commit on, not with what the last one left
            for (b = 0; b < 8; b = b + 1)
                if (!owned[b]) pin_q[8 + b] <= 1'b0;
            for (n = 0; n < 4; n = n + 1)
                if (commit[n]) begin
                    for (b = 0; b < 8; b = b + 1)
                        if (own[n][b]) begin pin_q[b] <= staged[n][b]; pin_q[8 + b] <= staged[n][8 + b]; end
                    for (b = 0; b < 6; b = b + 1)
                        if (own[n][8 + b]) pin_q[16 + b] <= staged[n][16 + b];
                end
        end
    assign uio_out     = pin_q[7:0];
    assign uio_oe      = pin_q[15:8] & owned[7:0];
    assign uo_out[7:2] = pin_q[21:16];

    wire _unused = &{1'b0, ena, owned[13:8], m_en, m_wr, 1'b0};
endmodule

`default_nettype wire
