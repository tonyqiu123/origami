"""Vectors: the sequence charts and command tables of the TM1637 data sheet (Titan Micro Electronics, V2.4), pages 3 to 5 and 10."""
import random

import pytest

from ..bench import Bench
from ..models.tm1637 import Tm1637, Tm1637Host
from ..tm1637 import RULES, check
from ..trace import Trace, bits_lsb
from .common import assert_all_rules_have_a_bad_trace, assert_rejected


def coded(*data, ack="0"):
    """Bytes as the levels in the clocks: the low bit first, then the ninth clock."""
    return "".join("".join(map(str, bits_lsb(value, 8))) + ack for value in data)


def draw(*transfers, low=None, high=None, late=None, stop=True, tail=5000, start=(1, 1), extra=(), host=None):
    """Both lines from strings of levels, one string from each START to its STOP. A clock is low for 2,000 ns, DIO changes 1,000 ns after it
    falls, then it is high for 2,000 ns. low, high and late = {number of the clock over all transfers: ns} change that. The clock of each STOP counts.
    `stop` is False to leave out the last STOP, `extra` has more changes. host = the levels that the controller gives, as in transfers."""
    low, high, late = low or {}, high or {}, late or {}
    changes = [(0, "clk", start[0]), (0, "dio", start[1])] + ([(0, "host", 1)] if host else [])
    t, n = 3000, 0
    for number, levels in enumerate(transfers):
        given = host[number] if host else None
        changes.append((t, "dio", 0))
        if host:
            changes.append((t, "host", 0))
        t += high.get(("start", number), 2000)
        last = number == len(transfers) - 1
        for place, level in enumerate(levels + ("0" if stop or not last else "")):
            down, up = low.get(n, 2000), high.get(n, 2000)
            changes += [(t, "clk", 0), (t + late.get(n, 1000), "dio", int(level)), (t + down, "clk", 1)]
            if host:
                changes.append((t + late.get(n, 1000), "host", int((given + "0")[place])))
            t += down + up
            n += 1
        if stop or not last:
            changes.append((t, "dio", 1))
            if host:
                changes.append((t, "host", 1))
            t += 4000
    changes = sorted(changes + list(extra), key=lambda c: c[0])
    return Trace(changes, end=t + tail)


SHOW = coded(0x40), coded(0xC0, 0x06, 0x5B, 0x4F), coded(0x8A)


def test_the_sequence_with_growing_addresses():
    report = check(draw(*SHOW))
    assert report.ok, report.violations
    assert report.bytes == [[0x40], [0xC0, 0x06, 0x5B, 0x4F], [0x8A]]
    assert report.registers == [0x06, 0x5B, 0x4F, None, None, None]
    assert report.on and report.brightness == 2


def test_the_sequence_with_fixed_addresses():
    report = check(draw(coded(0x44), coded(0xC5, 0x7F), coded(0xC2, 0x01), coded(0x87)))
    assert report.ok and report.writes == [(5, 0x7F), (2, 0x01)] and not report.on and report.brightness == 7, report.violations


def test_reading_the_keys():
    # Page 2: the key at SG3 and K1 gives 1010_1111 with the low bit first.
    report = check(draw(coded(0x42) + "10101111" + "0"))
    assert report.ok and report.keys == [0xF5], report.violations


KEYS = coded(0x42) + "10101111" + "0"
BAD = {
    "tm.idle": (draw(*SHOW, start=(1, 0)), ()),
    "tm.restart": (draw(coded(0x40) + "1", stop=False, extra=[(45_000, "dio", 0), (47_000, "clk", 0), (49_000, "clk", 1), (50_000, "dio", 1)]),
                   ("tm.byte",)),
    "tm.byte": (draw(coded(0x40)[:-1]), ()),
    "tm.ack": (draw(coded(0x40), coded(0xC0, 6, ack="1"), coded(0x8A)), ()),
    "tm.release": (draw(*SHOW, host=[coded(0x40, ack="1"), coded(0xC0, 6, 0x5B, 0x4F, ack="1"), coded(0x8A, ack="0")]), ()),
    "tm.pulse": (draw(*SHOW, high={3: 380}, low={3: 1700}), ()),
    "tm.fmax": (draw(*SHOW, high={3: 900}, low={3: 1050}, late={3: 500}), ()),
    "tm.setup": (draw(*SHOW, late={6: 1950}), ()),
    "tm.hold": (draw(*SHOW, high={("start", 0): 80}), ()),
    "tm.wait": (draw(KEYS, high={8: 900}), ()),
    "tm.command": (draw(coded(0x00)), ()),
    "tm.zero": (draw(coded(0x60), coded(0xC0, 1)), ()),
    "tm.mode": (draw(coded(0x41)), ()),
    "tm.address": (draw(coded(0x40), coded(0xC6, 1)), ()),
    "tm.data": (draw(coded(0x44), coded(0xC0, 1, 2)), ()),
    "tm.cut": (draw(*SHOW, stop=False), ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, also = BAD[rule]
    assert_rejected(check(trace, host="host" if "host" in trace.signals else None), rule, also)


@pytest.mark.parametrize("rule, trace", [
    ("tm.idle", draw(coded(0x40), extra=[(200, "clk", 0), (1200, "clk", 1)])),
    ("tm.pulse", draw(*SHOW, low={3: 380}, late={3: 200})),
    ("tm.fmax", draw(KEYS, high={12: 1000}, low={12: 2000})),
    ("tm.hold", draw(coded(0x40), extra=[(35_050, "dio", 1), (35_500, "dio", 0)])),
    ("tm.setup", draw(*SHOW, high={9: 60})),
    ("tm.zero", draw(coded(0x48))),
    ("tm.zero", draw(coded(0xD0, 1))),
    ("tm.zero", draw(coded(0xA0))),
    ("tm.mode", draw(coded(0x43))),
    ("tm.address", draw(coded(0x40), coded(0xC5, 1, 2))),
    ("tm.data", draw(coded(0x40, 0xC0))),
    ("tm.data", draw(coded(0x8F, 0x01))),
    ("tm.data", draw(KEYS + "10101111" + "0")),
    ("tm.release", draw(KEYS, host=[coded(0x42, ack="1") + "10100111" + "1"])),
    ("tm.byte", draw("")),
])
def test_other_ways_to_break_a_rule(rule, trace):
    report = check(trace, host="host" if "host" in trace.signals else None)
    assert rule in report.rules, report.violations


def test_a_controller_that_pulls_dio_low_before_the_ninth_clock_ends():
    # The chip still holds it low, so the wire stays as it is.
    good = [coded(0x40, ack="1"), coded(0xC0, 6, 0x5B, 0x4F, ack="1"), coded(0x8A, ack="1")]
    trace = draw(*SHOW, host=good, extra=[(40_000, "host", 0)])
    assert trace.wave("clk").at(40_000) and check(trace, host="host").ok


def test_limits_that_are_still_good():
    fast = {n: 1000 for n in range(60)}
    assert check(draw(*SHOW, low=fast, high=fast, late={n: 900 for n in range(60)})).ok
    assert check(draw(*SHOW, low={5: 400, 6: 1600}, high={4: 1600, 5: 1600}, late={5: 300})).ok


def session(seed, key=0xFF, **options):
    generator = random.Random(seed)
    values = [generator.randrange(256) for _ in range(6)]
    host, chip = Tm1637Host(**options), Tm1637(key=key)
    host.send([0x40], [0xC0, *values], [0x8D], [0x42, None], [0x44], [0xC3, 0x3F])
    return host, chip, values, Bench(host, chip).run(2_000_000)


@pytest.mark.parametrize("key", [0xFF, 0xF7, 0xEF, 0x35])
def test_the_models_with_each_other(key):
    host, chip, values, trace = session(key, key)
    report = check(trace)
    assert report.ok, report.violations
    assert chip.registers == [*values[:3], 0x3F, *values[4:]] == report.registers
    assert host.read == [key] == report.keys and all(host.acks)
    assert chip.on and chip.brightness == 5 and chip.stops == 6
    assert chip.taken == report.bytes


def test_a_controller_that_is_too_fast():
    assert "tm.fmax" in check(session(1, half_ns=900.0)[-1]).rules


def test_a_chip_that_refuses_a_byte():
    host, chip = Tm1637Host(), Tm1637(refuse=(2,))
    host.send([0x44], [0xC1, 0x55], [0xC1, 0x66])
    report = check(Bench(host, chip).run(1_000_000))
    assert report.rules == {"tm.ack"} and host.acks == [True, True, False, True, True]
    assert chip.registers[1] == 0x66
