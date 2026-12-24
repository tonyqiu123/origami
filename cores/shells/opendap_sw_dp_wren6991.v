// Shell for the opendap_sw_dp core of github.com/Wren6991/OpenDAP (CC0-1.0), core unchanged. SWD debug port, version 2 of the debug port
// architecture. The access port behind it is this shell: a write to any of its registers leaves on out_*, a read takes a byte from in_*
// (bit 31 of the answer says that there was one).
// Here clk is SWCLK itself: the virtual clock is an edge of a pin.
// The core starts in the dormant state. The host has to send the Selection Alert sequence and the SWD activation code first.
// Pins: swclk = clk, swdio = uio[0], needs a pull-up.
`default_nettype none

module opendap_sw_dp_wren6991 (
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
    wire        swdo, drive, ap_wen, ap_ren, power_debug, power_system, reset_debug;
    wire [31:0] ap_wdata;
    reg  [31:0] ap_rdata;

    always @(posedge clk)
        if (rst) ap_rdata <= 32'd0;
        else if (ap_ren) ap_rdata <= {in_valid, 23'd0, in_data};

    opendap_sw_dp #(
        .DPIDR   (32'h0BC1_2001),
        .TARGETID(32'h0001_0001)
    ) core (
        .swclk       (clk),
        .rst_n       (~rst),
        .swdi        (uio_in[0]),
        .swdo        (swdo),
        .swdo_en     (drive),
        .cdbgpwrupreq(power_debug),
        .cdbgpwrupack(power_debug),
        .csyspwrupreq(power_system),
        .csyspwrupack(power_system),
        .cdbgrstreq  (reset_debug),
        .cdbgrstack  (reset_debug),
        .instid      (4'd0),
        .eventstat   (1'b0),
        .ap_sel      (),
        .ap_addr     (),
        .ap_wdata    (ap_wdata),
        .ap_wen      (ap_wen),
        .ap_ren      (ap_ren),
        .ap_abort    (),
        .ap_rdata    (ap_rdata),
        .ap_rdy      (1'b1),
        .ap_err      (1'b0)
    );

    assign in_ready  = ap_ren;
    assign out_data  = ap_wdata[7:0];
    assign out_valid = ap_wen;
    assign uo_out    = 6'b000000;
    assign uio_out   = {7'b0000000, swdo};
    assign uio_oe    = {7'b0000000, drive};
endmodule

`default_nettype wire
