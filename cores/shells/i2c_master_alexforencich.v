// Shell for the i2c_master core of github.com/alexforencich/verilog-i2c (MIT), core unchanged. I2C controller that talks to
// the target at address 0x50.
// Every byte on in_* makes one message: START, address, one data byte, STOP. With ui_in[0] at 0 the byte is written. With ui_in[0]
// at 1 the message is a read, the byte on in_* is dropped and the byte read leaves on out_*.
// SCL is clk / 10 with PRESCALE 1: 40 kHz at clk = 400 kHz. A faster clk breaks the START hold time of standard mode.
// Pins: scl = uio[0], sda = uio[1], both open drain. read = ui_in[0].
`default_nettype none

module i2c_master_alexforencich (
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
    localparam [15:0] PRESCALE = 16'd1;

    wire read = ui_in[0];
    wire cmd_ready, data_ready;
    wire scl_o, scl_t, sda_o, sda_t;

    i2c_master core (
        .clk                      (clk),
        .rst                      (rst),
        .s_axis_cmd_address       (7'h50),
        .s_axis_cmd_start         (1'b1),
        .s_axis_cmd_read          (read),
        .s_axis_cmd_write         (~read),
        .s_axis_cmd_write_multiple(1'b0),
        .s_axis_cmd_stop          (1'b1),
        .s_axis_cmd_valid         (in_valid),
        .s_axis_cmd_ready         (cmd_ready),
        .s_axis_data_tdata        (in_data),
        .s_axis_data_tvalid       (in_valid & ~read),
        .s_axis_data_tready       (data_ready),
        .s_axis_data_tlast        (1'b1),
        .m_axis_data_tdata        (out_data),
        .m_axis_data_tvalid       (out_valid),
        .m_axis_data_tready       (out_ready),
        .m_axis_data_tlast        (),
        .scl_i                    (uio_in[0]),
        .scl_o                    (scl_o),
        .scl_t                    (scl_t),
        .sda_i                    (uio_in[1]),
        .sda_o                    (sda_o),
        .sda_t                    (sda_t),
        .busy                     (),
        .bus_control              (),
        .bus_active               (),
        .missed_ack               (),
        .prescale                 (PRESCALE),
        .stop_on_idle             (1'b1)
    );

    assign in_ready = read ? cmd_ready : data_ready;
    assign uio_out  = {6'b000000, sda_o, scl_o};
    assign uio_oe   = {6'b000000, ~sda_t, ~scl_t};
    assign uo_out   = 6'b000000;
endmodule

`default_nettype wire
