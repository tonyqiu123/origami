"""An incremental encoder with two channels. Source: see checkers/quadrature.py."""
from ..quadrature import CYCLE
from .base import Model, Wait


class QuadratureEncoder(Model):
    """Turns by the steps given to turn(): +1 with A ahead, -1 with B ahead, 0 waits, and 2 jumps over a state, as if the reader had missed one. A state
    lasts `state_ns`, times `width(n)` for step n. `done` counts the steps."""
    outputs = {"a": 0, "b": 0}

    def __init__(self, state_ns, width=None, start=0, pins=None):
        super().__init__(pins)
        self.state_ns, self.width, self.place = state_ns, width or (lambda n: 1.0), start
        self.drives["a"], self.drives["b"] = CYCLE[start]
        self.done, self._queue = 0, []
        self.spawn(self._run())

    def turn(self, *steps):
        self._queue += steps

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._queue)
            self.place = (self.place + self._queue.pop(0)) % 4
            self.drives["a"], self.drives["b"] = CYCLE[self.place]
            self.done += 1
            yield Wait(until=self.now + self.state_ns * self.width(self.done))
