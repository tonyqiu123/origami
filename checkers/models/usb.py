"""USB low speed: a host port that enumerates a device, and a device with a control and an interrupt endpoint.

Source: Universal Serial Bus Specification, revision 2.0. Clause numbers are from it.

Both drive D+ and D- and release them after each packet. The resting level comes from resistors: D- is pulled up by a low-speed
device, D+ is pulled down by the port (7.1.5). In `Bench` that is pulls={"dp": 0, "dm": 1}, and {"dp": 0, "dm": 0} with no device.
"""
from typing import NamedTuple

from ..trace import bits_lsb
from ..usb import BIT, DATA, NAMES, TOKENS, _fields, crc5, crc16
from .base import Model, Wait

PIDS = {name: pid for pid, name in NAMES.items()}
LINE = {(0, 1): "J", (1, 0): "K", (0, 0): "SE0", (1, 1): "SE1"}
LEVELS = {"J": (0, 1), "K": (1, 0), "SE0": (0, 0), "Z": (None, None)}
OTHER = {"J": "K", "K": "J"}


def packet_bits(name, address=0, endpoint=0, data=b""):
    """The bits of a packet from the PID to the CRC, before bit stuffing."""
    pid = PIDS[name]
    bits = bits_lsb(pid, 4) + bits_lsb(pid ^ 15, 4)
    if name in TOKENS.values():
        field = bits_lsb(address, 7) + bits_lsb(endpoint, 4)
        bits += field + crc5(field)
    elif name in DATA.values():
        field = [b for byte in data for b in bits_lsb(byte, 8)]
        bits += field + crc16(field)
    return bits


def stuff(bits):
    """Insert a 0 after every six ones. 7.1.9"""
    out, ones = [], 0
    for bit in bits:
        out.append(bit)
        ones = ones + 1 if bit else 0
        if ones == 6:
            out.append(0)
            ones = 0
    return out


class Received(NamedTuple):
    name: str               # as in checkers.usb, "?" if unreadable
    address: int
    endpoint: int
    data: bytes
    good: bool


class _Port(Model):
    """Sending and receiving, the same for both ends."""
    inputs = ("dp", "dm")

    def __init__(self, pins, speed_error):
        self.outputs = {"dp": None, "dm": None}
        super().__init__(pins)
        self.bit = BIT / (1 + speed_error)
        self.ended = float("-inf")      # when the last end of packet on the wire was over (SE0 to J)
        self.tamper = {}                # {packet name: [function(bits) -> bits, ...]}, each used once, to send broken packets

    def _line(self, pins=None):
        pins = pins or self.pins
        return LINE[pins["dp"], pins["dm"]]

    def _put(self, state):
        self.drives["dp"], self.drives["dm"] = LEVELS[state]

    def _pause(self, bits):
        """Wait until `bits` bit times after the end of the last packet."""
        yield Wait(until=self.ended + bits * self.bit)

    def _strobe(self):
        """An end of packet: SE0 for two bit times, J for one, then release. 7.1.7.4.1"""
        t = self.now
        self._put("SE0")
        yield Wait(until=t + 2 * self.bit)
        self._put("J")
        self.ended = self.now
        yield Wait(until=t + 3 * self.bit)
        self._put("Z")

    def _send(self, name, **fields):
        bits = packet_bits(name, **fields)
        if self.tamper.get(name):
            bits = self.tamper[name].pop(0)(bits)
        yield from self._send_raw(stuff([0] * 7 + [1] + bits))      # SYNC, 7.1.10

    def _send_raw(self, bits):
        level, t = "J", self.now
        for bit in bits:
            level = level if bit else OTHER[level]                  # NRZI, 7.1.8
            self._put(level)
            t += self.bit
            yield Wait(until=t)
        yield from self._strobe()

    def _receive(self):
        """Take the packet whose first K is on the wire now. Returns Received."""
        level, symbols, sample = "K", [], self.now + BIT / 2
        while True:
            yield Wait(until=sample, when=lambda pins: self._line(pins) != level)
            if self._line() != level:           # every edge sets the clock again
                level, sample = self._line(), self.now + BIT / 2
                continue
            if level == "SE0":
                break
            symbols.append(level)
            sample += BIT
            if level == "SE1" or symbols[-9:] == [level] * 9:       # not a packet
                yield Wait(when=lambda pins: self._line(pins) == "J")
                self.ended = self.now
                return Received("?", None, None, None, False)
        yield Wait(when=lambda pins: self._line(pins) != "SE0")
        self.ended = self.now
        bits = [int(a == b) for a, b in zip(["J"] + symbols, symbols)]
        good, data, ones = bits[:8] == [0] * 7 + [1], [], 0
        for bit in bits:
            if ones == 6:
                good, ones = good and not bit, 0
                continue
            data.append(bit)
            ones = ones + 1 if bit else 0
        name, address, endpoint, payload, fine = _fields(data[8:], lambda *_: False)
        return Received(name, address, endpoint, payload, bool(good and fine))


class Result(NamedTuple):
    time: float
    what: str
    status: str             # "ok", "STALL", "no answer", "NAK" (gave up) or "bad data"
    data: bytes

    @property
    def ok(self):
        return self.status == "ok"


class UsbHost(_Port):
    """A host port for one low-speed device. Queue work with the methods below, results come in order in `results`.

    The times are the ones the specification asks for. Shorter ones save simulation time, a device may not care.
    `device` describes what enumerate() found.
    """

    def __init__(self, debounce_ns=100e6, reset_ns=10e6, recovery_ns=10e6, address_ns=2e6, answer_bits=3.0, nak_limit=100,
                 pins=None):
        super().__init__(pins, 0.0)
        self.debounce, self.reset_ns, self.recovery, self.address_ns = debounce_ns, reset_ns, recovery_ns, address_ns
        self.answer_bits, self.nak_limit = answer_bits, nak_limit
        self.results = []
        self.device = {}
        self.address = 0
        self._toggles = {}
        self._jobs = []
        self._frame = None          # when the next keep-alive is due, None while the port is not enabled
        self.spawn(self._run())

    # work

    def enumerate(self, address=5):
        """Wait for a device, reset it, read its descriptors, give it an address and configure it. 9.1.2"""
        self._jobs.append(("enumerate", self._enumerate(address)))

    def reset(self):
        self._jobs.append(("reset", self._reset()))

    def control(self, setup, data=b""):
        """One control transfer. `setup` is the 8 bytes of table 9-2."""
        self._jobs.append(("control", self._control(bytes(setup), bytes(data))))

    def read(self, endpoint, tries=1, every_ns=1e6):
        """Poll an interrupt endpoint until it has data, at most `tries` times. 8.5.4"""
        self._jobs.append((f"read {endpoint}", self._poll(endpoint, tries, every_ns)))

    def raw(self, bits):
        """Send any bits after SYNC, with no bit stuffing added, and report what comes back."""
        self._jobs.append(("raw", self._raw(list(bits))))

    @property
    def idle(self):
        return not self._jobs

    # processes

    def _run(self):
        while True:
            yield Wait(until=self._frame, when=lambda pins: self._jobs)
            yield from self._keep_alive()
            if not self._jobs:
                continue
            what, job = self._jobs[0]
            start = self.now
            status, data = yield from job
            self.results.append(Result(start, what, status, data))
            self._jobs.pop(0)

    def _keep_alive(self):
        """One low-speed end of packet in every frame, so that the device does not go to sleep. 11.8.4.1"""
        if self._frame is not None and self.now >= self._frame:
            yield from self._pause(self.answer_bits)
            yield from self._strobe()
            while self._frame <= self.now:
                self._frame += 1e6

    def _sleep(self, ns):
        end = self.now + ns
        while self._frame is not None and self._frame < end:
            yield Wait(until=self._frame)
            yield from self._keep_alive()
        yield Wait(until=end)

    def _reset(self):
        self._frame = None
        self._put("SE0")
        yield Wait(until=self.now + self.reset_ns)
        self._put("Z")
        self.ended = self.now
        self.address, self._toggles = 0, {}
        self._frame = self.now + 1e6
        yield from self._sleep(self.recovery)       # 7.1.7.5
        return "ok", b""

    def _answer(self):
        """The packet that answers what was just sent, or None after 18 bit times. 7.1.19.1"""
        yield Wait(until=self.ended + 18 * BIT, when=lambda pins: self._line(pins) == "K")
        if self._line() != "K":
            return None
        return (yield from self._receive())

    def _transaction(self, kind, endpoint, pid=None, data=b""):
        """One transaction with retries. Returns the status and, for IN, the name and data of the packet."""
        errors = naks = 0
        while True:
            yield from self._keep_alive()
            yield from self._pause(self.answer_bits)
            yield from self._send(kind, address=self.address, endpoint=endpoint)
            if kind != "IN":
                yield from self._pause(self.answer_bits)
                yield from self._send(pid, data=data)
            answer = yield from self._answer()
            if answer is not None and answer.good:
                if kind == "IN" and answer.name in DATA.values():
                    yield from self._pause(self.answer_bits)
                    yield from self._send("ACK")
                    return "ok", answer.name, answer.data
                if answer.name == "ACK" and kind != "IN":
                    return "ok", None, b""
                if answer.name == "STALL" and kind != "SETUP":
                    return "STALL", None, b""
                if answer.name == "NAK" and kind != "SETUP":
                    naks += 1
                    if naks > self.nak_limit:
                        return "NAK", None, b""
                    yield from self._sleep(20 * BIT)
                    continue
            errors += 1
            if errors == 3:                                 # 10.2.6
                return "no answer", None, b""
            yield Wait(until=self.ended + 18 * BIT)         # the device gives up in this time, 7.1.19.1

    def _read(self, endpoint, pid):
        """An IN transaction that wants the data packet `pid`. A repeated old one is acknowledged and dropped. 8.6.4"""
        for _ in range(3):
            status, name, data = yield from self._transaction("IN", endpoint)
            if status != "ok" or name == pid:
                return status, data
        return "bad data", b""

    def _control(self, setup, data=b""):
        status, _, _ = yield from self._transaction("SETUP", 0, "DATA0", setup)
        if status != "ok":
            return status, b""
        size, pid, got = int.from_bytes(setup[6:8], "little"), "DATA1", b""
        flip = {"DATA0": "DATA1", "DATA1": "DATA0"}
        reading = bool(setup[0] & 0x80) and size > 0
        if reading:
            while len(got) < size:
                status, part = yield from self._read(0, pid)
                if status != "ok":
                    return status, got
                got, pid = got + part, flip[pid]
                if len(part) < 8:                           # a short packet ends the data stage. 5.5.3
                    break
            status, _, _ = yield from self._transaction("OUT", 0, "DATA1")
            return status if status != "ok" or len(got) <= size else "bad data", got
        for i in range(0, size, 8):
            status, _, _ = yield from self._transaction("OUT", 0, pid, data[i:i + 8])
            if status != "ok":
                return status, b""
            pid = flip[pid]
        status, part = yield from self._read(0, "DATA1")
        return "bad data" if part else status, b""

    def _descriptor(self, kind, size):
        """GET_DESCRIPTOR, 9.4.3."""
        status, data = yield from self._control(bytes([0x80, 6, 0, kind, 0, 0, size & 255, size >> 8]))
        if status == "ok" and (len(data) < 2 or data[1] != kind):
            status = "bad data"
        return status, data

    def _enumerate(self, address):
        self.device = {}
        while True:                                         # the line must be J for all of the debounce time. 7.1.7.3
            yield Wait(when=lambda pins: self._line(pins) == "J")
            end = self.now + self.debounce
            yield Wait(until=end, when=lambda pins: self._line(pins) != "J")
            if self._line() == "J":
                break
        yield from self._reset()
        status, head = yield from self._descriptor(1, 8)
        if status != "ok":
            return status, head
        if len(head) < 8 or head[0] != 18 or head[7] != 8:  # low speed has 8 byte packets on endpoint 0. 5.5.3
            return "bad data", head
        status, _ = yield from self._control(bytes([0, 5, address, 0, 0, 0, 0, 0]))
        if status != "ok":
            return status, b""
        yield from self._sleep(self.address_ns)             # 9.2.6.3
        self.address = address
        status, full = yield from self._descriptor(1, 18)
        if status != "ok" or len(full) != 18:
            return "bad data" if status == "ok" else status, full
        status, head = yield from self._descriptor(2, 9)
        if status != "ok" or len(head) != 9:
            return "bad data" if status == "ok" else status, head
        size = head[2] | head[3] << 8
        status, tree = yield from self._descriptor(2, size)
        if status != "ok" or len(tree) != size:
            return "bad data" if status == "ok" else status, tree
        status, _ = yield from self._control(bytes([0, 9, tree[5], 0, 0, 0, 0, 0]))
        if status != "ok":
            return status, b""
        self._toggles = {}
        self.device = {"address": address, "device": full, "configuration": tree}
        return "ok", full

    def _poll(self, endpoint, tries, every_ns):
        limit, self.nak_limit = self.nak_limit, 0
        status, data = "NAK", b""
        for n in range(tries):
            if n:
                yield from self._sleep(every_ns)
            due = self._toggles.get(endpoint, "DATA0")
            status, data = yield from self._read(endpoint, due)
            if status == "ok":
                self._toggles[endpoint] = "DATA1" if due == "DATA0" else "DATA0"
            if status != "NAK":
                break
        self.nak_limit = limit
        return status, data

    def _raw(self, bits):
        yield from self._pause(self.answer_bits)
        yield from self._send_raw([0] * 7 + [1] + bits)
        answer = yield from self._answer()
        if answer is None:
            return "no answer", b""
        return answer.name, answer.data or b""


class UsbDevice(_Port):
    """A low-speed device. `descriptors` maps (type, index) to bytes. Queue interrupt data with `reports[endpoint].append(bytes)`.

    `written` collects (setup, data) of requests the model does not know, which it accepts if they have no data to return.
    """

    def __init__(self, descriptors, endpoints=(1,), speed_error=0.0, answer_bits=4.0, busy=0, pins=None):
        """busy: how many times each data or status stage is answered with NAK first."""
        super().__init__(pins, speed_error)
        self.descriptors, self.answer_bits, self.busy = descriptors, answer_bits, busy
        self.reports = {n: [] for n in endpoints}
        self.written = []
        self._power_on()
        self.spawn(self._run())

    def _power_on(self):
        self.address, self.configuration = 0, 0
        self._toggles = {n: "DATA0" for n in self.reports}
        self._setup, self._reply, self._taken, self._pid, self._stalled, self._naks = None, b"", b"", "DATA1", False, 0

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._line(pins) == "J")
            packet = yield from self._next(None)
            if packet is None or not packet.good or packet.name not in TOKENS.values() or packet.address != self.address:
                continue
            if packet.endpoint != 0 and (packet.endpoint not in self.reports or not self.configuration):
                continue
            if packet.name == "IN":
                yield from self._in(packet.endpoint)
            else:
                yield from self._out(packet)

    def _next(self, timeout_bits):
        """The next packet, or None after a reset, a keep-alive or the timeout."""
        until = None if timeout_bits is None else self.ended + timeout_bits * BIT
        yield Wait(until=until, when=lambda pins: self._line(pins) != "J")
        line = self._line()
        if line == "K":
            return (yield from self._receive())
        if line == "SE0":
            start = self.now
            yield Wait(when=lambda pins: self._line(pins) != "SE0")
            self.ended = self.now
            if self.now - start >= 2500:                    # 7.1.7.5
                self._power_on()
        return None

    def _reply_with(self, name, **fields):
        yield from self._pause(self.answer_bits)
        yield from self._send(name, **fields)

    def _acknowledged(self):
        answer = yield from self._next(17)
        return answer is not None and answer.good and answer.name == "ACK"

    def _is_busy(self):
        self._naks += 1
        if self._naks <= self.busy:
            return True
        self._naks = 0
        return False

    def _in(self, endpoint):
        flip = {"DATA0": "DATA1", "DATA1": "DATA0"}
        if endpoint:
            if not self.reports[endpoint]:
                yield from self._reply_with("NAK")
                return
            yield from self._reply_with(self._toggles[endpoint], data=self.reports[endpoint][0])
            if (yield from self._acknowledged()):
                self.reports[endpoint].pop(0)
                self._toggles[endpoint] = flip[self._toggles[endpoint]]
            return
        if self._stalled or self._setup is None:
            yield from self._reply_with("STALL")
            return
        if self._is_busy():
            yield from self._reply_with("NAK")
            return
        size = int.from_bytes(self._setup[6:8], "little")
        if size and self._setup[0] & 0x80:                  # data stage of a control read
            part = self._reply[:8]
            yield from self._reply_with(self._pid, data=part)
            if (yield from self._acknowledged()):
                self._reply, self._pid = self._reply[8:], flip[self._pid]
            return
        yield from self._reply_with("DATA1", data=b"")      # status stage
        if (yield from self._acknowledged()):
            self._finish()

    def _out(self, token):
        packet = yield from self._next(17)
        if packet is None or not packet.good or packet.name not in DATA.values():
            return
        if token.name == "SETUP":
            if len(packet.data) == 8 and token.endpoint == 0:
                yield from self._reply_with("ACK")
                self._begin(packet.data)
            return
        if token.endpoint or self._stalled or self._setup is None:
            yield from self._reply_with("STALL")
            return
        if self._is_busy():
            yield from self._reply_with("NAK")
            return
        if not self._setup[0] & 0x80 and packet.name == self._pid:      # data stage of a control write
            self._taken += packet.data
            self._pid = "DATA0" if self._pid == "DATA1" else "DATA1"
        yield from self._reply_with("ACK")

    def _begin(self, setup):
        """A new request, 9.4. A known one gets its answer ready, a read that is not known gets STALL."""
        self._setup, self._reply, self._taken, self._pid, self._stalled, self._naks = setup, b"", b"", "DATA1", False, 0
        size = int.from_bytes(setup[6:8], "little")
        if setup[0] & 0x80 and size:
            reply = None
            if setup[:2] == b"\x80\x06":
                reply = self.descriptors.get((setup[3], setup[2]))
            elif setup[:2] == b"\x80\x08":
                reply = bytes([self.configuration])
            elif setup[:2] == b"\x80\x00":
                reply = b"\0\0"
            self._stalled = reply is None
            self._reply = (reply or b"")[:size]

    def _finish(self):
        """The status stage of a write is over: now the request takes effect. 9.4.6"""
        setup, self._setup = self._setup, None
        if setup[:2] == b"\x00\x05":
            self.address = setup[2] & 0x7F
        elif setup[:2] == b"\x00\x09":
            self.configuration = setup[2]
            self._toggles = {n: "DATA0" for n in self.reports}
        else:
            self.written.append((setup, self._taken))
