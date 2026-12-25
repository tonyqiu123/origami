"""Vectors: the worked packets of "Cyclic Redundancy Checks in USB" (USB Implementers Forum, crcdes.pdf), and transactions put
together by hand from figures 8-5 to 8-37 of the USB 2.0 specification. The encoder and the CRCs here are written on their own, the
CRCs in the reflected form, so that they do not share a mistake with the checker."""
import random

import pytest

from .. import usb
from ..bench import Bench
from ..models import UsbDevice, UsbHost
from ..trace import Trace
from ..usb import RULES, check
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

BIT = 1e9 / 1.5e6
PINS = {"J": (0, 1), "K": (1, 0), "0": (0, 0), "1": (1, 1)}
OUT, IN, SETUP, DATA0, DATA1, ACK, NAK, STALL = 0xE1, 0x69, 0x2D, 0xC3, 0x4B, 0xD2, 0x5A, 0x1E


# an encoder

def lsb(data):
    return "".join(str(byte >> i & 1) for byte in data for i in range(8))


def reflected_crc(text, polynomial, width):
    value = (1 << width) - 1
    for ch in text:
        value = value >> 1 ^ (polynomial if (value ^ int(ch)) & 1 else 0)
    return "".join(str(~value >> i & 1) for i in range(width))


def token(pid, address=0, endpoint=0):
    field = lsb([address])[:7] + lsb([endpoint])[:4]
    return lsb([pid]) + field + reflected_crc(field, 0x14, 5)


def data(pid, *payload):
    return lsb([pid]) + lsb(payload) + reflected_crc(lsb(payload), 0xA001, 16)


def with_stuffing(bits):
    return bits.replace("111111", "1111110")


class Bus:
    """Draws the two wires. Times are in bit times, the bus rests at J."""

    def __init__(self, start="J"):
        self.now, self.trace = 0.0, Trace()
        self.level = None
        self.to(start, 10)

    def to(self, state, bits, bit=BIT):
        if state != self.level:
            for name, value in zip(("dp", "dm"), PINS[state]):
                self.trace.add(self.now, name, value)
            self.level = state
        self.now += bits * bit
        self.trace.end = self.now
        return self

    def packet(self, bits, gap=3.0, sync="00000001", bit=BIT, late=None, se0=2.0, stretch=0.0, stuffing=True, after="J"):
        """`late` is (bit number, ns): that bit starts late. `stretch` is ns by which the last bit is longer."""
        bits = sync + bits
        if stuffing:
            bits = with_stuffing(bits)
        for n, ch in enumerate(bits):
            state = self.level if ch == "1" else "K" if self.level == "J" else "J"
            if late and n == late[0]:
                self.to(self.level, late[1] / BIT)
                self.to(state, 1 - late[1] / BIT)
            else:
                self.to(state, 1, bit)
        self.to(self.level, stretch / BIT)
        if se0:
            self.to("0", se0)
        return self.to(after, gap)


def request(kind, request, value=0, index=0, size=0):
    return [kind, request, value & 255, value >> 8, index & 255, index >> 8, size & 255, size >> 8]


GET8, SET_ADDRESS5, CONFIGURE = request(0x80, 6, 0x100, 0, 8), request(0, 5, 5), request(0, 9, 1)


def setup(bus, body, address=0):
    return bus.packet(token(SETUP, address)).packet(data(DATA0, *body)).packet(lsb([ACK]), 9)


# published packets

PAPER = [
    # NRZ with SYNC, before bit stuffing and NRZI, as printed. Then what they say.
    ("00000001101101001010100011110111", ("SETUP", 0x15, 0xE, None)),
    ("00000001100001110101110010111100", ("OUT", 0x3A, 0xA, None)),
    ("00000001100101100000111001001110", ("IN", 0x70, 0x4, None)),
    ("0000000111000011000000001000000001000000110000001111011101011110", ("DATA0", None, None, bytes([0, 1, 2, 3]))),
    ("0000000111010010110001001010001011100110100100010111000000111000", ("DATA1", None, None, bytes([0x23, 0x45, 0x67, 0x89]))),
]


@pytest.mark.parametrize("bits, want", PAPER)
def test_packets_of_the_crc_paper(bits, want):
    report = check(Bus().packet(bits[8:]).trace, transactions=False)
    assert report.ok, report.violations
    assert [(p.name, p.address, p.endpoint, p.data) for p in report.packets] == [want]


def test_frame_number_crcs_of_the_crc_paper():
    # Low-speed devices never see these tokens, so only the CRC is used.
    for field, rest in (("00001000111", "10100"), ("10000000000", "10111")):
        assert "".join(map(str, usb.crc5([int(b) for b in field]))) == rest


def test_crc_residuals():
    # 8.3.5.1 and 8.3.5.2 print what is left in the register after a good field and its CRC. usb.crc() returns that inverted.
    for f, size, residual in ((usb.crc5, 11, "01100"), (usb.crc16, 64, "1000000000001101")):
        field = [random.getrandbits(1) for _ in range(size)]
        assert "".join(str(1 - b) for b in f(field + f(field))) == residual


# good traffic

def control_read():
    """GET_DESCRIPTOR for 10 bytes from a device with address 0: figure 8-37, control read."""
    bus = setup(Bus(), request(0x80, 6, 0x100, 0, 10))
    bus.packet(token(IN)).packet(data(DATA1, *range(8))).packet(lsb([ACK]), 9)
    bus.packet(token(IN)).packet(lsb([NAK]), 9)
    bus.packet(token(IN)).packet(data(DATA0, 8, 9)).packet(lsb([ACK]), 9)
    return bus.packet(token(OUT)).packet(data(DATA1)).packet(lsb([ACK]), 9)


def test_control_read():
    report = check(control_read().trace)
    assert report.ok, report.violations
    assert [(t.kind, t.pid, t.result) for t in report.transactions] == [
        ("SETUP", "DATA0", "ACK"), ("IN", "DATA1", "ACK"), ("IN", None, "NAK"), ("IN", "DATA0", "ACK"), ("OUT", "DATA1", "ACK")]
    assert b"".join(t.data for t in report.transactions[1:4] if t.data) == bytes(range(10))
    assert {p.name: p.sender for p in report.packets} == {
        "SETUP": "host", "DATA0": "device", "ACK": "device", "IN": "host", "DATA1": "host", "NAK": "device", "OUT": "host"}


def test_address_and_configuration():
    bus = setup(Bus(), SET_ADDRESS5)
    bus.packet(token(IN)).packet(data(DATA1)).packet(lsb([ACK]), 100)
    setup(bus, CONFIGURE, 5).packet(token(IN, 5)).packet(data(DATA1)).packet(lsb([ACK]), 100)
    for pid, value in ((DATA0, 1), (DATA1, 2), (DATA0, 3)):
        bus.packet(token(IN, 5, 1)).packet(data(pid, value)).packet(lsb([ACK]), 9)
    report = check(bus.trace)
    assert report.ok, report.violations
    assert report.address == 5


def test_reset_and_keep_alive():
    bus = Bus("0").to("J", 150)
    bus.to("0", 10e6 / BIT).to("J", 1500).to("0", 2).to("J", 1500).to("0", 2).to("J", 10)
    report = check(bus.trace)
    assert report.ok, report.violations
    assert len(report.resets) == 1 and len(report.keep_alives) == 2


def test_limits_that_are_still_good():
    for args in (dict(bit=BIT * 1.0145), dict(bit=BIT / 1.0145), dict(late=(4, 9)), dict(se0=1.88), dict(se0=2.24), dict(stretch=99),
                 dict(stretch=-39)):
        report = check(Bus().packet(data(DATA0, 0x00, 0xA5), **args).trace, transactions=False)
        assert report.ok, (args, report.violations)
    for gap in (2.0, 7.5):
        report = check(Bus().packet(token(IN), gap).packet(lsb([NAK]), 9).trace)
        assert report.ok, report.violations


def test_the_gap_counts_in_bits_of_the_sender():
    """7.1.18.1. A device may be 1.5 % off, a host 0.05 %."""
    nak, setup = lsb([NAK]), data(DATA0, *request(0, 9, 1))
    for gap, bit, rules in ((2 / 1.0145, BIT / 1.0145, set()), (7.5 * 1.0145, BIT * 1.0145, set()), (1.95, BIT / 1.0145, {"usb.gap"}),
                            (7.63, BIT * 1.0145, {"usb.late"})):
        assert check(Bus().packet(token(IN), gap).packet(nak, 9, bit=bit).trace).rules == rules, gap
    for gap, rules in ((2.0, set()), (1.98, {"usb.gap"})):
        assert check(Bus().packet(token(SETUP), gap).packet(setup, 3).packet(lsb([ACK]), 9).trace).rules == rules, gap


def test_edges_that_are_not_quite_together():
    # D+ falls 150 ns before D- rises and the other way round: less than TLST, so this is one edge.
    moved = sorted(((c.time + (150 if c.value and c.time else 0), c.signal, c.value)
                    for c in Bus().packet(data(DATA0, 1, 2, 3), 10).trace.changes))
    report = check(Trace(moved), transactions=False)
    assert report.rules <= {"usb.eop_width", "usb.eop_start"}, report.violations
    assert report.packets[0].data == bytes([1, 2, 3])


# bad traffic: rule -> (trace, arguments, other rules that this trace breaks too)

ALONE = dict(transactions=False)


def read_of(size, *packets):
    """A control read with the given data packets, all acknowledged."""
    bus = setup(Bus(), request(0x80, 6, 0x100, 0, size))
    for body in packets:
        bus.packet(token(IN)).packet(body).packet(lsb([ACK]), 9)
    return bus


BAD = {
    "usb.idle": (Bus("K").to("K", 100).trace, {}, ("usb.cut",)),
    "usb.se1": (Bus().to("1", 1).to("J", 10).trace, {}, ()),
    "usb.sync": (Bus().packet(lsb([ACK]), sync="00010001").trace, ALONE, ()),
    "usb.stuff": (Bus().packet(data(DATA0, 0xFF), stuffing=False).trace, ALONE, ()),
    "usb.jitter": (Bus().packet(data(DATA0, 0, 0, 0), late=(20, 40)).trace, ALONE, ()),
    "usb.rate": (Bus().packet(data(DATA0, 0, 0, 0), bit=BIT * 1.03).trace, ALONE, ()),
    "usb.eop_start": (Bus().packet(data(DATA0, 0, 0, 0), stretch=150).trace, ALONE, ()),
    "usb.eop_width": (Bus().packet(lsb([ACK]), se0=1.5).trace, ALONE, ()),
    "usb.eop_idle": (Bus().packet(lsb([ACK]), after="K", gap=1).to("J", 20).trace, ALONE, ("usb.eop",)),
    "usb.eop": (Bus().packet(lsb([ACK]), se0=0, gap=20).trace, ALONE, ()),
    "usb.reset": (Bus().to("0", 150).to("J", 10).trace, {}, ()),
    "usb.pid": (Bus().packet(lsb([0xD3])).trace, ALONE, ()),
    "usb.length": (Bus().packet(data(DATA0, *range(9))).trace, ALONE, ()),
    "usb.crc5": (Bus().packet(token(IN, 1)[:-1] + "0").trace, ALONE, ()),
    "usb.crc16": (Bus().packet(data(DATA0, 1)[:-1] + "1").trace, ALONE, ()),
    "usb.gap": (Bus().packet(token(IN), 1.5).packet(lsb([NAK])).trace, {}, ()),
    "usb.late": (Bus().packet(token(IN), 9).packet(lsb([NAK])).trace, {}, ()),
    "usb.wait": (Bus().packet(token(IN), 12).packet(token(IN), 30).trace, {}, ()),
    "usb.order": (Bus().packet(lsb([ACK])).trace, {}, ()),
    "usb.ignore": (Bus().packet(token(SETUP)).packet(data(DATA0, *GET8)[:-1] + "0").packet(lsb([ACK])).trace, {}, ("usb.crc16",)),
    "usb.address": (Bus().packet(token(IN, 3)).packet(lsb([NAK])).trace, {}, ()),
    "usb.setup": (Bus().packet(token(SETUP)).packet(data(DATA0, *GET8)).packet(lsb([NAK])).trace, {}, ()),
    "usb.toggle": (read_of(16, data(DATA1, *range(8)), data(DATA1, *range(8))).trace, {}, ()),
    "usb.status": (setup(Bus(), CONFIGURE).packet(token(IN)).packet(data(DATA0)).packet(lsb([ACK])).trace, {}, ()),
    "usb.too_much": (read_of(2, data(DATA1, 1, 2, 3)).trace, {}, ()),
    "usb.cut": (Trace([c for c in Bus().packet(token(IN)).trace.changes if c.time < 30 * BIT], 30 * BIT), {}, ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, args, also = BAD[rule]
    assert_rejected(check(trace, **args), rule, also)


@pytest.mark.parametrize("rule, trace", [
    ("usb.stuff", Bus().packet(token(IN, 0x7F, 0xF), stuffing=False).trace),
    ("usb.pid", Bus().packet(lsb([0xA5]) + "00001000111" + "10100").trace),             # a start of frame, 8.6.5
    ("usb.pid", Bus().packet(lsb([0xF0])).trace),                                       # reserved
    ("usb.length", Bus().packet(token(IN)[:-8]).trace),
    ("usb.length", Bus().packet(token(IN) + "00000000").trace),
    ("usb.length", Bus().packet(lsb([ACK, 0])).trace),
    ("usb.length", Bus().packet(data(DATA0, 1) + "000").trace),
    ("usb.length", Bus().packet("0100").trace),
    ("usb.jitter", Bus().packet(data(DATA0, 0, 0, 0), late=(20, -15)).trace),           # only the paired edge is wrong
    ("usb.rate", Bus().packet(data(DATA0, 0, 0, 0), bit=BIT / 1.03).trace),
    ("usb.eop_start", Bus().packet(data(DATA0, 0, 0, 0), stretch=-60).trace),
    ("usb.eop_width", Bus().packet(lsb([ACK]), se0=2.5).trace),
])
def test_bad_packets(rule, trace):
    assert_rejected(check(trace, transactions=False), rule)


def test_a_missing_last_stuffed_bit():
    """7.1.9: the 0 is needed even if the six ones are the last bits of the packet."""
    for value in range(1 << 16):
        body = data(DATA1, value & 255, value >> 8)
        if ("00000001" + body).endswith("0111111"):
            break
    full = Bus().packet(body).trace
    assert check(full, transactions=False).ok
    short = Bus().packet(with_stuffing("00000001" + body)[8:-1], stuffing=False).trace
    report = check(short, transactions=False)
    assert report.rules == {"usb.stuff"} and report.packets[0].data


@pytest.mark.parametrize("rule, bus", [
    ("usb.order", Bus().packet(token(IN)).packet(lsb([ACK]))),
    ("usb.order", Bus().packet(token(SETUP)).packet(token(IN), 30)),
    ("usb.order", Bus().packet(token(IN)).packet(data(DATA0, 1)).packet(lsb([NAK]))),
    ("usb.ignore", Bus().packet(token(IN)).packet(lsb([DATA0, 1, 2, 3])).packet(lsb([ACK]))),
    ("usb.ignore", Bus().packet(token(IN)[:-1] + "1").packet(lsb([NAK]))),
    ("usb.ignore", Bus().packet(token(SETUP)[:-1] + "1").packet(data(DATA0, *GET8)).packet(lsb([ACK]))),
    ("usb.eop", Bus().packet(token(IN), se0=0, gap=20).packet(lsb([NAK]))),
    ("usb.setup", Bus().packet(token(SETUP)).packet(data(DATA1, *GET8)).packet(lsb([ACK]))),
    ("usb.setup", Bus().packet(token(SETUP)).packet(data(DATA0, 1, 2)).packet(lsb([ACK]))),
    ("usb.toggle", read_of(8, data(DATA0, *range(8)))),
    ("usb.status", read_of(8, data(DATA1, *range(8))).packet(token(OUT)).packet(data(DATA0)).packet(lsb([ACK]))),
    ("usb.late", Bus().packet(token(OUT)).packet(data(DATA0, 1), 8).packet(lsb([ACK]))),
])
def test_bad_transactions(rule, bus):
    assert rule in check(bus.trace).rules


def test_the_old_address_stays_until_the_status_stage():
    bus = setup(Bus(), SET_ADDRESS5).packet(token(IN, 5)).packet(data(DATA1)).packet(lsb([ACK]), 20)
    assert check(bus.trace).rules == {"usb.address"}
    bus = setup(Bus(), SET_ADDRESS5).packet(token(IN)).packet(data(DATA1)).packet(lsb([ACK]), 20)
    bus.packet(token(IN)).packet(lsb([STALL]), 20)
    assert check(bus.trace).rules == {"usb.address"}


def test_a_host_clock_is_judged_harder():
    slow = BIT * 1.005
    assert check(Bus().packet(data(DATA0, *range(8)), bit=slow).trace, transactions=False).ok
    assert check(Bus().packet(token(SETUP)).packet(data(DATA0, *range(8)), bit=slow).trace).rules == {"usb.rate"}


# models

DEVICE = bytes([18, 1, 0x10, 0x01, 0xFF, 0, 0, 8, 0x34, 0x12, 0x78, 0x56, 0, 1, 0, 0, 0, 1])                # table 9-8
TREE = bytes([9, 2, 25, 0, 1, 1, 0, 0x80, 50, 9, 4, 0, 0, 1, 0xFF, 0, 0, 0, 7, 5, 0x81, 3, 8, 0, 10])      # tables 9-10, 9-12, 9-13
QUICK = dict(debounce_ns=20_000, reset_ns=50_000, recovery_ns=20_000, address_ns=20_000)
REST = {"dp": 0, "dm": 1}


def pair(host=QUICK, **device):
    return UsbHost(**host), UsbDevice({(1, 0): DEVICE, (2, 0): TREE}, **device)


@pytest.mark.parametrize("settings", [{}, dict(speed_error=0.0149), dict(speed_error=-0.0149), dict(busy=2), dict(answer_bits=2.0),
                                      dict(answer_bits=7.4)])
def test_enumeration(settings):
    host, device = pair(**settings)
    host.enumerate(address=9)
    host.read(1)
    device.reports[1] += [b"\x01\x02\x03", b"\xff" * 8]
    host.read(1)
    host.read(1)
    trace = Bench(host, device, pulls=REST).run(8e6)
    assert [(r.what, r.status, r.data) for r in host.results] == [
        ("enumerate", "ok", DEVICE), ("read 1", "ok", b"\x01\x02\x03"), ("read 1", "ok", b"\xff" * 8), ("read 1", "NAK", b"")]
    assert host.device["configuration"] == TREE and device.configuration == 1 and device.address == 9
    report = check(trace, reset_ns=50_000)
    assert report.ok, report.violations[:5]
    assert report.address == 9 and len(report.resets) == 1 and report.keep_alives


def test_enumeration_with_the_real_times():
    host, device = pair(host={})
    host.enumerate()
    report = check(Bench(host, device, pulls=REST).run(140e6))
    assert host.results[0].ok and report.ok, report.violations[:5]
    # Debounce, reset and recovery. 7.1.7.3, 7.1.7.5
    assert report.resets[0][0] >= 100e6 and report.packets[0].time >= report.resets[0][1] + 10e6


@pytest.mark.parametrize("name, tamper, rule", [
    ("SETUP", lambda bits: bits[:-1] + [1 - bits[-1]], "usb.crc5"),
    ("DATA0", lambda bits: bits[:20] + [1 - bits[20]] + bits[21:], "usb.crc16"),
    ("IN", lambda bits: [1 - bits[0]] + bits[1:], "usb.pid"),
])
def test_a_broken_packet_is_ignored_and_repeated(name, tamper, rule):
    host, device = pair()
    host.tamper[name] = [tamper]
    host.enumerate()
    report = check(Bench(host, device, pulls=REST).run(8e6), reset_ns=50_000)
    assert host.results[0].ok
    assert report.rules == {rule}


def test_broken_answers_are_not_acknowledged():
    host, device = pair()
    device.tamper["DATA1"] = [lambda bits: bits[:30] + [1 - bits[30]] + bits[31:]]
    host.enumerate()
    report = check(Bench(host, device, pulls=REST).run(8e6), reset_ns=50_000)
    assert host.results[0].ok and report.rules == {"usb.crc16"}


def test_requests():
    host, device = pair()
    host.enumerate()
    host.control(request(0x80, 8, 0, 0, 1))                             # GET_CONFIGURATION
    host.control(request(0x80, 6, 0x300, 0, 255))                       # a string that is not there
    host.control(request(0x40, 1, 0, 0, 11), b"hello world")            # a vendor request with data
    host.control(request(0, 9, 0))
    host.read(1)
    host.reset()
    trace = Bench(host, device, pulls=REST).run(12e6)
    assert [(r.status, r.data) for r in host.results[1:]] == [
        ("ok", b"\x01"), ("STALL", b""), ("ok", b""), ("ok", b""), ("no answer", b""), ("ok", b"")]
    assert device.written == [(bytes(request(0x40, 1, 0, 0, 11)), b"hello world")]
    assert device.address == 0
    report = check(trace, reset_ns=50_000)
    assert report.ok, report.violations[:5]


def test_nobody_there():
    host = UsbHost(**QUICK)
    host.enumerate()
    Bench(host, pulls={"dp": 0, "dm": 0}).run(5e6)
    assert not host.results
    host = UsbHost(**QUICK)
    host.enumerate()
    Bench(host, pulls=REST).run(5e6)
    assert host.results[0].status == "no answer"


def test_random_reports():
    host, device = pair()
    host.enumerate()
    want = [random.randbytes(random.randrange(9)) for _ in range(60)]
    device.reports[1] += want
    for _ in want:
        host.read(1)
    report = check(Bench(host, device, pulls=REST).run(30e6), reset_ns=50_000)
    assert [r.data for r in host.results[1:]] == want
    assert report.ok, report.violations[:5]
