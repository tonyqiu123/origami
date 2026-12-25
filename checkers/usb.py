"""USB low speed: decoder and checker for the wires D+ and D- between a host (or hub) port and one device.

Source: Universal Serial Bus Specification, revision 2.0, 27 April 2000. All clause numbers are from it.

Who sent a packet follows from the order of a transaction (8.5): tokens come from the host, data after IN and handshakes after
host data come from the device. Timing limits differ for the two sides, so each packet is judged as its sender's.

A trace holds logic levels, so voltages, rise times and crossover points are outside this checker.
"""
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_lsb

BIT = 2000 / 3                  # ns, 1.5 Mbit/s. 7.1.11
RATE = {"device": 0.015, "host": 0.0005}                        # 7.1.11
NEXT_JITTER, PAIR_JITTER = 25.0, 10.0                           # ns, 7.1.13.1.1
EOP_START = {"device": (-40.0, 100.0), "host": (-40.0, 100.0)}  # ns, table 7-10, TLDEOP (no number is given for the host)
EOP_WIDTH = (1250.0, 1500.0)    # ns, table 7-10, TLEOPT
SKEW = 210.0                    # ns, table 7-10, TLST: a shorter SE0 is only a slow differential transition
RESET_SEEN = 2500.0             # ns, table 7-14, TDETRST
RESET = 10e6                    # ns, 7.1.7.5, TDRST
GAP, ANSWER, TIMEOUT = 2.0, 7.5, 18.0                           # bit times, 7.1.18.1, 7.1.19.1
MAX_DATA = 8                    # bytes, 8.4.4

TOKENS = {0b0001: "OUT", 0b1001: "IN", 0b1101: "SETUP"}
DATA = {0b0011: "DATA0", 0b1011: "DATA1"}
HANDSHAKES = {0b0010: "ACK", 0b1010: "NAK", 0b1110: "STALL"}
NAMES = {**TOKENS, **DATA, **HANDSHAKES}                        # table 8-1, those that a low-speed device can meet
OTHER = {0b0101: "SOF", 0b0111: "DATA2", 0b1111: "MDATA", 0b0110: "NYET", 0b1100: "PRE or ERR", 0b1000: "SPLIT", 0b0100: "PING"}

RULES = {
    "usb.idle": "An idle low-speed bus has D- high and D+ low (state J). Table 7-2",
    "usb.se1": "D+ and D- are never high together. 7.1.1",
    "usb.sync": "A packet starts with KJKJKJKK. 7.1.10, 8.2",
    "usb.stuff": "A 0 follows every six ones in a row, also just before the end of the packet. 7.1.9",
    "usb.jitter": "Data edges are on the bit grid of the packet: 25 ns to the next edge, 10 ns to the next edge of the same "
                  "direction. 7.1.13.1.1",
    "usb.rate": "1.5 Mbit/s, within 1.5 % from a device and 0.05 % from a host. 7.1.11",
    "usb.eop_start": "The end-of-packet SE0 starts on the bit grid, at most 40 ns early or 100 ns late. Table 7-10, TLDEOP",
    "usb.eop_width": "The end-of-packet SE0 lasts 1.25 to 1.50 us. 7.1.13.2.1",
    "usb.eop_idle": "After SE0 the sender drives J for one bit time. 7.1.7.4.1",
    "usb.eop": "A packet ends with SE0, it does not just stop. 7.1.7.4.1",
    "usb.reset": "An SE0 that is longer than an end of packet is a reset and lasts at least 10 ms. 7.1.7.5",
    "usb.pid": "The check bits of the PID are its complement, and the PID is one that low speed uses. 8.3.1, 8.6.5",
    "usb.length": "Tokens have 3 bytes, handshakes 1, data packets 3 to 11 whole bytes. 8.4.1, 8.4.4, 8.4.5",
    "usb.crc5": "The CRC of a token is right. 8.3.5.1",
    "usb.crc16": "The CRC of a data packet is right. 8.3.5.2",
    "usb.gap": "At least two bit times of its sender between the end of a packet and the next one. 7.1.18.1",
    "usb.late": "An answer starts at most 7.5 bit times of its sender after the packet it answers. 7.1.18.1",
    "usb.wait": "The host waits at least 18 bit times for an answer before it starts a new transaction. 7.1.19.1",
    "usb.order": "Packets follow the order of a transaction: token, data, handshake. 8.5",
    "usb.ignore": "Nobody answers a packet that was corrupted. 8.7.1",
    "usb.address": "A device answers only tokens with its own address, which is 0 after reset. 8.3.2, 9.4.6",
    "usb.setup": "SETUP is followed by a DATA0 with 8 bytes, and the device answers that with ACK. 8.5.3, 8.4.6.4",
    "usb.toggle": "DATA0 and DATA1 alternate, and move on only after an ACK. 8.6, 8.5.3",
    "usb.status": "The status stage of a control transfer is a DATA1 with no bytes. 8.5.3, 8.5.3.1",
    "usb.too_much": "A device never returns more bytes than wLength asked for. 9.3.5",
    "usb.cut": "The trace ends between packets, not inside one.",
}


class Packet(NamedTuple):
    time: float             # start of SYNC, ns
    end: float              # end of the SE0
    name: str               # "SETUP", "DATA0", ... or "?" if the PID is unreadable
    sender: str             # "host" or "device"
    address: int            # of a token, else None
    endpoint: int           # of a token, else None
    data: bytes             # of a data packet, else None
    good: bool              # nothing in it that makes a receiver ignore it (8.7.1)


class Transaction(NamedTuple):
    time: float
    kind: str               # "SETUP", "IN" or "OUT"
    address: int
    endpoint: int
    data: bytes             # None if there was no data packet
    pid: str                # "DATA0", "DATA1" or None
    result: str             # "ACK", "NAK", "STALL" or None for no answer


@dataclass
class UsbReport(Report):
    packets: list = field(default_factory=list)
    transactions: list = field(default_factory=list)
    resets: list = field(default_factory=list)          # (start, end) in ns
    keep_alives: list = field(default_factory=list)     # start of each lone end of packet, 11.8.4.1
    address: int = 0                                    # of the device at the end of the trace


def crc(bits, width, polynomial):
    """The CRC of 8.3.5 as a list of bits in the order they are sent."""
    top, mask = 1 << width - 1, (1 << width) - 1
    rest = mask
    for bit in bits:
        feedback = bool(rest & top) != bool(bit)
        rest = rest << 1 & mask
        if feedback:
            rest ^= polynomial
    return [1 - (rest >> i & 1) for i in reversed(range(width))]


def crc5(bits):
    return crc(bits, 5, 0b00101)


def crc16(bits):
    return crc(bits, 16, 0x8005)


def bus_states(trace, dp, dm):
    """[(start, end, "J" | "K" | "SE0" | "SE1"), ...]. An SE0 shorter than SKEW between J and K is part of the edge, which
    then counts from its middle."""
    waves = trace.wave(dp), trace.wave(dm)
    begin = max(w.times[0] for w in waves)
    names = {(0, 1): "J", (1, 0): "K", (0, 0): "SE0", (1, 1): "SE1"}
    marks = []
    for time in sorted({begin, *(t for w in waves for t in w.times if t > begin)}):
        name = names[waves[0].at(time), waves[1].at(time)]
        if not marks or marks[-1][1] != name:
            marks.append([time, name])
    n = 1
    while n + 1 < len(marks):
        (_, before), (start, name), (end, after) = marks[n - 1:n + 2]
        if name == "SE0" and end - start < SKEW and {before, after} == {"J", "K"}:
            marks[n + 1][0] = (start + end) / 2
            del marks[n]
        else:
            n += 1
    ends = [m[0] for m in marks[1:]] + [trace.end]
    return [(start, end, name) for (start, name), end in zip(marks, ends)]


def check(trace, dp="dp", dm="dm", reset_ns=RESET, answer_bits=ANSWER, transactions=True, tolerance_ns=1.0):
    """Decode all traffic. Lower reset_ns if a test bench shortens the reset to save time. With transactions=False every packet
    is judged alone, as a device's, and the rules about order, answers and toggles are left out."""
    out = UsbReport()
    states = bus_states(trace, dp, dm)
    order = _Transactions(out, answer_bits, tolerance_ns)
    slack = tolerance_ns
    n = 0
    if states[0][2] == "SE0":       # nothing attached yet, or the trace starts in a reset
        n = 1
    if n < len(states) and states[n][2] == "K":
        out.flag(states[n][0], "usb.idle", "the bus starts with D+ high, that is the idle state of full speed")

    while n < len(states):
        start, end, state = states[n]
        if state == "J":
            n += 1
        elif state == "SE1":
            out.flag(start, "usb.se1", f"both lines are high for {end - start:.0f} ns")
            n += 1
        elif state == "SE0":
            n += 1
            _lone_se0(out, order, start, end, n == len(states), reset_ns, slack)
            _after_se0(out, states, n)
        else:
            n = _packet(out, order if transactions else None, states, n, slack)
    order.close(None)
    out.address = order.address
    return out.sort()


def _lone_se0(out, order, start, end, last, reset_ns, slack):
    width = end - start
    if EOP_WIDTH[0] - slack <= width <= EOP_WIDTH[1] + slack:
        out.keep_alives.append(start)
    elif width >= reset_ns - slack:
        out.resets.append((start, end))
        order.reset()
    elif last:
        out.flag(start, "usb.cut", "the trace ends inside an SE0")
    elif width <= RESET_SEEN:
        out.flag(start, "usb.eop_width", f"SE0 lasts {width:.0f} ns")
    else:
        out.flag(start, "usb.reset", f"SE0 lasts {width / 1000:.1f} us, too long for an end of packet, too short for a reset")
        order.reset()


def _after_se0(out, states, n):
    if n < len(states) and states[n][2] != "J":
        out.flag(states[n][0], "usb.eop_idle", f"SE0 is followed by {states[n][2]}, not by J")


def _packet(out, order, states, n, slack):
    """Decode the packet whose first state is states[n]. Returns the index of the first state after its SE0."""
    edges, bits = [], []                    # edges: (time, bit number)
    start = states[n][0]
    while n < len(states) and states[n][2] in "JK":
        begin, end, _ = states[n]
        length = (end - begin) / BIT
        last = n + 1 == len(states)
        if length > 7.5 and (last or length > 1000 or _new_sync(states, n)):    # with bit stuffing seven is the most, 7.1.9
            if last and states[n][2] == "K":
                out.flag(start, "usb.cut", "the trace ends inside a packet")
            else:
                out.flag(begin, "usb.eop", f"no edge for {length:.1f} bit times and no SE0")
            if order:
                order.lost()
            return n + 1
        if last:
            out.flag(start, "usb.cut", "the trace ends inside a packet")
            return n + 1
        edges.append((begin, len(bits)))
        bits += [0] + [1] * (max(round(length), 1) - 1)
        n += 1
    se0, se0_end, state = states[n]
    if state == "SE1":
        if order:
            order.lost()
        return n                            # the main loop reports it

    flags = []
    good = True

    def bad(rule, text, time=start):
        flags.append((time, rule, text))
        return False

    if bits[:8] != [0] * 7 + [1]:
        good = bad("usb.sync", f"the packet starts with {''.join(map(str, bits[:8]))}, not 00000001")
    data, ones, stuffed = [], 0, False
    for bit in bits:
        if ones == 6:
            ones, stuffed = 0, False
            if bit:
                good = bad("usb.stuff", "seven ones in a row")
                data.append(bit)
            continue
        ones = ones + 1 if bit else 0
        stuffed = ones == 6
        data.append(bit)
    if stuffed:
        # A receiver must take this packet (7.1.9.1), but a sender must not send it.
        bad("usb.stuff", "six ones before the end of the packet and no 0 after them", se0)
    name, address, endpoint, payload, fine = _fields(data[8:], bad)
    good &= fine

    sender = order.sender(name) if order else "device"
    for item in flags:
        out.flag(*item)
    _timing(out, edges, len(bits), se0, sender, slack)
    width = se0_end - se0
    ended = n + 1 < len(states)
    if not ended:
        out.flag(start, "usb.cut", "the trace ends inside an end of packet")
    elif not EOP_WIDTH[0] - slack <= width <= EOP_WIDTH[1] + slack:
        out.flag(se0, "usb.eop_width", f"SE0 lasts {width:.0f} ns")
    _after_se0(out, states, n + 1)
    packet = Packet(start, se0_end, name, sender, address, endpoint, payload, good)
    out.packets.append(packet)
    if order:
        order.add(packet)
    return n + 1


def _new_sync(states, n):
    """Whether the bus rests in states[n] and a new packet begins after it, so that the packet before had no end."""
    following = states[n + 1:n + 7]
    return states[n][2] == "J" and len(following) == 6 and all(
        state in "JK" and round((end - start) / BIT) == 1 for start, end, state in following)


def _fields(bits, bad):
    """Take the bits after SYNC apart. Returns name, address, endpoint, data and whether a receiver may use the packet."""
    if len(bits) < 8:
        return "?", None, None, None, bad("usb.length", f"only {len(bits)} bits after SYNC")
    pid, inverse = from_lsb(bits[:4]), from_lsb(bits[4:8])
    if pid ^ inverse != 15:
        return "?", None, None, None, bad("usb.pid", f"PID {pid:04b} has the check bits {inverse:04b}")
    if pid not in NAMES:
        name = OTHER.get(pid, "reserved")
        return name, None, None, None, bad("usb.pid", f"PID {pid:04b} ({name}) is not used at low speed")
    name, rest = NAMES[pid], bits[8:]
    if pid in HANDSHAKES:
        return name, None, None, None, not rest or bad("usb.length", f"{name} with {len(rest)} more bits")
    if pid in TOKENS:
        if len(rest) != 16:
            return name, None, None, None, bad("usb.length", f"{name} with {len(rest)} bits after the PID, need 16")
        good = crc5(rest[:11]) == rest[11:] or bad("usb.crc5", f"CRC of {name} is wrong")
        return name, from_lsb(rest[:7]), from_lsb(rest[7:11]), None, good
    if len(rest) < 16 or len(rest) % 8:
        return name, None, None, None, bad("usb.length", f"{name} with {len(rest)} bits after the PID")
    payload = bytes(from_lsb(rest[i:i + 8]) for i in range(0, len(rest) - 16, 8))
    good = crc16(rest[:-16]) == rest[-16:] or bad("usb.crc16", f"CRC of {name} is wrong")
    if len(payload) > MAX_DATA:
        good = bad("usb.length", f"{name} with {len(payload)} bytes, low speed allows {MAX_DATA}")
    return name, None, None, payload, good


def _timing(out, edges, count, se0, sender, slack):
    """Bit time, jitter and the start of SE0, measured against the best bit grid through the edges of this packet."""
    m = len(edges)
    if m < 4:
        return
    mean_t, mean_n = sum(t for t, _ in edges) / m, sum(n for _, n in edges) / m
    bit = sum((n - mean_n) * (t - mean_t) for t, n in edges) / sum((n - mean_n) ** 2 for _, n in edges)
    span = (edges[-1][1] - edges[0][1]) * BIT
    allowed = RATE[sender] + (PAIR_JITTER + slack) / span         # jitter at both ends of a short packet also moves the slope
    if abs(bit / BIT - 1) > allowed:
        out.flag(edges[0][0], "usb.rate", f"{1000 / bit:.4f} Mbit/s from the {sender} ({100 * (BIT / bit - 1):+.2f} %)")
        return
    for step, limit in ((1, NEXT_JITTER), (2, PAIR_JITTER)):
        for (t0, n0), (t1, n1) in zip(edges, edges[step:]):
            error = t1 - t0 - (n1 - n0) * bit
            if abs(error) > limit + slack:
                out.flag(t1, "usb.jitter", f"edge {error:+.0f} ns off, counted from {step} edge{'s' * (step > 1)} before")
                return
    t, n = edges[-1]
    error = se0 - t - (count - n) * bit
    low, high = EOP_START[sender]
    if not low - slack <= error <= high + slack:
        out.flag(se0, "usb.eop_start", f"SE0 starts {error:+.0f} ns off the bit grid")


class _Transactions:
    """Follows tokens, data and handshakes, the address of the device and the data toggles."""

    def __init__(self, out, answer_bits, slack):
        self.out, self.answer_bits, self.slack = out, answer_bits, slack
        self.previous = None        # the last packet
        self.token = self.data = None
        self.control = None         # the control transfer that is running
        self.toggles = {}           # (endpoint, direction): the next data PID of an endpoint other than 0
        self.address = 0

    def reset(self):
        self.close(None)
        self.previous = self.control = None
        self.toggles, self.address = {}, 0

    def lost(self):
        self.close(None)
        self.previous = None

    def expects(self):
        """Who sends the next packet of the open transaction, or None."""
        if self.token is None:
            return None
        if self.data is None:
            return "device" if self.token.name == "IN" else "host"
        return "host" if self.token.name == "IN" else "device"

    def sender(self, name):
        return "host" if name in TOKENS.values() else self.expects() or "host"

    def close(self, result):
        if self.token and self.token.good:
            t, d = self.token, self.data
            self.out.transactions.append(Transaction(t.time, t.name, t.address, t.endpoint, d and d.data, d and d.name, result))
        self.token = self.data = None

    def add(self, packet):
        out, before = self.out, self.previous
        self.previous = packet
        gap = None if before is None else (packet.time - before.end) / BIT
        slack = self.slack / BIT
        rate = RATE[packet.sender]          # the bit times are those of the packet that follows, 7.1.18.1
        if gap is not None and gap * (1 + rate) < GAP - slack:
            out.flag(packet.time, "usb.gap", f"{packet.name} starts {gap:.2f} bit times after the packet before")
        is_data, is_handshake = packet.name in DATA.values(), packet.name in HANDSHAKES.values()
        expected = self.expects()

        if packet.name in TOKENS.values():
            if expected == "device" and gap < TIMEOUT - slack:
                out.flag(packet.time, "usb.wait", f"the host waited only {gap:.1f} bit times for an answer")
            if expected == "host" and self.token.name != "IN" and self.token.good:
                out.flag(packet.time, "usb.order", f"{self.token.name} was not followed by data")
            self.close(None)
            self.token = packet
            return

        if packet.name == "?" or not (is_data or is_handshake):
            # Unreadable. It takes the place of whatever was due, and its receiver must stay silent.
            if expected is None:
                self.token = packet
            elif self.data is None:
                self.data = packet
            else:
                self.close(None)
            return
        if expected is None:
            out.flag(packet.time, "usb.order", f"{packet.name} without a token before it")
            return
        if gap is not None and gap * (1 - rate) > self.answer_bits + slack:
            out.flag(packet.time, "usb.late", f"{packet.name} starts {gap:.1f} bit times after the packet before")
        if not self.token.good and packet.sender == "device":
            out.flag(packet.time, "usb.ignore", f"{packet.name} answers a corrupted token")
            self.close(None)
            return
        if packet.sender == "device" and self.token.address != self.address:
            out.flag(packet.time, "usb.address", f"answer to address {self.token.address}, the device has {self.address}")
        if self.data is not None and not self.data.good:
            out.flag(packet.time, "usb.ignore", f"{packet.name} answers a corrupted packet")
            self.close(packet.name)
            return

        if self.data is None:
            if is_data:
                self.data = packet
                if packet.good and self.token.good:
                    self._data(packet)
            elif self.token.name == "IN" and packet.name in ("NAK", "STALL"):
                self.close(packet.name)
            else:
                out.flag(packet.time, "usb.order", f"{packet.name} after {self.token.name}, need data")
                self.close(packet.name)
            return
        if is_data or (self.token.name == "IN" and packet.name != "ACK"):
            out.flag(packet.time, "usb.order", f"{packet.name} from the {packet.sender} after a data packet")
            self.close(None)
            return
        if self.token.name == "SETUP" and packet.name != "ACK":
            out.flag(packet.time, "usb.setup", f"the device answers SETUP with {packet.name}")
        if packet.good and packet.name == "ACK":
            self._accepted()
        self.close(packet.name)

    def _stage(self):
        """"data" or "status" for a transaction on the control endpoint after its SETUP."""
        return "data" if self.control["size"] and self.token.name == self.control["direction"] else "status"

    def _data(self, packet):
        """Judge a data packet that arrived whole."""
        out, token = self.out, self.token
        if token.name == "SETUP":
            if packet.name != "DATA0" or len(packet.data) != 8:
                out.flag(packet.time, "usb.setup", f"SETUP is followed by {packet.name} with {len(packet.data)} bytes")
            return
        if token.endpoint == 0:
            c = self.control
            if c is None:
                return
            if self._stage() == "status":
                if packet.name != "DATA1" or packet.data:
                    out.flag(packet.time, "usb.status", f"status stage with {packet.name} and {len(packet.data)} bytes")
                return
            if packet.name != c["next"]:
                out.flag(packet.time, "usb.toggle", f"{packet.name}, {c['next']} is due")
            if token.name == "IN" and c["done"] + len(packet.data) > c["size"]:
                out.flag(packet.time, "usb.too_much", f"{c['done'] + len(packet.data)} bytes, wLength is {c['size']}")
            return
        due = self.toggles.setdefault((token.endpoint, token.name), packet.name)
        if packet.name != due:
            out.flag(packet.time, "usb.toggle", f"{packet.name} on endpoint {token.endpoint}, {due} is due")

    def _accepted(self):
        """The data packet of this transaction was taken: move on."""
        token, data = self.token, self.data
        other = {"DATA0": "DATA1", "DATA1": "DATA0"}[data.name]
        if token.name == "SETUP":
            if len(data.data) == 8:
                self.control = {"request": data.data, "size": int.from_bytes(data.data[6:8], "little"), "next": "DATA1", "done": 0,
                                "direction": "IN" if data.data[0] & 0x80 else "OUT"}
            return
        if token.endpoint:
            self.toggles[token.endpoint, token.name] = other
            return
        c = self.control
        if c is None:
            return
        if self._stage() == "data":
            c["next"], c["done"] = other, c["done"] + len(data.data)
            return
        self.control = None
        kind, request, value = c["request"][0], c["request"][1], int.from_bytes(c["request"][2:4], "little")
        if (kind, request) == (0, 5):           # SET_ADDRESS works from the end of the status stage on. 9.4.6
            self.address = value & 0x7F
        elif (kind, request) == (0, 9):         # SET_CONFIGURATION starts all toggles at DATA0. 9.1.1.5
            self.toggles = _StartAtZero()


class _StartAtZero(dict):
    """Toggles of a device that was just configured: every endpoint begins with DATA0."""

    def setdefault(self, key, _):
        return super().setdefault(key, "DATA0")
