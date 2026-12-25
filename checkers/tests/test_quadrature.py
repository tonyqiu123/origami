"""Vectors: the output waveform of the Avago HEDR-5xxx data sheet: A leads B when it turns counter-clockwise."""
import random

import pytest

from ..bench import Bench
from ..models.quadrature import QuadratureEncoder
from ..quadrature import RULES, check
from .common import assert_all_rules_have_a_bad_trace, assert_rejected, drawing

A_LEADS = {"a": "0011 0011 0011 0", "b": "0001 1001 1001 1"}


def test_the_waveform_of_the_data_sheet():
    report = check(drawing(A_LEADS, 1000), state_ns=1000)
    assert report.ok and [s for _, s in report.steps] == [1] * 11, report.violations


def test_the_other_way_round():
    report = check(drawing({"a": A_LEADS["b"], "b": A_LEADS["a"]}, 1000))
    assert report.ok and report.position == -11


BAD = {
    "quad.both": (drawing({"a": "0011 0", "b": "0011 1"}, 1000), {}),
    "quad.state": (drawing({"a": "0001 1111", "b": "0000 0011"}, 400), {"state_ns": 700}),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, options = BAD[rule]
    assert_rejected(check(trace, **options), rule)


def test_the_model():
    r = random.Random(1)
    steps = [r.choice((1, -1)) for _ in range(300)]
    encoder = QuadratureEncoder(1000, lambda n: r.uniform(0.5, 1.5), start=2)
    encoder.turn(*steps)
    report = check(Bench(encoder).run(500_000), state_ns=1000)
    assert report.ok and [s for _, s in report.steps] == steps and encoder.done == 300, report.violations


def test_the_model_that_jumps():
    encoder = QuadratureEncoder(1000)
    encoder.turn(1, 2, 1)
    report = check(Bench(encoder).run(9000))
    assert report.rules == {"quad.both"} and report.position == 2
