"""Vectors: the sequence chart, the times and the bit order of the WS2812B data sheet (Worldsemi), pages 4 and 5."""
import random

import pytest

from ..bench import Bench
from ..models.ws2812 import Ws2812Chain, Ws2812Source
from ..trace import Trace
from ..ws2812 import RULES, check
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

ZERO, ONE = (400, 850), (800, 450)      # page 4, typical times


def draw(*bits, rest=60_000, start=0, changed=None):
    """A line from (high, low) times. changed = {bit number: (high, low)}. The last low time is `rest`."""
    trace, t = Trace([(0, "din", start)]), 1000
    for n, (high, low) in enumerate(bits):
        high, low = (changed or {}).get(n, (high, low))
        trace.add(t, "din", 1)
        trace.add(t + high, "din", 0)
        t += high + (low if n < len(bits) - 1 else 0)
    trace.end = t + rest
    return trace


def coded(text):
    return [ONE if ch == "1" else ZERO for ch in text.replace(" ", "")]


# Page 5: G7 to G0, R7 to R0, B7 to B0.
COLOUR = coded("10000001 01000000 00100000")
WANT = (0x40, 0x81, 0x20)


def test_the_bit_order_of_the_data_sheet():
    report = check(draw(*COLOUR))
    assert report.ok, report.violations
    assert report.frames == [[WANT]]


def test_a_reset_code_between_two_frames():
    report = check(draw(*COLOUR, *COLOUR, *COLOUR, changed={47: (400, 50_001)}))
    assert report.ok and report.frames == [[WANT, WANT], [WANT]], report.violations


@pytest.mark.parametrize("zero, one", [((250, 1000), (650, 600)), ((550, 700), (950, 300))])
def test_limits_that_are_still_good(zero, one):
    bits = [one if b == ONE else zero for b in COLOUR]
    assert check(draw(*bits)).ok


BAD = {
    "ws.idle": (Trace([(0, "din", 1), (400, "din", 0)], 100_000), ()),
    "ws.high": (draw(*COLOUR, changed={1: (600, 650)}), ("ws.low_0",)),
    "ws.low_0": (draw(*COLOUR, changed={1: (400, 650)}), ()),
    "ws.low_1": (draw(*COLOUR, changed={0: (800, 650)}), ()),
    "ws.reset": (draw(*COLOUR, *COLOUR, changed={23: (400, 40_000)}), ()),
    "ws.pixel": (draw(*COLOUR[:-1]), ()),
    "ws.cut": (draw(*COLOUR, rest=20_000), ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, also = BAD[rule]
    assert_rejected(check(trace), rule, also)


@pytest.mark.parametrize("rule, number, times", [
    ("ws.high", 1, (240, 850)), ("ws.high", 0, (960, 450)), ("ws.low_0", 1, (400, 1100)), ("ws.low_1", 0, (800, 290)),
])
def test_other_side_of_the_limits(rule, number, times):
    assert_rejected(check(draw(*COLOUR, changed={number: times})), rule)


def test_a_newer_part_needs_a_longer_reset():
    trace = draw(*COLOUR, *COLOUR, changed={23: (400, 60_000)}, rest=300_000)
    assert check(trace).ok
    assert check(trace, reset_ns=280_000).rules == {"ws.reset"}


def test_chain_of_leds():
    generator = random.Random(5)
    colours = [tuple(generator.randrange(256) for _ in range(3)) for _ in range(5)]
    source, first, second = Ws2812Source(), Ws2812Chain(3, pins={"dout": "link"}), Ws2812Chain(2, pins={"din": "link"})
    source.show(colours)
    source.show(colours[::-1])
    trace = Bench(source, first, second).run(600_000)
    assert first.frames == [colours[:3], colours[::-1][:3]]
    assert second.frames == [colours[3:], colours[::-1][3:]]
    report = check(trace)
    assert report.ok and report.frames == [colours, colours[::-1]], report.violations
    assert check(trace, "link").ok


def test_a_source_with_wrong_times():
    source = Ws2812Source(t0h=600)
    source.show([(0, 0, 0)])
    assert "ws.high" in check(Bench(source, Ws2812Chain(1)).run(200_000)).rules
