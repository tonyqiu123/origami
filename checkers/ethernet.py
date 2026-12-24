"""10BASE-T: decoder and checker for the transmit pair of a station, as two logic outputs.

The pair is positive while only `plus` is 1, negative while only `minus` is 1, and silent (0 V between the wires) if both are equal.

Sources
  DIX    The Ethernet, Data Link Layer and Physical Layer Specifications, version 2.0, November 1982 (Digital, Intel, Xerox):
         frame, CRC, preamble, Manchester code, bit rate, spacing. IEEE 802.3 clauses 3, 4 and 7 took these over.
  UNH    University of New Hampshire InterOperability Laboratory, 10BASE-T Embedded MAU Test Suite, version 5.4, and its 10BASE-T MAU
         notes. They give the limits of IEEE 802.3 clause 14, whose text is not free to download.
  QPHY   Teledyne LeCroy, QPHY-ENET manual, which gives the numbers of the TP_IDL template, 802.3 figure 14-10.
Clause numbers that start with 14 are those of IEEE 802.3, taken from UNH and QPHY.

Voltages and wave shapes are outside this checker, they come from the parts between the pins and the cable.
"""
import zlib
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_lsb

BIT = 100.0                     # ns. DIX 7.5.1
RATE = 0.0001                   # DIX 7.5.1
JITTER = 20.0                   # ns, between edges up to 8.5 bits apart. UNH test 14.1.11, 802.3 14.3.1.2.3
IDLE_START = (250.0, 450.0)     # ns, 2.5 to 4.5 bit times. QPHY, 802.3 figure 14-10
UNDERSHOOT = 4500.0             # ns, the pair is silent 45 bit times after the start of TP_IDL. QPHY, 802.3 figure 14-10
PULSE = (60.0, 200.0)           # ns, 0.6 to 2.0 bit times. UNH test 14.2.4, 802.3 figure 14-12
SILENCE = (8e6, 24e6)           # ns, 16 ms +- 8 ms. UNH test 14.1.1, 802.3 14.2.1.1
SPACING = 9600.0                # ns. DIX 6.3.2.2
SIZE = (64, 1518)               # octets with addresses, type and CRC. DIX 6.2.5
PREAMBLE = [1, 0] * 31 + [1, 1]                                 # DIX 7.5.1.3

RULES = {
    "eth.code": "Every bit cell has an edge in its middle. DIX 7.5.1.1",
    "eth.jitter": "Edges that are up to 8.5 bit times apart are within 20 ns of the 50 ns grid. UNH 14.1.11, 802.3 14.3.1.2.3",
    "eth.rate": "10 Mbit/s within 0.01 %. DIX 7.5.1",
    "eth.preamble": "A frame starts with 64 bits 1010...1011. DIX 7.5.1.3",
    "eth.octets": "A frame has whole octets. DIX 6.2",
    "eth.size": "A frame has 64 to 1518 octets. DIX 6.2.5",
    "eth.crc": "The frame check sequence is right. DIX 6.2.4",
    "eth.source": "The source address is not a multicast address. DIX 6.2.1.2",
    "eth.idle_start": "After the last bit the pair is positive for 2.5 to 4.5 bit times, then silent. UNH 14.1.7, 802.3 figure 14-10",
    "eth.spacing": "At least 9.6 us of silence between frames. DIX 6.3.2.2",
    "eth.pulse": "A link test pulse is one positive pulse of 0.6 to 2 bit times. UNH 14.1.9 and 14.2.4, 802.3 figure 14-12",
    "eth.pulse_early": "A link test pulse comes at least 8 ms after the last frame or pulse. UNH 14.1.1, 802.3 14.2.1.1",
    "eth.pulse_late": "The pair is never silent for more than 24 ms. UNH 14.1.1, 802.3 14.2.1.1",
    "eth.cut": "The trace ends in silence, not inside a frame or pulse.",
}


class Frame(NamedTuple):
    time: float             # start of the preamble, ns
    end: float              # end of the last bit
    data: bytes             # from the destination address to the last data octet, without the check sequence
    good: bool


@dataclass
class EthernetReport(Report):
    frames: list = field(default_factory=list)
    pulses: list = field(default_factory=list)          # start of every link test pulse

    @property
    def data(self):
        return [f.data for f in self.frames if f.good]


def crc32(octets):
    """The frame check sequence of DIX 6.2.4 as the four octets that are sent. zlib computes the same code."""
    return zlib.crc32(octets).to_bytes(4, "little")


def pair_levels(trace, plus, minus):
    """[(start, end, level), ...] with level 1, 0 or -1."""
    waves = trace.wave(plus), trace.wave(minus)
    begin = max(w.times[0] for w in waves)
    marks = []
    for time in sorted({begin, *(t for w in waves for t in w.times if t > begin)}):
        level = waves[0].at(time) - waves[1].at(time)
        if not marks or marks[-1][1] != level:
            marks.append((time, level))
    ends = [m[0] for m in marks[1:]] + [trace.end]
    return [(start, end, level) for (start, level), end in zip(marks, ends)]


def check(trace, plus="tdp", minus="tdn", link=True, tolerance_ns=1.0):
    """Decode all frames and link pulses. link=False leaves out the two rules about the time between link pulses."""
    out = EthernetReport()
    levels = pair_levels(trace, plus, minus)
    slack = tolerance_ns
    active = frame_end = None           # when the pair went silent after the last pulse or frame, and after the last frame
    n = 0
    while n < len(levels):
        start, end, level = levels[n]
        if level == 0:
            since = start if active is None else active
            if link and end - since > SILENCE[1] + slack:
                out.flag(since + SILENCE[1], "eth.pulse_late", f"the pair is silent for {(end - since) / 1e6:.1f} ms")
            n += 1
            continue
        if n + 1 == len(levels):
            out.flag(start, "eth.cut", "the trace ends on a driven pair")
            break
        width, following = end - start, levels[n + 1]
        if level == 1 and (following[2] == 0 or following[1] - following[0] > 2 * BIT):
            # A pulse on its own. A long negative part after it is the undershoot that the templates allow.
            if not PULSE[0] - slack <= width <= PULSE[1] + slack:
                out.flag(start, "eth.pulse", f"a positive pulse of {width:.0f} ns")
            if link and active is not None and start - active < SILENCE[0] - slack:
                out.flag(start, "eth.pulse_early", f"a link pulse {(start - active) / 1e6:.2f} ms after the last activity")
            out.pulses.append(start)
            n = _quiet(out, levels, n + 1, "eth.pulse", end, slack)
            active = end
            continue
        if level == -1 and following[2] == 0:
            out.flag(start, "eth.pulse", f"a negative pulse of {width:.0f} ns")
            n, active = n + 1, end
            continue
        if frame_end is not None and start - frame_end < SPACING - slack:
            out.flag(start, "eth.spacing", f"a frame starts {start - frame_end:.0f} ns after the one before")
        n, frame_end = _frame(out, levels, n, slack)
        active = levels[n][0] if n < len(levels) else trace.end
    return out.sort()


def _quiet(out, levels, n, rule, since, slack):
    """Skip what may follow a positive end: nothing, or one negative part. Returns the index of the silence."""
    if n < len(levels) and levels[n][2] == -1:
        start, end, _ = levels[n]
        if end - since > UNDERSHOOT + slack:
            out.flag(start, rule, f"the pair is negative for {end - start:.0f} ns after a pulse")
        n += 1
        if n < len(levels) and levels[n][2] == 1:
            out.flag(levels[n][0], rule, "the pair gets positive again after a pulse")
    return n


def _frame(out, levels, n, slack):
    """Decode the frame that starts with levels[n]. Returns the index of the first level after it and the end of its last bit."""
    start = levels[n][0]
    edges = [(levels[n][0], levels[n][2])]      # (time, new level)
    bits = []
    if levels[n][1] - start < 0.75 * BIT:
        middle = start + BIT / 2
    else:                                       # a whole bit without an edge: the first half of the first bit is missing
        middle = start + BIT
        bits.append(int(levels[n][2] == 1))
    k = n + 1
    ok = True
    while True:
        # Look for the edge in the middle of the next cell, a quarter of a bit around its place.
        while k < len(levels) and levels[k][0] < middle - BIT / 4:
            edges.append((levels[k][0], levels[k][2]))
            if levels[k][2] == 0:
                break
            k += 1
        if k >= len(levels) or levels[k][2] == 0 or levels[k][0] > middle + BIT / 4:
            break
        edges.append((levels[k][0], levels[k][2]))
        bits.append(int(levels[k][2] == 1))
        middle = levels[k][0] + BIT
        k += 1
    last_bit_end = middle - BIT / 2
    if k >= len(levels):
        out.flag(start, "eth.cut", "the trace ends inside a frame")
        return k, last_bit_end

    # No edge in the middle: the frame is over, and the pair has to be in the positive start of TP_IDL.
    rise, fall, level = levels[k - 1]
    if level == 1 and (levels[k][2] == 0 or levels[k][1] - levels[k][0] > 2 * BIT or fall - rise > IDLE_START[0] - slack):
        if not IDLE_START[0] - slack <= fall - rise <= IDLE_START[1] + slack:
            out.flag(rise, "eth.idle_start", f"the pair is positive for {fall - rise:.0f} ns at the end of the frame")
        k = _quiet(out, levels, k, "eth.idle_start", rise, slack)
    elif levels[k][2] == 0:
        out.flag(rise, "eth.idle_start", "the frame ends on a negative pair")
    else:
        out.flag(middle, "eth.code", f"no edge in the middle of bit {len(bits)} of the frame")
        ok = False
        while k < len(levels) and levels[k][2] != 0:
            k += 1
    # The first bit is left out of the timing, UNH 14.1.11, and its first half may be missing.
    _timing(out, [e for e in edges if e[0] > start + 1.25 * BIT], slack)
    if ok:
        _contents(out, start, last_bit_end, bits)
    else:
        out.frames.append(Frame(start, last_bit_end, b"", False))
    return k, last_bit_end


def _timing(out, edges, slack):
    if len(edges) > 20:
        # A least squares line through the edges, numbered in half bits from the first.
        numbers = [0]
        for (before, _), (time, _) in zip(edges, edges[1:]):
            numbers.append(numbers[-1] + max(round((time - before) / (BIT / 2)), 1))
        m = len(edges)
        mean_t, mean_n = sum(t for t, _ in edges) / m, sum(numbers) / m
        half = sum((n - mean_n) * (t - mean_t) for n, (t, _) in zip(numbers, edges)) / sum((n - mean_n) ** 2 for n in numbers)
        error = half / (BIT / 2) - 1
        if abs(error) > RATE + (JITTER + slack) / (edges[-1][0] - edges[0][0]):
            out.flag(edges[0][0], "eth.rate", f"{10 / (1 + error):.4f} Mbit/s")
            return
    for i, (first, _) in enumerate(edges):
        for time, _ in edges[i + 1:i + 18]:
            distance = time - first
            if distance > 8.5 * BIT + JITTER:
                break
            error = distance - round(distance / (BIT / 2)) * BIT / 2
            if abs(error) > JITTER + slack:
                out.flag(time, "eth.jitter", f"edge {error:+.0f} ns off the grid, counted from {distance / BIT:.1f} bits before")
                return


def _contents(out, start, end, bits):
    if bits[:64] != PREAMBLE:
        text = "".join(map(str, bits[:64]))
        hint = ", the two wires may be swapped" if text.startswith("01010101") else ""
        out.flag(start, "eth.preamble", f"the frame starts with {text}{hint}")
        # Go on after the first 11, as a receiver does.
        ends = [i + 1 for i in range(1, len(bits)) if bits[i - 1:i + 1] == [1, 1]]
        if not ends:
            out.frames.append(Frame(start, end, b"", False))
            return
        bits = bits[ends[0]:]
    else:
        bits = bits[64:]
    good = True
    if len(bits) % 8:
        out.flag(end, "eth.octets", f"{len(bits) % 8} bits are left over after {len(bits) // 8} octets")
        good = False
    octets = bytes(from_lsb(bits[i:i + 8]) for i in range(0, len(bits) - 7, 8))      # low-order bit first. DIX 6.2
    if not SIZE[0] <= len(octets) <= SIZE[1]:
        out.flag(start, "eth.size", f"the frame has {len(octets)} octets")
        good = False
    if crc32(octets[:-4]) != octets[-4:]:
        out.flag(start, "eth.crc", f"check sequence {octets[-4:].hex()}, need {crc32(octets[:-4]).hex()}")
        good = False
    if len(octets) >= 12 and octets[6] & 1:
        out.flag(start, "eth.source", f"source address {octets[6:12].hex('-')}")
    out.frames.append(Frame(start, end, octets[:-4], good))
