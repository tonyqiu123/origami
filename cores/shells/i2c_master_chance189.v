// Shell for the i2c_master core of github.com/chance189/I2C_Master (MIT), core unchanged. I2C controller for targets that have registers: the first
// byte of each message says where in the target the data are.
// A message is two bytes from in_*, the address with the read bit as it stands on the wire, and the place. For a write two bytes of data follow, for a read
// two bytes come back on out_*. At the end of each message out_* gives one more byte: 0, or 1 if the target did not acknowledge.
// The core does not wait for a late byte, so send the four bytes of a write together. If a write ends early, the shell drops the byte that is left over.
// A byte on out_* is lost if nobody takes it.
// The core uses both edges of its clock, so the shell divides clk by two for it. SCL is clk / 500, 800 Hz at clk = 400 kHz.
// SCL and SDA are inout ports. The core drives them to 1 as well, where the bus wants an open drain. So these pins drive only the 0, and a 1 lets go.
// Pins: scl = uio[0], sda = uio[1], both need a pull-up.
`default_nettype none

module i2c_master_chance189 (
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
    reg        half;            // the clock of the core
    reg  [7:0] address, place;
    reg  [1:0] have;            // how many of these two are here
    reg        owed;            // the second byte of data is still in the link
    reg        was_busy;

    wire       scl, sda, scl_out, scl_oe, sda_out, sda_oe;
    wire       busy, nack, more, got;
    wire [7:0] data;
    wire       write = ~address[0];
    wire       start = have == 2'd2 && !busy && (in_valid || !write);

    always @(posedge clk) half <= rst ? 1'b0 : ~half;

    always @(posedge half or posedge rst)
        if (rst) begin
            address  <= 8'd0;
            place    <= 8'd0;
            have     <= 2'd0;
            owed     <= 1'b0;
            was_busy <= 1'b0;
        end else begin
            was_busy <= busy;
            if (busy || owed) begin
                if (busy ? more : in_valid) owed <= 1'b0;
            end else if (start) begin
                have <= 2'd0;
                owed <= write;
            end else if (in_valid && have != 2'd2) begin
                if (have == 2'd0) address <= in_data;
                else              place   <= in_data;
                have <= have + 2'd1;
            end
        end

    i2c_master core (
        .i_clk         (half),
        .reset_n       (~rst),
        .i_addr_w_rw   (address),
        .i_sub_addr    ({8'h00, place}),
        .i_sub_len     (1'b0),
        .i_byte_len    (24'd2),
        .i_data_write  (in_data),
        .req_trans     (start),
        .data_out      (data),
        .valid_out     (got),
        .scl_o         (scl),
        .sda_o         (sda),
        .req_data_chunk(more),
        .busy          (busy),
        .nack          (nack)
    );

    origami_pad scl_pad (.clk(clk), .pad(scl), .in(uio_in[0]), .out(scl_out), .oe(scl_oe));
    origami_pad sda_pad (.clk(clk), .pad(sda), .in(uio_in[1]), .out(sda_out), .oe(sda_oe));

    // A byte moves in the clock in which half rises, or in the one after it.
    assign in_ready  = ~half & (busy ? more : owed | have != 2'd2 | write);
    assign out_valid = half & (got | was_busy & ~busy);
    assign out_data  = got ? data : {7'd0, nack};
    assign uio_out   = 8'h00;
    assign uio_oe    = {6'b000000, sda_oe & ~sda_out, scl_oe & ~scl_out};
    assign uo_out    = 6'b000000;
endmodule

`default_nettype wire
