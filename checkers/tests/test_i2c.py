"""Vectors: UM10204 revision 6 (figures 5, 6 and 9, the general call reset of 3.1.14, 10 bit addresses of 3.1.11, the times of
Table 10) and the byte write and random read of the Microchip 24AA02/24LC02B data sheet (figures 4-1 and 7-2)."""
import random

import pytest

from ..i2c import LIMITS, RULES, check
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected, drawing

# Clock shapes that meet every limit of their mode with little to spare.
SHAPES = {
    "standard": dict(low=5800, high=4200, move=1000, hd_sta=4100, su_sta=4800, su_sto=4100, buf=4800),
    "fast": dict(low=1600, high=900, move=500, hd_sta=620, su_sta=620, su_sto=620, buf=1350),
    "fast+": dict(low=600, high=400, move=350, hd_sta=270, su_sta=270, su_sto=270, buf=520),
}


def bus(text, speed="standard", at=None, **shape):
    """Both lines from symbols: S start, R repeated start, P stop, 0 and 1 bits as seen on SDA. Blanks are ignored.
    `shape` overrides times for the whole trace, `at` maps the number of a symbol to times for that symbol only."""
    base = {**SHAPES[speed], **shape}
    scl, sda = [(0.0, 1)], [(0.0, 1)]
    t = 10_000.0
    symbols = text.replace(" ", "")
    for n, symbol in enumerate(symbols):
        now = {**base, **(at or {}).get(n, {})}
        if symbol == "S":
            sda.append((t, 0))
            t += now["hd_sta"]
            scl.append((t, 0))
            continue
        # SCL is LOW since t.
        sda.append((t + now["move"], {"R": 1, "P": 0, "0": 0, "1": 1}[symbol]))
        t += now["low"]
        scl.append((t, 1))
        if symbol == "R":
            t += now["su_sta"]
            sda.append((t, 0))
            t += now["hd_sta"]
            scl.append((t, 0))
        elif symbol == "P":
            t += now["su_sto"]
            sda.append((t, 1))
            t += now["buf"]
        else:
            t += now["high"]
            scl.append((t, 0))
    return Trace.merge({"scl": scl, "sda": sda}, end=t + 1000)


# 24AA02/24LC02B figure 4-1: START, control byte 1010000 0, acknowledge, word address, acknowledge, data, acknowledge, STOP.
BYTE_WRITE = "S 1010000 0 0  00010010 0  01011010 0 P"
# Random read: the word address is written, then a repeated START and the control byte with R/W = 1. One byte, not acknowledged.
RANDOM_READ = "S 1010000 0 0  00010010 0 R 1010000 1 0  01011010 1 P"


@pytest.mark.parametrize("speed", LIMITS)
def test_byte_write(speed):
    report = check(bus(BYTE_WRITE, speed), speed)
    assert report.ok, report.violations
    (m,) = report.messages
    assert (m.address, m.read, m.ack, m.data, m.acks, m.stop) == (0x50, False, True, [0x12, 0x5A], [True, True], True)


@pytest.mark.parametrize("speed", LIMITS)
def test_random_read(speed):
    report = check(bus(RANDOM_READ, speed), speed)
    assert report.ok, report.violations
    first, second = report.messages
    assert (first.data, first.stop, second.repeated) == ([0x12], False, True)
    assert (second.address, second.read, second.data, second.acks) == (0x50, True, [0x5A], [False])


def test_drawn_by_hand():
    # Figures 5 and 6 drawn at 1 us a character: START, address 1010000, write, acknowledge, STOP.
    #         S      1          0          1          0          0          0          0          W          A          P
    scl = "1111 11111 000001111 000001111 000001111 000001111 000001111 000001111 000001111 000001111 000001111 000001111 11111111"
    sda = "1111 00000 011111111 100000000 011111111 100000000 000000000 000000000 000000000 000000000 000000000 000000000 11111111"
    report = check(drawing({"scl": scl, "sda": sda}, 1200), "standard")
    assert report.ok, report.violations
    assert (report.messages[0].address, report.messages[0].ack, report.messages[0].stop) == (0x50, True, True)


def test_general_call_reset():
    report = check(bus("S 0000000 0 0 00000110 0 P"))       # UM10204 3.1.14: general call, then 06h
    assert report.ok and (report.messages[0].address, report.messages[0].data) == (0, [0x06])


def test_ten_bit_address():
    report = check(bus("S 1111001 0 0 00110101 0 11110000 0 P"))        # 11110 A9 A8, then A7 to A0
    assert report.ok and report.messages[0].address10 == 0b01_00110101


def test_nobody_answers():
    report = check(bus("S 0101010 0 1 P  S 1010000 0 0 P"))
    assert report.ok, report.violations
    assert [m.ack for m in report.messages] == [False, True]


BAD = {
    # rule: (trace, arguments, other rules that this trace breaks too)
    "i2c.fSCL": (bus(BYTE_WRITE, low=5000, high=4200), {}, ()),
    "i2c.tHD_STA": (bus(BYTE_WRITE, hd_sta=3900), {}, ()),
    "i2c.tLOW": (bus(BYTE_WRITE, low=4600, high=6000), {}, ()),
    "i2c.tHIGH": (bus(BYTE_WRITE, low=7000, high=3900), {}, ()),
    "i2c.tSU_STA": (bus(RANDOM_READ, su_sta=4600), {}, ()),
    "i2c.tHD_DAT": (bus(BYTE_WRITE, move=0), {}, ()),
    "i2c.tSU_DAT": (bus(BYTE_WRITE, at={3: dict(move=5600)}), {}, ()),
    "i2c.tSU_STO": (bus(BYTE_WRITE, su_sto=3900), {}, ()),
    "i2c.tBUF": (bus(BYTE_WRITE + BYTE_WRITE, buf=4600), {}, ()),
    "i2c.tVD_DAT": (bus(RANDOM_READ, at={30: dict(move=3600)}), {}, ()),
    "i2c.tVD_ACK": (bus("S 1010000 1 0 01011010 1 P", at={9: dict(move=3600)}), {}, ()),
    "i2c.idle": (Trace([(0, "scl", 1), (0, "sda", 0), (5000, "sda", 1)], 20_000), {}, {"i2c.no_start"}),
    "i2c.no_start": (Trace([(0, "scl", 1), (0, "sda", 1), (10_000, "scl", 0), (15_000, "scl", 1)], 20_000), {}, ()),
    "i2c.byte": (bus("S 1010000 0 0 0101 P"), {}, ()),
    "i2c.void": (Trace([(0, "scl", 1), (0, "sda", 1), (10_000, "sda", 0), (15_000, "sda", 1)], 20_000), {}, ()),
    "i2c.after_nack": (bus("S 1010000 0 1 01011010 0 P"), {}, ()),
    "i2c.read_end": (bus("S 1010000 1 0 01011010 0 P"), {}, ()),
    "i2c.unfinished": (bus("S 1010000 0 0 01011010 0"), {}, ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, args, also = BAD[rule]
    assert_rejected(check(trace, **args), rule, also)


# The limits of Table 10 from both sides: the exact limit passes, 5 ns less does not.
EDGES = {"i2c.tHD_STA": "hd_sta", "i2c.tSU_STA": "su_sta", "i2c.tSU_STO": "su_sto", "i2c.tBUF": "buf",
         "i2c.tLOW": "low", "i2c.tHIGH": "high"}


@pytest.mark.parametrize("speed", LIMITS)
@pytest.mark.parametrize("rule", EDGES)
def test_limits_from_both_sides(speed, rule):
    name = EDGES[rule]
    limit = getattr(LIMITS[speed], name)
    slow = {"low": dict(high=9000), "high": dict(low=9000)}.get(name, {})       # keep the clock below its fastest
    text = RANDOM_READ + RANDOM_READ
    assert check(bus(text, speed, **{**slow, name: limit}), speed).ok
    assert_rejected(check(bus(text, speed, **{**slow, name: limit - 5}), speed), rule)


@pytest.mark.parametrize("speed, limit", [("standard", 250), ("fast", 100), ("fast+", 50)])
def test_set_up_time_from_both_sides(speed, limit):
    low = SHAPES[speed]["low"]
    assert check(bus(BYTE_WRITE, speed, at={2: dict(move=low - limit)}), speed).ok
    assert_rejected(check(bus(BYTE_WRITE, speed, at={2: dict(move=low - limit + 5)}), speed), "i2c.tSU_DAT")


@pytest.mark.parametrize("speed", LIMITS)
def test_a_clock_cycle_goes_from_fall_to_fall(speed):
    """Figure 38. A LOW that a device made longer brings the next rising edge closer, and that is no faster clock."""
    shape, cycle = SHAPES[speed], 1e9 / LIMITS[speed].f_scl
    exact = dict(high=cycle - shape["low"])
    spare = exact["high"] - LIMITS[speed].high
    late = bus(BYTE_WRITE, speed, at={4: dict(low=shape["low"] + spare, high=exact["high"] - spare)}, **exact)
    rises = [t for t, _ in late.wave("scl").edges(value=1)]
    assert min(b - a for a, b in zip(rises, rises[1:])) < cycle - 100
    assert check(late, speed).ok
    # One short cycle is one too many, and the first one after a START counts too.
    for symbol in (1, 5):
        report = check(bus(BYTE_WRITE, speed, at={symbol: dict(high=exact["high"] - 5)}, **exact), speed)
        assert [v.rule for v in report.violations if v.rule != "i2c.tHIGH"] == ["i2c.fSCL"]


def test_same_instant():
    # SDA moving with a falling SCL is data with no hold time, and with a rising SCL data with no set-up time. Never START or STOP.
    falling = check(bus(BYTE_WRITE, move=0))
    assert falling.rules == {"i2c.tHD_DAT"} and falling.messages[0].data == [0x12, 0x5A]
    assert check(bus(BYTE_WRITE, move=0), hold_ns=0).ok
    rising = check(bus(BYTE_WRITE, at={n: dict(move=5800) for n in range(1, 9)}))
    assert rising.rules == {"i2c.tSU_DAT"} and rising.messages[0].address == 0x50


def test_who_must_meet_the_data_valid_time():
    # The controller moves its own bits late in a long LOW: that is its choice, the set-up time is met.
    slow = bus(BYTE_WRITE, low=20_000, at={n: dict(move=10_000) for n in (1, 2, 3, 12, 14)})
    assert check(slow).ok
    assert check(slow, valid="all").rules == {"i2c.tVD_DAT"}


def test_stretching_lifts_the_data_valid_time():
    late = bus(RANDOM_READ, at={30: dict(move=8000, low=12_000)})
    assert check(late).rules == {"i2c.tVD_DAT"}
    assert check(late, valid=None).ok
    fall = [t for t, v in late.wave("scl").edges(value=0)][29 - 1]
    held = Trace.merge({s: [(t, v) for t, x, v in late.changes if x == s] for s in ("scl", "sda")}
                       | {"hold": [(0, 1), (fall + 100, 0), (fall + 11_000, 1)]}, late.end)
    assert check(held, stretch="hold").ok


def test_random_messages():
    rng = random.Random(3)
    for _ in range(40):
        speed = rng.choice(list(LIMITS))
        text, want = "", []
        for n in range(rng.randrange(1, 4)):
            address, read = rng.randrange(8, 120), rng.random() < 0.5
            data = [rng.randrange(256) for _ in range(rng.randrange(1, 5))]
            text += "SR"[n > 0] + f"{address:07b}{int(read)}0"
            text += "".join(f"{b:08b}{int(read and i == len(data) - 1)}" for i, b in enumerate(data))
            want.append((address, read, data))
        report = check(bus(text + "P", speed), speed)
        assert report.ok, (text, report.violations)
        assert [(m.address, m.read, m.data) for m in report.messages] == want
