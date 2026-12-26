// Designs for undefined.py. Each leaves some values open: an index past the end of an array or a vector, a case without a default, or an x.
// The parameter WRONG makes one that differs from it: 1 only where the value is open, 2 also where it is not.
`define PORTS input wire clk, input wire rst, input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire [4:0] ui_in, output wire [5:0] uo_out, \
    input wire [7:0] in_data, input wire in_valid, output wire in_ready, output wire [7:0] out_data, output wire out_valid, input wire out_ready
`define REST assign uio_out = 0, uio_oe = 0, uo_out = 0, in_ready = 1, out_valid = 1;

module past_array #(parameter WRONG = 0) (`PORTS);          // five bytes, an index of four bits, as in an open USB core
    `REST
    wire [7:0] bytes [4:0]; reg [3:0] at; reg [7:0] seen;
    assign bytes[0] = uio_in, bytes[1] = in_data, bytes[2] = 8'h5a, bytes[3] = {ui_in, 3'b101}, bytes[4] = ~uio_in;
    always @(posedge clk) begin
        at <= rst ? 0 : at + ui_in[0]; seen <= bytes[at];
        if (WRONG == 1 && at == 9) seen <= 8'h77;
        if (WRONG == 2 && at == 3) seen <= 8'h77;
    end
    assign out_data = seen;
endmodule

module past_vector #(parameter WRONG = 0) (`PORTS);         // the same with one bit of a vector
    `REST
    wire [12:0] bits = {uio_in, ui_in}; reg [3:0] at; reg seen;
    always @(posedge clk) begin
        at <= rst ? 0 : at + ui_in[0]; seen <= bits[at];
        if (WRONG == 1 && at == 14) seen <= 1;
        if (WRONG == 2 && at == 12) seen <= 1;
    end
    assign out_data = seen;
endmodule

module said_x #(parameter WRONG = 0) (`PORTS);              // the source itself writes x
    `REST
    reg [1:0] at; reg [7:0] seen;
    always @(posedge clk) begin
        at <= rst ? 0 : at + 1;
        case (at) 0: seen <= in_data; 1: seen <= uio_in; 2: seen <= in_data ^ uio_in; default: seen <= 8'hxx; endcase
        if (WRONG == 1 && at == 3) seen <= 8'h77;
        if (WRONG == 2 && at == 2) seen <= 8'h77;
    end
    assign out_data = seen;
endmodule

module two_the_same #(parameter WRONG = 0) (`PORTS);        // nothing is open here. Two registers hold the same, and the shell gives them other names
    `REST
    wire [7:0] shown; same_core #(WRONG) core (clk, ~rst, in_data, in_valid, shown);
    assign out_data = shown;
endmodule
module same_core #(parameter WRONG = 0) (input wire clk, input wire rst_n, input wire [7:0] d, input wire on, output wire [7:0] q);
    reg [7:0] one, other;
    always @(posedge clk or negedge rst_n) if (!rst_n) begin one <= 0; other <= 8'ha5; end else if (on) begin one <= d; other <= WRONG == 2 ? d ^ 8'h08 : d; end
    assign q = {one[7:1], other[3]};
endmodule
