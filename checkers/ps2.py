"""PS/2: decoder and checker for the clock and data wire between a keyboard or mouse (the device) and a host.

Source: Adam Chapweske, The PS/2 Mouse/Keyboard Protocol, 2003. IBM described the interface in its Technical Reference manuals,
which are out of print, and this article is the description that others cite. It has no clause numbers, so the rules name its parts:
General (Communication: General Description), To host (Device-to-Host) and To device (Host-to-Device Communication).

Both wires are open collector. The trace has the level of the wires, so the checker tells the two sides apart by their times: the
device makes clock pulses of 30 to 50 us, and only the host holds the clock low for longer.
"""
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_lsb

US = 1000.0
HALF = (30 * US, 50 * US)
INHIBIT = 100 * US              # shortest time that the host holds the clock low
HOST_LOW = 60 * US              # the clock is low for longer: this is the host
SETUP = (5 * US, 25 * US)       # from a data edge to the falling clock edge
HOLD = 5 * US                   # from the rising clock edge to a data edge
FREE = 50 * US                  # the clock is high before a device starts
START = 15e6                    # from the request of the host to the first clock pulse
PACKET = 2e6                    # length of a packet to the device
ANSWER = 20e6

RULES = {
    "ps2.idle": "Both wires are high at the start. General, bus states",
    "ps2.clock": "The clock of the device is high for 30 to 50 us and low for 30 to 50 us. General",
    "ps2.start": "The start bit is 0. General",
    "ps2.parity": "Data and parity have an odd number of ones. General",
    "ps2.stop": "The stop bit is 1. General",
    "ps2.free": "The clock is high for 50 us before the device starts. To host",
    "ps2.hold": "Device data changes at least 5 us after the rising clock edge. To host",
    "ps2.setup": "Device data changes 5 to 25 us before the falling clock edge. To host",
    "ps2.inhibit": "The host holds the clock low for at least 100 us. To host, To device step 1",
    "ps2.host_edge": "Host data changes only while the clock is low. To device",
    "ps2.ack": "The device pulls data low for the 11th clock pulse and lets go after it. To device steps 10 to 12",
    "ps2.begin": "The device starts its clock within 15 ms after the host pulled the clock low. To device, figure 4 (a)",
    "ps2.long": "A packet to the device takes at most 2 ms. To device, figure 4 (b)",
    "ps2.answer": "The device answers a byte of the host within 20 ms. To device",
    "ps2.cut": "The trace does not end inside a packet.",
}


class Byte(NamedTuple):
    time: float         # start of the packet
    end: float          # last clock edge
    value: int
    to_host: bool
    good: bool          # start, parity, stop and acknowledge are right


@dataclass
class Ps2Report(Report):
    bytes: list = field(default_factory=list)
    aborted: list = field(default_factory=list)     # start times of packets that the host stopped, the device repeats them

    @property
    def to_host(self):
        return [b.value for b in self.bytes if b.to_host and b.good]

    @property
    def to_device(self):
        return [b.value for b in self.bytes if not b.to_host and b.good]


def check(trace, clk="clk", data="data", answers=True):
    """answers=False leaves out the rule that every byte of the host is answered."""
    out = Ps2Report()
    clock, line = trace.wave(clk), trace.wave(data)
    if not (clock.values[0] and line.values[0]):
        out.flag(clock.times[0], "ps2.idle", "a wire is low at the start")
    lows = []                                       # (falling edge, rising edge)
    for fall, _ in clock.edges(value=0):
        lows.append((fall, clock.next_edge(fall)))
    waiting = None                                  # the end of a host byte that has no answer yet
    n = 0
    while n < len(lows):
        fall, rise = lows[n]
        if rise is None:
            if trace.end - fall < HOST_LOW:
                out.flag(trace.end, "ps2.cut", "the clock is low at the end of the trace")
            break
        if rise - fall > HOST_LOW:
            if rise - fall < INHIBIT:
                out.flag(fall, "ps2.inhibit", f"the host holds the clock low for {(rise - fall) / US:.0f} us")
            n += 1
            if line.at(rise) == 0:
                n, end = _to_device(out, trace, clock, line, lows, n, fall, rise)
                waiting = end if end is not None else waiting
            continue
        if waiting is not None and answers and fall - waiting > ANSWER:
            out.flag(waiting, "ps2.answer", f"the answer comes after {(fall - waiting) / 1e6:.1f} ms")
        waiting = None
        n = _to_host(out, trace, clock, line, lows, n)
    if waiting is not None and answers and trace.end - waiting > ANSWER:
        out.flag(waiting, "ps2.answer", "the device does not answer")
    return out.sort()


def _pulses(out, trace, lows, n, count):
    """Up to `count` clock pulses of the device from lows[n] on: (pulses, stopped by the host, trace ended)."""
    pulses = []
    while len(pulses) < count:
        if n + len(pulses) >= len(lows):
            return pulses, False, True
        fall, rise = lows[n + len(pulses)]
        if (trace.end if rise is None else rise) - fall > HOST_LOW:
            return pulses, True, False
        if rise is None:
            return pulses, False, True
        pulses.append((fall, rise))
    return pulses, False, False


def _clock(out, pulses):
    for i, (fall, rise) in enumerate(pulses):
        if not HALF[0] <= rise - fall <= HALF[1]:
            out.flag(fall, "ps2.clock", f"the clock is low for {(rise - fall) / US:.0f} us")
        if i and not HALF[0] <= fall - pulses[i - 1][1] <= HALF[1]:
            out.flag(pulses[i - 1][1], "ps2.clock", f"the clock is high for {(fall - pulses[i - 1][1]) / US:.0f} us")


def _to_host(out, trace, clock, line, lows, n):
    pulses, stopped, ended = _pulses(out, trace, lows, n, 11)
    start = pulses[0][0]
    _clock(out, pulses)
    before = lows[n - 1][1] if n else clock.times[0]
    first = line.last_edge(start)
    begin = start if first is None or first < before else first
    if begin - before < FREE:
        out.flag(begin, "ps2.free", f"the device starts {(begin - before) / US:.0f} us after the clock went high")
    for i, (fall, rise) in enumerate(pulses):
        edge = line.last_edge(fall)
        opened = pulses[i - 1][1] if i else before
        if edge is not None and edge >= opened:
            if i and edge - opened < HOLD:
                out.flag(edge, "ps2.hold", f"data changes {(edge - opened) / US:.1f} us after the rising clock edge")
            if not SETUP[0] <= fall - edge <= SETUP[1]:
                out.flag(edge, "ps2.setup", f"data changes {(fall - edge) / US:.1f} us before the falling clock edge")
        moves = line.next_edge(fall)
        if moves is not None and moves < rise:
            out.flag(moves, "ps2.hold", "data changes while the clock is low")
    if ended:
        out.flag(trace.end, "ps2.cut", f"the trace ends after {len(pulses)} clock pulses of a packet")
        return n + len(pulses) + 1
    if stopped:
        out.aborted.append(start)
        return n + len(pulses)
    bits = [line.before(fall) for fall, _ in pulses]
    out.bytes.append(Byte(start, pulses[-1][1], from_lsb(bits[1:9]), True, _judge(out, start, bits)))
    return n + 11


def _to_device(out, trace, clock, line, lows, n, request, release):
    """The host released the clock at `release` with data low. Returns the next pulse and the end of the packet."""
    pulses, stopped, ended = _pulses(out, trace, lows, n, 11)
    if not pulses:
        if ended and trace.end - request > START:
            out.flag(request, "ps2.begin", "the device does not start its clock")
        elif ended:
            out.flag(trace.end, "ps2.cut", "the trace ends in a request of the host")
        return n, None
    if pulses[0][0] - request > START:
        out.flag(request, "ps2.begin", f"the first clock pulse comes after {(pulses[0][0] - request) / 1e6:.1f} ms")
    _clock(out, pulses)
    if ended:
        out.flag(trace.end, "ps2.cut", f"the trace ends after {len(pulses)} clock pulses of a packet")
        return n + len(pulses) + 1, None
    if stopped:
        out.aborted.append(request)
        return n + len(pulses), None
    # The device reads while the clock is high: the start bit before the first pulse, then a bit after each of pulses 1 to 10.
    bits = [line.before(pulses[0][0])] + [line.before(fall) for fall, _ in pulses[1:]]
    for i, (_, rise) in enumerate(pulses[:10]):
        moves = line.next_edge(rise)
        until = pulses[i + 1][0]
        if moves is not None and moves < until and not (i == 9 and line.at(moves) == 0):
            out.flag(moves, "ps2.host_edge", "data changes while the clock is high")
    last_fall, last_rise = pulses[10]
    data_bits = [0] + [line.at(rise) for _, rise in pulses[:10]]
    good = _judge(out, request, data_bits)
    freed = line.next_edge(last_fall, 1)
    if line.at(last_fall) != 0:
        out.flag(last_fall, "ps2.ack", "no acknowledge")
        good = False
    elif freed is None or freed - last_rise > HALF[1]:
        out.flag(last_rise, "ps2.ack", "data stays low after the acknowledge")
    if bits[0] == 0 and last_rise - pulses[0][0] > PACKET:
        out.flag(pulses[0][0], "ps2.long", f"the packet takes {(last_rise - pulses[0][0]) / 1e6:.2f} ms")
    out.bytes.append(Byte(request, last_rise, from_lsb(data_bits[1:9]), False, good))
    return n + 11, last_rise


def _judge(out, time, bits):
    """Start, 8 data bits, parity and stop."""
    good = True
    for rule, bad, text in (("ps2.start", bits[0] != 0, "the start bit is 1"), ("ps2.stop", bits[10] != 1, "the stop bit is 0"),
                            ("ps2.parity", sum(bits[1:10]) % 2 == 0, "even parity")):
        if bad:
            out.flag(time, rule, text)
            good = False
    return good
