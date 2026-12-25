"""A UART on the other end of the line. Character structure: ANSI X3.16-1976, bit order: ANSI X3.15-1976."""
from ..trace import from_lsb
from ..uart import parity_bit
from .base import Model, Wait


class UartPeer(Model):
    """Sends what is queued with `send` and collects what it hears.

    speed_error makes its sender fast (positive) or slow, as a fraction. `received` has the good characters, `errors`
    has (time, "start" | "parity" | "stop" | "break").
    """
    inputs = ("rx",)
    outputs = {"tx": 1}

    def __init__(self, baud, data_bits=8, parity=None, stop_bits=1, speed_error=0.0, pins=None):
        super().__init__(pins)
        self.bit = 1e9 / baud
        self.sender_bit = self.bit / (1 + speed_error)
        self.data_bits, self.parity, self.stop_bits = data_bits, parity, stop_bits
        self.received, self.errors = [], []
        self._queue = []
        self.spawn(self._sender())
        self.spawn(self._receiver())

    def send(self, data, gap_bits=0.0, flip_parity=False, bad_stop=False, speed_error=None):
        """Queue characters. flip_parity and bad_stop send wrong ones on purpose, speed_error is for these characters only."""
        bit = self.sender_bit if speed_error is None else self.bit / (1 + speed_error)
        self._queue += [(value, gap_bits, flip_parity, bad_stop, bit) for value in data]

    def send_break(self, bits=12):
        self._queue.append((None, bits, False, False, self.sender_bit))

    @property
    def idle(self):
        return not self._queue and self.next_time is None

    def _sender(self):
        while True:
            yield Wait(when=lambda pins: self._queue)
            start = self.now
            while self._queue:
                value, gap, flip, bad_stop, bit = self._queue.pop(0)
                if value is None:
                    levels, length = [0], gap
                    tail = 1
                else:
                    levels = [0] + [value >> i & 1 for i in range(self.data_bits)]
                    if self.parity is not None:
                        levels.append(parity_bit(value, self.parity) ^ flip)
                    if bad_stop:
                        levels.append(0)
                    length, tail = len(levels), self.stop_bits + gap
                for n, level in enumerate(levels):
                    yield Wait(until=start + n * bit)
                    self.drives["tx"] = level
                yield Wait(until=start + length * bit)
                self.drives["tx"] = 1
                start += (length + tail) * bit
                yield Wait(until=start)

    def _receiver(self):
        yield Wait(when=lambda pins: pins["rx"] == 1)
        while True:
            yield Wait(when=lambda pins: pins["rx"] == 0)
            start, cells = self.now, []
            yield Wait(until=start + self.bit / 2)
            if self.pins["rx"]:
                self.errors.append((start, "start"))
                continue
            count = self.data_bits + (self.parity is not None) + 1
            for n in range(1, count + 1):
                yield Wait(until=start + (n + 0.5) * self.bit)
                cells.append(self.pins["rx"])
            value = from_lsb(cells[:self.data_bits])
            if cells[-1] == 0:
                self.errors.append((start, "stop" if any(cells) else "break"))
                yield Wait(when=lambda pins: pins["rx"] == 1)
            elif self.parity is not None and cells[self.data_bits] != parity_bit(value, self.parity):
                self.errors.append((start, "parity"))
            else:
                self.received.append(value)
