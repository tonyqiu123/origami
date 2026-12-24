"""Vectors: the check value of CRC-32/ISO-HDLC in the catalogue of parametrised CRC algorithms (reveng), and frames drawn half bit by
half bit from figures 7-6 and 7-7 of the DIX Ethernet specification 2.0. The CRC here is a polynomial division, 6.2.4 step by step."""
import random

import pytest

from ..bench import Bench
from ..ethernet import RULES, check, crc32
from ..models import EthernetPeer, make_frame
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

MS = 1e6
HALF = 50.0
PREAMBLE = "10" * 31 + "11"
ADDRESSES = bytes.fromhex("ffffffffffff" "020000000001")
ARP = ADDRESSES + bytes.fromhex("0806") + bytes(range(46))
HALVES = {"0": "+-", "1": "-+"}                 # figure 7-6: the complement first
LEVEL = {"+": (1, 0), "-": (0, 1), " ": (0, 0)}


# an encoder

def lsb(data):
    return "".join(str(byte >> i & 1) for byte in data for i in range(8))


def divide(data):
    """DIX 6.2.4: complement the first 32 bits, append 32 zeros, divide by G(x), complement the remainder. x31 is sent first."""
    bits = lsb(data)
    value = int("".join("10"[int(b)] for b in bits[:32]) + bits[32:], 2) << 32
    generator = 0x104C11DB7
    for place in reversed(range(32, len(bits) + 32)):
        if value >> place & 1:
            value ^= generator << place - 32
    return "".join("10"[int(b)] for b in f"{value:032b}")


def coded(bits, idle="+++++ "):
    """Half bits of a frame. `idle` is what follows the last bit."""
    return "".join(HALVES[b] for b in bits) + idle


def frame(body=ARP, preamble=PREAMBLE, crc=None, extra="", idle="+++++ "):
    return coded(preamble + lsb(body) + (divide(body) if crc is None else crc) + extra, idle)


PULSE = "++ "


class Pair:
    """Draws the pair from strings of half bits and from pauses in ns."""

    def __init__(self):
        self.trace, self.now, self.level = Trace(), 0.0, None
        self.wait(1000)

    def _to(self, ch):
        if ch != self.level:
            for name, value in zip(("tdp", "tdn"), LEVEL[ch]):
                self.trace.add(self.now, name, value)
            self.level = ch

    def wait(self, ns):
        self._to(" ")
        self.now += ns
        self.trace.end = self.now
        return self

    def draw(self, halves, half=HALF, late=None):
        """late = (number, ns): that half bit starts late."""
        begin = self.now
        for n, ch in enumerate(halves):
            self.now = begin + n * half + (late[1] if late and late[0] == n else 0)
            self._to(ch)
        self.now = begin + len(halves) * half
        self.trace.end = self.now
        return self


def one(halves, **args):
    return Pair().draw(halves, **args).wait(20_000).trace


def test_crc_check_value():
    # reveng catalogue, CRC-32/ISO-HDLC: the check value for the ASCII digits 1 to 9 is 0xcbf43926.
    assert crc32(b"123456789") == (0xCBF43926).to_bytes(4, "little")
    assert divide(b"123456789") == lsb(crc32(b"123456789"))


# good traffic

@pytest.mark.parametrize("body", [ARP, ADDRESSES + b"\x08\x00" + bytes(1500), ADDRESSES + b"\x08\x00" + b"\xff" * 47])
def test_good_frames(body):
    report = check(Pair().draw(frame(body)).wait(9600 - HALF).draw(frame(body)).wait(1000).trace)
    assert report.ok, report.violations
    assert report.data == [body, body]


@pytest.mark.parametrize("last", ["0", "1"])
def test_the_start_of_idle(last):
    """The pair stays positive for 250 to 450 ns, counted from the last edge, whether the last bit is a 0 or a 1."""
    for n in range(256):
        body = ARP[:-1] + bytes([n])
        if divide(body)[-1] == last:
            break
    already = 1 if last == "1" else 0           # the second half of a 1 is positive itself
    for halves, good in ((4, False), (5, True), (9, True), (10, False)):
        report = check(one(frame(body, idle="+" * (halves - already) + " ")))
        assert report.data == [body]
        assert report.rules == (set() if good else {"eth.idle_start"}), report.violations


def test_the_undershoot_after_a_transformer_is_no_violation():
    report = check(Pair().draw(frame(idle="+++++" + "-" * 60 + " ")).wait(8 * MS).draw("++" + "-" * 20 + " ").wait(1000).trace)
    assert report.ok and len(report.frames) == len(report.pulses) == 1, report.violations


def test_link_pulses():
    pair = Pair().wait(16 * MS).draw(PULSE).wait(8.01 * MS).draw(PULSE).wait(23.9 * MS).draw(frame()).wait(16 * MS).draw(PULSE)
    report = check(pair.wait(20 * MS).trace)
    assert report.ok, report.violations
    assert len(report.pulses) == 3 and len(report.frames) == 1


def test_limits_that_are_still_good():
    for args in (dict(late=(40, 19)), dict(late=(41, -19)), dict(half=HALF * 1.0003), dict(half=HALF / 1.0003)):
        report = check(one(frame(), **args))
        assert report.ok, (args, report.violations)


@pytest.mark.parametrize("trace", [one(frame()[1:]), one(frame(), late=(1, 24)), one(frame(), late=(1, -24))])
def test_the_first_bit_is_not_judged(trace):
    # UNH 14.1.10 and 14.1.11, from 802.3 14.3.1.2.3: the timing does not apply to the first bit.
    report = check(trace)
    assert report.ok and report.data == [ARP], report.violations


# bad traffic: rule -> (trace, arguments, other rules that this trace breaks too)

MIDDLE = 2 * 200                                # the start of bit 200, which is a data bit


def with_half(halves, n, ch):
    return halves[:n] + ch + halves[n + 1:]


BAD = {
    # The second half of a bit repeats the first, so the edge in the middle is gone.
    "eth.code": (one(with_half(frame(), MIDDLE + 1, frame()[MIDDLE])), {}, ()),
    "eth.jitter": (one(frame(), late=(41, 24)), {}, ()),
    "eth.rate": (one(frame(ADDRESSES + bytes(1502)), half=HALF * 1.001), {}, ()),
    "eth.preamble": (one(frame(preamble="10" * 27 + "11")), {}, ()),
    "eth.octets": (one(frame(extra="101")), {}, ()),
    "eth.size": (one(frame(ARP[:-1])), {}, ()),
    "eth.crc": (one(frame(crc=divide(ARP[:-1] + b"\0"))), {}, ()),
    "eth.source": (one(frame(ARP[:6] + b"\x03" + ARP[7:])), {}, ()),
    "eth.idle_start": (one(frame(idle=" ")), {}, ()),
    "eth.spacing": (Pair().draw(frame()).wait(9000).draw(frame()).wait(1000).trace, {}, ()),
    "eth.pulse": (one("+++++ "), {}, ()),
    "eth.pulse_early": (Pair().draw(PULSE).wait(7 * MS).draw(PULSE).wait(1000).trace, {}, ()),
    "eth.pulse_late": (Pair().draw(PULSE).wait(25 * MS).draw(PULSE).wait(1000).trace, {}, ()),
    "eth.cut": (Pair().draw(frame()[:MIDDLE]).trace, {}, ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, args, also = BAD[rule]
    assert_rejected(check(trace, **args), rule, also)


@pytest.mark.parametrize("rule, trace", [
    ("eth.jitter", one(frame(), late=(41, -24))),
    ("eth.rate", one(frame(ADDRESSES + bytes(1502)), half=HALF / 1.001)),
    ("eth.size", one(frame(ADDRESSES + bytes(1503)))),
    ("eth.preamble", one(frame(preamble="10" * 32 + "11"))),
    ("eth.idle_start", one(frame(idle="-- "))),
    ("eth.idle_start", one(frame(idle="+++++" + "-" * 100 + " "))),
    ("eth.pulse", one("+ ")),
    ("eth.pulse", one("-- ")),
    ("eth.pulse", one("++" + "-" * 100 + " ")),
    ("eth.pulse_early", Pair().draw(frame()).wait(7 * MS).draw(PULSE).wait(1000).trace),
    ("eth.pulse_late", Pair().draw(frame()).wait(25 * MS).trace),
])
def test_more_bad_traces(rule, trace):
    assert_rejected(check(trace), rule)


def test_swapped_wires():
    trace = one(frame())
    report = check(trace.rename({"tdp": "tdn", "tdn": "tdp"}))
    assert "eth.preamble" in report.rules and not report.data
    assert any("swapped" in v.text for v in report.violations)


def test_the_pulse_rules_can_be_left_out():
    assert check(BAD["eth.pulse_late"][0], link=False).ok


def test_after_a_code_violation_the_next_frame_is_read():
    broken = with_half(frame(), MIDDLE + 1, frame()[MIDDLE])
    report = check(Pair().draw(broken).wait(20_000).draw(frame()).wait(1000).trace)
    assert report.rules == {"eth.code"} and [f.good for f in report.frames] == [False, True]


# models

def join(a, b, until):
    """Two stations with their pairs crossed."""
    trace = Bench(a, b, pulls={"ap": 0, "an": 0, "bp": 0, "bn": 0}).run(until)
    return (trace.rename({"ap": "tdp", "an": "tdn"}), trace.rename({"bp": "tdp", "bn": "tdn"}))


def pair(**settings):
    a = EthernetPeer(pins=dict(rdp="ap", rdn="an", tdp="bp", tdn="bn"), **settings)
    return a, EthernetPeer(pins=dict(rdp="bp", rdn="bn", tdp="ap", tdn="an"))


@pytest.mark.parametrize("error", [0.0, 0.0001, -0.0001])
def test_frames_both_ways(error):
    generator = random.Random(3)
    a, b = pair(speed_error=error)
    mine = [make_frame(b"\xff" * 6, b"\2\0\0\0\0\1", 0x0800, generator.randbytes(generator.randrange(200))) for _ in range(8)]
    other = [make_frame(b"\2\0\0\0\0\1", b"\2\0\0\0\0\2", 0x0806, b"x" * n) for n in (0, 46, 1500)]
    for f in mine:
        a.send(f)
    for f in other:
        b.send(f)
    traces = join(a, b, 4 * MS)
    assert [(h.data, h.good) for h in b.received] == [(f, True) for f in mine]
    assert [(h.data, h.good) for h in a.received] == [(f, True) for f in other]
    for trace, want in zip(traces, (mine, other)):
        report = check(trace)
        assert report.ok, report.violations[:5]
        assert report.data == want


def test_pulses_of_the_model():
    a, b = pair()
    report = check(join(a, b, 100 * MS)[0])
    assert report.ok, report.violations
    assert len(report.pulses) == len(b.pulses) == 6


@pytest.mark.parametrize("wrong, rule", [
    (dict(check=b"\0\0\0\0"), "eth.crc"),
    (dict(extra_bits=[1, 0, 1]), "eth.octets"),
    (dict(preamble=[1, 0] * 10 + [1, 1]), "eth.preamble"),
])
def test_wrong_frames_of_the_model(wrong, rule):
    a, b = pair()
    a.send(ARP, **wrong)
    a.send(ARP)
    report = check(join(a, b, MS)[0])
    assert report.rules == {rule}, report.violations
    # A short preamble is no reason to drop a frame, a receiver may lose the first bits of it. DIX 7.5.1.2
    assert [h.good for h in b.received] == [rule == "eth.preamble", True]
