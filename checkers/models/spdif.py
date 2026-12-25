"""S/PDIF: a transmitter. Source: see checkers/spdif.py."""
from ..spdif import BLOCK, UI_PER_FRAME
from ..trace import bits_lsb
from .base import Model, Wait

STATES = {"X": "11100010", "Y": "11100100", "Z": "11101000"}        # after the state 0, EBU 3250 2.4


class SpdifSource(Model):
    """Sends `samples`, pairs of (left, right) as signed numbers of `word_bits` bits, and then stops. The first frame starts a block.

    level = 1 turns the polarity round. shift(n) is how late the UI number n begins, in UI: jitter. `status` has the channel status bits of a
    block, the same for both channels. user(n) and valid(n) give those bits of the sub-frame n."""
    outputs = {"spdif": 0}

    def __init__(self, samples, rate=48_000.0, word_bits=24, level=0, shift=None, status=(), user=None, valid=None, pins=None):
        super().__init__(pins)
        self.ui, self.samples, self.word_bits = 1e9 / rate / UI_PER_FRAME, list(samples), word_bits
        self.shift, self.status = shift or (lambda n: 0.0), list(status)
        self.user, self.valid = user or (lambda n: 0), valid or (lambda n: 0)
        self.drives["spdif"] = level
        self.sent = 0               # whole frames
        self.spawn(self._run())

    def states(self, frame, channel, state):
        """The 64 states of a sub-frame after `state`."""
        name = "Y" if channel else "X" if frame % BLOCK else "Z"
        out = [int(s) ^ state for s in STATES[name]]
        word = (self.samples[frame][channel] << 24 - self.word_bits) & 0xFFFFFF
        number = 2 * frame + channel
        place = frame % BLOCK
        bits = [*bits_lsb(word, 24), self.valid(number), self.user(number), self.status[place] if place < len(self.status) else 0]
        for bit in [*bits, sum(bits) % 2]:
            out += [1 - out[-1], out[-1] if bit else 1 - out[-1]]
        return out

    def _run(self):
        start, level, n = self.now, self.drives["spdif"], 0
        for frame in range(len(self.samples)):
            for channel in (0, 1):
                for state in self.states(frame, channel, level):
                    if state != level:
                        yield Wait(until=start + (n + self.shift(n)) * self.ui)
                        self.drives["spdif"] = level = state
                    n += 1
            self.sent += 1
        yield Wait(until=start + n * self.ui)
        self.drives["spdif"] = 1 - level            # the end of the last bit
