"""WS2812B: a chain of LEDs, and a source of colours for it. Source: see checkers/ws2812.py."""
from ..trace import bits_msb, from_msb
from ..ws2812 import RESET
from .base import Model, Wait


class Ws2812Chain(Model):
    """`count` LEDs. `shown` has the colours that are lit as (red, green, blue), `frames` every set of colours that was taken over.

    Each LED keeps the first 24 bits after a reset code and passes the rest on, so what comes out of the last one is on `dout`. The
    level is sampled `threshold_ns` after the rising edge, between T0H and T1H.
    """
    inputs = ("din",)
    outputs = {"dout": 0}

    def __init__(self, count, threshold_ns=600.0, reset_ns=RESET, delay_ns=150.0, pins=None):
        super().__init__(pins)
        self.count, self.threshold, self.reset_ns, self.delay = count, threshold_ns, reset_ns, delay_ns
        self.shown, self.frames = [(0, 0, 0)] * count, []
        self.spawn(self._run())

    def _run(self):
        bits, passing = [], False
        while True:
            fell = self.now
            yield Wait(until=fell + self.reset_ns if bits else None, when=lambda pins: pins["din"])
            if not self.pins["din"]:
                words = [from_msb(bits[i:i + 8]) for i in range(0, len(bits) // 24 * 24, 8)]
                for n, (g, r, b) in enumerate(zip(words[::3], words[1::3], words[2::3])):
                    self.shown[n] = (r, g, b)
                self.frames.append(list(self.shown))
                bits, passing = [], False
                continue
            rise, passing = self.now, len(bits) == 24 * self.count
            if passing:                                 # DOUT repeats the bit in its own timing, late by tPLZ
                self.drive("dout", 1, self.delay)
            yield Wait(until=rise + self.threshold)
            bit = self.pins["din"]
            if passing:
                self.at(rise + self.delay + (800 if bit else 400), lambda: self.drives.__setitem__("dout", 0))
            else:
                bits.append(bit)
            yield Wait(when=lambda pins: not pins["din"])


class Ws2812Source(Model):
    """Sends the colour lists given to show(), with the typical times of the data sheet or others."""
    outputs = {"din": 0}

    def __init__(self, t0h=400.0, t0l=850.0, t1h=800.0, t1l=450.0, reset_ns=RESET + 1000, pins=None):
        super().__init__(pins)
        self.times = ((t0h, t0l), (t1h, t1l))
        self.reset_ns = reset_ns
        self._queue = []
        self.spawn(self._run())

    def show(self, colours):
        self._queue.append([bit for r, g, b in colours for byte in (g, r, b) for bit in bits_msb(byte, 8)])

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._queue)
            t = self.now
            for bit in self._queue.pop(0):
                high, low = self.times[bit]
                self.drives["din"] = 1
                yield Wait(until=t + high)
                self.drives["din"] = 0
                t += high + low
                yield Wait(until=t)
            yield Wait(until=t + self.reset_ns)
