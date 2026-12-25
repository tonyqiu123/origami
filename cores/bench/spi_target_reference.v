// An SPI target of mode 0 with the interface of shells/spi_slave_nandland.v, for planted.py only. It was written from the sources named in
// checkers/spi.py and from no other core. The core of that shell sends its first bit twice, so its bench rejects it as it is, and no fault that is
// added to it shows anything. planted.py puts this one in its place, and NAME is the name of that core.
module NAME_inside (
    input clk, input rst, input [7:0] uio_in, output [7:0] uio_out, output [7:0] uio_oe, input [4:0] ui_in, output [5:0] uo_out,
    input [7:0] in_data, input in_valid, output in_ready, output reg [7:0] out_data, output reg out_valid, input out_ready
);
wire sck = ui_in[0], mosi = ui_in[1], cs_n = ui_in[2];
reg [7:0] reply = 0, taken = 0;     // the reply stays until another one is given
reg [6:0] past = 0;
reg [2:0] n = 0, at = 0;            // bits taken and bits sent of this byte
reg whole = 0;                      // changes when a byte is there
reg [2:0] way = 0;
always @(posedge sck or posedge cs_n)
    if (cs_n) n <= 0;
    else begin
        n <= n + 1;
        past <= {past[5:0], mosi};
        if (n == 7) begin
            taken <= {past, mosi};
            whole <= !whole;
        end
    end
always @(negedge sck or posedge cs_n) if (cs_n) at <= 0; else at <= at + 1;
assign in_ready = 1, uo_out = 0, uio_out = {7'd0, reply[3'd7 - at]}, uio_oe = {7'd0, ~cs_n};
always @(posedge clk) begin
    way <= {way[1:0], whole};
    out_valid <= !rst && way[2] != way[1];
    out_data <= taken;
    if (rst) reply <= 0;
    else if (in_valid) reply <= in_data;
end
endmodule
