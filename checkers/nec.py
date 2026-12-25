"""NEC code of infrared remote controls: decoder and checker for the wire to the light diode, 1 is light on.

Sources
  VIS    Vishay, Data formats for IR remote control, document 80071, revision 2.3, page 2 and figure 5
  REN    Renesas R01AN7636EJ0100, remote control signal transmission (NEC format), section 1.1.2 and figure 1-1
  RCV    Renesas R01AN5651EJ0101, remote control signal reception (NEC format), table 1-4: the widths that a real receiver takes
  SB     SB-Projects, NEC protocol: the low bit first, and the carrier duty of 1/4 or 1/3

None of them gives a tolerance for a transmitter. For the distances the limits of RCV are used. Two limits are assumptions:
  - A burst is right to 10 %.
  - The carrier is between 37 and 39 kHz. Receivers are made for 36, 38 and 40 kHz, so another part would fit better beyond that.
"""
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_lsb

MS, US = 1e6, 1e3
CARRIER = (37e3, 39e3)                  # Hz
DUTY = (0.25, 1 / 3)
BURST, LEADER = 0.5625 * MS, 9 * MS     # 21 or 22 pulses of the carrier, and 16 times as long
BURST_TOLERANCE = 0.1
# From the start of one burst to the start of the next, RCV table 1-4.
START, REPEAT, ZERO, ONE = (12.2 * MS, 15.8 * MS), (9.2 * MS, 12.1 * MS), (0.9 * MS, 1.3 * MS), (1.8 * MS, 2.6 * MS)
END = 19.6 * MS                         # a pattern has ended after this time without a burst
SLOT = (107 * MS, 111 * MS)             # 108 ms in VIS and REN, 110 ms in SB

RULES = {
    "nec.carrier": "The carrier has 38 kHz, 37 to 39 are taken. VIS page 2, REN 1.1.2",
    "nec.duty": "The light is on for 1/4 to 1/3 of the carrier period. SB modulation (recommended), VIS page 2, REN 1.1.2 (`duty` are other limits)",
    "nec.leader": "A frame starts with a burst of 9 ms and a pause of 4.5 ms, a repeat code with a pause of 2.25 ms. VIS page 2, REN 1.1.2, RCV table 1-4",
    "nec.burst": "The burst of a bit is 562 us long. VIS page 2, REN 1.1.2",
    "nec.bit": "From burst to burst a 0 takes 1.125 ms and a 1 takes 2.25 ms. VIS page 2, RCV table 1-4",
    "nec.count": "A frame has 32 bits and one more burst, a repeat code has one burst. REN 1.1.2, SB protocol",
    "nec.command": "The second command byte is the first one inverted. VIS page 2, REN 1.1.2",
    "nec.address": "The second address byte is the first one inverted. VIS page 2 (not with extended=True)",
    "nec.gap": "Nothing is sent for 19.6 ms after a frame. RCV table 1-4, pattern end",
    "nec.repeat": "A repeat code starts 108 or 110 ms after the start of the frame or the repeat code before it. VIS figure 5, REN figure 1-2, SB",
    "nec.cut": "The trace ends after a frame and its pause.",
}


class Frame(NamedTuple):
    time: float
    address: int            # 8 bits, or 16 with extended=True
    command: int
    repeats: int            # repeat codes that follow


@dataclass
class NecReport(Report):
    frames: list = field(default_factory=list)
    carrier: float = 0.0    # Hz
    duty: float = 0.0


def bursts(wave, end):
    """The bursts as (start, end, number of pulses). A burst is over when two periods of the carrier have no pulse."""
    out, rise = [], None
    for time, level in wave.edges():
        if level:
            rise = time
            if out and time - out[-1][1] < 2 * 1e9 / CARRIER[0]:
                out[-1][2] += 1
            else:
                out.append([time, time, 1])
        elif out:
            out[-1][1] = time
    return [tuple(b) for b in out]


def check(trace, wire="ir", extended=False, duty=DUTY, tolerance_ns=1.0):
    out = NecReport()
    wave = trace.wave(wire)
    if wave.values[0]:
        out.flag(wave.times[0], "nec.leader", "the light is on at the start of the trace")
    found = bursts(wave, trace.end)
    if not found:
        out.flag(trace.end, "nec.cut", "no burst")
        return out

    # The carrier: periods between rising edges inside the bursts, and the time with light in them. The carrier may run freely behind a mask, as in REN
    # 1.1.4 and figure 1-5. Then the first and the last pulse of a burst can be cut, so they do not count.
    rises, periods = [t for t, level in wave.edges() if level], []
    for start, stop, _ in found:
        inside_it = [start, *(t for t, _ in wave.edges(start, stop, value=1))]
        periods += [(a, b - a) for a, b in zip(inside_it[1:], inside_it[2:-1])]
    if periods:
        out.carrier = 1e9 * len(periods) / sum(p for _, p in periods)
        out.duty = sum(wave.next_edge(a, 0) - a for a, _ in periods) / sum(p for _, p in periods)
        if not CARRIER[0] <= out.carrier <= CARRIER[1]:
            out.flag(rises[0], "nec.carrier", f"{out.carrier / 1000:.2f} kHz")
        else:
            worst = max(periods, key=lambda p: abs(p[1] * out.carrier / 1e9 - 1))
            if abs(worst[1] * out.carrier / 1e9 - 1) > 0.1:
                out.flag(worst[0], "nec.carrier", f"one period of {worst[1] / US:.2f} us, the others have {1e6 / out.carrier:.2f}")
        if not duty[0] - 0.02 <= out.duty <= duty[1] + 0.02:
            out.flag(rises[0], "nec.duty", f"the light is on for {out.duty:.2f} of the time")
    else:
        out.flag(rises[0], "nec.carrier", "the bursts have no carrier")

    def right(length, need):
        return abs(length - need) <= BURST_TOLERANCE * need + tolerance_ns + 1e9 / CARRIER[0]       # the last pulse is short of a period

    def inside(length, limits):
        return limits[0] - tolerance_ns <= length <= limits[1] + tolerance_ns

    n, before = 0, None                 # before: the start of the last frame or repeat code
    while n < len(found):
        start, stop, _ = found[n]
        group = [found[n]]              # the bursts up to a pause that ends the pattern
        while n + 1 < len(found) and found[n + 1][0] - group[-1][0] < END - tolerance_ns:
            n += 1
            group.append(found[n])
        n += 1
        gaps = [b[0] - a[0] for a, b in zip(group, group[1:])]
        if not right(stop - start, LEADER):
            out.flag(start, "nec.leader", f"a burst of {(stop - start) / MS:.2f} ms at the start, need 9")
            continue
        for place, gap in enumerate(gaps):
            if place and right(group[place + 1][1] - group[place + 1][0], LEADER):       # another frame begins too soon
                out.flag(group[place][1], "nec.gap", f"a new burst {gap / MS:.1f} ms after the last one, need {END / MS:.1f}")
                n -= len(group) - place - 1
                group, gaps = group[:place + 1], gaps[:place]
                break
        repeat = bool(gaps) and inside(gaps[0], REPEAT) and len(gaps) == 1
        if gaps and not repeat and not inside(gaps[0], START):
            out.flag(start, "nec.leader", f"{gaps[0] / MS:.2f} ms from the leader to the first bit, need 13.5")
        for a, b, _ in group[1:]:
            if not right(b - a, BURST):
                out.flag(a, "nec.burst", f"{(b - a) / US:.0f} us")
        if n >= len(found) and trace.end - group[-1][0] < END - tolerance_ns:
            out.flag(trace.end, "nec.cut", f"the trace ends {(trace.end - group[-1][1]) / MS:.1f} ms after a burst")
        if repeat:
            if before is None:
                out.flag(start, "nec.repeat", "a repeat code before any frame")
            elif not inside(start - before, SLOT):
                out.flag(start, "nec.repeat", f"a repeat code {(start - before) / MS:.1f} ms after the start before it")
            if out.frames:
                out.frames[-1] = out.frames[-1]._replace(repeats=out.frames[-1].repeats + 1)
            before = start
            continue
        before = start
        bits = []
        for place, gap in enumerate(gaps[1:], 1):
            if not inside(gap, ZERO) and not inside(gap, ONE):
                out.flag(group[place][0], "nec.bit", f"{gap / MS:.3f} ms from burst to burst")
            bits.append(int(gap > (ZERO[1] + ONE[0]) / 2))
        if len(bits) != 32:
            out.flag(start, "nec.count", f"{len(bits)} bits")
            continue
        address, inverse, command, check_byte = (from_lsb(bits[i:i + 8]) for i in range(0, 32, 8))
        if command ^ check_byte != 0xFF:
            out.flag(start, "nec.command", f"{command:02X}H and then {check_byte:02X}H")
        if not extended and address ^ inverse != 0xFF:
            out.flag(start, "nec.address", f"{address:02X}H and then {inverse:02X}H")
        out.frames.append(Frame(start, address | inverse << 8 if extended else address, command, 0))
    return out.sort()
