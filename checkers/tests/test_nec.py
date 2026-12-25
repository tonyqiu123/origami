"""Vectors: the example of Vishay document 80071, page 2, the example of SB-Projects (address 59H, command 16H), and the times of both."""
import pytest

from ..nec import RULES, check
from ..trace import Trace, bits_lsb
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

MS = 1e6
PERIOD = 26_300.0           # Vishay page 2: 22 pulses of 8.77 us, one each 26.3 us


def coded(*data):
    return "".join("".join(map(str, bits_lsb(byte, 8))) for byte in data)


def frame(bits, start=5 * MS, leader=9.0, pause=4.5, distance=None, pulses=22, special=None):
    """The bursts of one frame as (start, number of pulses). `distance` = {bit: ms to the next burst}, `special` = {bit: number of pulses}."""
    out, t = [(start, round(leader * MS / PERIOD))], start + (leader + pause) * MS
    for n, bit in enumerate(bits):
        out.append((t, (special or {}).get(n, pulses)))
        t += (distance or {}).get(n, 2.25 if bit == "1" else 1.125) * MS
    return out + [(t, pulses)]


def repeat(start, pause=2.25):
    return [(start, 342), (start + (9 + pause) * MS, 22)]


def light(*groups, period=PERIOD, on=8_770.0, tail=25.0, moved=None):
    changes, n = [(0, 0)], 0
    for start, pulses in (burst for group in groups for burst in group):
        for k in range(pulses):
            changes += [(start + k * period, 1), (start + k * period + (moved or {}).get(n, on), 0)]
            n += 1
    return Trace([(t, "ir", v) for t, v in changes], end=changes[-1][0] + tail * MS)


EXAMPLE = coded(0x59, 0xA6, 0x16, 0xE9)


def test_the_example_of_sb_projects():
    report = check(light(frame(EXAMPLE)))
    assert report.ok, report.violations
    assert [f[1:] for f in report.frames] == [(0x59, 0x16, 0)] and round(report.carrier) == 38023 and 0.33 < report.duty < 0.34


def test_the_example_of_vishay():
    # The order on the wire is as written there.
    report = check(light(frame("00110111110010000001101011100101")))
    assert report.ok and [f[1:] for f in report.frames] == [(0b11101100, 0b01011000, 0)], report.violations


def test_repeat_codes():
    report = check(light(frame(EXAMPLE), repeat(113 * MS), repeat(221 * MS), frame(EXAMPLE, 300 * MS)))
    assert report.ok and [f.repeats for f in report.frames] == [2, 0], report.violations
    assert check(light(frame(EXAMPLE), repeat(115 * MS))).ok


BAD = {
    "nec.carrier": (light(frame(EXAMPLE), period=1e6 / 36, on=9_000), ()),
    "nec.duty": (light(frame(EXAMPLE), on=PERIOD / 2), ()),
    "nec.leader": (light(frame(EXAMPLE, leader=4.5)), ()),
    "nec.burst": (light(frame(EXAMPLE, special={4: 30})), ()),
    "nec.bit": (light(frame(EXAMPLE, distance={4: 1.6})), ()),
    "nec.count": (light(frame(EXAMPLE[:-1])), ()),
    "nec.command": (light(frame(coded(0x59, 0xA6, 0x16, 0xE8))), ()),
    "nec.address": (light(frame(coded(0x59, 0xA7, 0x16, 0xE9))), ()),
    "nec.gap": (light(frame(EXAMPLE), frame(EXAMPLE, 80 * MS)), ()),
    "nec.repeat": (light(frame(EXAMPLE), repeat(103 * MS)), ()),
    "nec.cut": (light(frame(EXAMPLE), tail=5), ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, also = BAD[rule]
    assert_rejected(check(trace), rule, also)


@pytest.mark.parametrize("rule, trace", [
    ("nec.carrier", light(frame(EXAMPLE), period=1e6 / 40, on=8_000)),
    ("nec.carrier", light([(n * 1000.0 + s, 1) for n, (s, _) in enumerate(frame(EXAMPLE))], on=562_500)),
    ("nec.duty", light(frame(EXAMPLE), on=PERIOD / 5)),
    ("nec.leader", light(frame(EXAMPLE, pause=2.25))),
    ("nec.leader", light(frame(EXAMPLE)[1:])),
    ("nec.bit", light(frame(EXAMPLE, distance={0: 2.7}))),
    ("nec.burst", light(frame(EXAMPLE, special={31: 16}))),
    ("nec.count", light(frame(EXAMPLE + "0"))),
    ("nec.count", light(frame(EXAMPLE)[:-1])),
    ("nec.repeat", light(repeat(5 * MS))),
    ("nec.repeat", light(frame(EXAMPLE), repeat(125 * MS))),
    ("nec.cut", Trace([(0, "ir", 0)], 1e6)),
])
def test_other_ways_to_break_a_rule(rule, trace):
    assert rule in check(trace).rules


def test_a_carrier_that_runs_behind_a_mask():
    # Renesas R01AN7636EJ0100, 1.1.4 and figure 1-5: the carrier runs all the time, and the ends of a burst cut it anywhere.
    whole = light(frame(EXAMPLE))
    edges = [(t, v) for t, v in zip(whole.wave("ir").times, whole.wave("ir").values)]
    first = next(n for n, (t, v) in enumerate(edges) if v and t > 15 * MS)              # the first burst behind the leader starts 7 us late
    cut = [(t + 7_000 if n == first else t, "ir", v) for n, (t, v) in enumerate(edges)]
    assert check(Trace(cut, end=whole.end)).ok
    late = [(t + 7_000 if n == first + 10 else t, "ir", v) for n, (t, v) in enumerate(edges)]        # the same inside a burst
    assert check(Trace(late, end=whole.end)).rules == {"nec.carrier"}


def test_other_limits_for_the_duty():
    trace = light(frame(EXAMPLE), on=PERIOD / 2)
    assert check(trace, duty=(0.25, 0.5)).ok and check(light(frame(EXAMPLE), on=PERIOD * 0.6), duty=(0.25, 0.5)).rules == {"nec.duty"}


def test_the_limits_of_a_real_receiver():
    assert check(light(frame(EXAMPLE, pause=6.7))).ok and check(light(frame(EXAMPLE, distance={0: 1.85, 1: 1.25}))).ok
    assert check(light(frame(EXAMPLE, pause=6.9))).rules == {"nec.leader"}


def test_an_address_of_16_bits():
    trace = light(frame(coded(0x34, 0x12, 0x16, 0xE9)))
    assert check(trace).rules == {"nec.address"}
    report = check(trace, extended=True)
    assert report.ok and report.frames[0].address == 0x1234
