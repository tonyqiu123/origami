"""MDIO: decoder and checker for the management interface of an Ethernet transceiver, two wires.

Sources
  802.3  IEEE 802.3, clause 22: 22.2.4.5 is the frame, 22.3.4 the times of MDIO
  LAN    Microchip (SMSC) LAN8720A data sheet, revision 1.4: section 3.5 draws the same frames, table 5.12 has the same times. The numbers
         below were taken from there.

The controller sends its bits around the rising edge of MDC, a transceiver changes MDIO after the rising edge. A bit is the level just
before the rising edge. Between two frames nobody drives MDIO and a pull-up holds it at 1.
"""
from bisect import bisect_right
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_msb

HIGH, LOW, PERIOD, SETUP, HOLD, VALID = 160, 160, 400, 10, 10, 300      # ns, LAN table 5.12

RULES = {
    "mdio.high": "MDC is high for at least 160 ns. LAN table 5.12, tclkh",
    "mdio.low": "MDC is low for at least 160 ns. LAN table 5.12, tclkl",
    "mdio.period": "MDC has a period of at least 400 ns. LAN table 5.12, tclkp",
    "mdio.setup": "A bit from the controller is steady 10 ns before MDC rises. 802.3 22.3.4, LAN table 5.12, tsu",
    "mdio.hold": "A bit from the controller holds 10 ns after MDC rises. 802.3 22.3.4, LAN table 5.12, tihold",
    "mdio.valid": "A bit from the transceiver is out 300 ns after MDC rises. 802.3 22.3.4, LAN table 5.12, tval",
    "mdio.preamble": "A frame begins with 32 ones. 802.3 22.2.4.5.2, LAN figures 3.5 and 3.6",
    "mdio.start": "The start of frame is 01. 802.3 22.2.4.5.3, LAN figures 3.5 and 3.6",
    "mdio.op": "The operation is 10 for a read or 01 for a write. 802.3 22.2.4.5.4",
    "mdio.turnaround": "The turnaround of a write is 10. 802.3 22.2.4.5.7",
    "mdio.answer": "A transceiver answers a read with 0 in the second bit of the turnaround. 802.3 22.2.4.5.7",
    "mdio.release": "The controller does not drive MDIO from the turnaround to the last bit of a read. 802.3 22.2.4.5.7 (given with drive)",
    "mdio.cut": "The trace ends after a whole frame.",
}


class Frame(NamedTuple):
    time: float         # the rising edge that takes the first bit of the start
    read: bool
    phy: int
    register: int
    data: int
    answered: bool      # True for a write


@dataclass
class MdioReport(Report):
    frames: list = field(default_factory=list)


def check(trace, mdc="mdc", mdio="mdio", drive=None, preamble=32, tolerance_ns=1.0):
    """`drive` names a signal that is 1 while the controller drives MDIO. `preamble` is the number of ones that the transceiver needs: many
    can do with 1 (802.3 22.2.4.5.2, preamble suppression)."""
    out = MdioReport()
    clock, data, driver = trace.wave(mdc), trace.wave(mdio), trace.wave(drive) if drive else None
    edges = list(clock.edges())
    for (start, level), (end, _) in zip(edges, edges[1:]):
        rule, least = ("mdio.high", HIGH) if level else ("mdio.low", LOW)
        if end - start < least - tolerance_ns:
            out.flag(start, rule, f"{end - start:.0f} ns, need {least}")
    for value in (0, 1):
        same = [t for t, level in edges if level == value]
        for start, end in zip(same, same[1:]):
            if end - start < PERIOD - tolerance_ns and not (value and out.rules & {"mdio.period"}):
                out.flag(start, "mdio.period", f"{end - start:.0f} ns between two {'rising' if value else 'falling'} edges, need {PERIOD}")

    rises = [t for t, level in edges if level]
    ones, frame, start, given = 0, [], None, set()      # given: the rising edges that take a bit of the transceiver
    for n, t in enumerate(rises):
        bit = data.before(t)
        if not frame and bit:
            ones += 1
            continue
        if not frame:
            start = t
            if ones < preamble:
                out.flag(t, "mdio.preamble", f"{ones} ones before the start, need {preamble}")
        frame.append(bit)
        reads = frame[2:4] == [1, 0]
        if len(frame) == 2 and not bit:
            out.flag(start, "mdio.start", "the start of frame is 00")
        if len(frame) == 4 and frame[2] == frame[3]:
            out.flag(t, "mdio.op", f"the operation is {frame[2]}{frame[3]}")
        if len(frame) == 16:
            if reads and bit:
                out.flag(t, "mdio.answer", "no transceiver answers")
            elif not reads and frame[14:] != [1, 0]:
                out.flag(t, "mdio.turnaround", f"the turnaround is {frame[14]}{frame[15]}")
        if reads and len(frame) > 15:
            given.add(n)
        if len(frame) == 32:
            out.frames.append(Frame(start, reads, from_msb(frame[4:9]), from_msb(frame[9:14]), from_msb(frame[16:]), not (reads and frame[15])))
            if driver and reads:
                begin = rises[n - 17]
                held = [begin] if driver.at(begin) else [time for time, _ in driver.edges(begin, t, value=1)]
                if held:
                    out.flag(held[0], "mdio.release", "the controller drives MDIO while it reads")
            ones, frame = 0, []
    if frame:
        out.flag(trace.end, "mdio.cut", f"the trace ends after {len(frame)} of 32 bits")

    for time, _ in data.edges():
        n = bisect_right(rises, time) - 1               # the last rising edge, also one at the same instant
        after = time - rises[n] if n >= 0 else None
        if n in given or n + 1 in given:                # the bits of the transceiver, and its end
            if after > VALID + tolerance_ns:
                out.flag(time, "mdio.valid", f"MDIO changes {after:.0f} ns after MDC rose, need at most {VALID}")
            continue
        if after is not None and after < HOLD - tolerance_ns:
            out.flag(time, "mdio.hold", f"MDIO changes {after:.0f} ns after MDC rose, need {HOLD}")
        if n + 1 < len(rises) and rises[n + 1] - time < SETUP - tolerance_ns:
            out.flag(time, "mdio.setup", f"MDIO changes {rises[n + 1] - time:.0f} ns before MDC rises, need {SETUP}")
    return out.sort()
