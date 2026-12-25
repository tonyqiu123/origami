`timescale 1ps/1ps
// Which bytes does the receiver of uart8_hell03end give, in every phase of the sender against its divider? The field `fails` of its pool entry has
// all lists that come out here. Copy i of the unchanged receiver hears the line i * FINE ps later. The line has the bytes, the pauses and the edges of
// test_uart in shell_sim.py. COPIES * FINE has to be more than 58 clocks, one period of the divider for the receiver.
//
//   D=cores/build/<folder of the core>/uart
//   iverilog -g2012 -I $D -o phases.vvp cores/bench/uart8_phases.v $D/Uart8Receiver.v $D/BaudRateGenerator.v && vvp -n phases.vvp
//
// PERIOD=900000 is the clock of the bench. All its edges lie on eighths of a clock, so eighths are enough. PERIOD=899964 is the clock on the RTL of the
// chip, 54 periods of 16,666 ps, which drifts against the line: there FINE=16071 and COPIES=3300. Set them with -P uart8_phases.PERIOD=... and so on.
// Prints: number of the copy, byte, err. 39 different lists with the first clock, 40 with the second, 45 together.
module uart8_phases;
parameter PERIOD = 900000, FINE = 112500, COPIES = 480;
localparam real BIT = 1.0e12 / 1200;
localparam STEP = 112500;
reg clk = 0;
always begin #(PERIOD / 2) clk = 1; #(PERIOD - PERIOD / 2) clk = 0; end
wire rxClk, txClk;
BaudRateGenerator #(.CLOCK_RATE(1111111), .BAUD_RATE(1200)) divider (.clk(clk), .rxClk(rxClk), .txClk(txClk));

reg line = 1;
genvar i;
generate for (i = 0; i < COPIES; i = i + 1) begin : copy
    reg rx = 1;
    always @(line) rx <= #(i * FINE + 50) line;
    wire [7:0] out;
    wire done, busy, err;
    Uart8Receiver receiver (.clk(rxClk), .en(1'b1), .in(rx), .out(out), .done(done), .busy(busy), .err(err));
    always @(posedge done) begin #1 $display("%0d %0d %0d", i, out, err); end
end endgenerate

reg [8 * 13 - 1:0] bytes = {8'h69, 8'h6D, 8'h61, 8'h67, 8'h69, 8'h72, 8'h80, 8'h01, 8'hAA, 8'h55, 8'hFF, 8'h00, 8'h4F};    // the first one is lowest
real start;
integer n, b;
task to(input real t); #($ceil(t / STEP) * STEP - $time); endtask      // the bench moves the line at the first eighth of a clock that is not before t
initial begin
    start = 320 * STEP;
    for (n = 0; n < 13; n = n + 1) begin
        for (b = 0; b < 9; b = b + 1) begin
            to(start + b * BIT);
            line = b == 0 ? 1'b0 : bytes[8 * n + b - 1];
        end
        to(start + 9 * BIT);
        line = 1;
        start = start + (n < 6 ? 11.3 : 10.0) * BIT;
    end
    to(start + 30 * BIT);
    $finish;
end
endmodule
