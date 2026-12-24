// Shell for the usb core of github.com/avakar/usbcorev (MIT-0), core unchanged. USB device at full speed, 12 Mbit/s, up to the level of
// transactions: tokens, data packets, CRC and handshakes. It has no control requests, so the address stays 0 and no host can
// enumerate it.
// clk = 48 MHz, 4 clocks a bit.
// OUT and SETUP data leave on out_*, before the CRC of the packet is known, and are lost if out_ready is 0. An IN token takes up to
// 8 bytes from in_*, or is answered with NAK if there is none. The data toggle is kept here.
// Pins: dp = uio[0], dm = uio[1]. A device at full speed has a pull-up of 1.5 kOhm on dp.
`default_nettype none

module usb_avakar (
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
    wire       tx_en, tx_j, tx_se0, active, direction_in, setup, strobe, success;
    reg        toggle, have;
    reg  [3:0] count;

    always @(posedge clk)
        if (rst) begin
            toggle <= 1'b0;
            have   <= 1'b0;
            count  <= 4'd0;
        end else begin
            if (success) toggle <= setup ? 1'b1 : ~toggle;
            if (!active) begin
                have  <= in_valid;
                count <= 4'd0;
            end else if (strobe && direction_in)
                count <= count + 4'd1;
        end

    usb core (
        .rst_n             (~rst),
        .clk_48            (clk),
        .rx_j              (uio_in[0]),
        .rx_se0            (~uio_in[0] & ~uio_in[1]),
        .tx_en             (tx_en),
        .tx_j              (tx_j),
        .tx_se0            (tx_se0),
        .usb_address       (7'd0),
        .usb_rst           (uo_out[0]),
        .transaction_active(active),
        .endpoint          (uo_out[4:1]),
        .direction_in      (direction_in),
        .setup             (setup),
        .data_toggle       (setup ? 1'b0 : toggle),
        .handshake         (direction_in & ~have ? 2'b10 : 2'b00),
        .data_out          (out_data),
        .data_in           (in_data),
        .data_in_valid     (in_valid & count != 4'd8),
        .data_strobe       (strobe),
        .success           (success)
    );

    assign in_ready   = strobe & direction_in;
    assign out_valid  = strobe & ~direction_in;
    assign uo_out[5]  = success;
    assign uio_out    = {6'b000000, ~tx_se0 & ~tx_j, ~tx_se0 & tx_j};
    assign uio_oe     = {6'b000000, tx_en, tx_en};
endmodule

`default_nettype wire
