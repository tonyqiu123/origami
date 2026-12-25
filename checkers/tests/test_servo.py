"""Vectors: the numbers of the Hitec servo manual and of the HS-422 specification, 0.9, 1.5 and 2.1 ms every 20 ms."""
import pytest

from ..servo import RULES, check
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

US = 1000.0


def draw(*widths, period=20_000, late=None):
    changes = [(0, "pwm", 0)]
    for n, width in enumerate(widths):
        t = (1000 + n * period + (late or {}).get(n, 0)) * US
        changes += [(t, "pwm", 1), (t + width * US, "pwm", 0)]
    return Trace(changes, end=changes[-1][0] + 1000 * US)


def test_the_three_places():
    report = check(draw(900, 1500, 2100))
    assert report.ok and [w / US for _, w in report.pulses] == [900, 1500, 2100], report.violations


BAD = {
    "servo.period": (draw(1500, 1500, 1500, late={2: 1500}), {}),
    "servo.width": (draw(1500, 2150), {}),
    "servo.steady": (draw(1500, 1508), {"asked": [0]}),
    "servo.cut": (Trace([(0, "pwm", 0), (5, "pwm", 1)], 1e6), {}),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, options = BAD[rule]
    assert_rejected(check(trace, **options), rule)


def test_the_other_sides():
    assert check(draw(850)).rules == {"servo.width"} and check(draw(850), limits=(0, 3e6)).ok
    assert check(draw(1500, 1500, period=16_600)).rules == {"servo.period"}
    assert check(draw(1500, 1700), asked=[5000 * US]).ok and check(draw(1500, 1504), asked=[]).ok
