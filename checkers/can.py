"""CAN 2.0A and 2.0B: decoder and checker for the level of the bus, and for the part that one node plays on it.

Source: Robert Bosch GmbH, CAN Specification, version 2.0, September 1991. Clause numbers are from part B, which covers both
formats: standard frames (11 bit identifier, part A) and extended frames (29 bits).

The bus is 1 (recessive) unless a node drives 0 (dominant). Trace.wired_and() makes it from the outputs of the nodes.

The specification has no number for how far an edge may be from its place. Two come from its rules here, for the bit of ten quanta
that clause 10 gives for nodes with fixed timing: 1 quantum SYNC_SEG, 1 PROP_SEG, 4 PHASE_SEG1, then the sample point, 4 PHASE_SEG2.
  EDGE_TOLERANCE    0.2 bits. Two quanta, half of the largest jump that a resynchronisation can make in such a bit (SJW up to 4).
  ANSWER_TOLERANCE  0.5 bits. The acknowledge and the error flags of other nodes come late by the way there and back, but have to
                    arrive before the sample point at 0.6.
"""
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_msb

SAMPLE = 0.6
EDGE_TOLERANCE = 0.2
ANSWER_TOLERANCE = 0.5
RATE_TOLERANCE = 0.0158         # clause 9, the most that any node may have

RULES = {
    "can.idle": "The bus is recessive while nobody sends. 3.2.5",
    "can.edge": "Edges are near a bit boundary, counted from the last edge that receivers use to synchronise. 10",
    "can.rate": "The bit rate of a frame is within 1.58 % of the agreed one. 9, 10",
    "can.stuff": "From the start of a frame to the end of its CRC no six bits in a row are equal. 6, 7.1",
    "can.id": "The seven highest identifier bits are not all recessive. 3.2.1",
    "can.srr": "The SRR bit of an extended frame is recessive. 3.2.1",
    "can.reserved": "Reserved bits are sent dominant. 3.2.1",
    "can.dlc": "The data length code is 0 to 8. 3.2.1, 3.2.2",
    "can.crc": "The CRC sequence fits the frame. 3.2.1",
    "can.crc_delimiter": "The bit after the CRC sequence is recessive. 3.2.1",
    "can.ack": "At least one receiver sends a dominant bit in the ACK slot. 3.2.1, 7.1",
    "can.ack_delimiter": "The bit after the ACK slot is recessive. 3.2.1",
    "can.end": "A frame ends with seven recessive bits. 3.2.1",
    "can.intermission": "No frame starts in the first two bits after a frame. 3.2.5",
    "can.error_flag": "Six dominant bits follow at once when an error was seen. 3.2.3, 7.2",
    "can.flag_length": "A flag is over after at most twelve dominant bits. 3.2.3, 3.2.4",
    "can.delimiter": "Eight recessive bits follow an error or overload flag. 3.2.3, 3.2.4",
    "can.overload": "At most two overload frames delay the next frame. 3.2.4",
    "can.cut": "The trace ends between frames, not inside one.",
    "can.node_ack": "A node acknowledges every frame of others with a matching CRC, and no other frame. 3.2.1",
    "can.node_lost": "A node that lost arbitration sends nothing more in this frame, except as a receiver. 2, 3.2.1",
    "can.node_flag": "A node sends six dominant bits right after it could see an error. 7.1, 7.2",
}


class Frame(NamedTuple):
    time: float             # start of frame, ns
    end: float              # end of the last bit of it that was read
    id: int
    extended: bool
    remote: bool
    dlc: int
    data: bytes             # empty for a remote frame
    good: bool              # valid for its receivers, clause 5
    acked: bool


@dataclass
class CanReport(Report):
    frames: list = field(default_factory=list)          # every frame whose CRC field was reached
    errors: list = field(default_factory=list)          # (time, rule) for each error that a node on the bus can see
    overloads: list = field(default_factory=list)       # start of each overload flag

    @property
    def data(self):
        """(identifier, data) of the good data frames."""
        return [(f.id, f.data) for f in self.frames if f.good and not f.remote]


def crc15(bits):
    """The CRC sequence of 3.2.1 as a list of bits."""
    register = 0
    for bit in bits:
        following = bit ^ (register >> 14)
        register = register << 1 & 0x7FFF
        if following:
            register ^= 0x4599
    return [register >> i & 1 for i in reversed(range(15))]


class _Error(Exception):
    def __init__(self, rule, text):
        self.rule, self.text = rule, text


class _End(Exception):
    """The trace is over."""


class _Reader:
    """Reads bits off a wave as a receiver does: hard synchronisation at the start, then again at every falling edge."""

    def __init__(self, out, wave, start, bit, edge_tolerance):
        self.out, self.wave, self.bit, self.tolerance = out, wave, bit, edge_tolerance
        self.start = start          # of the next bit
        self.bits = []              # (start, level) of every bit read so far
        self.falling = [(0, start)] # (bit number, time) of the edges used for synchronising
        self.late = False           # True while other nodes than the sender may drive the bus
        self.run = 0                # how many equal bits in a row, for stuffing

    def raw(self):
        """The level of the next bit."""
        start, bit = self.start, self.bit
        sample = start + SAMPLE * bit
        if sample > self.wave.end:
            raise _End
        level = self.wave.at(sample)
        self.bits.append((start, level))
        following = start + bit
        for time, value in self.wave.edges(sample, sample + bit):
            error = (time - start) / bit - 1
            late = ANSWER_TOLERANCE if self.late else self.tolerance
            if not -self.tolerance <= error <= late:
                self.out.flag(time, "can.edge", f"edge {error:+.2f} bits off after bit {len(self.bits) - 1} of the frame")
            if value == 0 and not (self.late and error > self.tolerance):
                following = time
                if not self.late:
                    self.falling.append((len(self.bits), time))
        self.start = following
        return level

    def stuffed(self, count):
        """The next `count` bits without the stuff bits. 6"""
        out = []
        while len(out) < count:
            before = self.bits[-1][1] if self.bits else None
            level = self.raw()
            self.run = self.run + 1 if level == before else 1
            out.append(level)
            if self.run == 5:
                if self.raw() == level:
                    self.run += 1
                    raise _Error("can.stuff", f"six bits in a row are {level}")
                self.run = 1
        return out


def check(trace, bit_rate, bus="can", node=None, passive=False, edge_tolerance=EDGE_TOLERANCE, rate_tolerance=RATE_TOLERANCE):
    """Decode all traffic on `bus`. If `node` names the signal that one node sends (0 dominant), its behaviour is judged too.
    passive=True is for a bus where error passive nodes may be alone: error flags are then not demanded."""
    out = CanReport()
    wave = trace.wave(bus)
    sent = trace.wave(node) if node else None
    bit = 1e9 / bit_rate
    now, state = wave.times[0], "idle"
    if wave.values[0] == 0:
        out.flag(now, "can.idle", "the bus starts dominant")
        now = wave.next_edge(now, 1)
        if now is None:
            return out
    overloads = 0
    try:
        while True:
            start = wave.next_edge(now - 0.4 * bit, 0)          # the edge may be a little early
            if start is None:
                break
            # `now` is the end of the last frame or delimiter, `place` counts the bits of the intermission.
            place = (start - now) / bit
            if state == "after" and place < 2 - edge_tolerance:
                reader = _Reader(out, wave, start, bit, edge_tolerance)
                if _is_flag(wave, start, bit):
                    overloads += 1
                    out.overloads.append(start)
                    if overloads > 2:
                        out.flag(start, "can.overload", f"overload frame number {overloads} in a row")
                    reader.late = True
                    now = _flag(out, reader, 0)
                    continue
                out.flag(start, "can.intermission", f"a frame starts {place:.1f} bits after the frame before")
            overloads = 0
            reader = _Reader(out, wave, start, bit, edge_tolerance)
            now = _frame(out, reader, sent, passive)
            state = "after"
            _rate(out, reader, rate_tolerance)
    except _End:
        out.flag(wave.end, "can.cut", "the trace ends inside a frame")
    return out.sort()


def _is_flag(wave, start, bit):
    """Whether the bus stays dominant for six bits from `start` on."""
    end = wave.next_edge(start, 1)
    return (wave.end if end is None else end) - start > 5.5 * bit


def _rate(out, reader, tolerance):
    first, last = reader.falling[0], reader.falling[-1]
    count = last[0] - first[0]
    if count >= 20:
        measured = (last[1] - first[1]) / count
        if abs(measured / reader.bit - 1) > tolerance:
            out.flag(first[1], "can.rate", f"{1e6 / measured:.2f} kbit/s ({100 * (reader.bit / measured - 1):+.1f} %)")


def _flag(out, reader, before):
    """Read a flag and its delimiter. `before` dominant bits at the end of reader.bits count for its length as well.
    Returns the end of the delimiter."""
    count = before
    time = reader.start
    while reader.raw() == 0:
        count += 1
    if count > before and count > 5 + 12:       # up to five bits of the broken frame can come first
        out.flag(time, "can.flag_length", f"{count} dominant bits")
    for n in range(2, 9):
        if n == 8 and reader.wave.at(reader.start + SAMPLE * reader.bit) == 0:
            break                               # a dominant eighth bit is an overload condition, 3.2.4
        if reader.raw() == 0:
            out.flag(reader.bits[-1][0], "can.delimiter", f"bit {n} after a flag is dominant")
            return _flag(out, reader, 1)
    return reader.start


def _frame(out, reader, sent, passive):
    """Read one frame, with the error frame that may follow. Returns when the intermission begins."""
    start = reader.start
    node = _Node(out, reader, sent, passive)
    known, crc_good = {}, False
    try:
        head = reader.stuffed(1 + 11 + 2)                       # SOF, identifier, RTR or SRR, IDE
        extended = head[13] == 1
        if extended:
            head += reader.stuffed(18 + 1)                      # identifier, RTR
            identifier, remote = from_msb(head[1:12] + head[14:32]), head[32]
        else:
            identifier, remote = from_msb(head[1:12]), head[12]
        node.arbitration = len(reader.bits)
        reserved = reader.stuffed(2 if extended else 1)         # r1, r0 or only r0
        dlc_bits = reader.stuffed(4)
        dlc = from_msb(dlc_bits)
        if all(head[1:8]):
            out.flag(start, "can.id", f"identifier {identifier:#x} starts with seven recessive bits")
        if extended and head[12] == 0:
            out.flag(start, "can.srr", "SRR is dominant")
        if any(reserved):
            out.flag(start, "can.reserved", f"reserved bits are {reserved}")
        if dlc > 8:
            out.flag(start, "can.dlc", f"data length code {dlc}")
        size = 0 if remote else min(dlc, 8)
        body = reader.stuffed(8 * size)
        data = bytes(from_msb(body[i:i + 8]) for i in range(0, len(body), 8))
        want, got = crc15(head + reserved + dlc_bits + body), reader.stuffed(15)
        known = dict(time=start, id=identifier, extended=extended, remote=bool(remote), dlc=dlc, data=data)
        crc_good, node.crc_end = want == got, len(reader.bits)
        if not crc_good:
            out.flag(start, "can.crc", f"CRC is {from_msb(got):#06x}, need {from_msb(want):#06x}")
            out.errors.append((start, "can.crc"))
        reader.late = True
        if reader.raw() == 0:
            raise _Error("can.crc_delimiter", "the CRC delimiter is dominant")
        acked = reader.raw() == 0
        if not acked and crc_good:
            raise _Error("can.ack", "nobody acknowledges the frame")
        if reader.raw() == 0:
            if not acked:
                # Nobody acknowledged the bad CRC, and the sender signals that at once, before the flag for the CRC is due. 7.2
                node.judge(crc_good, len(reader.bits) - 1, sender_only=True)
                out.frames.append(Frame(end=reader.start, good=False, acked=False, **known))
                return _after_error(out, reader, len(reader.bits) - 1, False, passive)
            raise _Error("can.ack_delimiter", "the ACK delimiter is dominant")
        for n in range(1, 8):
            if n == 7:
                # For a receiver the message is valid by now, and a dominant last bit is only an overload condition. 5, 7.1
                out.frames.append(Frame(end=reader.start, good=crc_good, acked=acked, **known))
                known = {}
            level = reader.raw()
            if n == 1 and not crc_good:                         # 7.2: the flag for a CRC error starts here
                node.judge(crc_good, len(reader.bits) - 1)
                if level == 0:
                    out.frames.append(Frame(end=reader.start, good=False, acked=acked, **known))
                    return _after_error(out, reader, len(reader.bits) - 1, False, passive)
                if not passive:
                    out.flag(reader.bits[-1][0], "can.error_flag", "no error flag after a CRC error")
            elif level == 0:
                raise _Error("can.end", f"bit {n} of the end of frame is dominant")
        node.judge(crc_good, None)
        return reader.start
    except _Error as error:
        time, level = reader.bits[-1]
        out.flag(time, error.rule, error.text)
        out.errors.append((time, error.rule))
        if known:
            out.frames.append(Frame(end=reader.start, good=False, acked=error.rule not in ("can.ack", "can.crc_delimiter"), **known))
        # Only the sender can tell that the acknowledge is missing, and only for the sender a dominant last bit is an error. 7.1
        last_bit = error.rule == "can.end" and not known
        node.judge(crc_good, len(reader.bits), sender_only=error.rule == "can.ack" or last_bit)
        reader.late = True
        return _after_error(out, reader, len(reader.bits), error.rule == "can.stuff" and level == 0, passive)


def _after_error(out, reader, first, may_be_over, passive):
    """The error frame. Its flag has to start with raw bit number `first`. may_be_over: the error was six dominant bits, which
    can be a flag themselves, from a node that saw another error first."""
    time = reader.bits[first][0] if first < len(reader.bits) else reader.start
    before = 0
    while before < len(reader.bits) and reader.bits[-1 - before][1] == 0:
        before += 1
    end = _flag(out, reader, before)
    count = next(n for n, (_, level) in enumerate(reader.bits[first:]) if level)
    if count < 6 and not passive and not may_be_over:
        out.flag(time, "can.error_flag", f"{count} dominant bits follow the error, need 6")
    return end


class _Node:
    """Judges what one node sent in a frame, bit by bit, against what was on the bus."""

    def __init__(self, out, reader, sent, passive):
        self.out, self.reader, self.sent, self.passive = out, reader, sent, passive
        self.arbitration = None     # number of raw bits up to the end of the arbitration field, None if it was not reached
        self.crc_end = None         # the same for the CRC field
        self.done = sent is None

    def level(self, n):
        return self.sent.at(self.reader.bits[n][0] + SAMPLE * self.reader.bit)

    def judge(self, crc_good, flag_from, sender_only=False):
        """flag_from: number of the raw bit with which an error flag has to start, None if there was no error."""
        if self.done:
            return
        self.done = True
        bits, out = self.reader.bits, self.out
        sending, lost = self.level(0) == 0, None
        for n in range(len(bits) if self.crc_end is None else self.crc_end):
            mine, bus = self.level(n), bits[n][1]
            if sending and mine == 1 and bus == 0:
                if self.arbitration is not None and n >= self.arbitration:
                    flag_from, sender_only = n + 1, False       # a bit error, 7.1: the sender sees it before the others
                    break
                sending, lost = False, n
            elif lost is not None and mine == 0:
                out.flag(bits[n][0], "can.node_lost", f"the node drives bit {n}, it lost the bus at bit {lost}")
                return
        if self.crc_end is not None and len(bits) > self.crc_end + 1 and (flag_from is None or flag_from > self.crc_end + 1):
            slot, acks = self.crc_end + 1, self.level(self.crc_end + 1) == 0
            if acks and (sending or not crc_good):
                out.flag(bits[slot][0], "can.node_ack", "the node acknowledges " + ("its own frame" if sending else "a bad frame"))
            if not acks and not sending and crc_good:
                out.flag(bits[slot][0], "can.node_ack", "the node does not acknowledge a good frame")
        if flag_from is None or self.passive or (sender_only and not sending):
            return
        begin = self.reader.start if flag_from >= len(bits) else bits[flag_from][0]
        for n in range(6):
            time = begin + (n + SAMPLE) * self.reader.bit
            if time <= self.sent.end and self.sent.at(time):
                out.flag(time, "can.node_flag", f"bit {n + 1} of the error flag of the node is recessive")
                return
