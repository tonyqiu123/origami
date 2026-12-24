// Shell for the jtaglet core of github.com/ChrisPVille/jtaglet (Apache-2.0), core unchanged. JTAG target (TAP) with IDCODE, BYPASS, an
// 8 bit data register (instruction 1000) and an 8 bit operation register (instruction 1001).
// Here clk is TCK itself: the virtual clock is an edge of a pin. TDO moves on the falling edge, so both edges are used.
// A write to the operation register leaves on out_*. A read of the data register returns in_data as it is then.
// Pins: tck = clk, tms = ui_in[0], tdi = ui_in[1], tdo = uo_out[0].
`default_nettype none

module jtaglet_chrispville (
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
    wire tdo;

    jtaglet #(
        .IR_LEN      (4),
        .ID_PARTVER  (4'h1),
        .ID_PARTNUM  (16'h0A11),
        .ID_MANF     (11'h000),
        .USERDATA_LEN(8),
        .USEROP_LEN  (8)
    ) core (
        .tck         (clk),
        .tms         (ui_in[0]),
        .tdi         (ui_in[1]),
        .tdo         (tdo),
        .trst        (~rst),
        .userData_in (in_data),
        .userData_out(),
        .userOp      (out_data),
        .userOp_ready(out_valid)
    );

    assign in_ready = 1'b0;
    assign uo_out   = {5'b00000, tdo};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
endmodule

`default_nettype wire
