"""Vectors: figures 3.5 and 3.6 of the LAN8720A data sheet, which are the frames of IEEE 802.3 clause 22, and its table 5.12."""
import random

import pytest

from ..bench import Bench
from ..mdio import RULES, Frame, check
from ..models.mdio import MdioHost, MdioPhy
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

ONES = "1" * 32
WRITE = ONES + "01 01 00001 00100 10 0000000111100001"         # register 4 of transceiver 1 = 01E1H
READ = ONES + "01 10 00001 00010 10 0000000000000111"          # register 2 of transceiver 1 is 0007H. The first 1 of the turnaround is the pull-up


def draw(text, high=None, low=None, move=None, extra=(), tail=2000, driven=None):
    """One character for each clock. MDC is low for 200 ns and high for 200 ns. The controller changes MDIO when MDC falls, `move` = {clock: ns
    after that}. The bits of a transceiver change 300 ns after the rising edge, and are the last 17 of a frame with the operation 10.
    `driven` = (first, last clock) in which the controller drives, counted from 0."""
    high, low, move = high or {}, low or {}, move or {}
    bits = text.replace(" ", "")
    reads, given = bits[34:36] == "10", range(47, 64)
    changes, t, rose = [(0, "mdc", 0), (0, "mdio", 1), (0, "drive", 0)], 1000, 0
    for n, bit in enumerate(bits):
        down, up = low.get(n, 200), high.get(n, 200)
        at = rose + move.get(n, 300) if reads and n in given else t + move.get(n, 0)
        changes += [(t, "mdc", 0), (at, "mdio", int(bit)), (t + down, "mdc", 1)]
        if driven and n in driven:
            changes.append((t, "drive", 1 if n == driven[0] else 0))
        rose = t + down
        t += down + up
    changes += [(t, "mdc", 0), (rose + 300 if reads else t, "mdio", 1)]
    changes = sorted([*changes, *extra], key=lambda c: c[0])
    return Trace(changes, end=t + tail)


def test_a_write():
    report = check(draw(WRITE))
    assert report.ok, report.violations
    assert [f[1:] for f in report.frames] == [(False, 1, 4, 0x01E1, True)]


def test_a_read():
    report = check(draw(READ, driven=(0, 46)), drive="drive")
    assert report.ok, report.violations
    assert [f[1:] for f in report.frames] == [(True, 1, 2, 0x0007, True)]


BAD = {
    "mdio.high": (draw(WRITE, high={5: 150}, low={5: 250, 6: 260}), ()),
    "mdio.low": (draw(WRITE, low={5: 150}, high={5: 250, 4: 250}), ()),
    "mdio.period": (draw(WRITE, low={5: 170}, high={5: 200, 4: 200}), ()),
    "mdio.setup": (draw(WRITE, move={33: 195}), ()),
    "mdio.hold": (draw(WRITE, move={33: -196}), ()),
    "mdio.valid": (draw(READ, move={61: 330}), ()),
    "mdio.preamble": (draw(WRITE[1:]), ()),
    "mdio.start": (draw(ONES + "00 01 00001 00100 10 0000000111100001"), ()),
    "mdio.op": (draw(ONES + "01 11 00001 00100 10 0000000111100001"), ()),
    "mdio.turnaround": (draw(ONES + "01 01 00001 00100 11 0000000111100001"), ()),
    "mdio.answer": (draw(ONES + "01 10 00001 00010 11 1111111111111111"), ()),
    "mdio.release": (draw(READ, driven=(0, 47)), ()),
    "mdio.cut": (draw(WRITE[:-1]), ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, also = BAD[rule]
    assert_rejected(check(trace, drive="drive" if rule == "mdio.release" else None), rule, also)


def test_a_controller_that_drives_in_the_middle_of_a_read():
    trace = draw(READ, extra=[(22_000, "drive", 1), (22_100, "drive", 0)])
    assert check(trace, drive="drive").rules == {"mdio.release"}


def test_other_starts_and_ends():
    assert check(draw(ONES + "01 00 00001 00100 10 0000000111100001")).rules == {"mdio.op"}
    assert check(draw(ONES + "01 01 00001 00100 00 0000000111100001")).rules == {"mdio.turnaround"}
    assert check(draw("1" + WRITE[-37:]), preamble=1).ok and check(draw("1" + WRITE[-37:])).rules == {"mdio.preamble"}
    assert check(draw(WRITE + WRITE)).ok
    assert check(draw(WRITE + WRITE[2:])).rules == {"mdio.preamble"}


@pytest.mark.parametrize("delay", [0.0, 150.0, 300.0])
def test_the_models_with_each_other(delay):
    generator = random.Random(int(delay))
    values = {n: generator.randrange(65536) for n in range(8)}
    host, phy, other = MdioHost(), MdioPhy(5, {2: 0x0007, 3: 0xC0F1}, delay), MdioPhy(18, {2: 0x1234}, delay)
    for register, value in values.items():
        host.write(5, register, value)
        host.read(5, register)
    host.read(18, 2)
    host.read(5, 20)
    host.read(3, 2)
    trace = Bench(host, phy, other).run(600_000)
    assert host.results == [*values.values(), 0x1234, 0xFFFF, None]
    assert phy.writes == list(values.items()) and not other.writes and len(phy.frames) == 19
    report = check(trace)
    assert report.rules == {"mdio.answer"} and len(report.violations) == 1
    assert report.frames[-3:-1] == [Frame(report.frames[-3].time, True, 18, 2, 0x1234, True), Frame(report.frames[-2].time, True, 5, 20, 0xFFFF, True)]


def test_a_transceiver_that_needs_the_preamble():
    host, phy = MdioHost(preamble=31), MdioPhy(1, {2: 7})
    host.read(1, 2)
    assert check(Bench(host, phy).run(100_000)).rules == {"mdio.preamble", "mdio.answer"} and host.results == [None]


def test_models_that_are_too_fast_or_too_slow():
    host, phy = MdioHost(period_ns=390), MdioPhy(1, {2: 0x5555}, delay_ns=320)
    host.read(1, 2)
    assert check(Bench(host, phy).run(100_000)).rules == {"mdio.period", "mdio.valid"}
