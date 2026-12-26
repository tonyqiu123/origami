// For places.py. The registers past and n have 172 bits, and a sheet has room for 183. So 11 places are left for values on the way, and each of the
// six outputs needs 28 of the old bits before the shift overwrites them.
`default_nettype none
module crowded (input wire clk, input wire rst, input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire [4:0] ui_in, output wire [5:0] uo_out,
    input wire [7:0] in_data, input wire in_valid, output wire in_ready, output wire [7:0] out_data, output wire out_valid, input wire out_ready);
    reg [167:0] past = 0; reg [3:0] n = 0; reg [5:0] shown = 0;
    wire [5:0] mix;
    genvar i, j;
    generate for (i = 0; i < 6; i = i + 1) begin : output_bit
        wire [13:0] pick;
        for (j = 0; j < 14; j = j + 1) begin : term
            assign pick[j] = past[(12 * j + 5 * i) % 168] & (past[(12 * j + 7 * i + 6) % 168] | n[(i + j) % 4]);
        end
        assign mix[i] = ^pick;
    end endgenerate
    always @(posedge clk)
        if (rst) begin past <= 0; n <= 0; shown <= 0; end
        else begin
            shown <= mix;
            if (in_valid) begin past <= {past[159:0], in_data}; n <= n + 1; end
        end
    assign uo_out = shown, out_data = past[167:160], out_valid = ui_in[0], in_ready = 1, uio_out = 0, uio_oe = 0;
endmodule
`default_nettype wire
