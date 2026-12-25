"""UART: decoder and checker for start-stop characters on one wire.

Sources
  X3.16  ANSI X3.16-1976, character structure and parity sense (adopted as FIPS PUB 17-1)
  X3.15  ANSI X3.15-1976, bit order (adopted as FIPS PUB 16-1)
  16550  Texas Instruments TL16C550C data sheet, the usual receiver: 1, 1.5 or 2 stop bits, break
  V.14   ITU-T V.14 (03/93), start-stop characters over synchronous channels

X3.16 asks for elements of equal length and gives no tolerance. V.14, section 3, says how far the speed of
a sender may be off for the receiver in a converter: +1 % to -2.5 % in the basic range, +2.3 % to -2.5 % in the
extended one. SENDER_RANGE is the second, for tests of a receiver. The limits for a sender come from the receiver:
it samples near the middle of a bit, so an edge half a bit away from its place is read wrong.
A sender may use half of that, a quarter of a bit (EDGE_TOLERANCE). A speed error of 2 % (SPEED_TOLERANCE)
moves the middle of the stop bit of an 8N1 character by 0.19 bits, which is inside that share.
"""
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_lsb

EDGE_TOLERANCE = 0.25
SPEED_TOLERANCE = 0.02
SENDER_RANGE = (-0.025, 0.023)      # V.14, 3 b

RULES = {
    "uart.idle": "The line is 1 (marking) between characters. X3.16 3.1.1",
    "uart.start": "A start element is 0 for one bit time. X3.16 3.1.1",
    "uart.edge": "All elements have equal length, so every edge is on the bit grid. X3.16 3.1.1",
    "uart.speed": "The bit time measured over the trace matches the agreed one. X3.16 3.1.1",
    "uart.parity": "The parity bit follows the data and has the agreed sense. X3.16 3.1.2, X3.15 3",
    "uart.stop": "The stop element is 1. X3.16 3.1.1",
    "uart.stop_length": "The stop element lasts the agreed number of bit times. X3.16 3.1.1, 4.1",
    "uart.break": "The line stays 0 no longer than a character (a break is an event, not a character). 16550, LSR bit 4",
    "uart.cut": "The trace ends between characters, not inside one.",
}


class Frame(NamedTuple):
    time: float         # start edge, ns
    value: int
    good: bool          # parity and stop element were right


@dataclass
class UartReport(Report):
    frames: list = field(default_factory=list)
    breaks: list = field(default_factory=list)      # (start, end) in ns
    bit_ns: float = 0.0                             # measured, 0 if nothing was received

    @property
    def data(self):
        return [f.value for f in self.frames if f.good]


def parity_bit(value, sense):
    """The parity bit for `value`. Even parity makes the number of ones even. X3.16 3.1.2"""
    ones = value.bit_count() & 1
    return {"even": ones, "odd": 1 - ones, "mark": 1, "space": 0}[sense]


def check(trace, baud, signal="txd", data_bits=8, parity=None, stop_bits=1,
          edge_tolerance=EDGE_TOLERANCE, speed_tolerance=SPEED_TOLERANCE, allow_break=False):
    """Decode every character on `signal`. `parity` is None, "even", "odd", "mark" or "space"."""
    out = UartReport()
    wave = trace.wave(signal)
    bit = 1e9 / baud
    body = 1 + data_bits + (parity is not None)     # elements before the stop element
    sum_nt = sum_nn = 0.0                           # least squares fit of edge time against bit number

    now = wave.times[0]
    if wave.values[0] == 0:
        out.flag(now, "uart.idle", "the line starts at 0")
        now = wave.next_edge(now, 1)
        if now is None:
            return out

    while (start := wave.next_edge(now, 0)) is not None:
        middle = start + bit / 2
        if middle > trace.end:
            out.flag(start, "uart.cut", "the trace ends inside a start element")
            break
        back = wave.next_edge(start, 1)
        if back is not None and back <= middle:
            out.flag(start, "uart.start", f"the line is 0 for {back - start:.0f} ns, a bit is {bit:.0f} ns")
            now = back
            continue
        stop_middle = start + (body + 0.5) * bit
        if stop_middle > trace.end:
            out.flag(start, "uart.cut", "the trace ends inside a character")
            break

        stop = trace.end if back is None else back
        if stop > start + (body + stop_bits) * bit:
            out.breaks.append((start, stop))
            if not allow_break:
                out.flag(start, "uart.break", f"the line is 0 for {(stop - start) / bit:.1f} bit times")
            if back is None:
                break
            now = back
            continue

        for time, _ in wave.edges(start, stop_middle):
            place = (time - start) / bit
            near = round(place)
            if abs(place - near) > edge_tolerance or near == 0:
                out.flag(time, "uart.edge", f"edge at {place:.2f} bit times after the start edge")
            else:
                sum_nt += near * (time - start)
                sum_nn += near * near

        cells = [wave.at(start + (n + 0.5) * bit) for n in range(1, body)]
        value, good = from_lsb(cells[:data_bits]), True     # low-order bit first. X3.15 2
        if parity is not None and cells[data_bits] != parity_bit(value, parity):
            out.flag(start, "uart.parity", f"parity bit is {cells[data_bits]} for {value:#04x}, {parity} parity")
            good = False
        if wave.at(stop_middle) == 0:
            out.flag(stop_middle, "uart.stop", f"the line is 0 in the stop element after {value:#04x}")
            out.frames.append(Frame(start, value, False))
            now = wave.next_edge(stop_middle, 1)
            if now is None:
                break
            continue
        out.frames.append(Frame(start, value, good))

        # The stop element runs up to the next start edge. Longer is fine, that is idle time.
        now = stop_middle
        following = wave.next_edge(now, 0)
        if following is not None:
            length = (following - start) / bit - body
            if length < stop_bits - edge_tolerance:
                out.flag(following, "uart.stop_length", f"stop element of {length:.2f} bit times, need {stop_bits}")

    if sum_nn:
        out.bit_ns = sum_nt / sum_nn
        if abs(out.bit_ns / bit - 1) > speed_tolerance:
            out.flag(wave.times[0], "uart.speed",
                     f"measured {1e9 / out.bit_ns:.0f} baud, agreed {baud} ({100 * (bit / out.bit_ns - 1):+.1f} %)")
    return out.sort()


def send(data, baud, start_ns=0.0, data_bits=8, parity=None, stop_bits=1, gap_bits=0.0):
    """The changes of a perfect sender: [(time, level), ...] with the line idle before and after.
    Returns the changes and the time at which the last stop element ends."""
    bit = 1e9 / baud
    now = start_ns
    changes = [(0.0, 1)]
    for value in data:
        cells = [0] + [value >> i & 1 for i in range(data_bits)]
        if parity is not None:
            cells.append(parity_bit(value, parity))
        for n, level in enumerate(cells + [1]):
            changes.append((now + n * bit, level))
        now += (len(cells) + stop_bits + gap_bits) * bit
    return changes, now
