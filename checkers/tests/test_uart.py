"""Vectors: the character structures of ANSI X3.16-1976 (FIPS PUB 17-1), clause 3 and figure 2, with the bit order of
ANSI X3.15-1976 (FIPS PUB 16-1), clause 2, applied by hand to letters of the ASCII table (ANSI X3.4, RFC 20)."""
import random

import pytest

from ..trace import Trace
from ..uart import RULES, check, send
from .common import assert_all_rules_have_a_bad_trace, assert_rejected, line

BIT = 1e9 / 115200


def wave(changes, end):
    return Trace([(t, "txd", v) for t, v in changes], end)


#   levels, arguments, data
GOOD = {
    # X3.16 3.1.1 and 3.1.2: start, b1 to b7, even parity, stop. A is 0x41, two ones, so the parity bit is 0.
    "A, 7 bits, even parity": ("0 1000001 0 1", dict(data_bits=7, parity="even"), [0x41]),
    # C is 0x43, three ones, so the parity bit is 1.
    "C, 7 bits, even parity": ("0 1100001 1 1", dict(data_bits=7, parity="even"), [0x43]),
    # X3.16 3.2.1: start, a1 to a8, stop. 4.2: no gap between characters.
    "A C, 8 bits, back to back": ("0 10000010 1 0 11000010 1", {}, [0x41, 0x43]),
    "gap of any length": ("0 10000010 1 1111111 0 11000010 1", {}, [0x41, 0x43]),
    # X3.16 4.1: two stop elements by agreement.
    "two stop elements": ("0 10000010 11 0 11000010 11", dict(stop_bits=2), [0x41, 0x43]),
    "odd parity": ("0 10000010 1 1", dict(parity="odd"), [0x41]),
    "all zeros is not a break": ("0 00000000 1", {}, [0x00]),
    "all ones": ("0 11111111 1", {}, [0xFF]),
    "five bits, one and a half stop": ("0 10101 1", dict(data_bits=5, stop_bits=1.5), [0b10101]),
}


@pytest.mark.parametrize("name", GOOD)
def test_good(name):
    levels, args, data = GOOD[name]
    for baud in (300, 115200, 3_000_000):
        report = check(line(levels, 1e9 / baud), baud, **args)
        assert report.ok, report.violations
        assert report.data == data


BAD = {
    # rule: (trace, arguments, other rules that this trace breaks too)
    "uart.idle": (Trace([(0, "txd", 0), (5 * BIT, "txd", 1)], 20 * BIT), {}, ()),
    "uart.start": (Trace([(0, "txd", 1), (1000, "txd", 0), (1000 + 0.4 * BIT, "txd", 1)], 1e6), {}, ()),
    # One edge of 0x41 comes 0.3 bits late.
    "uart.edge": (Trace([(0, "txd", 1), (1000, "txd", 0), (1000 + 1.3 * BIT, "txd", 1), (1000 + 2 * BIT, "txd", 0),
                         (1000 + 7 * BIT, "txd", 1), (1000 + 8 * BIT, "txd", 0), (1000 + 9 * BIT, "txd", 1)], 1e6), {}, ()),
    "uart.speed": (line("0 10101010 1", BIT * 1.025), {}, ()),
    "uart.parity": (line("0 1000001 1 1", BIT), dict(data_bits=7, parity="even"), ()),
    "uart.stop": (line("0 10000010 0 1", BIT), {}, ()),
    "uart.stop_length": (line("0 10000010 1 0 11000010 1", BIT), dict(stop_bits=2), ()),
    "uart.break": (line("0 00000000 0 0 0", BIT), {}, ()),
    "uart.cut": (Trace([(0, "txd", 1), (1000, "txd", 0), (1000 + BIT, "txd", 1)], 1000 + 3 * BIT), {}, ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, args, also = BAD[rule]
    assert_rejected(check(trace, 115200, **args), rule, also)


def test_values_with_errors_are_not_data():
    report = check(line("0 10000010 0 1 0 11000010 1", BIT), 115200)
    assert [f.value for f in report.frames] == [0x41, 0x43]
    assert report.data == [0x43]


def test_break_is_reported_and_can_be_allowed():
    report = check(line("0 00000000 0 0 1 0 10000010 1", BIT), 115200, allow_break=True)
    assert report.ok and len(report.breaks) == 1 and report.data == [0x41]


def test_wrong_speed_is_never_accepted():
    for factor in (0.5, 0.9, 0.96, 1.04, 1.1, 2):
        assert not check(line("0 10101010 1 0 11001100 1", BIT * factor), 115200).ok, factor


def test_speed_is_measured():
    report = check(line("0 10101010 1", BIT * 1.015), 115200)
    assert report.ok and report.bit_ns == pytest.approx(BIT * 1.015)


@pytest.mark.parametrize("parity", [None, "even", "odd", "mark", "space"])
def test_random_characters(parity):
    rng = random.Random(1)
    for bits in (5, 6, 7, 8, 9):
        data = [rng.randrange(1 << bits) for _ in range(40)]
        stop = rng.choice([1, 1.5, 2])
        changes, end = send(data, 9600, 500.0, bits, parity, stop, rng.choice([0, 0.3, 5]))
        report = check(wave(changes, end), 9600, data_bits=bits, parity=parity, stop_bits=stop)
        assert report.ok and report.data == data


def test_one_flipped_bit_breaks_parity():
    changes, end = send([0x35], 9600, 0.0, 8, "odd")
    levels = [v for _, v in changes][1:]
    for n in range(1, 10):
        flipped = levels.copy()
        flipped[n] ^= 1
        assert_rejected(check(line("".join(map(str, flipped)), 1e9 / 9600), 9600, parity="odd"), "uart.parity")
