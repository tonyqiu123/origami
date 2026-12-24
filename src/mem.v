// Origami: the program memory of one sheet, 256 words of 64 bits, around the IHP SRAM block.
// The names of these instances are used by the layout settings in src/config.json.
// Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
`default_nettype none

module origami_mem (
    input  wire        clk,
    input  wire        en,
    input  wire        wr,
    input  wire [7:0]  addr,
    input  wire [63:0] din,
    output wire [63:0] dout
);
    RM_IHPSG13_1P_256x64_c2_bm_bist sram (
        .A_CLK      (clk),
        .A_MEN      (en),
        .A_WEN      (wr),
        .A_REN      (~wr),
        .A_ADDR     (addr),
        .A_DIN      (din),
        .A_DLY      (1'b1),             // must be tied high, see the macro's datasheet
        .A_DOUT     (dout),
        .A_BM       ({64{1'b1}}),
        .A_BIST_CLK (1'b0),
        .A_BIST_EN  (1'b0),
        .A_BIST_MEN (1'b0),
        .A_BIST_WEN (1'b0),
        .A_BIST_REN (1'b0),
        .A_BIST_ADDR(8'd0),
        .A_BIST_DIN (64'd0),
        .A_BIST_BM  (64'd0)
    );
endmodule

`default_nettype wire
