// Origami: the host port. An SPI target, mode 0, most significant bit first, sampled by the chip clock.
//
// A transfer is: command byte, address byte, then data bytes until select goes high.
//   command[7:4]  operation       command[1:0]  sheet
//     1  write program: 8 bytes a word, first byte is bits 63:56, address counts up
//     2  run words now: 8 bytes a word, on a stopped sheet
//     3  write settings: address counts up
//     4  send bytes to the sheet's link in
//     5  read operand A of the last word run by operation 2
//     6  receive bytes from the sheet's link out
//     7  read program: one byte to skip, then 8 bytes a word, address counts up
// The chip answers during the same transfer:
//   byte 0: {late flag of sheets 3..0, link out has data of sheets 3..0}
//   byte 1: {bytes waiting in link in, bytes waiting in link out} of the selected sheet, four bits each. 15 can also mean 16
//   then the data that was asked for
//
// Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
`default_nettype none

module origami_host (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        sck,        // straight from the pins
    input  wire        cs_n,
    input  wire        mosi,
    output wire        miso,

    output reg  [1:0]  sel,
    output reg  [63:0] word,       // the last 8 data bytes
    output reg  [7:0]  addr,
    output reg         mem_wr,     // pulses for the selected sheet
    output reg         mem_rd,
    output reg         inj,
    output reg         cfg_wr,     // writes word[7:0]
    output reg         push,       // sends word[7:0]
    output reg         pop,

    input  wire [7:0]  status,     // of all sheets
    input  wire [7:0]  levels,     // of the selected sheet, as are the rest
    input  wire [7:0]  peek,
    input  wire [7:0]  link_data,
    input  wire [63:0] mem_q
);
    localparam OP_PROG = 4'd1, OP_RUN = 4'd2, OP_CFG = 4'd3, OP_SEND = 4'd4, OP_PEEK = 4'd5, OP_RECV = 4'd6, OP_READ = 4'd7;

    // ---- synchronise and find edges
    reg [2:0] sck_q;
    reg [1:0] cs_q, si_q;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            sck_q <= 3'd0; cs_q <= 2'b11; si_q <= 2'd0;
        end else begin
            sck_q <= {sck_q[1:0], sck}; cs_q <= {cs_q[0], cs_n}; si_q <= {si_q[0], mosi};
        end
    wire on   = ~cs_q[1];
    wire rise = on &  sck_q[1] & ~sck_q[2];
    wire fall = on & ~sck_q[1] &  sck_q[2];

    // ---- bytes
    reg [2:0]  nbit;
    reg [6:0]  sh;
    wire       done  = rise & (nbit == 3'd7);
    wire [7:0] rx    = {sh, si_q[1]};
    (* fsm_encoding = "none" *)     // synthesis keeps the bits as they are, so that formal/netlist.py finds them in the netlist
    reg [1:0]  phase;              // 0 command, 1 address, 2 data
    reg [3:0]  op;
    reg [2:0]  nbyte;              // byte of a word
    reg [7:0]  tx;
    reg        bump;               // the address moves on, one clock after it was used
    assign     miso = tx[7] & on;

    wire       is_word = (op == OP_PROG) | (op == OP_RUN);

    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            nbit <= 3'd0; sh <= 7'd0; phase <= 2'd0; op <= 4'd0; nbyte <= 3'd0; tx <= 8'd0; bump <= 1'b0;
            sel <= 2'd0; word <= 64'd0; addr <= 8'd0;
            mem_wr <= 1'b0; mem_rd <= 1'b0; inj <= 1'b0; cfg_wr <= 1'b0; push <= 1'b0; pop <= 1'b0;
        end else begin
            mem_wr <= 1'b0; mem_rd <= 1'b0; inj <= 1'b0; cfg_wr <= 1'b0; push <= 1'b0; pop <= 1'b0; bump <= 1'b0;
            if (bump) addr <= addr + 8'd1;
            if (!on) begin
                nbit <= 3'd0; phase <= 2'd0; nbyte <= 3'd0; tx <= status;
            end else begin
                if (rise) begin nbit <= nbit + 3'd1; sh <= rx[6:0]; end
                if (fall && nbit != 3'd0) tx <= {tx[6:0], 1'b0};
            end
            if (done) case (phase)
                2'd0: begin op <= rx[7:4]; sel <= rx[1:0]; phase <= 2'd1; tx <= 8'd0; end
                2'd1: begin
                    addr <= rx; phase <= 2'd2;
                    mem_rd <= (op == OP_READ);
                    tx     <= (op == OP_RECV) ? link_data : peek;
                end
                default: begin
                    word  <= {word[55:0], rx};
                    nbyte <= nbyte + 3'd1;
                    if (is_word && nbyte == 3'd7) begin
                        mem_wr <= (op == OP_PROG); inj <= (op == OP_RUN); bump <= (op == OP_PROG);
                    end
                    if (op == OP_CFG)  begin cfg_wr <= 1'b1; bump <= 1'b1; end
                    if (op == OP_SEND) push <= 1'b1;
                    if (op == OP_RECV) tx <= link_data;
                    if (op == OP_PEEK) tx <= peek;
                    if (op == OP_READ) begin
                        tx <= mem_q[{~nbyte, 3'b000} +: 8];
                        if (nbyte == 3'd7) bump <= 1'b1;
                    end
                end
            endcase
            // one clock after the command byte the sheet is known, so its levels can be loaded
            if (phase == 2'd1 && nbit == 3'd0 && !fall && !rise) tx <= levels;
            // a received byte leaves the link when its first bit is read, so a byte that nobody reads stays
            if (rise && phase == 2'd2 && nbit == 3'd0 && op == OP_RECV) pop <= 1'b1;
            // read the next word as soon as the address has moved
            if (bump && op == OP_READ) mem_rd <= 1'b1;
        end
endmodule

`default_nettype wire
