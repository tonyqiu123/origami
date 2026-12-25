// Origami: the datapath of one sheet. Purely combinational.
//
// One program word turns the visible state into the next state. This is the only
// place where an instruction has a meaning. The proof of every program is made
// against this module, so the proof and the chip cannot disagree about it.
//
// Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
`default_nettype none

module origami_exec (
    input  wire [63:0]  word,
    input  wire         valid,    // 0: change nothing
    input  wire [183:0] st,       // bytes 1 to 23
    input  wire [6:0]   flags,    // byte 0, bits 7:1
    input  wire         carry,
    input  wire [31:0]  specin,   // bytes 27:24, except that bit 15 is replaced by carry
    input  wire [31:0]  specout,  // bytes 31:28

    output wire [183:0] st_n,
    output wire [6:0]   flags_n,
    output wire         carry_n,
    output wire [31:0]  specout_n,
    output wire         commit,
    output wire         last,     // this word ends the pass
    output wire [7:0]   a_byte    // operand A, also used by the host to read state
);
    // The machine as 256 bits.
    wire [31:0]  si = {specin[31:16], carry, specin[14:0]};
    wire [255:0] m  = {specout, si, st, flags, 1'b1};

    // ---- fields
    assign      commit = word[63];
    wire [7:0]  table_ = word[62:55];
    wire [7:0]  ba     = word[54:47];
    wire [7:0]  bb     = word[46:39];
    wire [7:0]  bc     = word[38:31];
    wire [7:0]  bd     = word[30:23];
    wire [3:0]  op     = word[22:19];
    wire [3:0]  fl     = word[18:15];
    wire [4:0]  fy     = word[14:10];
    wire [4:0]  fa     = word[9:5];
    wire [4:0]  fb     = word[4:0];

    localparam MOV = 4'd0, LDI = 4'd1, ADD = 4'd2, ADC = 4'd3, SUB = 4'd4, SBC = 4'd5, ADDI = 4'd6, ADCI = 4'd7,
               AND = 4'd8, OR = 4'd9, XOR = 4'd10, SH = 4'd11, CEQ = 4'd12, CEQI = 4'd13, CLTI = 4'd14, CRC = 4'd15;

    // ---- bit slot
    wire lut = table_[{m[bc], m[bb], m[ba]}];

    // ---- byte slot
    wire [7:0] f8 = {flags, 1'b1};
    wire       go = valid & (f8[fl[2:0]] ^ fl[3]);
    assign last   = (op == CRC) & (fl == 4'd8);

    wire [7:0] A = m[{fa, 3'b000} +: 8];
    wire [7:0] B = m[{fb, 3'b000} +: 8];
    assign a_byte = A;

    // adder: add, adc, sub, sbc, addi, adci
    wire       is_imm = op[1] & op[2];
    wire       is_sub = op[2] & ~op[1];
    wire [7:0] addb   = is_imm ? {{3{fb[4]}}, fb} : (B ^ {8{is_sub}});
    wire       cin    = op[0] ? carry : is_sub;
    wire [8:0] sum    = {1'b0, A} + {1'b0, addb} + {8'd0, cin};

    // bits by index
    wire       is_sh  = (op == SH) & (fb[4:3] == 2'd0);
    wire       is_get = (op == SH) & (fb[4:3] == 2'd1);
    wire       is_put = (op == SH) & (fb[4:3] == 2'd2);
    wire [4:0] kbyte  = {2'b00, fb[2:0]} + 5'd2;
    wire [2:0] k      = m[{kbyte, 3'b000} +: 3] ^ {3{is_put ? fa[3] : fy[3]}};
    wire       got    = A[k] ^ fy[4];
    wire       put    = f8[fa[2:0]] ^ fa[4];

    // shift
    wire       shl  = fb[0];
    wire       sout = shl ? A[7] : A[0];
    reg        fill;
    always @* case (fb[2:1])
        2'd0: fill = 1'b0;
        2'd1: fill = 1'b1;
        2'd2: fill = carry;
        default: fill = sout;
    endcase

    reg [7:0] r;
    always @* case (op)
        MOV: r = B;
        LDI: r = {fa[2:0], fb};
        AND: r = A & B;
        OR:  r = A | B;
        XOR: r = A ^ B;
        SH:  r = is_put ? {8{put}} : shl ? {A[6:0], fill} : {fill, A[7:1]};
        default: r = sum[7:0];
    endcase

    // compare
    wire [7:0] cb   = (op == CEQ) ? B : {fl[2:0], fb};
    wire       eq   = (A == cb);
    wire       lt   = (A < cb);
    wire       old  = f8[fy[2:0]];
    wire       cres = is_get ? got : (op == CLTI) ? (lt | (eq & fy[3] & old)) : ((eq & (old | ~fy[3])) ^ fy[4]);
    wire       cgo  = (op == CEQ) | is_get ? go : valid & ((op == CEQI) | (op == CLTI));

    // crc step: bytes 4 to 7 shift left, then xor with bytes 8 to 11
    wire [31:0] crc  = m[63:32];
    wire [31:0] poly = m[95:64];
    wire        fbk  = (crc[31] ^ f8[fb[2:0]]) & ~fb[3];
    wire [31:0] crcn = {crc[30:0], 1'b0} ^ (poly & {32{fbk}});
    wire        cwr  = (op == CRC) & go;

    // ---- write back
    wire       ywr = go & ((op < SH) | is_sh | is_put);
    wire [7:0] wen = is_put ? 8'd1 << k : 8'hFF;
    // Whole-word masks, and no loops over bits: a simulator runs this many times faster, and it is the same logic.
    wire [255:0] ymask = ywr ? {32{wen}} & (256'hFF << {fy, 3'b000}) : 256'd0;
    wire [255:0] fmask = cgo ? 256'd1 << fy[2:0] : 256'd0;
    wire [255:0] dmask = {255'd0, valid} << bd;
    wire [255:0] n_y   = (m & ~ymask) | ({32{r}} & ymask);
    wire [255:0] n_c   = cwr ? {n_y[255:64], crcn, n_y[31:0]} : n_y;
    wire [255:0] n_f   = (n_c & ~fmask) | ({256{cres}} & fmask);
    wire [255:0] n     = (n_f & ~dmask) | ({256{lut}} & dmask);

    assign flags_n   = n[7:1];
    assign st_n      = n[191:8];
    assign specout_n = n[255:224];
    assign carry_n   = go & is_sh ? sout
                     : cwr             ? crc[31]
                     : go & (op >= ADD) & (op <= ADCI) ? sum[8]
                     : carry;

    wire _unused = &{1'b0, n[0], n[223:192], specin[15], 1'b0};
endmodule

`default_nettype wire
