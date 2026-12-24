"""I2S: decoder and checker for the transmitter side of the bus, three wires.

Source: Philips Semiconductors, I2S bus specification, February 1986, revised June 5, 1996. T is the clock period.
"""
from dataclasses import dataclass, field
from statistics import median
from typing import NamedTuple

from .trace import Report, from_msb

RULES = {
    "i2s.high": "The clock is high for at least 0.35 T. Figure 2 and table 1, tHC",
    "i2s.low": "The clock is low for at least 0.35 T. Figure 2 and table 1, tLC",
    "i2s.steady": "The clock runs all the time, at one rate. Section 3, continuous serial clock",
    "i2s.period": "The clock period is not shorter than the receiver can take. Table 1, note 1 (given with min_period_ns)",
    "i2s.delay": "Data and word select are stable 0.8 T after the rising clock edge. Figure 2 and table 1, tdtr",
    "i2s.padding": "Bits after the last bit of a word are 0. Section 3.1 (given with word_bits)",
    "i2s.rate": "The word rate is the one that was asked for (given with sample_rate). Section 3.2, two words for each sample",
    "i2s.length": "A word has at least the bits that were asked for (given with word_bits)",
    "i2s.cut": "The trace has at least one whole word for each channel.",
}


class Word(NamedTuple):
    time: float         # the rising edge that takes the first bit
    channel: int        # 0 left, 1 right. Section 3.2
    bits: tuple         # all bits up to the next word, MSB first


@dataclass
class I2sReport(Report):
    words: list = field(default_factory=list)       # whole words only
    clock_hz: float = 0.0
    word_bits: int = None

    def _signed(self, bits):
        """Two's complement, section 3.1. Missing bits are 0."""
        size = self.word_bits or len(bits)
        bits = list(bits[:size]) + [0] * (size - len(bits))
        return from_msb(bits) - (bits[0] << size)

    @property
    def left(self):
        return [self._signed(w.bits) for w in self.words if w.channel == 0]

    @property
    def right(self):
        return [self._signed(w.bits) for w in self.words if w.channel == 1]


def check(trace, sck="sck", ws="ws", sd="sd", word_bits=None, sample_rate=None, rate_tolerance=0.001, min_period_ns=0.0,
          tolerance_ns=1.0):
    """word_bits is the length of the samples, None takes every word as long as it is on the wire."""
    out = I2sReport(word_bits=word_bits)
    clock, select, data = trace.wave(sck), trace.wave(ws), trace.wave(sd)
    rises = [t for t, _ in clock.edges(value=1)]
    if len(rises) < 3:
        out.flag(trace.end, "i2s.cut", f"{len(rises)} rising clock edges")
        return out
    periods = [b - a for a, b in zip(rises, rises[1:])]
    period = median(periods)
    out.clock_hz = 1e9 / period
    if period < min_period_ns - tolerance_ns:
        out.flag(rises[0], "i2s.period", f"T is {period:.1f} ns, need {min_period_ns:.1f}")
    for start, length in zip(rises, periods):
        if abs(length - period) > 0.25 * period:
            out.flag(start, "i2s.steady", f"a clock period of {length:.1f} ns, the others have {period:.1f}")
    edges = list(clock.edges())
    for (start, level), (end, _) in zip(edges, edges[1:]):
        if end - start < 0.35 * period - tolerance_ns:
            out.flag(start, "i2s.high" if level else "i2s.low", f"{end - start:.1f} ns, need {0.35 * period:.1f}")

    # Both lines may change from the rising edge (hold time 0) to 0.8 T after it.
    for name, wave in ((ws, select), (sd, data)):
        for time, _ in wave.edges(rises[0], rises[-1]):
            after = time - clock.last_edge(time, 1)
            if after > 0.8 * period + tolerance_ns:
                out.flag(time, "i2s.delay", f"{name} changes {after:.1f} ns after the rising edge, 0.8 T is {0.8 * period:.1f}")

    # The MSB comes one clock after the change of word select. Section 3.2
    levels = [select.before(t) for t in rises]
    starts = [n + 1 for n in range(1, len(rises)) if levels[n] != levels[n - 1]]
    for first, following in zip(starts, starts[1:]):
        bits = tuple(data.before(t) for t in rises[first:following])
        word = Word(rises[first], levels[first], bits)
        out.words.append(word)
        if word_bits and len(bits) < word_bits:
            out.flag(word.time, "i2s.length", f"a word of {len(bits)} bits, need {word_bits}")
        if word_bits and any(bits[word_bits:]):
            out.flag(word.time, "i2s.padding", f"bits after the first {word_bits} are not 0")
    if {w.channel for w in out.words} != {0, 1}:
        out.flag(trace.end, "i2s.cut", f"{len(out.words)} whole words")
    elif sample_rate:
        same = [w.time for w in out.words if w.channel == out.words[0].channel]
        if len(same) > 1:
            rate = (len(same) - 1) * 1e9 / (same[-1] - same[0])
            if abs(rate / sample_rate - 1) > rate_tolerance:
                out.flag(same[0], "i2s.rate", f"{rate:.1f} samples a second, need {sample_rate}")
    return out.sort()
