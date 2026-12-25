#!/usr/bin/env python3
"""Show that the benches of our own cores reject wrong cores.

    planted.py CORE [FAULT ...]     same needs as run.py

The core is put into a wrapper that has its name and its ports and changes one thing on the way in or out. Every fault must make the
bench fail, and for the reason that is written beside it. The wrapper without a fault must pass. The files of the core stay as they are.
Prints one line for each and ends with 1 if a fault gets through.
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

# Follows the bits of SWD, to put right what the host sent wrong. n is the number of the bit that comes next: 0 waits for a start bit,
# 5 is the parity of a request, 45 the parity of the data of a write.
# Five ones may be the start of a line reset, which must stay whole, so a request that begins with them is left as it is.
SWD_BITS = """
reg swclk = 0, reading = 0, even = 0;
reg [5:0] n = 0, row = 0;       // n: which bit of a transaction comes next. row: 1s in a row, 50 are a line reset
reg [3:0] ones = 0;             // 1s in a row since the start bit. A request has at most 5, then its stop bit is 0
wire dio = uio_in[0];
always @(posedge clk) begin
    swclk <= ui_in[0];
    if (ui_in[0] && !swclk) begin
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
    end
end"""

# core: {fault: (which variant, what must be in the message of the bench, what is changed)}
FAULTS = {
    "i2c_controller": {
        "none": (0, None, {}),
        "none, FAST 0": (1, None, {}),
        "does not wait for a clock that is held low": (0, r"reply \d+ is", {"c_uio_in": "{uio_in[7:1], ~o_uio_oe[0]}"}),
        "says that every byte was acknowledged": (0, r"reply 21 is 0x0, need 0x1", {"extra": COMMANDS, "out_data": "reading ? o_out_data : 8'd0"}),
        "acknowledges the last byte that it reads": (0, r"reply 14 is", {"extra": COMMANDS, "c_in_data": "command ? in_data & 8'hF7 : in_data"}),
        "leaves out the repeated START": (0, r"reply 9 is", {"extra": COMMANDS, "c_in_data": "command && open ? in_data & 8'hFE : in_data"}),
        "leaves out the STOP": (0, r"reply 9 is", {"extra": COMMANDS, "c_in_data": "command ? in_data & 8'hFB : in_data"}),
        "drives SDA to 1": (0, r"two drivers on sda", {"uio_oe": "o_uio_oe | 8'h02", "uio_out": "{o_uio_out[7:2], ~o_uio_oe[1], o_uio_out[0]}"}),
        # One clock late passes, also with the latest data that table 10 allows: the core reads SDA later than it has to.
        "sees SDA half a bit late": (0, r"reply \d+ is", {"extra": "reg [3:0] late = 15; always @(posedge clk) late <= {late[2:0], uio_in[1]};",
                                             "c_uio_in": "{uio_in[7:2], late[3], uio_in[0]}"}),
        "is too slow": (0, r"slower than the speed", {"parameters": "FAST = 0"}),
        "is too fast": (1, r"i2c\.fSCL", {"parameters": "FAST = 1"}),
        "offers a reply for one clock only": (0, r"the reply does not wait", {"extra": "reg was = 0; always @(posedge clk) was <= o_out_valid;",
                                                      "out_valid": "o_out_valid && !was", "c_out_ready": "1'b1"}),
    },
    "spi_target": {
        "none": (0, None, {}),
        "none, MODE 3": (3, None, {}),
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
        "takes bytes that no scan asked for": (0, r"used up without Capture-DR", {"in_ready": "1'b1"}),
        "puts each byte out twice": (0, r"\[60, 60", {"extra": "reg again = 0; always @(posedge clk) again <= o_out_valid && !again;",
                                             "out_valid": "o_out_valid || again"}),
        "highest bit of the data first": (0, r"\[60, 1\]", {"out_data": "{" + ", ".join(f"o_out_data[{n}]" for n in range(8)) + "}"}),
    },
    "swd_target": {
        "none": (0, None, {}),
        "has another DPIDR": (0, r"read of DP 0x0: got 001 0xbc11003", {"parameters": "DPIDR = 32'h0BC11003"}),
        "answers a request with a wrong parity": (0, r"step 1, read of AP 0x4: got 001", {"extra": SWD_BITS, "c_uio_in": "{uio_in[7:1], n == 5 && ones < 5 ? even : uio_in[0]}"}),
        "accepts data with a wrong parity": (0, r"read of DP 0x4: got 001 0x40, need 001 0xc0", {"extra": SWD_BITS, "c_uio_in": "{uio_in[7:1], n == 45 && !reading ? even : uio_in[0]}"}),
        # One clock late passes: a bit goes out behind one rising edge and is read at the next, 2.5 clocks later.
        "SWDIO two clocks late": (0, r"read of DP 0x0: got 001", {"extra": "reg [1:0] late = 0; always @(posedge clk) late <= {late[0], o_uio_out[0]};",
                                          "uio_out": "{7'd0, late[1]}"}),
        "holds SWDIO into the turnaround": (0, r"SWDIO is driven by the target at clock", {"extra": "reg [2:0] on = 0; always @(posedge clk) on <= {on[1:0], o_uio_oe[0]};",
                                                    "uio_oe": "{7'd0, o_uio_oe[0] || on != 0}"}),
        "takes a byte for each request": (0, r"read of DP 0xc: got 001 0x0, need 001 0x800000a5", {"in_ready": "1'b1"}),
        "puts each byte out twice": (0, r"\[79, 79", {"extra": "reg again = 0; always @(posedge clk) again <= o_out_valid && !again;",
                                             "out_valid": "o_out_valid || again"}),
    },
}


def wrapper(name, change, parameters):
    """The Verilog of the wrapper. The core itself is called NAME_inside."""
    names = list(parameters)        # a fault may set a parameter that the variant leaves at its default
    inner = change.get("parameters") or ", ".join(f"{n} = {n}" for n in names)
    inner = ", ".join(f".{a.strip()}({b.strip()})" for a, b in (pair.split("=") for pair in inner.split(",") if "=" in pair))
    lines = [f"module {name}" + (" #(parameter " + ", ".join(f"{n} = 0" for n in names) + ")" if names else "") + f" (\n    {PORTS}\n);"]
    lines += [f"wire [{width - 1}:0] c_{p};" for p, width in INTO.items()] + [f"wire [{width - 1}:0] o_{p};" for p, width in OUT.items()]
    lines += [change.get("extra", "")]
    lines += [f"assign c_{p} = {change.get('c_' + p, p)};" for p in INTO] + [f"assign {p} = {change.get(p, 'o_' + p)};" for p in OUT]
    links = ", ".join([".clk(clk)", ".rst(rst)", *(f".{p}(c_{p})" for p in INTO), *(f".{p}(o_{p})" for p in OUT)])
    lines += [f"{name}_inside{' #(' + inner + ')' if inner else ''} core ({links});", "endmodule", ""]
    return "\n".join(lines)


def main():
    core = next(c for c in fetch.load_own() if c["name"] == sys.argv[1])
    name, bad = core["name"], 0
    text, count = re.subn(rf"\bmodule\s+{name}\b", f"module {name}_inside", (fetch.HERE / core["shell"]).read_text())
    assert count == 1, "one module with the name of the core"
    for fault, (variant, reason, change) in FAULTS[name].items():
        if sys.argv[2:] and fault not in sys.argv[2:]:
            continue
        parameters = core["variants"][variant]
        folder = fetch.BUILD / "sim" / "planted" / "_".join([name, *re.findall(r"\w+", fault)])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "core.v").write_text(text)
        (folder / "wrapper.v").write_text(wrapper(name, change, parameters))
        passed, why = run.judge(core, {"VARIANT": str(variant)}, parameters, folder / "build", [folder / "wrapper.v", folder / "core.v"])
        good = passed if reason is None else not passed and "Error" in why.split(":")[0] and re.search(reason, why) is not None
        bad += not good
        print(f"{'ok   ' if good else 'WRONG'} {name}, {fault}: {'passes' if passed else 'rejected'}{'' if passed else ', ' + ' '.join(why.split())[:300]}",
              flush=True)
    return int(bad > 0)


if __name__ == "__main__":
    os.environ.setdefault("COCOTB_ANSI_OUTPUT", "0")
    sys.exit(main())
