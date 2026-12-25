"""JTAG: decoder and checker for the test access port of one device.

Source: Texas Instruments, IEEE Std 1149.1 (JTAG) Testability Primer, SSYA002C, chapter 3. The text of IEEE 1149.1 itself is not
free. Times are not in the primer, they belong to the data sheet of each device: give them as arguments.
"""
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_lsb

# state: (next state with TMS 0, next state with TMS 1). Primer, figure 3-3.
STATES = {
    "Test-Logic-Reset": ("Run-Test/Idle", "Test-Logic-Reset"),
    "Run-Test/Idle": ("Run-Test/Idle", "Select-DR-Scan"),
    "Select-DR-Scan": ("Capture-DR", "Select-IR-Scan"),
    "Capture-DR": ("Shift-DR", "Exit1-DR"),
    "Shift-DR": ("Shift-DR", "Exit1-DR"),
    "Exit1-DR": ("Pause-DR", "Update-DR"),
    "Pause-DR": ("Pause-DR", "Exit2-DR"),
    "Exit2-DR": ("Shift-DR", "Update-DR"),
    "Update-DR": ("Run-Test/Idle", "Select-DR-Scan"),
    "Select-IR-Scan": ("Capture-IR", "Test-Logic-Reset"),
    "Capture-IR": ("Shift-IR", "Exit1-IR"),
    "Shift-IR": ("Shift-IR", "Exit1-IR"),
    "Exit1-IR": ("Pause-IR", "Update-IR"),
    "Pause-IR": ("Pause-IR", "Exit2-IR"),
    "Exit2-IR": ("Shift-IR", "Update-IR"),
    "Update-IR": ("Run-Test/Idle", "Select-DR-Scan"),
}

RULES = {
    "jtag.reset": "The port is brought to Test-Logic-Reset first, by five clocks with TMS 1 or by TRST. "
                  "Test Access Port and Operation",
    "jtag.setup": "TMS, TDI and TDO are stable before the rising edge of TCK, which samples them. Test Access Port and Operation",
    "jtag.hold": "TMS and TDI are stable after the rising edge of TCK. Test Access Port and Operation",
    "jtag.tdo": "TDO changes only after the falling edge of TCK. Test Access Port and Operation",
    "jtag.clock": "TCK is high and low for as long as the device needs (given with min_half_ns)",
    "jtag.ir_length": "A scan of the instruction register has as many bits as the register, or more. Instruction Register",
    "jtag.capture": "The first two bits out of the instruction register are 1 and 0. Instruction Register",
    "jtag.through": "After the bits of the register, TDO repeats TDI. Instruction Register, figures 3-4 and 3-5",
    "jtag.bypass": "With an instruction of all ones there is one register bit between TDI and TDO. "
                   "Bypass Register, BYPASS Instruction",
    "jtag.idcode": "The identification register has 32 bits and starts with a 1. Device Identification Register, figure 3-8",
    "jtag.wrong_id": "The identification register has the expected value (given with idcode)",
    "jtag.cut": "The trace does not end inside a scan.",
}


UNKNOWN = -1


class Scan(NamedTuple):
    time: float             # the first bit
    kind: str               # "ir" or "dr"
    instruction: int        # the instruction in force during the scan, None after a reset, UNKNOWN after a scan that was too short
    tdi: tuple              # bits, first one first
    tdo: tuple


@dataclass
class JtagReport(Report):
    scans: list = field(default_factory=list)
    resets: list = field(default_factory=list)      # times at which Test-Logic-Reset was entered
    idcode: int = None


def check(trace, ir_length, tck="tck", tms="tms", tdi="tdi", tdo="tdo", trst=None, idcode=None, idcode_instruction=None,
          setup_ns=1.0, hold_ns=1.0, min_half_ns=0.0):
    out = JtagReport()
    clock = trace.wave(tck)
    lines = {name: trace.wave(name) for name in (tms, tdi, tdo)}
    edges = list(clock.edges())
    for (start, level), (end, _) in zip(edges, edges[1:]):
        if end - start < min_half_ns:
            out.flag(start, "jtag.clock", f"TCK is {level} for {end - start:.1f} ns, need {min_half_ns}")
    for time, _ in lines[tdo].edges():
        if clock.at(time):
            out.flag(time, "jtag.tdo", "TDO changes while TCK is high")

    ones = 0
    state = None                    # unknown until the first reset
    ir = None                       # None: as after a reset, UNKNOWN: after a scan that did not fill the register
    scan = None
    resets = [] if trst is None else [t for t, _ in trace.wave(trst).edges(value=0)]
    if trst is not None and trace.wave(trst).values[0] == 0:
        resets.insert(0, trace.wave(trst).times[0])

    def enter_reset(time):
        nonlocal state, ir, scan
        if state != "Test-Logic-Reset":
            out.resets.append(time)
        state, ir, scan = "Test-Logic-Reset", None, None

    for rise in (t for t, v in edges if v == 1):
        while resets and resets[0] <= rise:
            enter_reset(resets.pop(0))
        for name, wave in lines.items():
            last = wave.last_edge(rise)
            if last is not None and rise - last < setup_ns:
                out.flag(rise, "jtag.setup", f"{name} changes {rise - last:.1f} ns before the rising edge, need {setup_ns}")
            following = wave.next_edge(rise)
            if name != tdo and following is not None and following - rise < hold_ns:
                out.flag(rise, "jtag.hold", f"{name} changes {following - rise:.1f} ns after the rising edge, need {hold_ns}")
        mode, din, dout = (lines[name].before(rise) for name in (tms, tdi, tdo))
        if trst is not None and trace.wave(trst).before(rise) == 0:
            continue
        ones = ones + 1 if mode else 0
        if state is None:
            if ones == 5:
                enter_reset(rise)
            elif not mode and "jtag.reset" not in out.rules:
                out.flag(rise, "jtag.reset", "TCK runs with TMS 0 before the port was reset")
            continue
        if state.startswith("Shift"):
            if scan is None:
                scan = (rise, state[-2:].lower(), [], [])
            scan[2].append(din)
            scan[3].append(dout)
        following = STATES[state][mode]
        if following == "Update-IR" and scan is None:
            ir = UNKNOWN                    # what Capture-IR loaded, and only its two lowest bits are fixed
        if following.startswith("Update") and scan is not None:
            time, kind, bits_in, bits_out = scan
            done = Scan(time, kind, ir, tuple(bits_in), tuple(bits_out))
            out.scans.append(done)
            if kind == "ir":
                _instruction(out, done, ir_length)
                ir = from_lsb(done.tdi[-ir_length:]) if len(done.tdi) >= ir_length else UNKNOWN
            else:
                _data(out, done, ir_length, idcode, idcode_instruction)
            scan = None
        if following == "Test-Logic-Reset":
            enter_reset(rise)
        state = following
    if scan is not None:
        out.flag(trace.end, "jtag.cut", f"the trace ends in {state}")
    return out.sort()


def _instruction(out, scan, length):
    if len(scan.tdi) < length:
        out.flag(scan.time, "jtag.ir_length", f"{len(scan.tdi)} bits for an instruction register of {length}")
    if scan.tdo[:2] != (1, 0)[:len(scan.tdo)]:
        out.flag(scan.time, "jtag.capture", f"the instruction register starts with {scan.tdo[:2]}")
    if scan.tdo[length:] != scan.tdi[:-length]:
        out.flag(scan.time, "jtag.through", f"TDO does not repeat TDI after {length} bits")


def _data(out, scan, ir_length, idcode, idcode_instruction):
    if scan.instruction == (1 << ir_length) - 1 or (scan.instruction is None and scan.tdo[0] == 0):
        if scan.tdo != (0, *scan.tdi[:-1]):
            out.flag(scan.time, "jtag.bypass", "TDO is not TDI one clock later, after a 0")
    elif scan.instruction is None or scan.instruction == idcode_instruction:
        if scan.tdo[0] != 1:
            out.flag(scan.time, "jtag.idcode", "the first bit is 0")
        elif len(scan.tdo) >= 32:
            out.idcode = from_lsb(scan.tdo[:32])
            if scan.tdo[32:] != scan.tdi[:-32]:
                out.flag(scan.time, "jtag.idcode", "TDO does not repeat TDI after 32 bits")
            if idcode is not None and out.idcode != idcode:
                out.flag(scan.time, "jtag.wrong_id", f"{out.idcode:08x}, need {idcode:08x}")
