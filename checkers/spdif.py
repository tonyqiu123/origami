"""S/PDIF: decoder and checker for the wire of the digital audio interface.

Source: EBU Tech 3250-E, specification of the digital audio interface, 3rd edition, 2004. The frames, the code and the preambles are the
same in the consumer form, S/PDIF or IEC 60958-3. UI is half of a bit, the shortest time between two transitions: 1/128 of a frame.

The jitter limit of the EBU is meant behind a high pass filter of 700 Hz (6.2.5.1). Here the place of a transition is measured from an even
clock through the transitions of its sub-frame, which also leaves slow changes out.
"""
from dataclasses import dataclass, field
from statistics import median
from typing import NamedTuple

from .trace import Report, from_lsb, straight_line

JITTER = 0.025              # UI, 6.2.5.1
UI_PER_FRAME = 128
BLOCK = 192                 # frames, 2.1.11
PREAMBLES = {(3, 3, 1, 1): "X", (3, 2, 1, 2): "Y", (3, 1, 1, 3): "Z"}       # the times between transitions in UI, 2.4

RULES = {
    "spdif.start": "Each sub-frame of 64 UI starts with a preamble X, Y or Z. EBU 3250 2.2.1, 2.4",
    "spdif.code": "In the time slots 4 to 31 each bit begins with a transition. EBU 3250 2.3",
    "spdif.jitter": "A transition is at most 0.025 UI off its place. EBU 3250 6.2.5.1",
    "spdif.order": "A sub-frame with X or Z comes first in a frame, one with Y second. EBU 3250 2.2.2",
    "spdif.block": "Z comes once in 192 frames. EBU 3250 2.2.2",
    "spdif.parity": "The time slots 4 to 31 have an even number of ones. EBU 3250 2.2.1",
    "spdif.padding": "The unused low bits of a sample are 0. EBU 3250 2.2.1 (given with word_bits)",
    "spdif.rate": "The frame rate is the sample rate (given with rate). EBU 3250 2.2.2",
    "spdif.cut": "The trace has at least one whole frame.",
}


class SubFrame(NamedTuple):
    time: float         # the first transition of the preamble
    preamble: str
    word: int           # the 24 bits of the time slots 4 to 27, the low bit first on the wire
    valid: int          # 0 is a good sample, 2.5
    user: int
    status: int
    parity: int

    @property
    def sample(self):
        """Two's complement, 24 bits. 2.2.1"""
        return self.word - (self.word >> 23 << 24)


@dataclass
class SpdifReport(Report):
    subframes: list = field(default_factory=list)       # whole ones only
    rate: float = 0.0                                   # frames a second
    jitter: float = 0.0                                 # UI

    @property
    def left(self):
        return [s.sample for s in self.subframes if s.preamble != "Y"]

    @property
    def right(self):
        return [s.sample for s in self.subframes if s.preamble == "Y"]


def check(trace, wire="spdif", rate=None, rate_tolerance=0.001, word_bits=None, jitter=JITTER, tolerance_ns=1.0):
    out = SpdifReport()
    edges = [t for t, _ in trace.wave(wire).edges()]
    if len(edges) < 40:
        out.flag(trace.end, "spdif.cut", f"{len(edges)} transitions")
        return out
    # Every sub-frame has gaps of 1 UI, so the shortest gaps give a first value. The preambles then give the exact one.
    gaps = [b - a for a, b in zip(edges, edges[1:])]
    ui = sorted(gaps)[len(gaps) // 20]
    ui = median(g for g in gaps if g < 1.5 * ui)
    steps = [round(g / ui) for g in gaps]

    starts = {n: PREAMBLES[tuple(steps[n:n + 4])] for n in range(len(steps) - 3) if tuple(steps[n:n + 4]) in PREAMBLES}
    if not starts:
        out.flag(edges[0], "spdif.start", "no preamble")
        out.flag(trace.end, "spdif.cut", "no whole sub-frame")
        return out.sort()
    n, before, frame, block = min(starts), "", 0, None
    while n in starts:
        total, m = 0, n
        while total < 64 and m < len(steps):
            total, m = total + steps[m], m + 1
        if total < 64:
            break                                       # the end of the trace
        if total > 64 or (m not in starts and m < len(steps) - 3):
            out.flag(edges[m], "spdif.start", f"no preamble 64 UI after the last one at {edges[n]:.0f} ns")
            n = min((k for k in starts if k > n), default=None)
            before = ""
            continue
        places = [sum(steps[n:k]) for k in range(n, m + 1)]
        start, step = straight_line(list(zip(places, edges[n:])))
        for place, time in zip(places[:-1], edges[n:]):
            off = time - (start + place * step)
            out.jitter = max(out.jitter, abs(off) / step)
            if abs(off) > jitter * step + tolerance_ns:
                out.flag(time, "spdif.jitter", f"a transition is {off / step:.2f} UI off its place")
        seen, bits = set(places), []
        for slot in range(8, 64, 2):
            if slot not in seen:
                out.flag(start + slot * step, "spdif.code", f"no transition at the start of time slot {slot // 2}")
                break
            bits.append(int(slot + 1 in seen))
        if len(bits) == 28:
            sub = SubFrame(edges[n], starts[n], from_lsb(bits[:24]), *bits[24:])
            out.subframes.append(sub)
            if sum(bits) % 2:
                out.flag(sub.time, "spdif.parity", f"{sum(bits)} ones")
            if word_bits and sub.word & (1 << 24 - word_bits) - 1:
                out.flag(sub.time, "spdif.padding", f"the sample {sub.word:06X}H has more than {word_bits} bits")
        if before and (starts[n] == "Y") == (before == "Y"):
            out.flag(edges[n], "spdif.order", f"{starts[n]} after {before}")
        if starts[n] == "Z":
            if block is not None and frame - block != BLOCK:
                out.flag(edges[n], "spdif.block", f"Z after {frame - block} frames")
            block = frame
        elif starts[n] == "X" and block is not None and frame - block == BLOCK:
            out.flag(edges[n], "spdif.block", f"no Z after {BLOCK} frames")
        frame += starts[n] == "Y"
        before, n = starts[n], m
    if {s.preamble == "Y" for s in out.subframes} != {True, False}:
        out.flag(trace.end, "spdif.cut", f"{len(out.subframes)} whole sub-frames")
        return out.sort()
    first, last = out.subframes[0].time, out.subframes[-1].time
    out.rate = 1e9 / UI_PER_FRAME / ((last - first) / (64 * round((last - first) / ui / 64)))
    if rate and abs(out.rate / rate - 1) > rate_tolerance:
        out.flag(first, "spdif.rate", f"{out.rate:.0f} frames a second, need {rate}")
    return out.sort()
