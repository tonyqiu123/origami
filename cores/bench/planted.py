#!/usr/bin/env python3
"""Show that the benches of our own cores, and of a few others, reject wrong cores.

    planted.py CORE [FAULT ...]     same needs as run.py

The core is put into a wrapper that has its name and its ports and changes one thing on the way in or out. Every fault must make the
bench fail, and for the reason that is written beside it. The wrapper without a fault must pass. The files of the core stay as they are.
Prints one line for each and ends with 1 if a fault gets through.

What the planted faults showed about the benches themselves, all corrected since:
  SWD   A core that drives SWDIO into the turnaround got through. The bench now looks at who drives the wire at every clock. IHI 0031, B4.1.3
  SWD   "Answers a request with a wrong parity" was rejected, but only because the wrapper broke the line reset. Since then each fault has
        the reason beside it that must be in the message, and any other one counts as a failure of the bench.
  SPI   MODE 3 on a mode 0 bus and MODE 1 on a mode 2 bus got through. They are no faults, no output differs, so they are controls now.
  CAN   On the model of the chip a node got through that takes a 0 in the last bit of a frame for an error, although a receiver has to ignore
        it. To save time that mode tests each fifth bit of a frame, and the last one was not among them. Now the last ten are always tested.
  CAN   The clock of the sheet starts anew at each falling edge. Our model of the sheet showed the 0 twice if the edge came just as the clock
        ticked, 2 times in 120. No scene looked for that until one of them met it by chance. The first scene for it had a start at each 121st of a
        bit, and a sheet got through that does it for one chip clock only. Now the steps are a third of a chip clock around the tick.
  CAN   A node that keeps the rest of a lost frame was rejected by a crash of the host model, not by a check. Now there is a check.
  MDIO  A preamble with 31 ones and a bit that changes as MDC rises were rejected because the transceiver read nonsense, not because of the rule.
        Now the rules of the wire are judged before the data.
  JTAG  The bench of jtaglet wrote the one byte 0x5A, which is the same backwards, so a core that puts out the highest bit first got through. Now 0x35.
"""
import os
import re
import sys

import run
from run import fetch

PORTS = """input clk, input rst, input [7:0] uio_in, output [7:0] uio_out, output [7:0] uio_oe, input [4:0] ui_in, output [5:0] uo_out,
    input [7:0] in_data, input in_valid, output in_ready, output [7:0] out_data, output out_valid, input out_ready"""

# What goes into the core (c_...) and what leaves the wrapper. o_... is what the core puts out. A fault replaces some of these.
INTO = {"uio_in": 8, "ui_in": 5, "in_data": 8, "in_valid": 1, "out_ready": 1}
OUT = {"uio_out": 8, "uio_oe": 8, "uo_out": 6, "in_ready": 1, "out_data": 8, "out_valid": 1}

# Which byte of the I2C controller is a command, and what the last command was.
COMMANDS = """
reg value_next = 0, reading = 0, open = 0;
wire moves = c_in_valid && o_in_ready, command = !value_next;
always @(posedge clk) if (!rst && moves) begin
    value_next <= command && !in_data[1];
    if (command) begin reading <= in_data[1]; open <= !in_data[2]; end
end"""

# Follows the bits of SWD, whose SWCLK is clk, to put right what the host sent wrong. n is the number of the bit that comes next: 0 waits for a start bit,
# 5 is the parity of a request, 45 the parity of the data of a write.
# Five ones may be the start of a line reset, which must stay whole, so a request that begins with them is left as it is.
SWD_BITS = """
reg reading = 0, even = 0;
reg [5:0] n = 0, row = 0;       // n: which bit of a transaction comes next. row: 1s in a row, 50 are a line reset
reg [3:0] ones = 0;             // 1s in a row since the start bit. A request has at most 5, then its stop bit is 0
wire dio = uio_in[0];
always @(posedge clk) begin
    row <= !dio ? 0 : row == 50 ? 50 : row + 1;
    ones <= !dio ? 0 : n == 0 ? 1 : ones == 15 ? 15 : ones + 1;
    if (dio && row >= 49) n <= 0;
    else if (n == 0) begin n <= dio; even <= 0; end
    else if ((n == 6 && dio) || (n == 7 && !dio) || n == 45) n <= 0;
    else begin
        n <= n + 1;
        if (n == 2) reading <= dio;
        if (n == 8) even <= 0;
        else if (n < 5 || n > 12) even <= even ^ dio;
    end
end"""

# Follows the pins of the USB receiver: how many clocks SE0 has lasted, and how many J or K since then.
USB_PINS = """
reg [14:0] se0s = 0;
reg [7:0] since = 255;
reg k = 0, lone = 0;            // k: there was a K since the last SE0. lone: this SE0 has none before it, so it ends no packet
wire se0 = ui_in[1:0] == 0;
always @(posedge clk) begin
    se0s <= !se0 ? 0 : se0s == 32767 ? 32767 : se0s + 1;
    since <= se0 ? 0 : since == 255 ? 255 : since + 1;
    k <= !se0 && (k || ui_in[1]);
    if (se0 && se0s == 0) lone <= !k;
end"""


# Takes a byte at the end of a select in which SCK did not move.
EMPTY_SELECT = {"extra": """
reg sck = 0, cs = 1, clocked = 0;
always @(posedge clk) begin
    sck <= ui_in[0];
    cs <= ui_in[2];
    clocked <= !ui_in[2] && !cs && (clocked || ui_in[0] != sck);
end""", "in_ready": "o_in_ready || ui_in[2] && !cs && !clocked"}

TWICE = {"extra": "reg again = 0; always @(posedge clk) again <= o_out_valid && !again;", "out_valid": "o_out_valid || again"}


def usb_false_end(when):
    """The receiver puts out an end when that is true."""
    return {"extra": USB_PINS, "out_valid": f"o_out_valid || {when}", "out_data": f"{when} ? 8'hC0 : o_out_data"}


# The link of the chip, SPEC.md section 5: a buffer of sixteen bytes, one for each way. A change with "link" puts the core behind two of them,
# of that many bytes, and tells the bench with LINK=16.
LINK = """
module link_buffer (input clk, input rst, input [7:0] in_data, input in_valid, output in_ready, output [7:0] out_data, output out_valid, input out_ready);
reg [7:0] held [0:15];
reg [4:0] count = 0;
reg [3:0] first = 0;
wire [3:0] last = first + count[3:0];
wire put = in_valid && in_ready, take = out_valid && out_ready;
assign in_ready = count != DEPTH, out_valid = count != 0, out_data = out_valid ? held[first] : 8'd0;
always @(posedge clk) if (rst) begin count <= 0; first <= 0; end else begin
    if (put) held[last] <= in_data;
    first <= first + take;
    count <= count + put - take;
end
endmodule
"""

# A sheet of the chip as a USB receiver sees it: a chip clock of 60 MHz, two flip-flops at the pins, a clock for the core that starts anew at
# the edges of D- and goes on without them, and the link behind it. clk only takes the bytes out of the link. This is a model for the bench,
# it is not made from the chip. PHASE is where a bit is sampled, in fortieths of a bit and about two early. LOCKS says when an edge counts.
SHEET = """
reg chip = 0, seen = 1, tick = 0, run = 0;
reg [4:0] first = 1, pins = 1;
reg [5:0] left = 40;
reg [8:0] quiet = 0;            // chip clocks since the last edge of D-
always #8.333 chip = !chip;
always @(posedge chip) begin
    first <= ui_in;
    pins <= first;
    seen <= pins[0];
    quiet <= pins[0] != seen ? 0 : quiet == 511 ? 511 : quiet + 1;
    tick <= left == 1;
    left <= pins[0] != seen && (LOCKS) ? PHASE : left == 1 ? 40 : left - 1;
end
always @(negedge chip) run = tick;
reg [7:0] held [0:15];
reg [4:0] put = 0, took = 0;
wire [4:0] waiting = put - took;
wire [7:0] from_data;
wire from_valid;
assign out_valid = waiting != 0, out_data = out_valid ? held[took[3:0]] : 8'd0;
always @(posedge run) if (rst) put <= 0; else if (from_valid && waiting != DEPTH) begin
    held[put[3:0]] <= from_data;
    put <= put + 1;
end
always @(posedge clk) if (rst) took <= 0; else if (out_valid && out_ready) took <= took + 1;
LINKED linked (run, rst, uio_in, uio_out, uio_oe, pins, uo_out, in_data, in_valid, in_ready, from_data, from_valid, waiting != 16);
"""

# The same for a CAN node: 120 chip clocks to a bit of 500 kbit/s. The clock starts anew at falling edges only, with the first edge AFTER chip
# clocks later, and the outputs of the core come LATE chip clocks behind it. AFTER + LATE + 3 at the input make one bit. Where the clock lies in
# the bit depends on the program, so there are two: 102 + 15, and 77 + 40 as in programs/can_node.json. Both ways have a link.
# If the falling edge comes just as the clock ticks, that tick has to show the level from before the edge, because the clock starts anew and shows
# the 0 a second time. SHOWN is what a tick shows.
CAN_SHEET = """
reg chip = 0, tick = 0, run = 0;
reg [4:0] first = 31, pins = 31, seen = 31, shown = 31;
reg [6:0] left = 120;
always #8.333 chip = !chip;
always @(posedge chip) begin
    first <= ui_in;
    pins <= first;
    seen <= pins;
    tick <= left == 1;
    if (left == 1) shown <= SHOWN;
    left <= seen[0] && !pins[0] ? AFTER : left == 1 ? 120 : left - 1;
end
always @(negedge chip) run = tick;
wire [7:0] out, oe;
reg [16*LATE-1:0] way = 0;
always @(posedge chip) way <= {way, out, oe};
assign uio_out = way[16*LATE-1 -: 8], uio_oe = way[16*LATE-9 -: 8];
wire [7:0] to_data, from_data;
wire to_valid, to_ready, from_valid, from_ready;
link_crossing to_core (clk, run, rst, in_data, in_valid, in_ready, to_data, to_valid, to_ready);
link_crossing from_core (run, clk, rst, from_data, from_valid, from_ready, out_data, out_valid, out_ready);
LINKED linked (run, rst, uio_in, out, oe, shown, uo_out, to_data, to_valid, to_ready, from_data, from_valid, from_ready);
"""
CROSSING = """
module link_crossing (input put_clk, input take_clk, input rst, input [7:0] in_data, input in_valid, output in_ready,
    output [7:0] out_data, output out_valid, input out_ready);
reg [7:0] held [0:15];
reg [4:0] put = 0, took = 0;
wire [4:0] waiting = put - took;
assign in_ready = waiting != 16, out_valid = waiting != 0, out_data = out_valid ? held[took[3:0]] : 8'd0;
always @(posedge put_clk) if (rst) put <= 0; else if (in_valid && in_ready) begin
    held[put[3:0]] <= in_data;
    put <= put + 1;
end
always @(posedge take_clk) if (rst) took <= 0; else if (out_valid && out_ready) took <= took + 1;
endmodule
"""


# A sheet that begins its pass PART of a virtual clock after the edge of clk. So a byte comes out of the link, and a place in the link gets free, late in the
# virtual clock, and not right after its edge as in the ordinary simulator. A bench has to take what is there AT the next edge, as section 5 of SPEC.md says.
LATE_SHEET = """
realtime last = 0, period = 0;
reg late = 0;
always @(posedge clk) begin
    period = $realtime - last;
    last = $realtime;
end
always @(clk) late <= #(period * PART) clk;
wire [7:0] to_data, from_data;
wire to_valid, to_ready, from_valid, from_ready;
link_crossing to_core (clk, late, rst, in_data, in_valid, in_ready, to_data, to_valid, to_ready);
link_crossing from_core (late, clk, rst, from_data, from_valid, from_ready, out_data, out_valid, out_ready);
LINKED linked (late, rst, uio_in, uio_out, uio_oe, ui_in, uo_out, to_data, to_valid, to_ready, from_data, from_valid, from_ready);
"""


def can_sheet(after=102, late=15, fault=None, shown="seen"):
    """The core, or the second one with a fault, on such a sheet."""
    return {"sheet": CAN_SHEET.replace("AFTER", str(after)).replace("LATE", str(late)).replace("SHOWN", shown), **(node(fault) if fault is not None else {})}


def reference(fault, core="usb_reference.v"):
    """Another core of the same kind instead of ours. Some mistakes are in the middle of a core, where a wrapper cannot reach."""
    return {"core": core, "parameters": f"FAULT = {fault}"}


def node(fault):
    return reference(fault, "can_reference.v")


def sheet(phase=19, locks="1", depth=16):
    return {"sheet": SHEET.replace("PHASE", str(phase)).replace("LOCKS", locks).replace("DEPTH", str(depth))}


# core: {fault: (which variant, what must be in the message of the bench, what is changed)}
def keeps_back(count):
    """The core never gets the bytes from this one on, although the link has taken them."""
    return {"link": 16, "extra": "reg [7:0] n = 0; always @(posedge clk) if (!rst && in_valid && in_ready && n != 255) n <= n + 1;",
            "c_in_valid": f"in_valid && n < {count}"}


FAULTS = {
    # Two cores of other people. Behind the link a test must wait for the last bytes, and must still see it if they never come.
    "i2s_top_tx_matejgomboc": {
        "none": (0, None, {}),
        "none, with a link": (0, None, {"link": 16}),
        "loses the last byte behind a link": (0, r"assert within|False = within", keeps_back(12)),
    },
    "i2c_master_alexforencich": {
        "none": (0, None, {}),
        "none, with a link": (0, None, {"link": 16}),
        "loses the last byte behind a link": (0, r"\[3\], \[1\], \[2\]", keeps_back(3)),
    },
    "mdio_master_alexforencich": {
        "none": (0, None, {}),
        "none, with a link": (0, None, {"link": 16}),
        # The core takes a bit just before MDC rises for the next one, so one clock more is too late.
        "sees MDIO one clock late": (0, r"read \['0xf0'", {"extra": "reg late = 1; always @(posedge clk) late <= uio_in[0];", "c_uio_in": "{uio_in[7:1], late}"}),
        "drives MDIO while it reads": (0, r"two drivers on mdio", {"uio_oe": "8'h01"}),
        "a preamble of 31 bits": (0, r"mdio\.preamble", {
            "extra": """reg was = 0; reg [5:0] n = 0;
always @(posedge clk) begin was <= o_uo_out[0]; if (was && !o_uo_out[0]) n <= n + 1; end""", "uo_out": "{o_uo_out[5:1], o_uo_out[0] && n != 0}"}),
        "changes MDIO as MDC rises": (0, r"mdio\.(setup|hold)", {
            "extra": "reg [3:0] way = 0; always @(posedge clk) way <= {way, o_uio_out[0], o_uio_oe[0]};", "uio_out": "{7'd0, way[3]}", "uio_oe": "{7'd0, way[2]}"}),
        "MDC is high for 100 ns": (0, r"mdio\.high", {
            "extra": "wire was; assign #100 was = o_uo_out[0];", "uo_out": "{o_uo_out[5:1], o_uo_out[0] && !was}"}),
        "loses the last byte behind a link": (0, r"the last read is not done", keeps_back(63)),
    },
    "tm1637_alangarf": {
        "none": (0, None, {}),
        "none, with a link": (0, None, {"link": 16}),
        "sends the high bit first": (0, r"on the wires, need", {"c_in_data": "{" + ", ".join(f"in_data[{n}]" for n in range(8)) + "}"}),
        "sends no STOP": (0, r"is not done", {"c_ui_in": "ui_in & 5'h1E"}),
        "sends a STOP after each byte": (0, r"on the wires, need", {"c_ui_in": "ui_in | 5'h01"}),
        "drives its lines to 1": (0, r"two drivers on dio", {"uio_oe": "8'h03", "uio_out": "{6'd0, ~o_uio_oe[1:0]}"}),
        "holds DIO low in the ninth clock": (0, r"tm\.release", {
            "extra": """wire line = !o_uio_oe[0], data = !o_uio_oe[1];
reg line_was = 1, data_was = 1; reg [3:0] n = 0;
always @(posedge clk) begin
    line_was <= line; data_was <= data;
    if (line && line_was && data_was && !data) n <= 0;
    else if (line_was && !line) n <= n == 9 ? 1 : n + 1;
end""", "uio_oe": "o_uio_oe | {6'd0, n == 9, 1'b0}"}),
    },
    "ir_remote_matthewpoh": {
        "none": (0, None, {}),
        "none, with a link": (0, None, {"link": 16}),
        "light without a carrier": (0, r"nec\.carrier", {
            "extra": "reg [6:0] n = 0; always @(posedge clk) n <= o_uo_out[0] === 1 ? 100 : n ? n - 1 : 0;", "uo_out": "{o_uo_out[5:1], o_uo_out[0] || n != 0}"}),
        "the light is on for one clock in each period": (0, r"nec\.duty", {
            "extra": "reg was = 0; always @(posedge clk) was <= o_uo_out[0];", "uo_out": "{o_uo_out[5:1], o_uo_out[0] && !was}"}),
        "takes an address for a command": (0, r"a frame starts after an address", {"c_ui_in": "ui_in & 5'h1E"}),
        "sends the high bit first": (0, r"need \[\(89, 22\)", {"c_in_data": "{" + ", ".join(f"in_data[{n}]" for n in range(8)) + "}"}),
    },
    "diff_manchester_encoder_alxlcv": {
        "none": (0, None, {}),
        "none, with a link": (0, None, {"link": 16}),
        "none, the wire is the other way round": (0, None, {"uo_out": "o_uo_out ^ 6'd1"}),
        # The shell inverts each bit. Without that a 1 is what ECMA-89 calls a ZERO.
        "a 1 has the change at the start of the bit": (0, r"the wire has", {"c_in_data": "~in_data", "c_in_valid": "1'b1", "in_ready": "o_in_ready"}),
        "one level is longer than the other": (0, r"dm\.jitter", {"extra": "reg was = 0; always @(posedge clk) was <= o_uo_out[0];", "uo_out": "o_uo_out | was"}),
        "loses the last byte behind a link": (0, r"the wire has", keeps_back(65)),
    },
    "diff_manchester_decoder_alxlcv": {
        "none": (0, None, {}),
        "none, with a link": (0, None, {"link": 16}),
        "a 1 has the change at the start of the bit": (0, r"received", {"out_data": "o_out_data ^ 8'd1"}),
        "loses one bit": (0, r"received", {"extra": "reg [7:0] n = 0; always @(posedge clk) if (!rst && o_out_valid && n != 255) n <= n + 1;",
                                          "out_valid": "o_out_valid && n != 77"}),
    },
    "servo_pwm_ch_ghlhub": {
        "none": (0, None, {}),
        "none, with a link": (0, None, {"link": 16}),
        "a pulse is one step short": (0, r"need 1504", {"c_in_data": "in_data ? in_data - 1 : 0"}),
        "goes on after a 0": (0, r"after a 0", {"c_in_valid": "in_valid && in_data != 0", "in_ready": "1'b1"}),
        "two pulses in each 20 ms": (0, r"servo\.(period|width|steady)", {
            "extra": "reg [13:0] n = 0; always @(posedge clk) n <= o_uo_out[0] === 1 ? 0 : n == 16383 ? n : n + 1;",
            "uo_out": "{5'd0, o_uo_out[0] === 1 || (n > 8000 && n < 9500)}"}),
    },
    "quad_decoder_swaathir": {
        "none": (0, None, {}),
        "none, with a link": (0, None, {"link": 16}),
        "none, the channels are swapped": (0, None, {"c_ui_in": "{ui_in[4:2], ui_in[0], ui_in[1]}"}),
        "counts the edges of one channel only": (0, r"need one byte for each", {"c_ui_in": "{ui_in[4:1], 1'b0}"}),
        "never shows a fault": (0, r"the fault flag is not there", {"out_data": "o_out_data & 8'hFD"}),
        "keeps the fault flag": (0, r"after the fault flag was cleared", {"c_in_valid": "1'b0", "in_ready": "1'b1"}),
        "loses a step": (0, r"need one byte for each", {"extra": "reg [7:0] n = 0; always @(posedge clk) if (!rst && o_out_valid && n != 255) n <= n + 1;",
                                                        "out_valid": "o_out_valid && n != 30"}),
    },
    "spdif_rx_benpayne": {
        "none": (0, None, {}),
        "gives the lower half of a byte first": (0, r"received", {"out_data": "{o_out_data[3:0], o_out_data[7:4]}"}),
        "loses one sample": (0, r"received", {"extra": "reg [7:0] n = 0; always @(posedge clk) if (!rst && o_out_valid && n != 255) n <= n + 1;",
                                             "out_valid": "o_out_valid && n != 120"}),
        "looks at the wire at every fourth clock": (0, r"received|is not done", {
            "extra": "reg [1:0] n = 0; reg seen = 0; always @(posedge clk) begin n <= n + 1; if (n == 0) seen <= ui_in[0]; end",
            "c_ui_in": "{ui_in[4:1], seen}"}),
    },
    "i2c_controller": {
        "none": (0, None, {}),
        "none, FAST 0": (1, None, {}),
        # The rule that the clock starts anew when SCL rises is needed: without it the HIGH after a stretched LOW is too short.
        "a free clock": (0, r"i2c\.tHIGH", {"lock": False}),
        "a free clock, FAST 0": (1, r"i2c\.tHIGH", {"lock": False}),
        "does not wait for a clock that is held low": (0, r"reply \d+ is", {"c_uio_in": "{uio_in[7:1], ~o_uio_oe[0]}"}),
        "says that every byte was acknowledged": (0, r"reply 21 is 0x0, need 0x1", {"extra": COMMANDS, "out_data": "reading ? o_out_data : 8'd0"}),
        "acknowledges the last byte that it reads": (0, r"reply 14 is", {"extra": COMMANDS, "c_in_data": "command ? in_data & 8'hF7 : in_data"}),
        "leaves out the repeated START": (0, r"reply 9 is", {"extra": COMMANDS, "c_in_data": "command && open ? in_data & 8'hFE : in_data"}),
        "leaves out the STOP": (0, r"reply 9 is", {"extra": COMMANDS, "c_in_data": "command ? in_data & 8'hFB : in_data"}),
        "drives SDA to 1": (0, r"two drivers on sda", {"uio_oe": "o_uio_oe | 8'h02", "uio_out": "{o_uio_out[7:2], ~o_uio_oe[1], o_uio_out[0]}"}),
        # A bit is three clocks long, and SDA is read at its end. Up to two clocks late it is still the right bit. A whole bit late the core
        # takes the last bit of a byte for the acknowledge. The first byte that ends with a 1 is the fifth, 0xFF.
        "sees SDA a whole bit late": (0, r"reply 4 is 0x1, need 0x0", {
            "extra": "reg [2:0] late = 7; always @(posedge clk) late <= {late[1:0], uio_in[1]};", "c_uio_in": "{uio_in[7:2], late[2], uio_in[0]}"}),
        "is too slow": (0, r"slower than the speed", {"parameters": "FAST = 0"}),
        "is too fast": (1, r"i2c\.fSCL", {"parameters": "FAST = 1"}),
        "offers a reply for one clock only": (0, r"the reply does not wait", {"extra": "reg was = 0; always @(posedge clk) was <= o_out_valid;",
                                                      "out_valid": "o_out_valid && !was", "c_out_ready": "1'b1"}),
        "none, behind the link": (0, None, {"link": 16}),
        "none, FAST 0, behind the link": (1, None, {"link": 16}),
        # The link hides a core that does not wait until it is full: reply 17 is lost, and SCL goes on. Nineteen bytes and a STOP are 172.
        "does not wait for the host, behind the link": (0, r"the host takes no reply, and 172 clocks of SCL came, need 153", {"c_out_ready": "1'b1", "link": 16}),
        "behind a link of fifteen bytes": (0, r"the host takes no reply, and 144 clocks of SCL came, need 153", {"link": 15}),
    },
    "spi_target": {
        "none": (0, None, {}),
        "none, MODE 3": (3, None, {}),
        "none, behind the link": (0, None, {"link": 16}),
        "none, MODE 3, behind the link": (3, None, {"link": 16}),
        "uses up a byte in a select without a clock": (0, r"a byte is used up without a clock edge in a select", EMPTY_SELECT),
        "uses up a byte in a select without a clock, behind the link": (0, r"the next answer is \[\[0\]\], need \[\[195\]\]",
                                                                         {**EMPTY_SELECT, "link": 16}),
        "wrong phase": (0, r"went back", {"parameters": "MODE = 1"}),
        "wrong polarity": (1, r"spi\.phase", {"parameters": "MODE = 3"}),
        # Modes 0 and 3 sample on the rising edge, 1 and 2 on the falling one. This core has its first bit out before the first edge in
        # every mode, so the two of a pair are the same core: two copies side by side gave the same outputs in all of 8000 clocks.
        "none, MODE 3 on a bus of mode 0": (0, None, {"parameters": "MODE = 3"}),
        "none, MODE 1 on a bus of mode 2": (2, None, {"parameters": "MODE = 1"}),
        "has its first bit out only after the first edge": (0, r"went back: \[\[1, 0, 255\]", {
            "extra": "reg on = 0; always @(posedge clk) on <= !ui_in[2] && (on || ui_in[0]);", "uio_out": "{7'd0, o_uio_out[0] && on}"}),
        "drives MISO without a select": (0, r"miso is driven \d+ ns after cs_n became 1", {"uio_oe": "8'h01"}),
        "ignores the select": (0, r"went back", {"c_ui_in": "{ui_in[4:3], 1'b0, ui_in[1:0]}", "uio_oe": "{7'd0, ~ui_in[2]}"}),
        "MISO one clock late": (1, r"went back", {"extra": "reg late = 0; always @(posedge clk) late <= o_uio_out[0];", "uio_out": "{7'd0, late}"}),
        "sends its last byte again when it has none": (0, r"came back as \[1, 1\]", {
            "extra": "reg [7:0] last = 0; reg any = 0; always @(posedge clk) if (in_valid && in_ready) begin last <= in_data; any <= 1; end",
            "c_in_valid": "in_valid || any", "c_in_data": "in_valid ? in_data : last"}),
        "takes a byte early and forgets it when the select ends": (0, r"went back: \[\[0, 129, 0\], \[0\]", {
            "extra": """reg [7:0] held = 0; reg full = 0, cs = 1;
always @(posedge clk) begin
    cs <= ui_in[2];
    if (in_valid && in_ready) begin held <= in_data; full <= 1; end
    else if (o_in_ready || (ui_in[2] && !cs)) full <= 0;
end""", "in_ready": "!full && !ui_in[2]", "c_in_valid": "full", "c_in_data": "held"}),
        "lowest bit first": (0, r"came out: \[242, 0, 255, 170\], need \[79, 0, 255, 85\]", {"out_data": "{" + ", ".join(f"o_out_data[{n}]" for n in range(8)) + "}"}),
        "keeps a byte until the host takes it": (0, r"out_valid was 1 for \d+ clocks, for 3 bytes", {
            "extra": """reg [7:0] held = 0; reg full = 0;
always @(posedge clk) if (o_out_valid) begin held <= o_out_data; full <= 1; end else if (out_ready) full <= 0;""",
            "out_valid": "full", "out_data": "held"}),
    },
    "jtaglet_chrispville": {        # clk is TCK here
        "none": (0, None, {}),
        "TDO changes as TCK rises": (0, r"assert|jtag\.", {"extra": "reg late = 0; always @(posedge clk) late <= o_uo_out[0];", "uo_out": "{o_uo_out[5:1], late}"}),
        "works on the other edge of TCK": (0, r"assert|jtag\.", {"c_clk": "~clk"}),
        "has another IDCODE": (0, r"assert \d+ == 278990849", {        # the reset lasts 20 clocks, and the scan begins about ten later
            "extra": "reg [5:0] n = 0; always @(negedge clk) n <= n == 63 ? 63 : n + 1;", "uo_out": "{o_uo_out[5:1], o_uo_out[0] ^ (n == 40)}"}),
        "sees TMS one clock late": (0, r"assert|jtag\.|is not done", {"extra": "reg was = 1; always @(posedge clk) was <= ui_in[0];", "c_ui_in": "{ui_in[4:1], was}"}),
        "highest bit of the data first": (0, r"\[172\]", {"out_data": "{" + ", ".join(f"o_out_data[{n}]" for n in range(8)) + "}"}),
        "loses the byte of the operation register": (0, r"\[\]", {"out_valid": "1'b0"}),
        "puts the byte out twice": (0, r"\[53, 53\]", {"extra": "reg again = 0; always @(posedge clk) again <= o_out_valid && !again;", "out_valid": "o_out_valid || again"}),
        "gives an old byte for the data register": (0, r"assert", {"c_in_data": "8'd0"}),
    },
    "jtag_target": {
        "none": (0, None, {}),
        "drives TDO in every state": (0, r"TDO is driven at \d+ ns in Test-Logic-Reset", {"uio_oe": "8'h01"}),
        "TDO one clock late": (0, r"wanted, seen", {"extra": "reg late = 0; always @(posedge clk) late <= o_uio_out[0];", "uio_out": "{7'd0, late}"}),
        "works on the other edge of TCK": (0, r"wanted, seen", {"c_ui_in": "{ui_in[4:1], ~ui_in[0]}"}),
        "has another IDCODE": (0, r"wanted, seen", {"parameters": "IDCODE = 32'h10A11003"}),
        "needs six clocks with TMS at 1 for a reset": (0, r"wanted, seen\): \[\(\d{7}", {
            "extra": """reg tck = 0; reg [2:0] ones = 0;
always @(posedge clk) begin tck <= ui_in[0]; if (ui_in[0] && !tck) ones <= !ui_in[1] ? 0 : ones == 7 ? 7 : ones + 1; end""",
            "c_ui_in": "{ui_in[4:2], ui_in[1] && ones != 4, ui_in[0]}"}),
        "none, behind the link": (0, None, {"link": 16}),
        "takes bytes that no scan asked for": (0, r"used up without Capture-DR", {"in_ready": "1'b1"}),
        "takes bytes that no scan asked for, behind the link": (0, r"the scan read 0x0, need 0x96", {"in_ready": "1'b1", "link": 16}),
        "puts each byte out twice": (0, r"\[60, 60", {"extra": "reg again = 0; always @(posedge clk) again <= o_out_valid && !again;",
                                             "out_valid": "o_out_valid || again"}),
        "highest bit of the data first": (0, r"\[60, 1\]", {"out_data": "{" + ", ".join(f"o_out_data[{n}]" for n in range(8)) + "}"}),
    },
    "swd_target": {
        "none": (0, None, {}),
        "has another DPIDR": (0, r"read of DP 0x0: got 001 0xbc11003", {"parameters": "DPIDR = 32'h0BC11003"}),
        "answers a request with a wrong parity": (0, r"step 1, read of AP 0x4: got 001", {
            "extra": SWD_BITS, "c_uio_in": "{uio_in[7:1], n == 5 && ones < 5 ? even : uio_in[0]}"}),
        "accepts data with a wrong parity": (0, r"read of DP 0x4: got 001 0x40, need 001 0xc0", {
            "extra": SWD_BITS, "c_uio_in": "{uio_in[7:1], n == 45 && !reading ? even : uio_in[0]}"}),
        "SWDIO one clock late": (0, r"step 1, read of DP 0x0: got", {"extra": "reg late = 0; always @(posedge clk) late <= o_uio_out[0];",
                                                                    "uio_out": "{7'd0, late}"}),
        "works on the other edge of SWCLK": (0, r"step 1, read of DP 0x0: got", {"c_clk": "~clk"}),
        "holds SWDIO into the turnaround": (0, r"SWDIO is driven by the target at clock", {
            "extra": "reg on = 0; always @(posedge clk) on <= o_uio_oe[0];", "uio_oe": "{7'd0, o_uio_oe[0] || on}"}),
        "none, behind the link": (0, None, {"link": 16}),
        "takes a byte for each request": (0, r"read of DP 0xc: got 001 0x0, need 001 0x800000a5", {"in_ready": "1'b1"}),
        "takes a byte for each request, behind the link": (0, r"read of DP 0xc: got 001 0x0, need 001 0x800000a5", {"in_ready": "1'b1", "link": 16}),
        "puts each byte out twice": (0, r"\[79, 79", TWICE),
    },
    "usb_receiver": {
        "none": (0, None, {}),
        # The pins one clock later change nothing: every bit is still there once.
        "none, pins one clock late": (0, None, {"extra": "reg [4:0] pins = 1; always @(posedge clk) pins <= ui_in;", "c_ui_in": "pins"}),
        "none, on a sheet": (0, None, sheet()),
        "none, the second receiver": (0, None, reference(0)),
        "takes four 0s for SYNC": (0, r"every kind of packet: packet 0, .* bits 0001[01]{24}, need [01]{24}\.", reference(1)),
        "takes a 0 and a 1 for SYNC": (0, r"keep-alive, reset and resume: packet \d+, ", reference(2)),
        "sees SYNC one bit late": (0, r"every kind of packet: packet 0, .* bits [01]{23}, need [01]{24}\.", reference(3)),
        # The first packet with six 1s in a row is number 4, SETUP 0x7f 0xf, and its stuffed bit comes right behind a whole byte.
        "keeps a stuffed bit": (0, r"every kind of packet: packet 4, .* bits [01]{25}, need [01]{24}\.", reference(4)),
        "drops the bit after five 1s": (0, r"every kind of packet: packet 4, .* bits [01]+, need [01]{24}\.", reference(5)),
        "does not see SE0 after K": (0, r"every kind of packet: packet 1, IN ", reference(6)),
        "puts a byte out twice if a stuffed bit follows": (0, r"every kind of packet: packet 4, .* bits [01]{31}, need [01]{24}\.", reference(7)),
        # The first packet whose bits are a multiple of seven is number 14, with 56.
        "loses the last byte at SE0": (0, r"every kind of packet: packet 14, .* bits [01]{49}, need [01]{56}\.", reference(8)),
        "loses the last byte if a stuffed bit and SE0 follow": (0, r"a full byte before SE0: packet 2, .* bits [01]{49}, need [01]{56}\.", reference(10)),
        # Three clocks after a first SE0 are one too many only if that SE0 was the last and the gap is the shortest.
        "is busy for three clocks if a full byte comes before SE0": (0, r"short and long SE0: packet 8, ACK, its end came only at", reference(11)),
        "no mark for seven 1s": (0, r"seven 1s in a row: packet 0, .* bits [01]+, need broken", reference(9)),
        # Six bits without an edge of D- and a sender 1.5 % off need the clock to start anew inside a packet too.
        "on a sheet, locks only when a packet begins": (0, r"(every kind of packet|random traffic): packet \d+", sheet(locks="quiet > 290")),
        "on a sheet, samples at the end of each bit": (0, r"random traffic: packet \d+", sheet(phase=36)),
        "on a sheet, with a link of fifteen bytes": (0, r"a host that takes each byte 7\d\.\d+ us after it came loses some", sheet(depth=15)),
        # Turns the level round at a seventh 1 in a packet, so that the core sees the 0 that should be there.
        "does not notice a seventh 1": (0, r"seven 1s in a row: packet 0, .* bits [01]+, need broken", {"extra": """
reg old = 1, turned = 0, busy = 0;
reg [2:0] ones = 0;
wire seventh = busy && ones == 6 && ui_in[0] == old;
wire turn = turned ^ seventh;
always @(posedge clk) begin
    old <= ui_in[0];
    busy <= ui_in[1:0] != 0 && (busy || ui_in[1]);
    ones <= seventh || ui_in[0] != old ? 0 : ones == 7 ? 7 : ones + 1;
    turned <= ui_in[1:0] != 0 && turn;
end""", "c_ui_in": "ui_in[1:0] != 0 && turn ? ~ui_in : ui_in"}),
        # Six 1s and then SE0 are allowed, if the sixth is the last bit seen twice.
        "takes six 1s at the end for broken": (0, r"one more bit before SE0: packet 0, .* bits broken, need [01]+", {"extra": """
reg old = 1;
reg [2:0] ones = 0;
always @(posedge clk) if (ui_in[1:0] != 0) begin
    old <= ui_in[0];
    ones <= ui_in[0] != old ? 0 : ones == 7 ? 7 : ones + 1;
end""", "out_data": "o_out_data[7] && ones == 6 ? 8'h80 : o_out_data"}),
        "forgets the bits that are left over": (0, r"every kind of packet: packet 0, .* bits [01]{21}, need [01]{24}\.",
                                                {"out_data": "o_out_data[7] ? 8'hC0 : o_out_data"}),
        "leaves out the last bit": (0, r"every kind of packet: packet 0, .* bits [01]{23}, need [01]{24}\.",
                                    {"out_data": "o_out_data[7] && o_out_data[5:0] != 0 ? {1'b1, o_out_data[5:0], 1'b0} : o_out_data"}),
        "calls a good packet broken": (0, r"every kind of packet: packet 0, .* bits broken, need", {"out_data": "o_out_data[7] ? 8'h80 : o_out_data"}),
        "highest bit first": (0, r"every kind of packet: packet 0, .* bits [01]+, need",
                              {"out_data": "o_out_data[7] ? o_out_data : {1'b0, " + ", ".join(f"o_out_data[{n}]" for n in range(7)) + "}"}),
        "puts each byte out twice": (0, r"every kind of packet: packet 0, .* bits [01]+, need", TWICE),
        "needs two clocks of SE0": (0, r"short and long SE0: packet 0, ", {
            "extra": "reg [4:0] now = 1, old = 1; always @(posedge clk) begin now <= ui_in; old <= now; end",
            "c_ui_in": "now[1:0] == 0 && old[1:0] != 0 && ui_in[1:0] != 0 ? old : now"}),
        "is blind after a packet for nine bits": (0, r"every kind of packet: packet 1, IN ",
                                                  {"extra": USB_PINS, "c_ui_in": "since < 9 && !se0 ? 5'd1 : ui_in"}),
        "is blind after a reset of 10 ms": (0, r"keep-alive, reset and resume: packet 2, IN ", {"extra": USB_PINS + """
reg [6:0] blind = 0;
always @(posedge clk) blind <= se0s > 14000 ? 127 : blind == 0 ? 0 : blind - 1;""", "c_ui_in": "blind != 0 && !se0 ? 5'd1 : ui_in"}),
        "is blind if it starts at K": (0, r"switched on 0 bits behind the start of a packet", {"extra": """
reg [6:0] blind = 0;
reg started = 0;
always @(posedge clk) begin
    started <= !rst;
    blind <= rst ? 0 : !started && ui_in[1] ? 120 : blind == 0 ? 0 : blind - 1;
end""", "c_ui_in": "blind != 0 ? 5'd1 : ui_in"}),
        "takes a keep-alive for a packet": (0, r"enumeration: packet \d+, .* an end came at \d+ ns, too early",
                                            usb_false_end("lone && !se0 && since == 0 && se0s < 4")),
        "takes a reset for a packet": (0, r"enumeration: packet 0, .* an end came at \d+ ns, too early", usb_false_end("lone && se0s == 100")),
        "takes a resume for a packet": (0, r"keep-alive, reset and resume: packet 7, .* an end came at \d+ ns, too early", {"extra": """
reg [7:0] k = 0;
always @(posedge clk) k <= !ui_in[1] ? 0 : k == 255 ? 255 : k + 1;""",
                                        "out_valid": "o_out_valid || k == 200", "out_data": "k == 200 ? 8'hC0 : o_out_data"}),
        "keeps a byte until the host takes it": (0, r"with out_ready at 0 the bytes from number 1 on.* it gave \[\(\d+, 45\), \(\d+, 45\)", {"extra": """
reg waits = 0;
reg [7:0] kept = 0;
always @(posedge clk) begin
    waits <= !rst && !out_ready && (o_out_valid || waits);
    if (o_out_valid) kept <= o_out_data;
end""", "out_valid": "o_out_valid || waits", "out_data": "o_out_valid ? o_out_data : kept"}),
        "offers a byte only to a host that is ready": (0, r"every kind of packet: with out_ready at 0 .* gave \[\]",
                                                        {"out_valid": "o_out_valid && out_ready"}),
        "drives an output": (0, r"a receiver drives a pin at \d+ ns: uo_out 000001", {"uo_out": "{5'd0, ui_in[1]}"}),
        "drives a line of the bus": (0, r"a receiver drives a pin at \d+ ns: .* uio_oe 00000001", {"uio_oe": "{7'd0, ui_in[1]}"}),
    },
    "can_node": {
        "none": (0, None, {}),
        "none, the second node": (0, None, node(0)),
        "none, the second node with more bits of the check sum": (0, None, node(14)),
        "none, on a sheet": (0, None, can_sheet()),
        "none, on a sheet with an early clock": (0, None, can_sheet(77, 40)),
        "none, the second node on a sheet": (0, None, can_sheet(fault=0)),
        "on a sheet that shows a start bit twice": (0, r"a start at any time within a bit: (txd|frame)", can_sheet(77, 40, shown="pins")),
        # This clock ticks at another place in the bit than the program of the chip, and only the full form has starts there.
        "on a sheet with a late clock that shows a start bit twice": (0, r"a start at any time within a bit, all of it: (txd|frame)", can_sheet(shown="pins")),
        "on a sheet that puts txd out late": (0, r"txd is 0 from bit", can_sheet(late=70)),
        "on a sheet, takes a dominant last bit for an error": (0, r"a 0 at each bit of a standard frame: txd is", can_sheet(fault=12)),
        "a free clock": (0, r"every kind of frame: txd is 0 from bit", {"lock": False}),
        "txd one bit late": (0, r"every kind of frame: txd is 0 from bit", {
            "extra": "reg late = 1; always @(posedge clk) late <= !o_uio_oe[0] || o_uio_out[0];", "uio_oe": "8'd1", "uio_out": "{7'd0, late}"}),
        "puts each byte out twice": (0, r"every kind of frame: frame 0", TWICE),
        "touches the bus right after reset": (0, r"switched on [\d.]+ bits after the start", node(1)),
        "starts after two bits of pause": (0, r"can\.intermission|txd is 0 from bit", node(2)),
        "forgets the stuffed bit behind the check sum": (0, r"txd is", node(3)),
        "reads a length of 9 to 15 as that many bytes": (0, r"lengths of 9 to 15: txd is", node(4)),
        "waits for data in a remote frame": (0, r"every kind of frame: txd is", node(5)),
        "does not acknowledge": (0, r"every kind of frame: txd is", node(6)),
        "acknowledges a frame with a wrong check sum": (0, r"own frames right after a remote frame: txd is .* for 1\.00 bits, need .* for 6\.00 bits", node(7)),
        "goes on sending when it has lost": (0, r"own frames right after a remote frame: txd is", node(8)),
        "keeps the rest of a lost frame": (0, r"the node says that it sent .*, and the host has given it nothing to send", node(9)),
        "takes a bit error for a lost arbitration": (0, r"a 0 at each bit of its own standard frame: ", node(10)),
        "sends the flag for a wrong check sum too early": (0, r"own frames right after a remote frame: txd is .* for 6\.00 bits, need .* for 6\.00 bits", node(11)),
        "takes a dominant last bit for an error": (0, r"a 0 at each bit of a standard frame: txd is", node(12)),
        "sends five bits of flag": (0, r"txd is 0 from bit [\d.]+ for 5\.\d+ bits, need 0 from bit [\d.]+ for 6\.\d+", node(13)),
        "does not see a start in the third bit of the pause": (0, r"pauses of two and three bits, a sender \+0\.0 % off: txd is", node(15)),
        "does not say what was wrong": (0, r"the host reads", node(16)),
        # Our own core had this one. The first own frame of the scene has no data and needs a 1 there.
        "takes the first bit of the check sum from the host if there is no data": (0, r"own frames right after a remote frame: txd is 0 from bit 86\.00 for 3\.00 bits, need 0 from bit 86\.00 for 2\.00", node(18)),
        # So did this one: it took the 0 after ten recessive bits for a start. Behind a frame that is right, after reset it is not.
        "ten recessive bits after reset are enough": (0, r"switched on [\d.]+ bits after the start, .* need the last 4 of six", node(19)),
        "sees no start in the third bit of the pause after a remote frame": (0, r"a start right after a frame without data: txd is", node(20)),
        "sends one bit late after a remote frame": (0, r"own frames right after a remote frame: txd is", node(21)),
        # Behind the link the bench allows a start one bit later if the host was only just in time, so there it must still find this.
        "sends one bit late after its own frame": (0, r"nobody acknowledges: txd is 0 from bit 592\.00 for 5\.00 bits, need 0 from bit 591\.00 for 5\.00", node(22)),
        "on a sheet, sends one bit late after its own frame": (0, r"nobody acknowledges: txd is 0 from bit 59[12]\.\d+ for 5\.00 bits, need 0 from bit 591\.00 for 5\.00", can_sheet(fault=22)),
        "sends its flag one bit late": (0, r"a start right after a frame without data: txd is .* for 5\.00 bits, need .* for 6\.00 bits", node(17)),
    },
}
# The benches of line_sim.py once read the links in the last quarter of the virtual clock, after its falling edge. So they lost each byte that came in the second
# half, which no ordinary simulator showed. Two benches got not one byte from the chip.
for _name in ("mdio_master_alexforencich", "tm1637_alangarf", "ir_remote_matthewpoh", "diff_manchester_encoder_alxlcv", "diff_manchester_decoder_alxlcv",
              "spdif_rx_benpayne", "servo_pwm_ch_ghlhub", "quad_decoder_swaathir"):
    for _part in ("0.1", "0.6", "0.9"):
        FAULTS[_name][f"none, on a sheet whose pass begins {_part} of a virtual clock after the edge"] = (0, None, {"sheet": LATE_SHEET.replace("PART", _part)})


def wrapper(name, change, parameters):
    """The Verilog of the wrapper. The core itself is called NAME_inside."""
    names = list(parameters)        # a fault may set a parameter that the variant leaves at its default
    inner = change.get("parameters") or ", ".join(f"{n} = {n}" for n in names)
    inner = ", ".join(f".{a.strip()}({b.strip()})" for a, b in (pair.split("=") for pair in inner.split(",") if "=" in pair))
    lines = [f"module {name}" + (" #(parameter " + ", ".join(f"{n} = 0" for n in names) + ")" if names else "") + f" (\n    {PORTS}\n);"]
    lines += [f"wire [{width - 1}:0] c_{p};" for p, width in INTO.items()] + [f"wire [{width - 1}:0] o_{p};" for p, width in OUT.items()]
    lines += [change.get("extra", "")]
    lines += [f"assign c_{p} = {change.get('c_' + p, p)};" for p in INTO] + [f"assign {p} = {change.get(p, 'o_' + p)};" for p in OUT]
    links = ", ".join([f".clk({change.get('c_clk', 'clk')})", ".rst(rst)", *(f".{p}(c_{p})" for p in INTO), *(f".{p}(o_{p})" for p in OUT)])
    lines += [f"{name}_inside{' #(' + inner + ')' if inner else ''} core ({links});", "endmodule", ""]
    if change.get("sheet"):
        lines[0] = lines[0].replace(f"module {name}", f"module {name}_linked", 1)
        lines += [CROSSING if "link_crossing" in change["sheet"] else "",
                  f"module {name} (\n    {PORTS}\n);", change["sheet"].replace("LINKED", f"{name}_linked"), "endmodule", ""]
    if change.get("link"):
        given = "".join(f", .{n}({n})" for n in names)[2:]
        lines[0] = lines[0].replace(f"module {name}", f"module {name}_linked", 1)
        lines += [LINK.replace("DEPTH", str(change["link"])),
                  f"module {name}" + (" #(parameter " + ", ".join(f"{n} = 0" for n in names) + ")" if names else "") + f" (\n    {PORTS}\n);",
                  "wire [7:0] to_data, from_data;", "wire to_valid, to_ready, from_valid, from_ready;",
                  "link_buffer to_core (clk, rst, in_data, in_valid, in_ready, to_data, to_valid, to_ready);",
                  "link_buffer from_core (clk, rst, from_data, from_valid, from_ready, out_data, out_valid, out_ready);",
                  f"{name}_linked{' #(' + given + ')' if given else ''} linked (clk, rst, uio_in, uio_out, uio_oe, ui_in, uo_out,",
                  "    to_data, to_valid, to_ready, from_data, from_valid, from_ready);", "endmodule", ""]
    return "\n".join(lines)


def main():
    core = next(c for c in fetch.load_all() if c["name"] == sys.argv[1])
    name, bad = core["name"], 0
    text, count = re.subn(rf"\bmodule\s+{name}\b", f"module {name}_inside", (fetch.HERE / core["shell"]).read_text())
    assert count == 1, "one module with the name of the core"
    for fault, (variant, reason, change) in FAULTS[name].items():
        if sys.argv[2:] and fault not in sys.argv[2:]:
            continue
        parameters = core["variants"][variant] if "variants" in core else {}
        folder = fetch.BUILD / "sim" / "planted" / "_".join([name, *re.findall(r"\w+", fault)])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "core.v").write_text((run.HERE / change["core"]).read_text() if change.get("core") else text)
        (folder / "wrapper.v").write_text(wrapper(name, change, parameters))
        extra = {"VARIANT": str(variant), "LINK": "16" if change.get("link") or change.get("sheet") else "0", "LOCK": "1" if change.get("lock", True) else "0"}
        passed, why = run.judge(core, extra, parameters, folder / "build",
                                [folder / "wrapper.v", folder / "core.v", *(a for a in fetch.compile_args(core) if not a.endswith(core["shell"]))])
        good = passed if reason is None else not passed and "Error" in why.split(":")[0] and re.search(reason, why) is not None
        bad += not good
        print(f"{'ok   ' if good else 'WRONG'} {name}, {fault}: {'passes' if passed else 'rejected'}{'' if passed else ', ' + ' '.join(why.split())[:300]}",
              flush=True)
    return int(bad > 0)


if __name__ == "__main__":
    os.environ.setdefault("COCOTB_ANSI_OUTPUT", "0")
    sys.exit(main())
