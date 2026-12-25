// Shell for the ws2812_sequence core of github.com/splinedrive/fpga_neo_pixel (ISC), core unchanged. It sends one 24 bit LED word.
// The shell collects three bytes (green, red, blue) for it.
// The core rounds its pulse times to whole clocks. The short one has to be three clocks or more: with two, a 1 has no low time at all.
// Three clocks may last 550 ns, the most for the high time of a 0, so clk must be faster than 5.45 MHz. At clk = 6 MHz the short pulse is
// 500 ns, for which T0H_TIME is set, and a bit is 500 + 833 ns, 750 kbit/s.
// Pins: dout = uo_out[0].
`default_nettype none

module ws2812_sequence_splinedrive (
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
    wire        dout, done;
    reg  [23:0] word;
    reg  [1:0]  count;

    always @(posedge clk) begin
        if (rst) begin
            word  <= 24'h000000;
            count <= 2'd0;
        end else if (done)
            count <= 2'd0;
        else if (in_valid & in_ready) begin
            word  <= {word[15:0], in_data};
            count <= count + 2'd1;
        end
    end

    ws2812_sequence #(
        .SYSTEM_CLOCK_FREQ(6_000_000),
        .T0H_TIME(0.5e-6)
    ) core (
        .clk   (clk),
        .resetn(~rst),
        .enable((count == 2'd3) & ~done),
        .din   (word),
        .dout  (dout),
        .done  (done)
    );

    assign in_ready = count != 2'd3;
    assign uo_out   = {5'b00000, dout};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
endmodule

`default_nettype wire
