// Shell for the tt_um_matthewpoh_ir_remote core of github.com/matthewpoh-ops/ttgf-ir-remote (Apache-2.0), core unchanged. Infrared remote
// control transmitter with the NEC code and a 38 kHz carrier, for clk = 2 MHz.
// With ui_in[0] at 1 a byte on in_* sets the address. With ui_in[0] at 0 it is a command and is sent with that address.
// The core looks for a rising edge on its button inputs and samples the byte two clocks later, so a byte is held for four clocks.
// Pins: ir = uo_out[0], busy = uo_out[1]. set address = ui_in[0].
`default_nettype none

module ir_remote_matthewpoh (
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
    wire [7:0] core_out;
    wire       busy = core_out[2];
    reg  [3:0] age;
    wire       press = in_valid & ~age[3] & (~busy | (age != 4'd0));

    always @(posedge clk) age <= (rst | age[3]) ? 4'd0 : {age[2:0], press};

    tt_um_matthewpoh_ir_remote core (
        .ui_in  (in_data),
        .uo_out (core_out),
        .uio_in ({6'b000000, press & ~ui_in[0], press & ui_in[0]}),
        .uio_out(),
        .uio_oe (),
        .ena    (1'b1),
        .clk    (clk),
        .rst_n  (~rst)
    );

    assign in_ready = age[3];
    assign uo_out   = {4'b0000, busy, core_out[0]};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
endmodule

`default_nettype wire
