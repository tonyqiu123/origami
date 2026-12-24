"""Vectors: figures 4-2 and 4-3 of the Motorola SPI Block Guide V03.06 for the four modes, and the Read JEDEC ID
instruction of the Winbond W25Q128JV data sheet, revision F, section 8.2.27 (9Fh answers EFh 40h 18h)."""
import random

import pytest

from ..spi import RULES, check, used_transfers
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected, drawing

# One byte drawn from the figures: 0xA5 out, 0x3C in, MSB first. One character is a quarter of a clock cycle.
#          idle lead 1    2    3    4    5    6    7    8    idle
CS =      "11   00   0000 0000 0000 0000 0000 0000 0000 0000 1111"
SCK_0 =   "00   00   1100 1100 1100 1100 1100 1100 1100 1100 0000"      # CPOL 0
SCK_1 =   "11   11   0011 0011 0011 0011 0011 0011 0011 0011 1111"      # CPOL 1
# CPHA 0: the first bit is there with select, later ones change on even edges (4.4.2).
MOSI_A5 = "00   11   1100 0011 1100 0000 0011 1100 0011 1111 1111"
MISO_3C = "00   00   0000 0011 1111 1111 1111 1100 0000 0000 0000"
# CPHA 1: every bit changes on odd edges (4.4.3).
MOSI_A5_LATE = "00 00 1111 0000 1111 0000 0000 1111 0000 1111 1111"
MISO_3C_LATE = "00 00 0000 0000 1111 1111 1111 1111 0000 0000 0000"
QUARTER = 250.0


def figure(mode, **changed):
    late = mode & 1
    rows = {"cs_n": CS, "sck": SCK_1 if mode & 2 else SCK_0,
            "mosi": MOSI_A5_LATE if late else MOSI_A5, "miso": MISO_3C_LATE if late else MISO_3C}
    return drawing({**rows, **changed}, QUARTER)


@pytest.mark.parametrize("mode", range(4))
def test_block_guide_figures(mode):
    report = check(figure(mode), mode)
    assert report.ok, report.violations
    assert (report.mosi, report.miso) == ([0xA5], [0x3C])
    assert report.clock_hz == pytest.approx(1e6)


@pytest.mark.parametrize("mode", range(4))
def test_lsb_first(mode):
    report = check(figure(mode), mode, msb_first=False)
    assert (report.mosi, report.miso) == ([0xA5], [0x3C])       # both are palindromes
    report = check(figure(mode, mosi=(MISO_3C_LATE if mode & 1 else MISO_3C)[::1]), mode, word_bits=4, msb_first=False)
    assert report.mosi == [0b1100, 0b0011]


@pytest.mark.parametrize("mode", range(4))
def test_every_other_mode_is_rejected(mode):
    for other in range(4):
        if other != mode:
            assert not check(figure(mode), other).ok, other


def transaction(mosi, miso, mode=0, half=50.0, words=1, delay=6.0):
    """A select drawn from edge times, for the flash vectors. Bits are strings, MSB first."""
    mosi, miso = mosi.replace(" ", ""), miso.replace(" ", "")
    idle = mode >> 1
    changes = [(0, "cs_n", 1), (0, "sck", idle), (0, "mosi", 0), (0, "miso", 1)]
    t = 1000.0
    changes.append((t, "cs_n", 0))
    rise = t + half + (half if idle else 0)
    if idle:
        changes.append((rise - half, "sck", 0))
    for n, (out, back) in enumerate(zip(mosi, miso)):
        changes.append((rise - half + 0.5, "mosi", int(out)))
        if n:
            changes.append((rise - half + delay, "miso", int(back)))
        changes.append((rise, "sck", 1))
        if n < len(mosi) - 1 or not idle:
            changes.append((rise + half, "sck", 0))
        rise += 2 * half
    end = rise - half + (half if not idle else 0)
    changes.append((end, "cs_n", 1))
    changes.sort(key=lambda c: c[0])
    return Trace(changes, end + 1000)


@pytest.mark.parametrize("mode", [0, 3])
def test_read_jedec_id(mode):
    trace = transaction("1001 1111  0000 0000 0000 0000 0000 0000", "1111 1111  1110 1111 0100 0000 0001 1000", mode)
    report = check(trace, mode)
    assert report.ok, report.violations
    assert report.mosi == [0x9F, 0, 0, 0]
    assert report.miso[1:] == [0xEF, 0x40, 0x18]


def moved(trace, signal, value, time, new_time):
    """The same trace with one change moved in time."""
    out = [c for c in trace.changes if c != (time, signal, value)]
    assert len(out) == len(trace.changes) - 1, "no such change"
    return Trace(sorted(out + [(new_time, signal, value)], key=lambda c: c[0]), trace.end)


BASE = figure(0)        # mode 0: select falls at 500, edges at 1000, 1500, ..., 8500, select rises at 9000
LATE_EDGE_16 = "00 00 1100 1100 1100 1100 1100 1100 1100 1111 1100"
TWO = Trace([(t, s, v) for t, s, v in BASE.changes if t < 9000]
            + [(9000, "cs_n", 1), (9400, "cs_n", 0)]
            + [(t + 8900, s, v) for t, s, v in BASE.changes if 500 < t], 20000)

BAD = {
    "spi.idle": (moved(BASE, "sck", 1, 1000, 400), dict(shared_bus=True), {"spi.word"}),
    "spi.word": (drawing({"cs_n": "11 00 0000 1111", "sck": "00 00 1100 0000",
                          "mosi": "00 11 1111 1111", "miso": "00 11 1111 1111"}, QUARTER), {}, ()),
    # MOSI moves in the middle of the first high half, after bit 7 was taken at 1000.
    "spi.phase": (moved(BASE, "mosi", 0, 1500, 1250), {}, ()),
    "spi.setup": (moved(BASE, "mosi", 0, 1500, 1999.5), {}, ()),
    "spi.hold": (moved(BASE, "mosi", 0, 1500, 1001.0), {}, ()),
    "spi.lead": (moved(BASE, "cs_n", 0, 500, 700), {}, ()),
    "spi.trail": (moved(BASE, "cs_n", 1, 9000, 8700), {}, ()),
    "spi.deselect": (TWO, {}, {"spi.lead"}),
    "spi.clock": (moved(BASE, "sck", 0, 1500, 1003.0), dict(mosi=None), {"spi.phase"}),
    "spi.unselected": (drawing({"cs_n": "1111 1111", "sck": "0011 0000", "mosi": "00000000", "miso": "00000000"}, QUARTER),
                       {}, ()),
    "spi.cut": (Trace([c for c in BASE.changes if c.time < 9000], 9000), {}, ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, args, also = BAD[rule]
    assert_rejected(check(trace, 0, **args), rule, also)


def test_clock_resting_at_the_wrong_level_at_the_end():
    assert_rejected(check(figure(0, sck=LATE_EDGE_16), 0, shared_bus=True), "spi.idle")


def test_select_that_ends_with_the_last_edge():
    trace = moved(BASE, "cs_n", 1, 9000, 8500)
    assert_rejected(check(trace, 0), "spi.trail")
    assert check(trace, 0, trail_ns=0).ok       # what a flash allows: tCHSH counts from the rising edge
    late = moved(figure(1), "cs_n", 1, 9000, 8500)      # in mode 1 this is the sampling edge of the last bit
    assert_rejected(check(late, 1, trail_ns=0), "spi.trail")


def test_loose_phase_still_needs_the_hold_time():
    args = dict(strict_phase=False)
    assert check(moved(BASE, "mosi", 0, 1500, 1250), 0, **args).ok
    assert_rejected(check(moved(BASE, "mosi", 0, 1500, 1001), 0, **args), "spi.hold")


def test_shared_bus_may_clock_other_targets():
    trace, args, _ = BAD["spi.unselected"]
    assert check(trace, 0, shared_bus=True).ok


BYTE = {"cs_n": CS, "sck": SCK_0, "mosi": MOSI_A5, "miso": MISO_3C}
EMPTY = {"cs_n": "0011 1111", "sck": "0" * 8, "mosi": "0" * 8, "miso": "0" * 8}
ONE_EDGE = {**EMPTY, "sck": "0111 1111"}


def after_each_other(*parts):
    return drawing({name: "".join(part[name].replace(" ", "") for part in parts) for name in BYTE}, QUARTER)


@pytest.mark.parametrize("parts, lengths", [
    ((BYTE, BYTE), [1, 1]),
    ((EMPTY, BYTE, BYTE), [1, 1]),              # DISPUTES.md, 1: only this one is left out
    ((EMPTY, EMPTY, BYTE), [0, 1]),
    ((BYTE, EMPTY, BYTE), [1, 0, 1]),
    ((BYTE, EMPTY), [1, 0]),
    ((EMPTY,), [0]),
    ((ONE_EDGE, BYTE), [0, 1]),
])
def test_an_empty_select_is_left_out_only_at_the_start(parts, lengths):
    trace = after_each_other(*parts)
    assert [len(t.mosi) for t in used_transfers(check(trace, 0), trace)] == lengths


def test_random_words():
    rng = random.Random(2)
    for _ in range(30):
        mode, bits = rng.choice([0, 3]), 8 * rng.randrange(1, 6)
        out = "".join(rng.choice("01") for _ in range(bits))
        back = "1" + "".join(rng.choice("01") for _ in range(bits - 1))
        report = check(transaction(out, back, mode, half=rng.choice([20.0, 33.5, 500.0])), mode)
        assert report.ok, report.violations
        assert report.mosi == [int(out[i:i + 8], 2) for i in range(0, bits, 8)]
        assert report.miso == [int(back[i:i + 8], 2) for i in range(0, bits, 8)]
