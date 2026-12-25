// Pulse dialling, as rotary telephones did it: the contact opens once for each count of the digit, ten times for a 0. Ten pulses a second.
// An example for docs/programs.md. Ours, Copyright (c) 2026 tonyqiu123. SPDX-License-Identifier: Apache-2.0
//
// clk = 1 kHz. A pulse is 60 ms open and 40 ms closed. After a digit the contact stays closed for 700 ms more.
// The host sends one byte for each digit. uo_out[0] is chip pin uo[2]: 1 closes the contact.
`default_nettype none

module dial (
    input  wire       clk,
    input  wire       rst,
    input  wire [7:0] in_data,
    input  wire       in_valid,
    output wire       in_ready,
    output wire [5:0] uo_out
);
    reg [3:0] left;     // pulses that are not over yet
    reg [9:0] ms;       // what is left of this pulse, or of the pause

    assign in_ready = left == 0 && ms == 0;
    assign uo_out   = {5'd0, left == 0 || ms < 40};

    always @(posedge clk)
        if (rst) begin
            left <= 0;
            ms   <= 0;
        end else if (in_ready) begin
            if (in_valid) begin
                left <= in_data[3:0] == 0 ? 4'd10 : in_data[3:0];
                ms   <= 99;
            end
        end else if (ms != 0) begin
            ms <= ms - 1;
        end else begin
            left <= left - 1;
            ms   <= left == 1 ? 10'd699 : 10'd99;
        end
endmodule

`default_nettype wire
