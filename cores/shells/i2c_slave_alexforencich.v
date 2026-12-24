// Shell for the i2c_slave core of github.com/alexforencich/verilog-i2c (MIT), core unchanged.
// I2C target at 7 bit address 0x50. Written bytes leave on out_*, read bytes come from in_*.
// The core holds SCL low (clock stretching) while it waits for either side.
//
// Timing. The core moves SDA at the FILTER_LEN + 2nd clock after SCL falls. UM10204 allows 3.45 us
// for this in Standard-mode (tVD;DAT). FILTER_LEN = 1 keeps the needed clock low. The spike filter
// that longer settings give is only asked for from Fast-mode up (tSP).
// Pins: scl = uio[0], sda = uio[1], both open drain.
`default_nettype none

module i2c_slave_alexforencich (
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
    wire scl_o, scl_t, sda_o, sda_t;

    i2c_slave #(
        .FILTER_LEN(1)
    ) core (
        .clk                (clk),
        .rst                (rst),
        .release_bus        (1'b0),
        .s_axis_data_tdata  (in_data),
        .s_axis_data_tvalid (in_valid),
        .s_axis_data_tready (in_ready),
        .s_axis_data_tlast  (1'b0),
        .m_axis_data_tdata  (out_data),
        .m_axis_data_tvalid (out_valid),
        .m_axis_data_tready (out_ready),
        .m_axis_data_tlast  (),
        .scl_i              (uio_in[0]),
        .scl_o              (scl_o),
        .scl_t              (scl_t),
        .sda_i              (uio_in[1]),
        .sda_o              (sda_o),
        .sda_t              (sda_t),
        .busy               (),
        .bus_address        (),
        .bus_addressed      (),
        .bus_active         (),
        .enable             (1'b1),
        .device_address     (7'h50),
        .device_address_mask(7'h7f)
    );

    assign uio_out = {6'b000000, sda_o, scl_o};
    assign uio_oe  = {6'b000000, ~sda_t, ~scl_t};
    assign uo_out  = 6'b000000;
endmodule

`default_nettype wire
