// A second USB receiver with the interface of own/usb_receiver.v, for planted.py only. It was written from the comment at the top of that file
// and from USB 2.0, without its code. FAULT 0 is right, the others are mistakes that the bench has to find.
module usb_receiver_inside (
    input clk, input rst, input [7:0] uio_in, output [7:0] uio_out, output [7:0] uio_oe, input [4:0] ui_in, output [5:0] uo_out,
    input [7:0] in_data, input in_valid, output in_ready, output reg [7:0] out_data, output reg out_valid, input out_ready
);
parameter FAULT = 0;
reg old = 1;                    // D- one bit ago
reg [6:0] past = 7'h7F;         // the last bits on an idle bus
reg active = 0, late = 0, broken = 0, again = 0, waits = 0, ending = 0;
reg [1:0] blind = 0;            // only with FAULT 11
wire [1:0] pins = blind != 0 ? 2'b01 : ui_in[1:0];
reg [2:0] ones = 0;             // 1s in a row. The one at the end of SYNC counts, 7.1.9
reg [6:0] held = 7'h40;         // the new bits come in at the top. The 1 in front of them shows how many there are
wire se0 = pins == 0 && !(FAULT == 6 && !old);
wire one = pins[0] == old;     // no change is a 1, 7.1.8
wire [7:0] last = {past, one};
wire sync = FAULT == 1 ? last[3:0] == 0 : FAULT == 2 ? last[1:0] == 1 : last == 8'b0000_0001;      // 7.1.10
wire stuffed = ones == (FAULT == 5 ? 5 : 6);
wire whole = held[0];           // this bit is the seventh
assign uo_out = 0, uio_out = 0, uio_oe = 0, in_ready = 0;
always @(posedge clk) begin
    out_valid <= 0;
    again <= 0;
    waits <= 0;
    ending <= 0;
    blind <= blind - (blind != 0);
    if (rst) begin
        active <= 0;
        late <= 0;
        old <= 1;
        past <= 7'h7F;
    end else if (ending) begin
        out_valid <= 1;                     // only with FAULT 10, the end one clock later because a byte was still there
        out_data <= {1'b1, held};
    end else if (se0) begin
        if (FAULT == 11 && again) blind <= 3;
        if (FAULT == 10 && again) begin
            out_valid <= 1;
            ending <= 1;
        end else if (active) begin
            out_valid <= 1;
            out_data <= broken && FAULT != 9 ? 8'h80 : {1'b1, held};
        end
        active <= 0;
        late <= 0;
        old <= 1;
        past <= 7'h7F;
    end else begin
        old <= pins[0];
        // Only with FAULT 8, a byte that leaves one bit late, unless SE0 is there. FAULT 10 gets that right, but waits for a stuffed bit too.
        if (waits && FAULT == 10 && stuffed) waits <= 1;
        else if (waits) out_valid <= 1;
        if (!active) begin
            past <= last[6:0];
            late <= sync;
            if (FAULT == 3 ? late : sync) begin
                active <= 1;
                broken <= 0;
                ones <= FAULT == 1 ? 0 : 1;
                held <= 7'h40;
            end
        end else if (stuffed && FAULT != 4) begin
            ones <= 0;
            if (one && FAULT != 5) broken <= 1;
            if (again && FAULT == 7) out_valid <= 1;
        end else if (!broken) begin
            ones <= !one ? 0 : ones == 7 ? 7 : ones + 1;
            held <= whole ? 7'h40 : {one, held[6:1]};
            if (whole) begin
                out_data <= {1'b0, one, held[6:1]};
                out_valid <= FAULT != 8 && FAULT != 10;
                waits <= FAULT == 8 || FAULT == 10;
                again <= 1;
            end
        end
    end
end
endmodule
