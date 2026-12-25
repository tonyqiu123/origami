// Origami: a small first-in first-out buffer for bytes.
// Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
`default_nettype none

module origami_link #(
    parameter DEPTH_LOG2 = 4
) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       clear,
    input  wire       push,
    input  wire [7:0] din,
    output wire       ready,
    output wire       ready_n,  // room after this clock
    input  wire       pop,
    output wire [7:0] dout,
    output wire       valid,
    output wire       valid_n,  // data after this clock
    output wire [DEPTH_LOG2:0] used
);
    localparam N = 1 << DEPTH_LOG2;
    reg [7:0]            mem [0:N-1];
    reg [DEPTH_LOG2:0]   wp, rp;
    assign used  = wp - rp;
    assign ready = ~used[DEPTH_LOG2];
    wire                 do_push = push & ready;
    wire                 do_pop  = pop & valid;
    wire [DEPTH_LOG2:0]  used_n = used + {{DEPTH_LOG2{1'b0}}, do_push} - {{DEPTH_LOG2{1'b0}}, do_pop};

    assign valid   = (used != 0);
    assign valid_n = (used_n != 0);
    assign ready_n = ~used_n[DEPTH_LOG2];
    assign dout  = mem[rp[DEPTH_LOG2-1:0]];

    integer i;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            wp <= 0; rp <= 0;
            for (i = 0; i < N; i = i + 1) mem[i] <= 8'd0;
        end else if (clear) begin
            wp <= 0; rp <= 0;
        end else begin
            if (do_push) begin mem[wp[DEPTH_LOG2-1:0]] <= din; wp <= wp + 1'b1; end
            if (do_pop) rp <= rp + 1'b1;
        end
endmodule

`default_nettype wire
