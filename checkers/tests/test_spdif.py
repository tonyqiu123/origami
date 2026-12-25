"""Vectors: figure 1 and figure 4 and the table of preambles of EBU Tech 3250-E. The waves of the first tests are drawn by hand."""
import math
import random

import pytest

from ..bench import Bench
from ..models.spdif import SpdifSource
from ..spdif import RULES, check
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

UI = 1e9 / 48_000 / 128
X, Y, Z = "11100010", "11100100", "11101000"        # 2.4, after the state 0


def coded(bits):
    """Two states for each bit, after the state 0: the first differs from the state before, the second too if the bit is 1. 2.3"""
    out = "0"
    for bit in bits.replace(" ", ""):
        first = "10"[int(out[-1])]
        out += first + (first if bit == "0" else "10"[int(first)])
    return out[1:]


def sub(preamble, bits):
    return preamble + coded(bits)


# Time slots 4 to 31: the sample with its low bit first, then validity, user, status and parity. 400001H is 4194305.
LEFT, RIGHT = "1000 0000 0000 0000 0000 0010 0101", "0000 1111 0000 0000 0000 0001 0001"
GOOD = sub(X, LEFT) + sub(Y, RIGHT)


def draw(states, ui=UI, moved=None, invert=False):
    """`moved` = {number of the UI: part of a UI}. The wire is 0 before, and one more transition ends the last bit."""
    changes = [(0.0, int(invert))]
    for n, state in enumerate(states + ("0" if states[-1] == "1" else "1")):
        changes.append((3000.0 + (n + (moved or {}).get(n, 0)) * ui, int(state) ^ invert))
    return Trace([(t, "spdif", v) for t, v in changes], end=changes[-1][0] + 500)


@pytest.mark.parametrize("invert", [False, True])
def test_two_frames(invert):
    report = check(draw(GOOD * 2, invert=invert), rate=48_000, word_bits=24)
    assert report.ok, report.violations
    first, second = report.subframes[:2]
    assert (first.preamble, first.sample, first.valid, first.user, first.status, first.parity) == ("X", 0x400001, 0, 1, 0, 1)
    assert (second.preamble, second.sample, second.status, second.parity) == ("Y", 0x8000F0 - (1 << 24), 0, 1)
    assert len(report.subframes) == 4 and len(report.left) == 2


def test_all_preambles_of_the_table():
    frames = sub(Z, LEFT) + sub(Y, RIGHT) + GOOD
    assert [s.preamble for s in check(draw(frames)).subframes] == ["Z", "Y", "X", "Y"]


ODD = LEFT[:-1] + "0"               # it ends in the state 1, so everything after it is the other way round
BAD = {
    "spdif.start": (draw(GOOD + "1100" * 32 + GOOD), ()),
    "spdif.code": (draw(sub(X, LEFT)[:40] + "1" + sub(X, LEFT)[41:] + sub(Y, RIGHT) + GOOD), ()),
    "spdif.jitter": (draw(GOOD * 2, moved={20: 0.05}), ()),
    "spdif.order": (draw(GOOD + sub(X, LEFT) + GOOD), ()),
    "spdif.block": (draw((sub(Z, LEFT) + sub(Y, RIGHT)) * 2), ()),
    "spdif.parity": (draw(sub(X, ODD) + (sub(Y, RIGHT) + GOOD).translate({48: "1", 49: "0"})), ()),
    "spdif.padding": (draw(GOOD * 2), ()),
    "spdif.rate": (draw(GOOD * 2, ui=UI * 1.002), ()),
    "spdif.cut": (draw(sub(X, LEFT)), ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, also = BAD[rule]
    options = {"spdif.padding": {"word_bits": 20}, "spdif.rate": {"rate": 48_000}}.get(rule, {})
    assert_rejected(check(trace, tolerance_ns=0.1, **options), rule, also)


def test_blocks_that_are_too_long():
    frames = (sub(Z, LEFT) + sub(Y, RIGHT)) + GOOD * 191
    assert check(draw(frames + frames)).ok
    assert check(draw(frames + GOOD * 2)).rules == {"spdif.block"}


def test_a_wire_without_audio():
    assert check(Trace([(0, "spdif", 0)], 1e6)).rules == {"spdif.cut"}
    assert check(draw("10" * 200)).rules == {"spdif.start", "spdif.cut"}


@pytest.mark.parametrize("rate, bits, level", [(48_000, 16, 0), (44_100, 24, 1), (32_000, 20, 0)])
def test_the_model(rate, bits, level):
    generator = random.Random(rate)
    top = 1 << bits - 1
    samples = [(-top, top - 1), (0, -1)] + [tuple(generator.randrange(-top, top) for _ in range(2)) for _ in range(200)]
    source = SpdifSource(samples, rate, bits, level, shift=lambda n: 0.018 * math.sin(n / 5), status=[0, 0, 1], user=lambda n: n % 3 == 0,
                         valid=lambda n: n == 7)
    report = check(Bench(source).run(2000 + 1e9 * 203 / rate), rate=rate, word_bits=bits)
    assert report.ok, report.violations[:5]
    scale = 1 << 24 - bits
    assert list(zip(report.left, report.right)) == [(a * scale, b * scale) for a, b in samples]
    assert [n for n, s in enumerate(report.subframes) if s.valid] == [7] and [n for n, s in enumerate(report.subframes) if s.preamble == "Z"] == [0, 384]
    assert [s.status for s in report.subframes[:8]] == [0, 0, 0, 0, 1, 1, 0, 0] and report.subframes[3].user and not report.subframes[4].user
    assert 0.015 < report.jitter < 0.026


def test_the_model_with_much_jitter():
    source = SpdifSource([(1, 2)] * 20, shift=lambda n: 0.12 * math.sin(n / 5))
    report = check(Bench(source).run(500_000))
    assert report.rules == {"spdif.jitter"} and len(report.subframes) == 40
