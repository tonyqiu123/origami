"""Differential Manchester code: a transmitter. Source: see checkers/diff_manchester.py."""
from .base import Model, Wait


class DiffManchesterSource(Model):
    """Sends `symbols`, any of "0", "1", "J" and "K", and then `fill` for ever. `level` is the wire before it starts. shift(n) is how late, in
    bits, the transition at half bit n comes."""
    outputs = {"txd": 0}

    def __init__(self, symbols, bit_ns, fill="0", level=0, shift=None, pins=None):
        super().__init__(pins)
        self.half, self.symbols, self.fill, self.shift = bit_ns / 2, symbols, fill, shift or (lambda n: 0.0)
        self.drives["txd"] = level
        self.sent = 0               # whole symbols
        self.spawn(self._run())

    def _run(self):
        start, level, n = self.now, self.drives["txd"], 0
        while True:
            symbol = self.symbols[self.sent] if self.sent < len(self.symbols) else self.fill
            if symbol is None:
                return
            for turns in (symbol in "0K", symbol in "01"):          # at the start of the symbol, in its middle
                if turns:
                    level ^= 1
                    yield Wait(until=start + (n + 2 * self.shift(n)) * self.half)
                    self.drives["txd"] = level
                n += 1
            yield Wait(until=start + n * self.half - 0.4 * self.half)
            self.sent += 1
