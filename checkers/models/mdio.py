"""MDIO: an Ethernet transceiver with its registers, and a controller for it. Source: see checkers/mdio.py."""
from ..mdio import PERIOD, VALID
from ..trace import bits_msb, from_msb
from .base import Model, Wait


class MdioPhy(Model):
    """`registers` maps numbers to values, a register that is not there reads as FFFFH (LAN8720A, section 3.5). `writes` has every write
    to this address, `frames` every whole frame as (read, address, register). It wants `preamble` ones before a frame."""
    inputs = ("mdc", "mdio")
    outputs = {"mdio": None}

    def __init__(self, address, registers=None, delay_ns=VALID, preamble=32, pins=None):
        super().__init__(pins)
        self.address, self.registers = address, dict(registers or {})
        self.delay, self.preamble = delay_ns, preamble
        self.writes, self.frames = [], []
        self._ones, self._bits, self._giving = 0, [], []

    def on_change(self, old, new):
        if old["mdc"] or not new["mdc"]:
            return
        bit, bits = old["mdio"], self._bits     # MDIO may change at the same instant
        if not bits and (bit or self._ones < self.preamble):
            self._ones = self._ones + 1 if bit else 0
            return
        bits.append(bit)
        if bits[:2] == [0, 0]:                  # no frame of clause 22
            self._ones, self._bits = 0, []
            return
        reads = bits[2:4] == [1, 0]
        mine = from_msb(bits[4:9]) == self.address
        register = from_msb(bits[9:14])
        if len(bits) == 15 and reads and mine:
            self._giving = [0] + bits_msb(self.registers.get(register, 0xFFFF), 16) + [None]
        if len(bits) == 32:
            self.frames.append((reads, from_msb(bits[4:9]), register))
            if mine and bits[2:4] == [0, 1] and bits[14:16] == [1, 0]:
                self.registers[register] = from_msb(bits[16:])
                self.writes.append((register, self.registers[register]))
            self._ones, self._bits = 0, []
        if self._giving:
            self.drive("mdio", self._giving.pop(0), self.delay)


class MdioHost(Model):
    """Runs the frames given to write() and read(). `results` has the data of each read, None if nobody answered. It changes MDIO when MDC
    falls and reads it just before MDC rises."""
    inputs = ("mdio",)
    outputs = {"mdc": 0, "mdio": None}

    def __init__(self, period_ns=PERIOD, preamble=32, pins=None):
        super().__init__(pins)
        self.half, self.ones, self.results, self._queue = period_ns / 2, preamble, [], []
        self.spawn(self._run())

    def write(self, phy, register, value):
        self._queue.append([1] * self.ones + [0, 1, 0, 1] + bits_msb(phy, 5) + bits_msb(register, 5) + [1, 0] + bits_msb(value, 16))

    def read(self, phy, register):
        self._queue.append([1] * self.ones + [0, 1, 1, 0] + bits_msb(phy, 5) + bits_msb(register, 5) + [None] * 18)

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._queue)
            frame, seen = self._queue.pop(0), []
            for level in frame:
                self.drives.update(mdc=0, mdio=level)
                yield Wait(until=self.now + self.half)
                seen.append(self.pins["mdio"])
                self.drives["mdc"] = 1
                yield Wait(until=self.now + self.half)
            if frame[-1] is None:
                self.results.append(None if seen[-17] else from_msb(seen[-16:]))
            self.drives.update(mdc=0, mdio=None)
            yield Wait(until=self.now + self.half)
