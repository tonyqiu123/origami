"""Vectors: figure 9 of ECMA-89, the symbols 1 0 1 1 0 J K on a wire of either polarity, and its definitions of ZERO and ONE."""
import random

import pytest

from ..bench import Bench
from ..diff_manchester import RULES, check
from ..models.diff_manchester import DiffManchesterSource
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

RATE, HALF = 1e6, 500.0

# Figure 9, one character for each half of a bit, behind five zeros so that a decoder finds the middles, and three more.
FIGURE_9 = {
    "upper": "01 01 01 01 0" + "1" + "10 10 01 10 10 00 11 01 01 01",
    "lower": "10 10 10 10 1" + "0" + "01 01 10 01 01 11 00 10 10 10",
}


def draw(halves, start=0, moved=None, tail=0.0, half=HALF):
    """`moved` = {number of the half bit: ns}. The wire has the level `start` before."""
    changes, t = [(0.0, start)], 2000.0
    for n, ch in enumerate(halves.replace(" ", "")):
        changes.append((t + n * half + (moved or {}).get(n, 0), int(ch)))
    return Trace([(time, "txd", v) for time, v in changes], end=changes[-1][0] + half + tail)


@pytest.mark.parametrize("name", FIGURE_9)
def test_figure_9(name):
    report = check(draw(FIGURE_9[name], start=1 - int(FIGURE_9[name][0])), RATE, nondata=True)
    assert report.ok, report.violations
    assert "10110JK" in report.symbols and report.symbols.replace("10110JK", "", 1).strip("0") == "", report.symbols


ZEROS_AND_ONES = "10 10 10 01 01 10 01 10 10 01 01"        # with the level 0 before: 0 0 0 1 0 1 1 1 0 1 0


def test_zeros_and_ones():
    # A polarity change at the start of the bit is a ZERO, none is a ONE. 1.3.3
    report = check(draw(ZEROS_AND_ONES), RATE)
    assert report.ok and report.symbols[-10:] == "0010111010", (report.symbols, report.violations)


BAD = {
    "dm.middle": (draw("10 10 10 01 01 00 10 10 10 01 01 01"), ()),
    "dm.pair": (draw("10 10 10 10 10 01 01 11 01 01 01 01 01"), ()),
    "dm.silence": (draw(ZEROS_AND_ONES + "11111"), ()),
    "dm.jitter": (draw(ZEROS_AND_ONES, moved={5: 40}), ()),
    "dm.rate": (draw(ZEROS_AND_ONES, half=HALF * 1.02), ()),
    "dm.cut": (draw("10 10 10"), ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, also = BAD[rule]
    assert_rejected(check(trace, RATE, nondata=rule == "dm.pair", tolerance_ns=0.1), rule, also)


def test_a_wire_that_stops():
    assert check(draw(ZEROS_AND_ONES, tail=3000), RATE).rules == {"dm.silence"}
    assert check(Trace([(0, "txd", 1)], 9000), RATE).rules == {"dm.cut"}


def test_other_codes_are_no_differential_manchester():
    bits = [random.Random(3).randrange(2) for _ in range(60)]
    plain = "".join("10" if b else "01" for b in bits)      # Manchester: it decodes, but to the changes of the bits and not to the bits
    report = check(draw(plain, start=1 - int(plain[0])), RATE)
    assert report.ok and "".join(map(str, bits)) not in report.symbols
    nrz = "".join(str(b) * 2 for b in bits)
    assert not check(draw(nrz), RATE).ok


@pytest.mark.parametrize("level", [0, 1])
@pytest.mark.parametrize("symbols", ["0100110111010001111", "JK0JK000110JK1JK111", None])
def test_the_model(level, symbols):
    generator = random.Random(level)
    symbols = symbols or "".join(generator.choice("01") for _ in range(400))
    source = DiffManchesterSource(symbols, 1000.0, level=level, shift=lambda n: generator.uniform(-0.02, 0.02))
    report = check(Bench(source).run(1000.0 * (len(symbols) + 6)), RATE, nondata="J" in symbols)
    assert report.ok, report.violations
    assert symbols[1:] in report.symbols and 0.005 < report.jitter < 0.028
    assert report.symbols[report.symbols.index(symbols[1:]) + len(symbols) - 1:].strip("0") == ""


def test_the_model_with_too_much_jitter():
    source = DiffManchesterSource("01" * 40, 1000.0, shift=lambda n: 0.05 if n == 33 else 0.0)
    assert check(Bench(source).run(60_000), RATE).rules == {"dm.jitter"}
