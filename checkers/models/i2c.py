"""An I2C EEPROM target, a device that stretches the clock, and an I2C controller.

EEPROM behaviour: Microchip 24AA02/24LC02B data sheet (DS21709C). Bus rules and times: NXP UM10204 revision 6.
"""
from dataclasses import dataclass, field

from ..i2c import HOLD_NS, LIMITS
from ..trace import bits_msb, from_msb
from .base import Model, Wait


class Eeprom(Model):
    """256 bytes in pages of 8. It is busy for write_ns after a write and gives no acknowledge then.

    The real part answers to all of 0x50 to 0x57. Set mask=0x78 for that, by default only `address` answers.
    data_ns is tAA, SCL falling to SDA valid: 300 at least, 900 at most in Fast-mode. stretch_ns holds SCL LOW for that
    long after each acknowledge (the real part does not stretch).
    """
    inputs = ("scl", "sda")
    outputs = {"scl": None, "sda": None}

    def __init__(self, address=0x50, mask=0x7F, size=256, page=8, data_ns=600.0, write_ns=5_000_000.0, stretch_ns=0.0,
                 pins=None):
        super().__init__(pins)
        self.memory = bytearray(b"\xff" * size)
        self.address, self.mask, self.page = address, mask, page
        self.data_ns, self.write_ns, self.stretch_ns = data_ns, write_ns, stretch_ns
        self.pointer = 0
        self.busy_until = 0.0
        self._state = "idle"        # idle, address, write, read
        self._bits, self._out, self._written = [], [], None
        self._clocks = 0            # falling SCL edges since the byte began

    def on_change(self, old, new):
        scl, sda = old["scl"], old["sda"]
        if scl and not new["scl"]:
            self._fall(sda)
            scl = 0
        if sda != new["sda"] and scl:
            if new["sda"]:
                self._stop()
            else:
                self._begin()
        # A rising SCL needs no action: the bit is taken when SCL falls, SDA is steady in between.

    def _begin(self):
        self._state, self._bits, self._clocks, self._written = "address", [], -1, None
        self.drive("sda", None)

    def _stop(self):
        if self._state == "write" and self._written:
            base = self.pointer - self.pointer % self.page
            for value in self._written:
                self.memory[self.pointer] = value
                self.pointer = base + (self.pointer + 1 - base) % self.page
            self.busy_until = self.now + self.write_ns
        self._state = "idle"
        self.drive("sda", None)

    def _fall(self, bit):
        """SCL fell and `bit` was on SDA before. The fall right after a START carries no bit."""
        if self._state == "idle":
            return
        self._clocks += 1
        if self._clocks == 0:
            return
        if self._clocks <= 8:
            self._bits.append(bit)
        if self._state == "read":
            if self._clocks < 8:
                self._send(self._out[self._clocks])
            elif self._clocks == 8:
                self._send(None)                            # let the controller acknowledge
            elif bit:
                self._state = "idle"                        # not acknowledged: the read is over
            else:
                self._load()
        elif self._clocks == 8:
            if self._accept(from_msb(self._bits)):
                self._send(0)
            else:
                self._state = "idle"
        elif self._clocks == 9:
            if self._reading:
                self._state = "read"
                self._load()
            else:
                self._state = "write"
                self._send(None)
                self._next()

    def _accept(self, value):
        """A whole byte came in. True to acknowledge it."""
        if self._state == "address":
            self._reading = bool(value & 1)
            return (value >> 1 ^ self.address) & self.mask == 0 and self.now >= self.busy_until
        if self._written is None:
            self.pointer = value % len(self.memory)
            self._written = []
        else:
            self._written.append(value)
        return True

    def _load(self):
        self._out = bits_msb(self.memory[self.pointer], 8)
        self.pointer = (self.pointer + 1) % len(self.memory)
        self._send(self._out[0])
        self._next()

    def _next(self):
        self._bits, self._clocks = [], 0
        if self.stretch_ns:
            self.drive("scl", 0)
            self.drive("scl", None, self.stretch_ns)

    def _send(self, bit):
        self.drive("sda", 0 if bit == 0 else None, self.data_ns)


class ClockStretcher(Model):
    """Holds SCL LOW after every falling edge, for the times in `holds` (ns) in turn. A time that is shorter than the LOW of the
    controller changes nothing. A target may do this for every bit. UM10204 3.1.9"""
    inputs = ("scl",)
    outputs = {"scl": None}

    def __init__(self, holds=(), pins=None):
        super().__init__(pins)
        self.holds = list(holds)
        self._count = 0

    def on_change(self, old, new):
        if old["scl"] and not new["scl"] and self.holds:
            self.drive("scl", 0)
            self.drive("scl", None, self.holds[self._count % len(self.holds)])
            self._count += 1


@dataclass
class I2cResult:
    time: float
    kind: str                   # write, read, write_read
    address: int
    acks: list = field(default_factory=list)    # one for each byte the target had to acknowledge, address first
    data: list = field(default_factory=list)    # bytes read
    error: str = ""             # "nack" or "timeout"

    @property
    def ok(self):
        return not self.error


class I2cController(Model):
    """A single controller. Queue `write`, `read` and `write_read`, results come in order in `results`.

    All times are the shortest that Table 10 allows for the speed, except SCL, which runs at f_scl with 60 % LOW. It
    waits for a target that stretches the clock.
    """
    inputs = ("scl", "sda")
    outputs = {"scl": None, "sda": None}

    def __init__(self, speed="standard", f_scl=None, hold_ns=HOLD_NS, timeout_ns=25e6, pins=None):
        super().__init__(pins)
        self.limits = LIMITS[speed]
        period = 1e9 / (f_scl or self.limits.f_scl)
        self.low, self.high = 0.6 * period, 0.4 * period
        self.hold, self.timeout = hold_ns, timeout_ns
        self.results = []
        self._queue = []
        self.spawn(self._run())

    def write(self, address, data):
        self._queue.append(("write", address, list(data), 0))

    def read(self, address, count):
        self._queue.append(("read", address, [], count))

    def write_read(self, address, data, count):
        """A write, a repeated START and a read, as for a random read of a memory. UM10204 3.1.10"""
        self._queue.append(("write_read", address, list(data), count))

    @property
    def idle(self):
        return not self._queue and self.next_time is None

    class _Stuck(Exception):
        pass

    def _raise_scl(self):
        """Let go of SCL and wait until it is really HIGH. Returns that time."""
        self.drives["scl"] = None
        limit = self.now + self.timeout
        yield Wait(until=limit, when=lambda pins: pins["scl"] == 1)
        if not self.pins["scl"]:
            raise self._Stuck
        return self.now

    def _bit(self, level):
        """One clock. SCL is LOW when this starts and when it ends. Returns the level seen on SDA."""
        fell = self.now
        yield Wait(until=fell + self.hold)
        self.drives["sda"] = None if level else 0
        yield Wait(until=fell + self.low)
        rose = yield from self._raise_scl()
        yield Wait(until=rose + self.high / 2)
        seen = self.pins["sda"]
        yield Wait(until=rose + self.high)
        self.drives["scl"] = 0
        return seen

    def _byte(self, value):
        for level in bits_msb(value, 8):
            yield from self._bit(level)
        return (yield from self._bit(1)) == 0

    def _start(self):
        """START from a free bus, or a repeated START if SCL is LOW."""
        if self.drives["scl"] == 0:
            fell = self.now
            yield Wait(until=fell + self.hold)
            self.drives["sda"] = None
            yield Wait(until=fell + self.low)
            rose = yield from self._raise_scl()
            yield Wait(until=rose + self.limits.su_sta)
        self.drives["sda"] = 0
        yield Wait(until=self.now + self.limits.hd_sta)
        self.drives["scl"] = 0

    def _stop(self):
        fell = self.now
        yield Wait(until=fell + self.hold)
        self.drives["sda"] = 0
        yield Wait(until=fell + self.low)
        rose = yield from self._raise_scl()
        yield Wait(until=rose + self.limits.su_sto)
        self.drives["sda"] = None
        yield Wait(until=self.now + self.limits.buf)

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._queue and pins["scl"] and pins["sda"])
            kind, address, data, count = self._queue.pop(0)
            result = I2cResult(self.now, kind, address)
            try:
                yield from self._message(result, data, count)
            except self._Stuck:
                result.error = "timeout"
                self.drives.update(scl=None, sda=None)
            self.results.append(result)

    def _message(self, result, data, count):
        parts = []
        if result.kind != "read":
            parts.append([result.address << 1, *data])
        if result.kind != "write":
            parts.append([result.address << 1 | 1])
        for part in parts:
            yield from self._start()
            for value in part:
                result.acks.append((yield from self._byte(value)))
                if not result.acks[-1]:
                    result.error = "nack"
                    yield from self._stop()
                    return
        if result.kind != "write":
            for n in range(count):
                bits = []
                for _ in range(8):
                    bits.append((yield from self._bit(1)))
                yield from self._bit(int(n == count - 1))   # acknowledge all but the last byte. UM10204 3.1.6
                result.data.append(from_msb(bits))
        yield from self._stop()
