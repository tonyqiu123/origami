"""Vectors: the check value of CRC-15/CAN in the catalogue of parametrised CRC algorithms (reveng), and frames drawn field by field
from clause 3.2.1 of the CAN specification 2.0 B. The stuffing and the CRC here are written on their own, the CRC as a polynomial
division, so that they do not share a mistake with the checker."""
import random

import pytest

from ..bench import Bench
from ..can import RULES, check, crc15
from ..models import CanMessage, CanNode
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

RATE = 125_000
BIT = 1e9 / RATE


# an encoder

def divide(text):
    """The remainder of clause 3.2.1: the bits followed by 15 zeros, divided by X15 + X14 + X10 + X8 + X7 + X4 + X3 + 1."""
    value, generator = int(text + "0" * 15, 2), 0b1100010110011001
    for place in reversed(range(15, len(text) + 15)):
        if value >> place & 1:
            value ^= generator << place - 15
    return f"{value:015b}"


def with_stuffing(text):
    out = ""
    for ch in text:
        out += ch
        if len(out) >= 5 and out[-5:] == ch * 5:
            out += "10"[int(ch)]
    return out


def body(id=0x123, data=(), extended=False, rtr=0, srr=1, reserved=None, dlc=None):
    dlc = len(data) if dlc is None else dlc
    if extended:
        head = f"0{id >> 18:011b}{srr}1{id & 0x3FFFF:018b}{rtr}{reserved or '00'}"
    else:
        head = f"0{id:011b}{rtr}0{reserved or '0'}"
    return head + f"{dlc:04b}" + "".join(f"{byte:08b}" for byte in data)


def frame(text=None, crc=None, tail="1 0 1 1111111", gap=3, **fields):
    """A whole frame as on the bus. `tail` is CRC delimiter, ACK slot, ACK delimiter and end of frame."""
    text = text or body(**fields)
    return with_stuffing(text + (crc or divide(text))) + tail.replace(" ", "") + "1" * gap


FLAG = "000000" + "1" * 8


def bus(*parts, bit=BIT, shift=None, start=2000.0, tail=20):
    """A trace from strings of bus levels. shift = (bit number, bit times) moves the start of one bit."""
    bits = "".join(parts).replace(" ", "")
    changes = [(0.0, 1)] + [(start + (n + (shift[1] if shift and shift[0] == n else 0)) * bit, int(ch)) for n, ch in enumerate(bits)]
    end = start + len(bits) * bit
    return Trace([(t, "can", v) for t, v in changes + [(end, 1)]], end + tail * bit)


def test_crc_check_value():
    # reveng catalogue, CRC-15/CAN: the check value for the ASCII digits 1 to 9 is 0x059e.
    bits = "".join(f"{byte:08b}" for byte in b"123456789")
    assert int(divide(bits), 2) == 0x059E
    assert crc15([int(b) for b in bits]) == [int(b) for b in f"{0x059E:015b}"]


GOOD = {
    "standard, no data": (dict(id=0x123), (0x123, False, False, b"")),
    "standard, 8 bytes": (dict(id=0x7E0, data=range(8)), (0x7E0, False, False, bytes(range(8)))),
    "many stuff bits": (dict(id=0, data=[0] * 8), (0, False, False, bytes(8))),
    "all ones": (dict(id=0x7EF, data=[255] * 8), (0x7EF, False, False, b"\xff" * 8)),
    "extended": (dict(id=0x1ABCDEF0, extended=True, data=[1, 2, 3]), (0x1ABCDEF0, True, False, b"\1\2\3")),
    # 3.2.2: a remote frame has no data, whatever its data length code says.
    "remote": (dict(id=0x55, rtr=1, dlc=5), (0x55, False, True, b"")),
    "extended remote": (dict(id=0x55, extended=True, rtr=1, dlc=8), (0x55, True, True, b"")),
}


@pytest.mark.parametrize("name", GOOD)
@pytest.mark.parametrize("rate", [125_000, 500_000])
def test_good(name, rate):
    fields, want = GOOD[name]
    report = check(bus(frame(**fields), frame(**fields), bit=1e9 / rate), rate)
    assert report.ok, report.violations
    assert [(f.id, f.extended, f.remote, f.data) for f in report.frames] == [want] * 2
    assert all(f.good and f.acked for f in report.frames)


def test_a_stuff_bit_after_the_last_crc_bit():
    """6: the rule holds for the whole CRC sequence, so five equal bits at its end are followed by one more bit."""
    for value in range(1 << 16):
        text = body(data=[value >> 8, value & 255])
        if divide(text).endswith("011111") or divide(text).endswith("100000"):
            break
    assert check(bus(frame(text)), RATE).ok


def test_the_third_bit_of_the_intermission_may_be_a_start():
    assert check(bus(frame(gap=2), frame()), RATE).ok


def test_overload_frames():
    report = check(bus(frame(gap=0), FLAG, FLAG, "111", frame()), RATE)
    assert report.ok and len(report.overloads) == 2 and len(report.frames) == 2, report.violations
    # The second bit of the intermission, and a dominant eighth bit of a delimiter. 3.2.4
    report = check(bus(frame(gap=1), "0000000", "1111111", FLAG, "111", frame()), RATE)
    assert report.ok and len(report.overloads) == 2, report.violations


def test_limits_that_are_still_good():
    for args in (dict(bit=BIT * 1.015), dict(bit=BIT / 1.015), dict(shift=(3, 0.19)), dict(shift=(3, -0.19))):
        report = check(bus(frame(id=0x2AA), **args), RATE)
        assert report.ok, (args, report.violations)
    slot = len(with_stuffing(body() + divide(body()))) + 1
    assert check(bus(frame(), shift=(slot, 0.45)), RATE).ok


# bad traffic: rule -> (trace, arguments, other rules that this trace breaks too)

BROKEN = with_stuffing(body(id=0x2AA, data=[0x55]))[:20]        # ends with a recessive bit, see the test below


def with_node(bus_trace, levels, start=2000.0):
    """Adds the signal "tx" of one node to a trace, from a string of its bits."""
    out = dict(can=[(c.time, c.value) for c in bus_trace.changes],
               tx=[(0.0, 1)] + [(start + n * BIT, int(ch)) for n, ch in enumerate(levels.replace(" ", ""))])
    return Trace.merge(out, bus_trace.end)


SILENT = with_node(bus(frame()), "1" * 80)
SENT = with_stuffing(body(id=0x123) + divide(body(id=0x123)))
LOSER = with_stuffing(body(id=0x133) + divide(body(id=0x133)))

BAD = {
    "can.idle": (Trace([(0, "can", 0), (100, "can", 1)], 1e6), {}, ()),
    "can.edge": (bus(frame(id=0x2AA), shift=(4, 0.3)), {}, ()),
    "can.rate": (bus(frame(id=0x2AA, data=[0x55] * 4), bit=BIT * 1.02), {}, ()),
    "can.stuff": (bus(BROKEN, "000000", FLAG, "111"), {}, ()),
    "can.id": (bus(frame(id=0x7F1)), {}, ()),
    "can.srr": (bus(frame(id=0x1ABCDEF0, extended=True, srr=0)), {}, ()),
    "can.reserved": (bus(frame(reserved="1")), {}, ()),
    "can.dlc": (bus(frame(data=[0] * 8, dlc=9)), {}, ()),
    "can.crc": (bus(frame(crc=divide(body(id=0x124)), tail="1 1", gap=0), FLAG, "111"), {}, ()),
    "can.crc_delimiter": (bus(frame(tail="0", gap=0), FLAG, "111"), {}, ()),
    "can.ack": (bus(frame(tail="1 1", gap=0), FLAG, "111"), {}, ()),
    "can.ack_delimiter": (bus(frame(tail="1 0 0", gap=0), FLAG, "111"), {}, ()),
    "can.end": (bus(frame(tail="1 0 1 1110", gap=0), FLAG, "111"), {}, ()),
    "can.intermission": (bus(frame(gap=1), frame()), {}, ()),
    "can.error_flag": (bus(frame(tail="1 0 0", gap=0), "1" * 20), {}, ("can.ack_delimiter",)),
    "can.flag_length": (bus(frame(tail="1 0 0", gap=0), "0" * 18, "1" * 11), {}, ("can.ack_delimiter",)),
    "can.delimiter": (bus(frame(tail="1 0 0", gap=0), "000000 1111", FLAG, "111"), {}, ("can.ack_delimiter",)),
    "can.overload": (bus(frame(gap=0), FLAG, FLAG, FLAG, "111"), {}, ()),
    "can.cut": (bus(BROKEN[:10], tail=0), {}, ()),
    "can.node_ack": (SILENT, dict(node="tx"), ()),
    "can.node_lost": (with_node(bus(frame(id=0x123)), LOSER), dict(node="tx"), ()),
    "can.node_flag": (with_node(bus(frame(tail="1 0 0", gap=0), FLAG, "111"), "1" * (len(SENT) + 1) + "0" + "1" * 30), dict(node="tx"),
                      ("can.ack_delimiter",)),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, args, also = BAD[rule]
    assert_rejected(check(trace, RATE, **args), rule, also)


@pytest.mark.parametrize("rule, trace, also", [
    ("can.stuff", bus(with_stuffing(body(id=0x2AA))[:12], "111111", "000000" + "1" * 8, "111"), ()),
    ("can.rate", bus(frame(id=0x2AA, data=[0x55] * 4), bit=BIT / 1.02), ()),
    ("can.edge", bus(frame(id=0x2AA), shift=(3, -0.3)), ()),
    ("can.reserved", bus(frame(id=0x1ABCDEF0, extended=True, reserved="10")), ()),
    ("can.reserved", bus(frame(id=0x1ABCDEF0, extended=True, reserved="01")), ()),
    ("can.error_flag", bus(frame(crc=divide(body(id=0x124)), tail="1 1 1 1111111")), ("can.crc",)),
    ("can.error_flag", bus(frame(tail="1 0 0", gap=0), "0000", "1" * 20), ("can.ack_delimiter",)),
    ("can.error_flag", bus(frame(tail="1 1 1 1111111")), ("can.ack",)),
    ("can.end", bus(frame(tail="1 0 1 1111110", gap=0), FLAG, "111"), ()),
])
def test_more_bad_frames(rule, trace, also):
    assert_rejected(check(trace, RATE), rule, also)


def test_an_error_passive_bus_needs_no_flags():
    trace = bus(frame(tail="1 1 1 1111111"))
    assert check(trace, RATE, passive=True).rules == {"can.ack"}


def test_bad_frames_are_not_data():
    report = check(bus(frame(data=[1], crc="0" * 15, tail="1 1 1", gap=0), FLAG, "111", frame(data=[2])), RATE)
    assert [f.good for f in report.frames] == [False, True] and report.data == [(0x123, b"\2")]


def test_a_node_that_does_its_part():
    ack = "1" * (len(SENT) + 1) + "0" + "1" * 20
    assert check(with_node(bus(frame()), ack), RATE, node="tx").ok
    assert check(with_node(bus(frame()), SENT + "1" * 20), RATE, node="tx").ok
    lost = LOSER[:7] + "1" * (len(SENT) - 6) + "0" + "1" * 20
    assert BAD["can.node_lost"] and check(with_node(bus(frame()), lost), RATE, node="tx").ok


def test_a_node_must_not_acknowledge():
    bad = bus(frame(crc=divide(body(id=0x124)), tail="1 0 1", gap=0), FLAG, "111")
    ack = "1" * (len(with_stuffing(body() + divide(body(id=0x124)))) + 1) + "0 1 000000" + "1" * 20
    assert check(with_node(bad, ack), RATE, node="tx").rules == {"can.crc", "can.node_ack"}
    assert check(with_node(bus(frame()), SENT + "1 0" + "1" * 20), RATE, node="tx").rules == {"can.node_ack"}


def test_a_dominant_last_bit_is_an_error_for_the_sender_only():
    """5 and 7.1. The bit before it is one for both."""
    for end, receiver, sender in (("1111110", set(), {"can.node_flag"}), ("111110", {"can.node_flag"}, {"can.node_flag"})):
        trace = bus(frame(tail="1 0 1" + end, gap=0), FLAG, "111")
        ack = "1" * (len(SENT) + 1) + "0" + "1" * 30
        assert check(with_node(trace, ack), RATE, node="tx").rules == {"can.end"} | receiver
        assert check(with_node(trace, SENT + "1" * 30), RATE, node="tx").rules == {"can.end"} | sender
        flag = SENT + "111" + end[:-1] + "1" + "000000" + "1" * 20
        assert check(with_node(trace, flag), RATE, node="tx").rules == {"can.end"}


# models

WIRE = dict(tx="can", rx="can")


def nodes(count, rate=RATE, **settings):
    return [CanNode(rate, pins=WIRE, **settings) for _ in range(count)]


@pytest.mark.parametrize("rate", [125_000, 500_000])
def test_messages_between_nodes(rate):
    a, b, c = nodes(3, rate)
    a.send(0x123, b"hello")
    a.send(0x1ABCDEF0, b"\xff\x00\xff\x00\xff\x00\xff\x00", extended=True)
    a.send(0x10, remote=True, dlc=4)
    trace = Bench(a, b, c).run(1e6 * 500_000 / rate)
    want = [CanMessage(0x123, b"hello"), CanMessage(0x1ABCDEF0, b"\xff\x00" * 4, True), CanMessage(0x10, b"", False, True, 4)]
    assert a.sent == b.received == c.received == want
    assert not a.errors and not b.errors
    report = check(trace, rate)
    assert report.ok, report.violations
    assert report.data == [(m.id, m.data) for m in want[:2]]


def test_arbitration():
    """The lowest identifier wins, a standard frame wins against an extended one, data against a remote frame. 2, 3.2.1"""
    many = nodes(5)
    many[0].send(0x124, b"a")
    many[1].send(0x123, b"b")
    many[2].send(0x123 << 18 | 7, b"c", extended=True)
    many[3].send(0x123, remote=True, dlc=1)
    listener = many[4]
    trace = Bench(*many).run(10e6)
    assert [(m.id, m.extended, m.remote) for m in listener.received] == [
        (0x123, False, False), (0x123, False, True), (0x123 << 18 | 7, True, False), (0x124, False, False)]
    assert many[0].lost == 3 and not listener.errors
    report = check(trace, RATE)
    assert report.ok, report.violations


@pytest.mark.parametrize("error", [0.005, -0.005])
def test_clocks_that_differ(error):
    a, b = CanNode(RATE, speed_error=error, pins=WIRE), CanNode(RATE, speed_error=-error, pins=WIRE)
    for n in range(20):
        a.send(n, bytes([n] * (n % 9)))
        b.send(0x100 + n, bytes([255 - n] * (n % 9)))
    trace = Bench(a, b).run(60e6)
    assert len(a.received) == len(b.received) == 20 and not a.errors and not b.errors
    report = check(trace, RATE)
    assert report.ok, report.violations[:5]


@pytest.mark.parametrize("change, kind, rules", [
    (lambda bits: bits[:30] + [1 - bits[30]] + bits[31:], "crc", {"can.crc"}),
    (lambda bits: bits[:13] + [0] * 7 + bits[20:], "stuff", {"can.stuff"}),
])
def test_a_broken_frame_is_sent_again(change, kind, rules):
    a, b, c = nodes(3)
    a.send(0x2AA, b"\x55\x55\x55", tamper=change)
    report = check(Bench(a, b, c).run(4e6), RATE)
    assert b.received == c.received == a.sent == [CanMessage(0x2AA, b"\x55\x55\x55")]
    assert [k for _, k in b.errors] == [kind]
    assert report.rules == rules, report.violations
    # Clause 8: the sender counts 8 up and 1 down, a receiver 1 up and 1 down.
    assert (a.transmit_errors, b.receive_errors) == (7, 0)


def test_a_disturbed_frame():
    """A third node destroys a recessive bit. The sender sees a bit error first and flags it, the others follow."""
    a, b, c = nodes(3)
    bits = with_stuffing(body(id=0x2AA, data=[0x55]))
    c.jam = (bits.index("1", 21),)
    a.send(0x2AA, b"\x55")
    report = check(Bench(a, b, c).run(4e6), RATE)
    assert b.received == [CanMessage(0x2AA, b"\x55")] and [k for _, k in a.errors] == ["bit"]
    assert report.errors and report.rules <= {"can.stuff"}, report.violations


def test_nobody_acknowledges():
    a, b = nodes(2, acknowledge=False)
    a.send(0x55, b"x")
    trace = Bench(a, b).run(100e6)
    # Clause 8, rule 3, exception 1: alone on the bus a node becomes error passive, but never bus off.
    assert a.state == "error passive" and not a.sent and a.transmit_errors == 128
    assert check(trace, RATE, passive=True).rules - {"can.cut"} == {"can.ack"}
    a, b = nodes(2, acknowledge=False, attempts=3)
    a.send(0x55, b"x")
    Bench(a, b).run(20e6)
    assert a.given_up == [CanMessage(0x55, b"x")] and len(a.errors) == 3


def test_overload_of_a_node():
    a, b = nodes(2)
    b.overload = 2
    a.send(1, b"1")
    a.send(2, b"2")
    report = check(Bench(a, b).run(4e6), RATE)
    assert report.ok and len(report.overloads) == 2 and len(b.received) == 2, report.violations


def test_nodes_with_their_own_pins_pass_the_node_rules():
    """The bus here is made by a model, as on a board with transceivers."""
    from ..models import Model

    class Transceivers(Model):
        inputs, outputs = ("tx0", "tx1"), {"can": 1}

        def on_change(self, old, new):
            self.drives["can"] = min(new.values())

    a = CanNode(RATE, push_pull=True, pins=dict(tx="tx0", rx="can"))
    b = CanNode(RATE, push_pull=True, pins=dict(tx="tx1", rx="can"))
    a.send(0x055, b"a", tamper=lambda bits: bits[:35] + [1 - bits[35]] + bits[36:])
    for n in range(10):
        a.send(0x100 + 2 * n, bytes(range(n % 9)))
        b.send(0x101 + 2 * n, bytes(range(n % 9)))
    trace = Bench(a, b, Transceivers()).run(40e6)
    assert len(a.received) == 10 and len(b.received) == 11 and a.lost + b.lost > 5
    for name in ("tx0", "tx1"):
        report = check(trace, RATE, node=name)
        assert report.rules == {"can.crc"}, report.violations


def test_random_traffic():
    generator = random.Random(1)
    many = nodes(3, 500_000)
    want = []
    for n in range(80):
        extended = generator.random() < 0.5
        message = CanMessage(n << 18 | generator.randrange(1 << 18) if extended else n, generator.randbytes(generator.randrange(9)), extended)
        generator.choice(many[:2]).send(message.id, message.data, extended)
        want.append(message)
    report = check(Bench(*many).run(60e6), 500_000)
    assert sorted(many[2].received) == sorted(want)
    assert report.ok, report.violations[:5]
    assert len(report.frames) == 80
