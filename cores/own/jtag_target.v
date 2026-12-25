// JTAG target: a test access port with IDCODE, BYPASS and an 8 bit data register. README.md in this folder says what it does.
// Ours, written for this chip in ordinary Verilog. Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
//
// Pins: tck = ui_in[0], tms = ui_in[1], tdi = ui_in[2], tdo = uio[0], driven only in the two shift states.
`default_nettype none

module jtag_target #(parameter [31:0] IDCODE = 32'h10A1_1001) (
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
    // The low three bits are the place in a column of the state diagram, the top bit is 1 in the IR column.
    localparam [2:0] SELECT = 3'd1, CAPTURE = 3'd2, SHIFT = 3'd3, EXIT1 = 3'd4, PAUSE = 3'd5, EXIT2 = 3'd6, UPDATE = 3'd7;
    localparam [3:0] IDLE = 4'd0, RESET = 4'd8;
    localparam [3:0] I_IDCODE = 4'b0001, I_DATA = 4'b0010;

    wire tck = ui_in[0], tms = ui_in[1], tdi = ui_in[2];

    reg  [3:0]  tap, ir, ir_shift;
    reg  [31:0] dr;
    reg         bypass, tck_q, tdo, drive, full;

    wire       rise  = tck && !tck_q;
    wire       fall  = !tck && tck_q;
    wire       in_ir = tap[3];
    wire [2:0] at    = tap[2:0];
    wire       data  = ir == I_DATA;
    wire       id    = ir == I_IDCODE;

    always @(posedge clk) begin
        tck_q <= tck;
        full  <= fall && tap == {1'b0, UPDATE} && data;
        if (rise) begin
            case (at)
                3'd0:    tap <= tms ? (in_ir ? RESET : {1'b0, SELECT}) : IDLE;
                SELECT:  tap <= !tms ? {in_ir, CAPTURE} : in_ir ? RESET : {1'b1, SELECT};
                CAPTURE: tap <= {in_ir, tms ? EXIT1 : SHIFT};
                SHIFT:   tap <= {in_ir, tms ? EXIT1 : SHIFT};
                EXIT1:   tap <= {in_ir, tms ? UPDATE : PAUSE};
                PAUSE:   tap <= {in_ir, tms ? EXIT2 : PAUSE};
                EXIT2:   tap <= {in_ir, tms ? UPDATE : SHIFT};
                UPDATE:  tap <= tms ? {1'b0, SELECT} : IDLE;
            endcase
            if (in_ir && at == CAPTURE) ir_shift <= 4'b0001;
            if (in_ir && at == SHIFT)   ir_shift <= {tdi, ir_shift[3:1]};
            if (!in_ir && at == CAPTURE) begin
                bypass <= 1'b0;
                if (id) dr <= IDCODE;
                else if (data) dr[7:0] <= in_valid ? in_data : 8'd0;
            end
            if (!in_ir && at == SHIFT) begin
                bypass   <= tdi;
                dr[31:8] <= {tdi, dr[31:9]};
                dr[7:0]  <= {data ? tdi : dr[8], dr[7:1]};
            end
        end
        if (fall) begin
            drive <= at == SHIFT;
            tdo   <= in_ir ? ir_shift[0] : id || data ? dr[0] : bypass;
            if (tap == {1'b1, UPDATE}) ir <= ir_shift;
        end
        if (tap == RESET) ir <= I_IDCODE;
        if (rst) begin
            tap <= RESET; tck_q <= 1'b1; drive <= 1'b0; full <= 1'b0; ir <= I_IDCODE;
        end
    end

    assign in_ready  = rise && tap == {1'b0, CAPTURE} && data && in_valid;
    assign out_valid = full;
    assign out_data  = dr[7:0];
    assign uio_out   = {7'd0, tdo};
    assign uio_oe    = {7'd0, drive};
    assign uo_out    = 6'd0;
    wire _unused = &{1'b0, uio_in, ui_in[4:3], out_ready, 1'b0};
endmodule

`default_nettype wire
