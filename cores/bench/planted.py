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
  SPI, CAN  The same with 0x5A and 0xC3 for spireg, and with 0xA5, 0x00 and 0xFF for can_top. Now 0x35 and 0xC8 are among the bytes.
  SPI   Controllers that take the lowest bit first, or read 0xFF whatever comes, got through: the flash of the bench answered nothing while they listened.
        Now the other side sends a byte in each select.
  SPI   A controller got through, spi_module_janschiefer, whose select can fall together with the first edge of SCK. That happens in one of four phases, and
        only to a byte after a pause, and only the first byte came after one. Now eight more do, in each phase. checkers/DISPUTES.md, 17
  UART  Receivers that look at a bit just after its beginning or just before its end got through, and in one of three benches one that is 6 % too fast.
        The other side had the exact rate. Now it also sends 2.5 % too slowly and 2.3 % too fast, the ends of the extended range in V.14, section 3.
  I2S   A receiver that takes left for right got through. The bench now looks at the place of the first word.
  1-Wire  A controller that tells of a presence pulse although nobody is there got through. Now one reset is without a device.
  1-Wire  "Reads just after the 15 us" got through, but it was no fault: it made the core read after 8 us, which is allowed. It is a control now, and another
        one reads after 18 us. The other side held a 0 for 20 us before, now for the 15 us that a controller can count on.
  CAN   "Does not acknowledge" and "acknowledges one bit late" got through because they never changed a bit. Corrected, they are found.
  WS2812  For one round the bench asked the core for the pause between two refreshes, which is not its task. checkers/DISPUTES.md, 16
  I2C   The last byte in the link got lost for i2c_master_chance189, whose flip-flops run on clk divided by two. Our model of the link was at fault. In
        Verilog such flip-flops act a moment after the edge of clk, and the link had changed by then. checkers/QUESTIONS.md, 13
A core that fails its bench as it is (the field `fails` in pool.json) hides a fault that is added to it. Its list expects that failure, with the
reason from there, and its faults are in a reference core. Only those of the USB host are in the core itself.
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
# What a link gives changes 1 ps after the edge, like everything that the bench itself gives. All flip-flops of a design see the inputs as they are AT the
# edge, section 5, also those on a clock that the design divides from clk.
LINK = """
module link_buffer (input clk, input rst, input [7:0] in_data, input in_valid, output in_ready, output [7:0] out_data, output out_valid, input out_ready);
reg [7:0] held [0:15];
reg [4:0] count = 0;
reg [3:0] first = 0;
wire [3:0] last = first + count[3:0];
wire put = in_valid && in_ready, take = out_valid && out_ready;
assign #0.001 in_ready = count != DEPTH, out_valid = count != 0, out_data = count != 0 ? held[first] : 8'd0;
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
assign #0.001 in_ready = waiting != 16, out_valid = waiting != 0, out_data = waiting != 0 ? held[took[3:0]] : 8'd0;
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


def can_bits(fault, jump=1, early=0):
    """The second bit level of a CAN node."""
    return {"core": "can_bit_reference.v", "parameters": f"FAULT = {fault}, JUMP = {jump}, EARLY = {early}"}


def reference(fault, core="usb_reference.v"):
    """Another core of the same kind instead of the one of the pool. Some mistakes are in the middle of a core, where a wrapper cannot reach."""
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
        # The core takes a bit one clock after MDC rises. What was on the wire a clock before that is still the bit before it.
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
# The other 22 cores. Until the bench of jtaglet let a fault through, only the benches above had been tested with faults. These were chosen from the
# protocols, before anybody knew which of them the benches find. Where a fault cannot be made at the pins of a core, a reference takes its place.
TURNED = "{" + ", ".join(f"%s[{n}]" for n in range(8)) + "}"            # the bits of a byte the other way round
COUNT = "reg [7:0] n = 0; always @(posedge clk) if (!rst && o_out_valid && out_ready && n != 255) n <= n + 1;"


def loses(byte):
    return {"extra": COUNT, "out_valid": f"o_out_valid && n != {byte}"}


def slower(clocks):
    """The core misses every clock with that number."""
    return {"extra": f"reg [7:0] tick = 0; reg run = 1; always @(negedge clk) begin tick <= tick == {clocks - 1} ? 0 : tick + 1; run <= tick != 0; end",
            "c_clk": "clk && run", "out_valid": "o_out_valid && run", "in_ready": "o_in_ready && run", "c_in_valid": "in_valid && run"}


def fails(name):
    """What the bench says of a core of the pool that it rejects as it is, from pool.json."""
    return next(c for c in fetch.load_all() if c["name"] == name)["fails"]


def uart(hz, baud, sends, receives, broken=None):
    """What can be wrong with 8N1. X3.16 for the elements, X3.15 for the order of the bits, TL16C550C for a usual receiver.
    `broken`: the bench rejects the core as it is, with this in the message. The faults are not in the core, so they count all the same."""
    def fault(n):
        return {"core": "uart_reference.v", "parameters": f"FAULT = {n}, HZ = {hz}, BAUD = {baud}"}
    late = r"not done after \d+ clocks"
    out = {"the core as it is: it fails" if broken else "none": (0, broken, {}), "none, another UART": (0, None, fault(0))}
    if sends:
        out |= {
            "sends the highest bit first": (0, r"assert \[242, 0, 255, 170", fault(1)),
            "sends a parity bit": (0, late, fault(2)),
            "sends seven bits": (0, late + r"|assert \[207, 128", fault(3)),
            "sends no stop element": (0, late, fault(4)),
            "sends half a stop element": (0, r"uart\.stop", fault(5)),
            "sends half a start element": (0, late + r"|'start'|uart\.(start|edge)", fault(6)),
            "the line rests at 0": (0, late + r"|'(stop|break)'", fault(7)),
            "sends every level the other way round": (0, late + r"|'(start|stop|break)'", fault(8)),
            "a short wrong level in the middle of a bit": (0, r"assert \[71, 8, 247|uart\.edge", fault(9)),
            "sends 6 % too slowly": (0, late + r"|'stop'|uart\.(speed|edge)|assert \[", fault(10)),
            "sends 6 % too fast": (0, late + r"|'stop'|uart\.(speed|edge)|assert \[", fault(11)),
            "does not send every fifth byte": (0, late, fault(12)),
            "sends every fifth byte twice": (0, r"170, 170", fault(13)),
            "sends a byte that nobody gave": (0, r"assert \[0, 79, 0, 255", fault(14)),
        }
    if receives:
        wrong = late + r"|assert \["
        out |= {
            "takes the highest bit first": (0, r"assert \[242, 0, 255, 170", fault(21)),
            "waits for a parity bit": (0, wrong, fault(22)),
            "takes seven bits": (0, wrong, fault(23)),
            # V.14, section 3 b: at -2.5 % or +2.3 % the last element is a quarter of a bit off its place, and these two look an eighth from its ends.
            "looks at a bit just before its end": (0, r"from a sender that is [+]2\.3 % off", fault(24)),
            "looks at a bit just after its beginning": (0, r"from a sender that is -2\.5 % off", fault(25)),
            "needs a pause between two characters": (0, wrong, fault(26)),
            "loses every fifth byte": (0, late, fault(27)),
            "puts each byte out twice": (0, r"assert \[79, 79", fault(28)),
            "takes every level the other way round": (0, wrong, fault(29)),
        }
        if not sends:
            out |= {"receives 6 % too slowly": (0, wrong, fault(10)), "receives 6 % too fast": (0, wrong, fault(11))}
    return out


def spi_controller(late_select=False, broken=None):
    """Mode 0 of the Motorola SPI Block Guide, with one byte for each select.
    `late_select`: the select may rise with the last edge of SCK. `broken`: the bench rejects the core as it is, with this in the message."""
    def fault(n):
        return reference(n, "spi_reference.v")
    out = {
        "the core as it is: after a pause its select can fall with the first edge of SCK" if broken else "none": (0, broken, {}),
        "none, another controller": (0, None, fault(0)),
        "sends the lowest bit first": (0, r"assert \[249, 242", fault(1)),
        "takes the lowest bit first": (0, r"received \[52, 150", fault(2)),
        "SCK rests at 1": (0, r"spi\.(idle|phase)", fault(3)),
        "MOSI changes as SCK rises": (0, r"spi\.(phase|setup|hold)", fault(4)),
        "seven clocks": (0, r"spi\.word", fault(5)),
        "nine clocks": (0, r"spi\.word", fault(6)),
        "one select for all bytes": (0, r"spi\.cut", fault(7)),
        "the select is 1 while it is meant": (0, r"spi\.\w+", fault(8)),
        "SCK rises with the select": (0, r"spi\.(lead|idle)", fault(10)),
        "SCK rises with the select, only after a pause and one time in four": (0, r"spi\.lead", fault(18)),
        "does not send every fifth byte": (0, r"assert \[159, 79, 0, 255, 170", fault(11)),
        "sends every fifth byte twice": (0, r"85, 85", fault(12)),
        "does not listen, every reply is 0xFF": (0, r"received \[255, 255", fault(13)),
        "takes MISO one bit late": (0, r"received \[\d+", fault(14)),
        "puts each reply out twice": (0, r"assert \[159|spi\.\w+|received \[44, 44", fault(15)),
        "SCK runs without a select": (0, r"spi\.(unselected|idle)", fault(16)),
        "SCK at half the speed": (0, r"assert 2[45]\d{4}\.", fault(17)),
    }
    if not late_select:
        out["the select rises before the last clock ends"] = (0, r"spi\.(trail|idle|hold)", fault(9))
    return out


# n is the number of edges of SCK that this select has had, without one that comes just now. was is the level of SCK one clock ago.
SCK_EDGES = """
reg was = 0;
reg [4:0] n = 0;
wire moved = o_uo_out[0] != was;
always @(posedge clk) begin was <= o_uo_out[0]; n <= o_uio_out[0] ? 0 : n + moved; end"""


def spi_modes():
    """A controller with a parameter MODE, in all four modes of the Block Guide, 4.4. The faults of spi_controller() are in mode 0 only.
    With CPHA = 1 the last edge of SCK is the one at which the last bit is taken, so a select that rises with it is worse there than with CPHA = 0."""
    out = {}
    for mode in range(4):
        cpol, cpha = mode >> 1, mode & 1
        if mode:
            out[f"none, MODE {mode}"] = (mode, None, {})
        for other in range(4):
            if other != mode:       # SCK rests at the wrong level, or MOSI moves at the edge at which it is taken
                out[f"MODE {other} on a bus of mode {mode}"] = (mode, r"spi\.setup" if other >> 1 == cpol else r"spi\.idle", {"parameters": f"MODE = {other}"})
        out |= {
            f"mode {mode}, the select rises with the last edge of SCK": (mode, r"spi\.trail: select ends 0\.0 ns", {
                "extra": SCK_EDGES, "uio_out": "{o_uio_out[7:1], o_uio_out[0] || n == 15 && moved}"}),
            f"mode {mode}, the select falls with the first edge of SCK": (mode, r"spi\.lead: first clock edge 0\.0 ns", {
                "extra": SCK_EDGES, "uio_out": "{o_uio_out[7:1], o_uio_out[0] || n == 0 && !moved}"}),
            # Half a period too early each bit is the one before it. With CPHA = 1 the first one comes from a wire that nobody drives yet, a 1.
            f"mode {mode}, takes MISO half a period of SCK too early": (mode, r"received \[150, 180" if cpha else r"received \[22, 52", {
                "extra": "reg [1:0] way = 3; always @(posedge clk) way <= {way[0], ui_in[0]};", "c_ui_in": "{ui_in[4:1], way[1]}"}),
        }
    return out


# MOSI or MISO as it was in the clock of SCK before
BIT_LATE = "reg [1:0] was = 0; always @(posedge ui_in[0]) was[0] <= %s; always @(negedge ui_in[0]) was[1] <= was[0];"
FIRST_CLOCK = "reg seen = 0; always @(negedge ui_in[0] or posedge ui_in[2]) seen <= !ui_in[2];"


def spi_target(miso, off_bus, instead=None, broken=None):
    """The same block guide from the other side. `miso` is the output with MISO on its bit 0. `off_bus`: it lets go of MISO without a select.
    `instead` is a reference for a core that the bench rejects as it is, with `broken` in the message. A fault in such a core would prove nothing:
    the first run showed the message of the core itself for two of them."""
    wrong = r"AssertionError: \["
    width = {"uio_out": 8, "uo_out": 6}[miso]
    out = {
        "none": (0, None, {}),
        "puts out the lowest bit first": (0, wrong, {"out_data": TURNED.replace("%s", "o_out_data")}),
        "answers with the lowest bit first": (0, wrong, {"c_in_data": TURNED.replace("%s", "in_data")}),
        "works on the other edge of SCK": (0, wrong, {"c_ui_in": "{ui_in[4:1], ~ui_in[0]}"}),
        "does not begin anew with a select": (0, wrong, {"c_ui_in": "{ui_in[4:3], 1'b0, ui_in[1:0]}"}),
        "works without a select only": (0, wrong, {"c_ui_in": "{ui_in[4:3], ~ui_in[2], ui_in[1:0]}"}),
        "misses the first clock of a select": (0, wrong, {"extra": FIRST_CLOCK, "c_ui_in": "{ui_in[4:1], ui_in[0] && seen}"}),
        "takes MOSI one bit late": (0, wrong, {"extra": BIT_LATE.replace("%s", "ui_in[1]"), "c_ui_in": "{ui_in[4:2], was[1], ui_in[0]}"}),
        "MISO comes one bit late": (0, wrong, {"extra": BIT_LATE.replace("%s", f"o_{miso}[0]"), miso: f"{{{width - 1}'d0, was[1]}}"}),
        "MISO is always 0": (0, wrong, {miso: f"{width}'d0"}),
        "puts each byte out twice": (0, wrong, TWICE),
        "loses the second byte": (0, wrong, loses(1)),
    }
    if off_bus:
        out["drives MISO without a select"] = (0, r"miso is driven", {"uio_oe": "8'h01"})
    if instead:
        out = {"none, another target" if name == "none" else name: (variant, reason, {**change, "core": instead}) for name, (variant, reason, change) in out.items()}
        out["the core as it is: it sends its first bit twice"] = (0, broken, {})
    return out


# Follows an I2C bus. n: how many times SCL fell since the START, 9 is the acknowledge bit of the address and 18 the one of the first byte behind it.
I2C_BITS = """
reg scl = 1, sda = 1, open = 0, hide = 0;
reg [5:0] n = 0;
wire down = scl && uio_in[0] && sda && !uio_in[1], up = scl && uio_in[0] && !sda && uio_in[1];
always @(posedge clk) begin
    scl <= uio_in[0];
    sda <= uio_in[1];
    if (down) begin n <= 0; open <= 1; end
    else if (scl && !uio_in[0] && n != 63) n <= n + 1;
    if (up) open <= 0;
    hide <= uio_in[0] && (hide || down && open);
end"""

# Counts the clocks of a pulse on the 1-Wire bus and knows which command it belongs to.
OWM_PULSE = """
reg pulse = 0, one = 0;         // the command was a reset pulse, a 1 or a read
reg [9:0] age = 1023;           // clocks since the wire was pulled low
reg was = 0;
always @(posedge clk) begin
    if (in_valid && in_ready) begin pulse <= in_data[1]; one <= in_data[0]; end
    was <= o_uio_oe[0];
    age <= o_uio_oe[0] && !was ? 1 : age == 1023 ? 1023 : age + 1;
end"""

# Follows what a CAN node sends: how long can_tx has been 1, whether it has sent a frame of its own, and the bits since its start.
CAN_SENT = """
reg [7:0] quiet = 0;            // clocks with can_tx at 1, ten are a bit. Nine bits in a row are the end of its frame, 5 is the most inside
reg sent = 0;
reg [10:0] age = 0;             // clocks since the first 0 of the frame
always @(posedge clk) begin
    quiet <= !o_uo_out[0] ? 0 : quiet == 255 ? 255 : quiet + 1;
    age <= age == 0 ? !o_uo_out[0] : age == 2047 ? 2047 : age + 1;
    sent <= !rst && (sent || age != 0 && quiet > 90);
end"""

FAULTS |= {
    "uart_alexforencich": uart(921_600, 115_200, True, True),
    "simpleuart_picorv32": uart(921_600, 115_200, True, True),
    "rxuartlite_zipcpu": uart(1_843_200, 115_200, False, True),
    "txuartlite_zipcpu": uart(921_600, 115_200, True, False),
    "uart_rx_ben_marshall": uart(1_000_000, 9_600, False, True),
    "uart_tx_ben_marshall": uart(1_000_000, 9_600, True, False),
    "uart_rx_wangxuan": uart(1_000_000, 9_600, False, True),
    "uart_tx_wangxuan": uart(1_000_000, 9_600, True, False),
    # Its receiver looks at the end of a bit. Which bytes come out wrong depends on the phase of its divider, see its details in pool.json. So the core as it
    # is runs in three phases. Every one of them has to give a list that `fails` knows.
    "uart8_hell03end": uart(1_111_111, 1_200, True, True, broken=fails("uart8_hell03end")) | {
        f"the core as it is: it fails when the line comes {n} clocks later too": (0, fails("uart8_hell03end"), {
            "extra": f"reg [{n - 1}:0] late = -1; always @(posedge clk) late <= {{late[{n - 2}:0], ui_in[0]}};", "c_ui_in": f"{{ui_in[4:1], late[{n - 1}]}}"}) for n in (20, 40)},
    "spi_master_nandland": spi_controller(late_select=True),
    "spi_master_cs_nandland": spi_controller() | spi_modes(),
    "spi_module_janschiefer": spi_controller(broken=fails("spi_module_janschiefer")),
    "spi_slave_nandland": spi_target("uio_out", True, "spi_target_reference.v", fails("spi_slave_nandland")),
    "spireg_opensatellite": spi_target("uo_out", False),
    # UM10204
    "i2c_slave_alexforencich": {
        "none": (0, None, {}),
        "puts out the lowest bit first": (0, r"AssertionError: \[", {"out_data": TURNED.replace("%s", "o_out_data")}),
        "answers with the lowest bit first": (0, r"assert \[72, 183\]", {"c_in_data": TURNED.replace("%s", "in_data")}),
        "answers to every address": (0, r"\[True, True, True\]", {"extra": I2C_BITS, "uio_oe": "{6'd0, o_uio_oe[1] || n == 9 && open, o_uio_oe[0]}", "uio_out": "8'd0"}),
        "does not acknowledge its address": (0, r"\[False, False, False\]", {"extra": I2C_BITS, "uio_oe": "{6'd0, o_uio_oe[1] && n != 9, o_uio_oe[0]}"}),
        "does not acknowledge data": (0, r"\[False, False, True\]", {"extra": I2C_BITS, "uio_oe": "{6'd0, o_uio_oe[1] && n != 18, o_uio_oe[0]}"}),
        "moves SDA 2.5 us later": (0, r"i2c\.(tVD_DAT|tVD_ACK|tSU_DAT)", {
            "extra": "reg [2:0] way = 0; always @(posedge clk) way <= {way[1:0], o_uio_oe[1]};", "uio_oe": "{6'd0, way[2], o_uio_oe[0]}", "uio_out": "8'd0"}),
        "drives its wires to 1": (0, r"two drivers on (scl|sda)", {"uio_oe": "8'h03", "uio_out": "{6'd0, ~o_uio_oe[1:0]}"}),
        "never lets go of SCL when it has to answer": (0, r"assert \[|not done after", {"c_in_valid": "1'b0"}),
        "puts each byte out twice": (0, r"AssertionError: \[53, 53", TWICE),
        "loses the second byte": (0, r"AssertionError: \[53, 0\]", loses(1)),
        "does not see a START without a STOP before it": (0, r"a repeated START|not done after", {
            "extra": I2C_BITS, "c_uio_in": "{uio_in[7:2], uio_in[1] || hide || down && open, uio_in[0]}"}),
    },
    # WS2812B data sheet, pages 4 and 5. A clock is 167 ns: a 0 is high for 500 ns, a 1 for longer.
    "ws2812_sequence_splinedrive": {
        "none": (0, None, {}),
        "sends the lowest bit first": (0, r"assert \[\[\(72, 255, 0\)\]", {"c_in_data": TURNED.replace("%s", "in_data")}),
        "sends red before green": (0, r"assert \[\[\(255, 18, 0\)\]", {
            "extra": """reg [7:0] held = 0; reg [1:0] at = 0;
always @(posedge clk) if (rst) at <= 0; else if (at == 0 ? in_valid : at == 2 ? o_in_ready : in_valid && o_in_ready) begin at <= at + 1; if (at == 0) held <= in_data; end""",
            "in_ready": "at == 0 || at != 2 && o_in_ready", "c_in_valid": "at == 2 || at != 0 && in_valid", "c_in_data": "at == 2 ? held : in_data"}),
        "a 0 is high for 667 ns": (0, r"ws\.high", {"extra": "reg was = 0; always @(posedge clk) was <= o_uo_out[0];", "uo_out": "{5'd0, o_uo_out[0] || was}"}),
        "a 1 is high for 600 ns": (0, r"ws\.high", {"extra": "wire late; assign #600 late = o_uo_out[0];", "uo_out": "{5'd0, o_uo_out[0] && !late}"}),
        "the line rests at 1": (0, r"not done after|ws\.\w+", {"extra": "reg [5:0] low = 63; always @(posedge clk) low <= o_uo_out[0] ? 0 : low == 63 ? 63 : low + 1;",
                                                              "uo_out": "{5'd0, o_uo_out[0] || low == 63}"}),
        "sends 23 bits": (0, r"ws\.pixel", {
            "extra": """reg was = 0; reg [4:0] n = 0; reg [5:0] low = 0;
always @(posedge clk) begin was <= o_uo_out[0]; low <= o_uo_out[0] ? 0 : low == 63 ? 63 : low + 1; n <= low == 63 ? 0 : n + (was && !o_uo_out[0]); end""",
            "uo_out": "{5'd0, o_uo_out[0] && n != 23}"}),
        "every level the other way round": (0, r"not done after|ws\.\w+", {"uo_out": "o_uo_out ^ 6'd1"}),
        "is a quarter too slow": (0, r"ws\.(high|low_0|low_1)", slower(4)),
    },
    # Philips I2S bus specification. The core makes SCK = clk / 2 and WS.
    "i2s_top_rx_matejgomboc": {
        "none": (0, None, {}),
        "puts out the lowest bit first": (0, r"AssertionError: \[", {"out_data": TURNED.replace("%s", "o_out_data")}),
        "WS changes with the first bit of a word": (0, r"AssertionError: \[", {
            "extra": "reg [1:0] way = 0; always @(posedge clk) way <= {way[0], o_uo_out[1]};", "uo_out": "{4'd0, way[1], o_uo_out[0]}"}),
        "WS changes as SCK rises": (0, r"i2s\.\w+|AssertionError: \[", {
            "extra": "reg way = 0; always @(posedge clk) way <= o_uo_out[1];", "uo_out": "{4'd0, way, o_uo_out[0]}"}),
        "takes SD one bit late": (0, r"AssertionError: \[", {
            "extra": "reg [1:0] way = 0; always @(posedge clk) way <= {way[0], ui_in[0]};", "c_ui_in": "{ui_in[4:1], way[1]}"}),
        "takes left for right": (0, r"left and right have changed places", {"uo_out": "o_uo_out ^ 6'd2"}),
        "SCK the other way round": (0, r"i2s\.\w+|AssertionError: \[", {"uo_out": "o_uo_out ^ 6'd1"}),
        "is a tenth too slow": (0, r"i2s\.(rate|period)", slower(10)),
        "loses the fifth word": (0, r"AssertionError: \[", loses(4)),
        "puts each word out twice": (0, r"AssertionError: \[", TWICE),
    },
    # Bosch CAN 2.0 and ISO 11898-1, ten clocks to a bit
    "can_top_wangxuan": {
        "none": (0, None, {}),
        "puts out the lowest bit first": (0, r"AssertionError: \(\[172, 0, 19\]", {"out_data": TURNED.replace("%s", "o_out_data")}),
        "sends the lowest bit first": (0, r"assert \[", {"c_in_data": TURNED.replace("%s", "in_data")}),
        "does not acknowledge": (0, r"not done after|can\.(ack|node_ack)", {"extra": CAN_SENT, "uo_out": "{5'd0, o_uo_out[0] || sent}"}),
        "acknowledges one bit late": (0, r"not done after|can\.\w+", {
            "extra": CAN_SENT + "\nreg [9:0] way = 1023; always @(posedge clk) way <= {way[8:0], o_uo_out[0]};", "uo_out": "{5'd0, sent ? way[9] : o_uo_out[0]}"}),
        "can_tx the other way round": (0, r"not done after|can\.\w+", {"uo_out": "o_uo_out ^ 6'd1"}),
        "holds the bus at 0": (0, r"not done after|can\.\w+", {"uo_out": "6'd0"}),
        "sends one wrong bit in its data": (0, r"not done after|can\.\w+|assert \[", {"extra": CAN_SENT, "uo_out": "{5'd0, o_uo_out[0] ^ (!sent && age >= 300 && age < 310)}"}),
        "is 2 % too slow": (0, r"can\.(rate|edge)", slower(50)),
        "loses the second byte": (0, r"not done after|\[53, 200\]", loses(1)),
        "puts out one byte too many": (0, r"\[53, 0, 200, 0\]", TWICE),
    },
    # Bosch CAN 2.0, clause 10, for the bit level alone. A second core shows that the bench asks for no more than the rules, and has the mistakes that are
    # in the middle of the timing. What this bench cannot tell is a core that jumps further than its SJW, because that number is not known here.
    "can_level_bit_wangxuan": {
        "none": (0, None, {}),
        "none, behind the link": (0, None, {"link": 16}),
        "none, another core": (0, None, can_bits(0)),
        "none, another core that jumps two quanta and takes the clock before an edge for its place": (0, None, can_bits(0, 2, 1)),
        "none, another core that jumps as far as an edge asks": (0, None, can_bits(6)),
        "samples in the middle of a bit": (0, r"right only from 0\.6 to 0\.94", can_bits(1)),
        "samples at the end of a bit": (0, r"% off|right only from 0\.6 to 0\.94", can_bits(2)),
        "synchronises after a bit that was 0 already": (0, r"\(rule 2\)", can_bits(3, 2)),
        "synchronises twice in a bit": (0, r"\(rule 1\)", can_bits(4, 2)),
        "does not synchronise hard on an idle bus": (0, r"\(rule 3\)", can_bits(5)),
        "does not synchronise within a frame": (0, r"from a node that is .* % off", can_bits(7)),
        "follows its own edges while it sends": (0, r"can_tx changes at the bits", can_bits(8)),
        "takes can_rx the other way round": (0, r"a bus at rest", {"c_ui_in": "ui_in ^ 5'd1"}),
        "can_tx the other way round": (0, r"a bus at rest", {"uo_out": "o_uo_out ^ 6'd1"}),
        "tells every bit the other way round": (0, r"a bus at rest", {"out_data": "o_out_data ^ 8'd1"}),
        "tells every bit twice": (0, r"a bus at rest", TWICE),
        "loses the 71st bit": (0, r"frame 1 after a pause", loses(70)),
        "sends 0 when it is given nothing": (0, r"a bus at rest", {"c_in_valid": "1'b1", "c_in_data": "in_valid ? in_data : 8'd0"}),
        "sends nothing": (0, r"can_tx changes at the bits \[\]", {"uo_out": "6'd1"}),
        "sends every bit the other way round": (0, r"can_tx changes at the bits", {"c_in_data": "in_data ^ 8'd1"}),
        "is 2 % too slow": (0, r"after a pause|% off|right only|can_tx changes", slower(50)),
        "sends seven quanta late": (0, r"can\.node_ack|can_tx changes|reads its own bits|acknowledges a node", {
            "extra": "reg [6:0] way = -1; always @(posedge clk) way <= {way[5:0], o_uo_out[0]};", "uo_out": "{5'd0, way[6]}"}),
    },
    # The PS/2 protocol, from the host. The core looks neither at the parity nor at the stop bit, so it cannot refuse a broken byte. That is a gap
    # of the core which its shell tells, and no fault for this list.
    "ps2_controller_jku": {
        "none": (0, None, {}),
        "puts out the lowest bit first": (0, r"assert \[|not done after", {"out_data": TURNED.replace("%s", "o_out_data")}),
        "takes DATA the other way round": (0, r"assert \[|not done after|AssertionError: \[", {"c_ui_in": "ui_in ^ 5'd2"}),
        "takes DATA one bit late": (0, r"assert \[|not done after|AssertionError: \[", {
            "extra": BIT_LATE.replace("%s", "ui_in[1]"), "c_ui_in": "{ui_in[4:2], was[1], ui_in[0]}"}),
        "misses one clock in each frame": (0, r"assert \[|not done after|AssertionError: \[", {
            "extra": "reg [3:0] n = 0; always @(posedge ui_in[0]) n <= n == 10 ? 0 : n + 1;", "c_ui_in": "{ui_in[4:1], ui_in[0] || n == 4}"}),
        "loses the fifth byte": (0, r"not done after", loses(4)),
        "puts each byte out twice": (0, r"ps2\.cut", TWICE),
    },
    # USB 2.0, chapters 7 and 8, low speed: eight clocks to a bit
    # The core as it is fails, checkers/DISPUTES.md, 7. So each reason here is one that the core alone does not give.
    "usb_hid_host_min_nand2mario": {
        "the core as it is: its ACK comes too late": (0, fails("usb_hid_host_min_nand2mario"), {}),
        "D+ for D-": (0, r"not done after", {"c_uio_in": "{uio_in[7:2], uio_in[0], uio_in[1]}", "uio_out": "{6'd0, o_uio_out[0], o_uio_out[1]}"}),
        "drives the bus for five bits after a packet": (0, r"two drivers on d[pm]", {
            "extra": "reg [39:0] on = 0; always @(posedge clk) on <= {on[38:0], o_uio_oe[0]};",
            "uio_oe": "o_uio_oe[0] || on != 0 ? 8'h03 : 8'h00", "uio_out": "o_uio_oe[0] ? o_uio_out : 8'h02"}),
        "the end of a packet has SE0 for one bit": (0, r"not done after \d+ clocks: got \[\]", {
            "extra": "reg [3:0] se0 = 0; always @(posedge clk) se0 <= !o_uio_oe[0] || o_uio_out[1:0] != 0 ? 0 : se0 == 15 ? 15 : se0 + 1;",
            "uio_out": "o_uio_oe[0] && o_uio_out[1:0] == 0 && se0 >= 8 ? 8'h02 : o_uio_out"}),
        "is 2.5 % too slow": (0, r"usb\.rate", slower(40)),
        # The packet that a host begins right after one of the device is ACK, 8.6.
        "does not acknowledge data": (0, r"not done after \d+ clocks: got \[\]", {
            "extra": """reg [7:0] since = 255; reg was = 0, blocked = 0;
wire begins = o_uio_oe[0] && !was && since < 120;
always @(posedge clk) begin
    was <= o_uio_oe[0];
    since <= !o_uio_oe[0] && uio_in[1:0] != 2 ? 0 : since == 255 ? 255 : since + 1;
    blocked <= o_uio_oe[0] && (blocked || begins);
end""", "uio_oe": "blocked || begins ? 8'h00 : o_uio_oe"}),
        "the lowest bit of a key first": (0, r"AssertionError: \[32, 184\]", {"out_data": TURNED.replace("%s", "o_out_data")}),
        "tells each key twice": (0, r"AssertionError: \[4, 4", TWICE),
        "loses the first key": (0, r"not done after \d+ clocks: got \[29\]", loses(0)),
    },
    # DS18B20 data sheet. A clock is 1 us.
    "sockit_owm_freecores": {
        "none": (0, None, {}),
        "a reset pulse of 400 us": (0, r"ow\.low|no presence|not done after", {"extra": OWM_PULSE, "uio_oe": "{7'd0, o_uio_oe[0] && !(pulse && was && age >= 400)}"}),
        "a 0 is low for 30 us": (0, r"ow\.(write|start)|assert", {"extra": OWM_PULSE, "uio_oe": "{7'd0, o_uio_oe[0] && !(!pulse && !one && was && age >= 30)}"}),
        "a 1 is low for 25 us": (0, r"ow\.(write|start)|assert", {"extra": OWM_PULSE, "uio_oe": "{7'd0, o_uio_oe[0] || !pulse && one && age < 25}"}),
        # A bit is there from the moment the controller lets go of the line until 15 us after the start of the slot. By its source the core lets go after
        # 5 us and reads after 15. A wire that comes to it later shows it an older level, so it reads too early then, or, with 7 us, in good time.
        "none, takes the level 8 us after the start of a slot": (0, None, {
            "extra": "reg [6:0] way = -1; always @(posedge clk) way <= {way[5:0], uio_in[0]};", "c_uio_in": "{uio_in[7:1], way[6]}"}),
        "takes the level 15 us before the start of a slot": (0, r"assert b'\\xff\\xff", {
            "extra": "reg [29:0] way = -1; always @(posedge clk) way <= {way[28:0], uio_in[0]};", "c_uio_in": "{uio_in[7:1], way[29]}"}),
        "takes the level while it still pulls the line low": (0, r"assert b'\\x00\\x00", {
            "extra": "reg [9:0] way = -1; always @(posedge clk) way <= {way[8:0], uio_in[0]};", "c_uio_in": "{uio_in[7:1], way[9]}"}),
        "takes the level 18 us after the start of a slot": (0, r"assert b'\\xff\\xff", {
            "extra": OWM_PULSE + "\nreg late = 1; always @(posedge clk) if (age == 17) late <= uio_in[0];", "out_data": "{o_out_data[7:1], pulse ? o_out_data[0] : late}"}),
        "tells of a presence pulse although nobody is there": (0, r"although nobody is there", {"extra": OWM_PULSE, "out_data": "{o_out_data[7:1], o_out_data[0] && !pulse}"}),
        "drives the wire to 1": (0, r"two drivers on dq", {"uio_oe": "8'h01", "uio_out": "{7'd0, ~o_uio_oe[0]}"}),
        "tells every bit the other way round": (0, r"no presence|assert", {"out_data": "o_out_data ^ 8'd1"}),
        "loses the reply of the twentieth command": (0, r"not done after", loses(19)),
        "gives each reply twice": (0, r"assert|no presence|ow\.\w+", TWICE),
    },
    # IHI 0031, chapter B4. SWCLK is a pin here.
    "swdcap_disdi": {
        "none": (0, None, {}),
        "SWDIO one clock late": (0, r"not done after|assert|swd\.\w+", {"extra": "reg late = 0; always @(posedge ui_in[0]) late <= o_uio_out[0];", "uio_out": "{7'd0, late}"}),
        "works on the other edge of SWCLK": (0, r"not done after|assert|swd\.\w+", {"c_ui_in": "{ui_in[4:1], ~ui_in[0]}"}),
        "drives SWDIO all the time": (0, r"two drivers on swdio", {"uio_oe": "8'h01"}),
        "one wrong bit in the data of a read": (0, r"not done after|swd\.read_parity|assert", {
            "extra": "reg [5:0] m = 0; always @(posedge ui_in[0]) m <= !o_uio_oe[0] ? 0 : m == 63 ? 63 : m + 1;", "uio_out": "{7'd0, o_uio_out[0] ^ (m == 10)}"}),
        "answers a request with a wrong parity": (0, r"a request with a wrong parity has the answer", {
            "extra": SWD_BITS.replace("posedge clk", "posedge ui_in[0]"), "c_uio_in": "{uio_in[7:1], n == 5 && ones < 5 ? even : uio_in[0]}"}),
        "accepts data with a wrong parity": (0, r"a write with a wrong parity is carried out", {
            "extra": SWD_BITS.replace("posedge clk", "posedge ui_in[0]"), "c_uio_in": "{uio_in[7:1], n == 45 && !reading ? even : uio_in[0]}"}),
        "its eight inputs the other way round": (0, r"assert", {"c_in_data": TURNED.replace("%s", "in_data")}),
        "its six outputs the other way round": (0, r"assert", {"uo_out": "{o_uo_out[0], o_uo_out[1], o_uo_out[2], o_uo_out[3], o_uo_out[4], o_uo_out[5]}"}),
    },
}

# Follows the bus of an I2C controller. bit_ is the bit that is on the wire: 1 to 8, 9 is the acknowledge, 0 comes before the first one of a message.
I2C_BUS = """
reg scl = 1, sda = 1, reads = 0;        // both wires one clock ago, and the direction of this message
reg [3:0] bit_ = 0, whole = 0;          // whole bytes before this one
wire wire_scl = uio_in[0], wire_sda = uio_in[1];
always @(posedge clk) begin
    scl <= wire_scl;
    sda <= wire_sda;
    if (scl && wire_scl && sda && !wire_sda) begin bit_ <= 0; whole <= 0; reads <= 0; end
    else if (scl && !wire_scl) begin
        bit_ <= bit_ == 9 ? 1 : bit_ + 1;
        if (bit_ == 9) whole <= whole + 1;
        if (bit_ == 8 && whole == 0) reads <= sda;
    end
end"""

# The core as it is fails only in the last part of its bench, after a byte that nobody acknowledges. So a fault that shows before that is seen for itself.
_refused = fails("i2c_master_chance189")
FAULTS["i2c_master_chance189"] = {
    "the core as it is: after a refusal it leaves the bus in the ninth clock": (0, _refused, {}),
    "the core as it is, behind the link": (0, _refused, {"link": 16}),
    **{f"the core as it is, on a sheet whose pass begins {part} of a virtual clock after the edge": (0, _refused, {"sheet": LATE_SHEET.replace("PART", part)})
       for part in ("0.1", "0.6", "0.9")},
    "takes every byte for acknowledged": (0, r"came back: .*need \[1, 1, 53, 200, 0\]", {
        "extra": I2C_BUS, "c_uio_in": "{uio_in[7:2], uio_in[1] && !(bit_ == 9 && !(reads && whole != 0)), uio_in[0]}"}),
    "does not acknowledge the first byte that it reads": (0, r"came back: \[0, 200, 255", {
        "extra": I2C_BUS, "uio_oe": "o_uio_oe & ~{6'd0, bit_ == 9 && reads && whole == 1, 1'b0}"}),
    "acknowledges the last byte that it reads": (0, r"i2c\.read_end", {
        "extra": I2C_BUS, "uio_oe": "o_uio_oe | {6'd0, bit_ == 9 && reads && whole == 2, 1'b0}"}),
    # The target takes the message after for more data, one bit late, and lets go where the core looks for the acknowledge.
    "leaves out the STOP": (0, r"not done after .* got \[0, 1, 0, 1\]", {
        "extra": I2C_BUS, "uio_oe": "o_uio_oe | {6'd0, scl && wire_scl && !sda, 1'b0}"}),
    "drives SDA to 1": (0, r"two drivers on sda", {"uio_oe": "o_uio_oe | 8'h02", "uio_out": "{o_uio_out[7:2], ~o_uio_oe[1], o_uio_out[0]}"}),
    # From SDA to SCL it is 54 clocks of the core at a START, 108 of the shell. With SDA 107 later one is left, 2.5 us. Data and STOP have room for that.
    "holds a START for 2.5 us": (0, r"i2c\.tHD_STA", {
        "extra": "reg [106:0] way = 0; always @(posedge clk) way <= {way[105:0], o_uio_oe[1]};", "uio_oe": "{o_uio_oe[7:2], way[106], o_uio_oe[0]}"}),
    # SDA moves 8 clocks after SCL has fallen. With SCL 10 later it moves before that, which is a START or a STOP, and no address gets an acknowledge.
    "moves SDA before SCL falls": (0, r"not done after .* got \[1, 1, 1, 1\]", {
        "extra": "reg [9:0] way = 0; always @(posedge clk) way <= {way[8:0], o_uio_oe[0]};", "uio_oe": "{o_uio_oe[7:1], way[9]}"}),
    # It takes the last bit of a byte for the acknowledge, and each of the four messages has a byte that ends with a 1.
    "sees SDA a whole bit late": (0, r"not done after .* got \[1, 1, 1, 1\]", {
        "extra": "reg [499:0] way = -1; always @(posedge clk) way <= {way[498:0], uio_in[1]};", "c_uio_in": "{uio_in[7:2], way[499], uio_in[0]}"}),
    "lowest bit first": (0, r"came back: \[0, 19, 242, 0", {"out_data": "{" + ", ".join(f"o_out_data[{n}]" for n in range(8)) + "}"}),
    "loses the first byte that it reads": (0, r"not done after", loses(1)),
    "gives each reply twice": (0, r"came back: \[0, 0, 200, 200", TWICE),
}

# The benches of line_sim.py once read the links in the last quarter of the virtual clock, after its falling edge. So they lost each byte that came in the second
# half, which no ordinary simulator showed. Two benches got not one byte from the chip.
for _name in ("mdio_master_alexforencich", "tm1637_alangarf", "ir_remote_matthewpoh", "diff_manchester_encoder_alxlcv", "diff_manchester_decoder_alxlcv",
              "spdif_rx_benpayne", "servo_pwm_ch_ghlhub", "quad_decoder_swaathir", "can_level_bit_wangxuan"):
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
        (folder / "core.v").write_text((run.HERE / change["core"]).read_text().replace("NAME_inside", f"{name}_inside") if change.get("core") else text)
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
