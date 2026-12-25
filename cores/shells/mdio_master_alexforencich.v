// Shell for the mdio_master core of github.com/alexforencich/verilog-ethernet (MIT), core unchanged. Management interface of an Ethernet
// transceiver (IEEE 802.3 clause 22), controller side.
// clk = 1 MHz. One phase of MDC is prescale + 1 = 2 clocks, so MDC runs at 250 kHz. Clause 22 allows up to 2.5 MHz and has no lower limit.
// The core takes MDIO `prescale` clocks after MDC rises, so one clock here, and a transceiver has 300 ns for its bit (22.3.4). So clk must stay
// below 3.3 MHz, and the prescaler must be 1 or more: with 0 every word that the core reads is shifted by one bit.
// Four bytes from in_* make one command: {op, phy address, 0}, {register, 000}, data high, data low. op is 01 for a write and 10 for a read.
// A read gives two bytes, high byte first.
// Pins: mdc = uo_out[0], mdio = uio[0], needs a pull-up.
`default_nettype none

module mdio_master_alexforencich (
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
    reg  [31:0] command;
    reg  [2:0]  count;
    reg         low_byte;
    wire        ready, mdc, mdio_o, mdio_t, data_valid;
    wire [15:0] data;
    wire        full = count == 3'd4;

    always @(posedge clk)
        if (rst) begin
            count    <= 3'd0;
            low_byte <= 1'b0;
        end else begin
            if (in_valid && in_ready) begin
                command <= {command[23:0], in_data};
                count   <= count + 3'd1;
            end else if (full && ready)
                count <= 3'd0;
            if (out_valid && out_ready) low_byte <= ~low_byte;
        end

    mdio_master core (
        .clk           (clk),
        .rst           (rst),
        .cmd_phy_addr  (command[29:25]),
        .cmd_reg_addr  (command[23:19]),
        .cmd_data      (command[15:0]),
        .cmd_opcode    (command[31:30]),
        .cmd_valid     (full),
        .cmd_ready     (ready),
        .data_out      (data),
        .data_out_valid(data_valid),
        .data_out_ready(out_ready & low_byte),
        .mdc_o         (mdc),
        .mdio_i        (uio_in[0]),
        .mdio_o        (mdio_o),
        .mdio_t        (mdio_t),
        .busy          (),
        .prescale      (8'd1)
    );

    assign in_ready  = ~full;
    assign out_data  = low_byte ? data[7:0] : data[15:8];
    assign out_valid = data_valid;
    assign uo_out    = {5'b00000, mdc};
    assign uio_out   = {7'b0000000, mdio_o};
    assign uio_oe    = {7'b0000000, ~mdio_t};
endmodule

`default_nettype wire
