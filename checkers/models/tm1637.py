"""TM1637: the display driver, and a controller for it. Source: see checkers/tm1637.py."""
from ..trace import bits_lsb, from_lsb
from ..tm1637 import REGISTERS
from .base import Model, Wait


class Tm1637(Model):
    """Takes commands and shows `registers`, `on` and `brightness`. `key` is the byte that it gives when the keys are read.

    `taken` has every whole byte, a list for each START. It pulls DIO low `pull_ns` after the clock falls and lets go `release_ns` after it
    falls (page 10, tPZL at most 100 ns and tPLZ at most 300 ns). refuse = {n: ...} leaves out the acknowledge of the byte number n, counted
    from 0 over all transfers. Such a byte has no effect.
    """
    inputs = ("clk", "dio")
    outputs = {"dio": None}

    def __init__(self, key=0xFF, pull_ns=100.0, release_ns=300.0, refuse=(), pins=None):
        super().__init__(pins)
        self.registers, self.on, self.brightness = [0] * REGISTERS, False, 0
        self.key, self.pull_ns, self.release_ns, self.refuse = key, pull_ns, release_ns, set(refuse)
        self.taken, self.count, self.stops = [], 0, 0
        self._address, self._fixed, self._reading = 0, False, False
        self._bits = None           # the levels at the rising edges of this byte, None after a STOP
        self._giving = []           # key bits that are still to come

    def _pull(self, level):
        self.drive("dio", None if level else 0, self.release_ns if level else self.pull_ns)

    def on_change(self, old, new):
        if old["clk"] and new["clk"] and old["dio"] != new["dio"]:
            self._giving = []
            if new["dio"]:
                self._bits, self.stops = None, self.stops + 1
            else:
                self._bits = []
                self.taken.append([])
        elif self._bits is not None and new["clk"] and not old["clk"]:
            self._bits.append(new["dio"])
        elif self._bits is not None and old["clk"] and not new["clk"]:
            self._fall()

    def _fall(self):
        """CLK falls: this is where DIO changes hands."""
        transfer = self.taken[-1]
        if len(self._bits) == 8:
            good = self.count not in self.refuse
            self.count += 1
            if good:
                self._take(from_lsb(self._bits), self._reading and len(transfer) == 1)
            self._pull(0 if good else 1)
            return
        if len(self._bits) == 9:
            self._bits = []
            self._giving = bits_lsb(self.key, 8) if self._reading and len(transfer) == 1 else []
            self._pull(1)
        if self._giving:
            self._pull(self._giving.pop(0))

    def _take(self, value, given):
        byte = len(self.taken[-1])
        self.taken[-1].append(value)
        if given:
            return
        if byte == 0:
            self._reading = value >> 6 == 1 and value & 3 == 2
            if value >> 6 == 1:
                self._fixed = bool(value & 4)
            elif value >> 6 == 2:
                self.on, self.brightness = bool(value & 8), value & 7
            elif value >> 6 == 3:
                self._address = value & 0xF
        elif self.taken[-1][0] >> 6 == 3 and self._address < REGISTERS:
            self.registers[self._address] = value
            self._address += 0 if self._fixed else 1


class Tm1637Host(Model):
    """Sends the transfers given to send(): a list of bytes each, None for a byte that the chip gives. `read` has those bytes, `acks` the
    acknowledge of every byte. Both lines are open drain."""
    inputs = ("clk", "dio")
    outputs = {"clk": None, "dio": None}

    def __init__(self, half_ns=2500.0, pins=None):
        super().__init__(pins)
        self.half, self.read, self.acks, self._queue = half_ns, [], [], []
        self.spawn(self._run())

    def send(self, *transfers):
        self._queue += transfers

    def _set(self, pin, level):
        self.drives[pin] = None if level else 0

    def _bit(self, level):
        """One clock: DIO moves in the middle of the low time, and the level on the wire is taken in the middle of the high time."""
        self._set("clk", 0)
        yield Wait(until=self.now + self.half / 2)
        self._set("dio", level)
        yield Wait(until=self.now + self.half / 2)
        self._set("clk", 1)
        yield Wait(until=self.now + self.half / 2)
        self._seen = self.pins["dio"]
        yield Wait(until=self.now + self.half / 2)

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._queue)
            self._set("dio", 0)
            yield Wait(until=self.now + self.half)
            for byte in self._queue.pop(0):
                bits = []
                for level in bits_lsb(0xFF if byte is None else byte, 8) + [1]:
                    yield from self._bit(level)
                    bits.append(self._seen)
                self.acks.append(not bits[8])
                if byte is None:
                    self.read.append(from_lsb(bits[:8]))
            yield from self._bit(0)
            self._set("dio", 1)
            yield Wait(until=self.now + 2 * self.half)
