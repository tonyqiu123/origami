"""I2S: a transmitter and a receiver, each of them as master or slave. Source: see checkers/i2s.py."""
from ..trace import from_msb
from .base import Model, Wait


class I2sClock(Model):
    """The controller of figure 1: makes SCK and WS with `slot_bits` clocks for each word. WS changes on the falling edge."""
    outputs = {"sck": 0, "ws": 1}

    def __init__(self, sample_rate, slot_bits=32, pins=None):
        super().__init__(pins)
        self.half = 1e9 / sample_rate / slot_bits / 4
        self.slot_bits = slot_bits
        self.spawn(self._run())

    def _run(self):
        t, n = self.now, 0
        while True:
            self.drives["ws"] = 1 ^ (n // self.slot_bits & 1)
            self.drives["sck"] = 0
            yield Wait(until=t + self.half)
            self.drives["sck"] = 1
            t, n = t + 2 * self.half, n + 1
            yield Wait(until=t)


class I2sTransmitter(Model):
    """A slave: sends samples when WS asks for them, on the falling edge. samples is a list of (left, right)."""
    inputs = ("sck", "ws")
    outputs = {"sd": 0}

    def __init__(self, samples, word_bits=16, delay_ns=10.0, pins=None):
        super().__init__(pins)
        self.samples, self.word_bits, self.delay = list(samples), word_bits, delay_ns
        self._last, self._bits, self._pair = None, [], None

    def on_change(self, old, new):
        if new["sck"] and not old["sck"]:
            select = old["ws"]
            if self._last is not None and select != self._last:
                if select == 0:
                    self._pair = self.samples.pop(0) if self.samples else (0, 0)
                value = self._pair[select] if self._pair else 0
                self._bits = [value >> i & 1 for i in reversed(range(self.word_bits))]
            self._last = select
        elif old["sck"] and not new["sck"]:
            self.drive("sd", self._bits.pop(0) if self._bits else 0, self.delay)


class I2sReceiver(Model):
    """A slave: collects samples as (left, right) in `samples`, cut or filled to `word_bits`."""
    inputs = ("sck", "ws", "sd")

    def __init__(self, word_bits=16, pins=None):
        super().__init__(pins)
        self.word_bits = word_bits
        self.samples = []
        self._last, self._bits, self._left = None, None, None

    def on_change(self, old, new):
        if not (new["sck"] and not old["sck"]):
            return
        select = old["ws"]
        if self._bits is not None:
            self._bits.append(old["sd"])            # the last bit of a word comes one clock after WS changes
        if self._last is not None and select != self._last:
            if self._bits is not None:
                bits = (self._bits + [0] * self.word_bits)[:self.word_bits]
                value = from_msb(bits) - (bits[0] << self.word_bits)
                if self._last == 0:
                    self._left = value
                elif self._left is not None:
                    self.samples.append((self._left, value))
            self._bits = []
        self._last = select
