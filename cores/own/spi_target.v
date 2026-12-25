// SPI target, all four modes. Ours, written for this chip in ordinary Verilog. Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
//
// Every byte that the controller sends while cs_n is low is offered on out_* for one clock, and is lost if out_ready is 0 then. On the chip
// that happens only when the host has left four bytes waiting. The byte that goes back at the same time comes from in_*. It is
// 0 if in_* had none when its first bit was due. A byte on in_* is used up only when the controller clocks its first bit.
// clk samples the bus, so half a period of SCK must be longer than one clock plus the time an output takes to appear.
// Pins: sck = ui_in[0], mosi = ui_in[1], cs_n = ui_in[2], miso = uio[0], driven only while cs_n is low.
`default_nettype none

module spi_target #(parameter MODE = 0) (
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
    localparam CPOL = MODE >= 2, CPHA = MODE % 2 == 1;

    wire sck = ui_in[0] ^ CPOL;                 // from here on a clock that rests at 0
    wire sel = ~ui_in[2];

    reg  [7:0] shift, got;                      // what goes out, top bit first, and what came in
    reg  [2:0] count;                           // bits received
    reg        sck_q, sel_q, full, have;

    wire turn   = sel && sel_q && sck != sck_q;
    wire sample = turn && sck != CPHA;          // modes 0 and 2 read on the first edge of a bit, 1 and 3 on the second
    wire drive  = turn && sck == CPHA;          // and MISO moves on the other one
    wire load   = (sel && !sel_q) || (drive && count == 3'd0);

    always @(posedge clk) begin
        sck_q <= sck;
        sel_q <= sel;
        full  <= sample && count == 3'd7;
        if (!sel) count <= 3'd0;
        else if (sample) count <= count + 3'd1;
        if (sample) got <= {got[6:0], ui_in[1]};
        if (load) begin
            shift <= in_valid ? in_data : 8'd0;
            have  <= in_valid;
        end else if (drive) shift <= {shift[6:0], 1'b0};
        if (rst) begin
            sel_q <= 1'b0; full <= 1'b0; count <= 3'd0; shift <= 8'd0;
        end
    end

    assign in_ready  = sample && count == 3'd0 && have;
    assign out_valid = full;
    assign out_data  = got;
    assign uio_out   = {7'd0, shift[7]};
    assign uio_oe    = {7'd0, sel};
    assign uo_out    = 6'd0;
    wire _unused = &{1'b0, uio_in, ui_in[4:3], out_ready, 1'b0};
endmodule

`default_nettype wire
