"""Vectors: figure 1 and the limits of figure 2 and table 1 of the Philips I2S bus specification (1996)."""
import random

import pytest

from ..bench import Bench
from ..i2s import RULES, check
from ..models.i2s import I2sClock, I2sReceiver, I2sTransmitter
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

T = 400.0       # the 2.5 MHz example of section 4


def draw(words, slot=8, high=0.5, delay=0.5, stretch=None, move=None, period=T):
    """Words as (channel, bits) texts. Lines change `delay` periods after the rising edge. stretch = (clock, periods) makes one
    clock longer, move = (clock, periods) gives the data of one clock its own delay."""
    select, data = [], ["0"]
    for channel, bits in words:
        bits = bits.replace(" ", "").ljust(slot, "0")
        select += [channel] * len(bits)
        data += bits
    waves, t = {"sck": [(0.0, 0)], "ws": [(0.0, 1 - words[0][0])], "sd": [(0.0, 0)]}, period
    for n, (ws, sd) in enumerate(zip([1 - words[0][0]] * 2 + select, "00" + "".join(data))):
        waves["sck"] += [(t, 1), (t + high * period, 0)]
        waves["ws"].append((t + (delay - 1) * period, ws))
        waves["sd"].append((t + ((move[1] if move and move[0] == n else delay) - 1) * period, int(sd)))
        t += period * (stretch[1] if stretch and stretch[0] == n else 1)
    for name in ("ws", "sd"):
        waves[name] = [(max(time, 0.0), v) for time, v in waves[name]]
    return Trace.merge(waves, t)


# Figure 1: WS low is the left channel, the MSB comes one clock after WS changes.
WORDS = [(0, "1010 0101"), (1, "0111 1110"), (0, "1000 0001"), (1, "1111 1111"), (0, "0")]


def test_figure_1():
    report = check(draw(WORDS))
    assert report.ok, report.violations
    assert report.left == [0xA5 - 256, 0x81 - 256] and report.right == [0x7E, -1]
    assert report.clock_hz == pytest.approx(2.5e6)


def test_words_are_cut_and_filled():
    """Section 3.1: the MSB has a fixed place, a receiver ignores what it does not need and fills up with zeros."""
    trace = draw(WORDS)
    assert check(trace, word_bits=4).left == [0xA - 16, -8]
    long = draw([(0, "1010 0101"), (1, "0111 1110"), (0, "0")], slot=16)
    report = check(long, word_bits=8)
    assert report.ok and report.left == [0xA5 - 256] and report.right == [0x7E]


@pytest.mark.parametrize("args", [dict(delay=0.0), dict(delay=0.8), dict(high=0.35), dict(high=0.65), dict(delay=0.5, high=0.5)])
def test_limits_that_are_still_good(args):
    report = check(draw(WORDS, **args), min_period_ns=T, sample_rate=1e9 / T / 16)
    assert report.ok, report.violations
    assert report.right == [0x7E, -1]


BAD = {
    "i2s.high": (draw(WORDS, high=0.3), {}),
    "i2s.low": (draw(WORDS, high=0.7), {}),
    "i2s.steady": (draw(WORDS, stretch=(12, 1.5)), {}),
    "i2s.period": (draw(WORDS), dict(min_period_ns=420.0)),
    "i2s.delay": (draw(WORDS, move=(4, 0.9)), {}),
    "i2s.padding": (draw(WORDS), dict(word_bits=6)),
    "i2s.rate": (draw(WORDS), dict(sample_rate=150_000)),
    "i2s.length": (draw(WORDS), dict(word_bits=12)),
    "i2s.cut": (draw(WORDS[:1]), {}),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, args = BAD[rule]
    assert_rejected(check(trace, **args), rule)


def test_no_clock():
    assert check(Trace([(0, "sck", 0), (0, "ws", 0), (0, "sd", 0)], 1e6)).rules == {"i2s.cut"}


def test_left_justified_data_is_read_shifted():
    """Data without the delay of one clock is a common mistake. The bits then come out one place to the right."""
    words = [(0, "1100 0000"), (1, "1100 0000"), (0, "1100 0000"), (1, "0")]
    trace = draw(words)
    early = Trace.merge({"sck": [(0, 0)] + list(trace.wave("sck").edges()), "ws": [(0, 1)] + list(trace.wave("ws").edges()),
                         "sd": [(0, 0)] + [(t - T, v) for t, v in trace.wave("sd").edges()]}, trace.end)
    assert check(early, word_bits=8).right != check(trace, word_bits=8).right


@pytest.mark.parametrize("slot, sent, received", [(32, 24, 24), (16, 16, 16), (32, 16, 24), (32, 24, 16)])
def test_models(slot, sent, received):
    generator = random.Random(slot)
    samples = [tuple(generator.randrange(-1 << sent - 1, 1 << sent - 1) for _ in range(2)) for _ in range(20)]
    receiver = I2sReceiver(received)
    trace = Bench(I2sClock(48_000, slot), I2sTransmitter(samples, sent), receiver).run(1e9 / 48_000 * 23)
    shift = received - sent
    want = [tuple(v << shift if shift >= 0 else v >> -shift for v in pair) for pair in samples]
    assert receiver.samples[:20] == want
    report = check(trace, word_bits=sent, sample_rate=48_000)
    assert report.ok, report.violations[:5]
    assert list(zip(report.left, report.right))[:20] == samples


def test_a_slow_transmitter():
    trace = Bench(I2sClock(48_000, 32), I2sTransmitter([(1, 2)] * 5, delay_ns=130.0), I2sReceiver()).run(200_000)
    assert check(trace).rules == {"i2s.delay"}
