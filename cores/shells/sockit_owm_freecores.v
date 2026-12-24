// Shell for the sockit_owm core of github.com/freecores/sockit_owm (LGPL-3.0-or-later), core unchanged. 1-Wire master, one bit or one
// reset pulse for each command.
// clk = 1 MHz: the base period of the core is 5 us, CDR_N = 4. BAW is given because the core picks a value that is one bit short
// for an 8 bit bus unless it is compiled by Icarus Verilog.
// Each byte from in_* is a write to the control register: bit 3 starts, bit 1 makes a reset pulse, bit 0 is the data bit (1 also reads),
// bit 2 selects overdrive speed. So 0Ah is a reset pulse, 08h writes a 0, 09h writes a 1 or reads. When the command is done one byte
// comes back: bit 0 is the level that was sampled, 0 after a reset pulse means that a slave is there.
// Pins: dq = uio[0], open drain, needs a pull-up.
`default_nettype none

module sockit_owm_freecores (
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
    localparam IDLE = 2'd0, RUN = 2'd1, REPLY = 2'd2;
    reg  [1:0] state;
    wire [7:0] status;
    wire       pull_low;
    wire       write = in_valid & in_ready;

    always @(posedge clk)
        if (rst) state <= IDLE;
        else case (state)
            IDLE:    if (in_valid)   state <= RUN;
            RUN:     if (!status[3]) state <= REPLY;
            default: if (out_ready)  state <= IDLE;
        endcase

    sockit_owm #(
        .BDW  (8),
        .BAW  (2),
        .OWN  (1),
        .CDR_N(4),
        .CDR_O(0)
    ) core (
        .clk    (clk),
        .rst    (rst),
        .bus_ren(1'b0),
        .bus_wen(write),
        .bus_adr(2'b00),
        .bus_wdt(in_data),
        .bus_rdt(status),
        .bus_irq(),
        .owr_p  (),
        .owr_e  (pull_low),
        .owr_i  (uio_in[0])
    );

    assign in_ready  = state == IDLE;
    assign out_valid = state == REPLY;
    assign out_data  = status;
    assign uo_out    = 6'b000000;
    assign uio_out   = 8'h00;
    assign uio_oe    = {7'b0000000, pull_low};
endmodule

`default_nettype wire
