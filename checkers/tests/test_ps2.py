"""Vectors: figure 3 of the article (the scan code 15h of the Q key), the steps 1 to 12 of a packet to the device, and its times."""
import random

import pytest

from ..bench import Bench
from ..models.ps2 import Ps2Device, Ps2Host
from ..ps2 import RULES, check
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

US = 1000.0
Q_KEY = "0 10101000 0 1"        # start, 15h with the low bit first, parity, stop


class Wires:
    """Draws the two wires. Times are in us."""

    def __init__(self, clk=1, data=1):
        self.waves, self.t = {"clk": [(0.0, clk)], "data": [(0.0, data)]}, 0.0

    def put(self, name, value, at=0.0):
        self.waves[name].append(((self.t + at) * US, value))
        return self

    def wait(self, us):
        self.t += us
        return self

    def device(self, bits, low=40, high=40, setup=20, changed=None, count=11):
        """A packet to the host. changed = {bit: {"low" / "high" / "setup": us}}."""
        for n, bit in enumerate(bits.replace(" ", "")[:count]):
            own = {"low": low, "high": high, "setup": setup, **(changed or {}).get(n, {})}
            self.put("data", int(bit)).wait(own["setup"]).put("clk", 0).wait(own["low"]).put("clk", 1).wait(own["high"] - own["setup"])
        return self.put("data", 1)

    def host(self, bits, inhibit=100, begin=200, ack=True, change_at=10, low=40, high=40, release=0):
        """A packet to the device, steps 1 to 12."""
        self.put("clk", 0).wait(inhibit).put("data", 0).wait(5).put("clk", 1).wait(begin)
        for bit in bits.replace(" ", "")[1:]:
            self.put("clk", 0).put("data", int(bit), change_at).wait(low).put("clk", 1).wait(high)
        if ack:
            self.put("data", 0, -20)
        self.put("clk", 0).wait(low).put("clk", 1)
        if ack:
            self.put("data", 1, release)
        return self

    def done(self, rest=500):
        for wave in self.waves.values():
            wave.sort(key=lambda c: c[0])
        return Trace.merge(self.waves, (self.t + rest) * US)


def wires(**levels):
    return Wires(**levels).wait(200)


def test_figure_3():
    report = check(wires().device(Q_KEY).wait(60).device(Q_KEY).done())
    assert report.ok and report.to_host == [0x15, 0x15], report.violations


def test_a_byte_to_the_device():
    # EDh sets the lamps of a keyboard: 1011 0111 with the low bit first, six ones, so the parity bit is 1.
    report = check(wires().host("0 10110111 1 1").wait(500).device("0 01011111 1 1").done(30_000))
    assert report.ok, report.violations
    assert report.to_device == [0xED] and report.to_host == [0xFA]


@pytest.mark.parametrize("args", [dict(low=30, high=30, setup=5), dict(low=50, high=50, setup=25), dict(low=30, high=50, setup=25)])
def test_limits_that_are_still_good(args):
    report = check(wires().device(Q_KEY, **args).done())
    assert report.ok, report.violations


def test_a_packet_that_the_host_stops():
    """To host: the device repeats a packet if the host pulls the clock low before the 11th pulse."""
    trace = wires().device(Q_KEY, count=4).put("clk", 0).wait(100).put("clk", 1).wait(60).device(Q_KEY).done()
    report = check(trace)
    assert report.ok and len(report.aborted) == 1 and report.to_host == [0x15], report.violations


BAD = {
    "ps2.idle": (Wires(data=0).wait(200).put("data", 1).wait(100).device(Q_KEY).done(), ()),
    "ps2.clock": (wires().device(Q_KEY, changed={4: {"low": 28}}).done(), ()),
    "ps2.start": (wires().device("1" + Q_KEY[1:]).done(), ()),
    "ps2.parity": (wires().device("0 10101000 1 1").done(), ()),
    "ps2.stop": (wires().device("0 10101000 0 0").done(), ()),
    "ps2.free": (wires().device(Q_KEY).wait(5).device(Q_KEY).done(), ()),
    "ps2.hold": (wires().device(Q_KEY, low=40, high=30, setup=26).done(), ("ps2.setup",)),
    "ps2.setup": (wires().device(Q_KEY, setup=3).done(), ()),
    "ps2.inhibit": (wires().put("clk", 0).wait(80).put("clk", 1).done(), ()),
    "ps2.host_edge": (wires().host("0 10110111 1 1", change_at=50).done(), ("ps2.parity", "ps2.stop")),
    "ps2.ack": (wires().host("0 10110111 1 1", ack=False).done(), ()),
    "ps2.begin": (wires().host("0 10110111 1 1", begin=15_100).done(), ()),
    "ps2.long": (wires().host("0 10110111 1 1", low=50, high=170).done(), ("ps2.clock",)),
    "ps2.answer": (wires().host("0 10110111 1 1").done(21_000), ()),
    "ps2.cut": (wires().device(Q_KEY, count=6).done(), ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, also = BAD[rule]
    assert_rejected(check(trace), rule, also)


@pytest.mark.parametrize("rule, trace, also", [
    ("ps2.clock", wires().device(Q_KEY, changed={4: {"low": 53}}).done(), ()),
    ("ps2.clock", wires().device(Q_KEY, changed={4: {"high": 60}}).done(), ()),
    ("ps2.clock", wires().device(Q_KEY, changed={4: {"high": 27}}).done(), ()),
    ("ps2.setup", wires().device(Q_KEY, setup=30).done(), ()),
    ("ps2.parity", wires().host("0 10110111 0 1").done(), ()),
    ("ps2.stop", wires().host("0 10110111 1 0").done(), ("ps2.ack",)),
    ("ps2.ack", wires().host("0 10110111 1 1", release=200).done(), ()),
    ("ps2.answer", wires().host("0 10110111 1 1").wait(21_000).device("0 01011111 1 1").done(), ()),
    ("ps2.begin", wires().put("clk", 0).wait(100).put("data", 0).wait(5).put("clk", 1).done(16_000), ()),
    ("ps2.cut", wires().put("clk", 0).wait(100).put("data", 0).wait(5).put("clk", 1).done(1000), ()),
])
def test_more_bad_traces(rule, trace, also):
    assert_rejected(check(trace), rule, also)


# models

def join(device, host, until):
    trace = Bench(device, host).run(until)
    report = check(trace)
    return report


@pytest.mark.parametrize("half", [30, 40, 50])
def test_keyboard_and_host(half):
    generator = random.Random(half)
    codes = [generator.randrange(256) for _ in range(20)]
    device, host = Ps2Device(half), Ps2Host()
    device.send(*codes)
    report = join(device, host, 40e6)
    assert host.received == [(c, True) for c in codes]
    assert report.ok and report.to_host == codes, report.violations[:5]


def test_commands():
    device, host = Ps2Device(answer=lambda byte: [0xFA, 0xAA] if byte == 0xFF else [0xFA]), Ps2Host()
    host.send(0xED, 0x07, 0xFF)
    report = join(device, host, 40e6)
    assert device.received == [0xED, 0x07, 0xFF] == report.to_device
    assert [b for b, good in host.received if good] == [0xFA, 0xFA, 0xFA, 0xAA] == report.to_host
    assert report.ok and not host.failed, report.violations


def test_the_host_stops_a_packet():
    device, host = Ps2Device(), Ps2Host()
    device.send(0x1C, 0xF0)
    host.stop(5)
    report = join(device, host, 10e6)
    assert report.ok and report.to_host == [0x1C, 0xF0] and len(report.aborted) == 1 == device.stopped, report.violations


def test_errors_of_the_models():
    device, host = Ps2Device(), Ps2Host()
    device.send(0x15, wrong_parity=True)
    assert join(device, host, 5e6).rules == {"ps2.parity"} and host.received == [(0x15, False)]
    device, host = Ps2Device(), Ps2Host(wrong_parity=True)
    host.send(0xED)
    assert join(device, host, 5e6).rules == {"ps2.parity"} and device.errors == 1
    device, host = Ps2Device(acknowledge=False), Ps2Host()
    host.send(0xED)
    assert join(device, host, 5e6).rules == {"ps2.ack"} and host.failed == [0xED]
    host = Ps2Host()
    host.send(0xED)
    assert join(Ps2Device(half_us=20, setup_us=5), host, 5e6).rules == {"ps2.clock"}
