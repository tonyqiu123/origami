"""Vectors: the state diagram and the register rules of the TI JTAG primer (SSYA002C), figures 3-3, 3-5 and 3-8."""
import random

import pytest

from ..bench import Bench
from ..jtag import RULES, STATES, UNKNOWN, check
from ..models.jtag import JtagHost, JtagTap
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected, drawing

T = 100.0
RESET, TO_IR, TO_DR, END = "11111 0", "1100", "100", "10"       # TMS along the arrows of figure 3-3


class Port:
    """Draws the four wires clock by clock. TMS and TDI change with the falling edge, TDO 10 ns after it."""

    def __init__(self):
        self.rows = []              # (tms, tdi, tdo)

    def tms(self, text):
        self.rows += [(int(ch), 1, 1) for ch in text.replace(" ", "")]
        return self

    def scan(self, path, tdi, tdo, pause=None):
        """Bits with the first one first. The last one leaves the Shift state. pause = bit after which Pause is entered."""
        self.tms(path)
        for n, (i, o) in enumerate(zip(tdi, tdo)):
            last = n == len(tdi) - 1
            self.rows.append((int(last or n == pause), int(i), int(o)))
            if n == pause:
                self.tms("0010")
        return self.tms(END)

    def draw(self, setup=None, hold=None, tdo_at=10.0, high=0.5, end=True):
        """setup / hold = (signal, clock, ns) moves the change before or after that rising edge close to it."""
        waves = {"tck": [(0.0, 0)], "tms": [(0.0, 1)], "tdi": [(0.0, 1)], "tdo": [(0.0, 1)]}
        for n, row in enumerate(self.rows):
            fall = 100.0 + n * T
            rise = fall + T * (1 - high)
            waves["tck"] += [(fall, 0), (rise, 1)]
            for name, value in zip(("tms", "tdi", "tdo"), row):
                at = fall + (tdo_at if name == "tdo" else 0)
                if setup and setup[:2] == (name, n):
                    at = rise - setup[2]
                if hold and hold[:2] == (name, n - 1):
                    at = fall - T * high + hold[2]
                waves[name].append((at, value))
        waves["tck"].append((100.0 + len(self.rows) * T, 0))
        return Trace.merge(waves, 200.0 + len(self.rows) * T)


def bits(value, count):
    return "".join(str(value >> i & 1) for i in range(count))


ID = 0x1234_5AB1                    # figure 3-8: version 1, part 2345, manufacturer 558h, then the fixed 1


def start():
    return Port().tms(RESET)


def test_the_state_diagram():
    """Primer: from every state five clocks with TMS 1 reach Test-Logic-Reset, and there are six states that TMS can hold."""
    for state in STATES:
        for _ in range(5):
            state = STATES[state][1]
        assert state == "Test-Logic-Reset"
    assert sum(name in following for name, following in STATES.items()) == 6


def test_idcode_after_a_reset():
    report = check(start().scan(TO_DR, "1" * 32, bits(ID, 32)).draw(), 4, idcode=ID)
    assert report.ok, report.violations
    assert report.idcode == ID and report.scans[0].instruction is None


def test_instruction_then_data():
    port = start().scan(TO_IR, "0100", "1000").scan(TO_DR, "10110", "00111").scan(TO_IR, "1111", "1000", pause=1)
    report = check(port.scan(TO_DR, "110100", "011010", pause=2).draw(), 4)
    assert report.ok, report.violations
    assert [(s.kind, s.instruction) for s in report.scans] == [("ir", None), ("dr", 0b0010), ("ir", 0b0010), ("dr", 15)]
    assert report.scans[3].tdi == (1, 1, 0, 1, 0, 0)


def test_a_device_without_an_identification_register():
    assert check(start().scan(TO_DR, "1101", "0110").draw(), 4).ok


def test_reset_by_trst():
    port = Port().tms("0").scan(TO_DR, "1101", "0110").draw()
    trace = Trace.merge({n: [(0, port.wave(n).values[0])] + list(port.wave(n).edges()) for n in ("tck", "tms", "tdi", "tdo")}
                        | {"trst": [(0, 0), (50, 1)]}, port.end)
    assert check(trace, 4, trst="trst").ok
    assert check(port, 4).rules == {"jtag.reset"}


GOOD_IR = start().scan(TO_IR, "0100", "1000")
FIRST = 5 + 1 + 4                   # number of the clock that shifts the first bit of GOOD_IR


BAD = {
    "jtag.reset": (Port().tms("11110").scan(TO_IR, "0100", "1000").draw(), {}, ()),
    "jtag.setup": (GOOD_IR.draw(setup=("tdi", FIRST, 5)), dict(setup_ns=10), ()),
    "jtag.hold": (GOOD_IR.draw(hold=("tdi", FIRST, 3)), dict(hold_ns=5), ()),
    "jtag.tdo": (GOOD_IR.draw(tdo_at=-20), {}, ()),
    "jtag.clock": (GOOD_IR.draw(high=0.2), dict(min_half_ns=25), ()),
    "jtag.ir_length": (start().scan(TO_IR, "010", "100").draw(), {}, ()),
    "jtag.capture": (start().scan(TO_IR, "0100", "0000").draw(), {}, ()),
    "jtag.through": (start().scan(TO_IR, "11010100", "10001100").draw(), {}, ()),
    "jtag.bypass": (start().scan(TO_IR, "1111", "1000").scan(TO_DR, "1101", "1101").draw(), {}, ()),
    "jtag.idcode": (start().scan(TO_DR, "0" * 34, bits(ID, 32) + "11").draw(), {}, ()),
    "jtag.wrong_id": (start().scan(TO_DR, "1" * 32, bits(ID ^ 1 << 28, 32)).draw(), dict(idcode=ID), ()),
    "jtag.cut": (Port().tms(RESET + TO_IR + "000").draw(), {}, ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, args, also = BAD[rule]
    assert_rejected(check(trace, 4, **args), rule, also)


@pytest.mark.parametrize("rule, trace, args", [
    ("jtag.setup", GOOD_IR.draw(setup=("tms", FIRST + 3, 5)), dict(setup_ns=10)),
    ("jtag.setup", GOOD_IR.draw(tdo_at=45), dict(setup_ns=10)),
    ("jtag.hold", GOOD_IR.draw(hold=("tms", FIRST + 2, 3)), dict(hold_ns=5)),
    ("jtag.clock", GOOD_IR.draw(high=0.8), dict(min_half_ns=25)),
    ("jtag.idcode", start().scan(TO_IR, "1000", "1000").scan(TO_DR, "1" * 32, bits(ID ^ 1, 32)).draw(), dict(idcode_instruction=1)),
    ("jtag.bypass", start().scan(TO_DR, "1101", "0101").draw(), {}),
])
def test_more_bad_traces(rule, trace, args):
    assert_rejected(check(trace, 4, **args), rule)


def test_a_drawing_with_a_floating_start():
    trace = drawing({"tck": "0101", "tms": "1111", "tdi": "0000", "tdo": "0000"}, 50)
    assert check(trace, 4).ok


# models

@pytest.mark.parametrize("pause", [0, 3])
def test_models(pause):
    generator = random.Random(pause)
    tap = JtagTap(5, registers={0b00010: (8, 0x3C), 0b10001: (41, 0)})
    host = JtagHost(pause=pause)
    host.reset()
    host.dr(0, 32)
    host.ir(0b00010, 5)
    host.dr(0xA5, 8)
    host.dr(0, 8)
    host.ir(0b11111, 5)
    host.dr(0b1011, 4)
    value = generator.randrange(1 << 41)
    host.ir(0b10001, 5)
    host.idle(3)
    host.dr(value, 41)
    host.dr(0, 41)
    report = check(Bench(host, tap).run(100_000), 5, idcode=tap.idcode)
    assert report.ok, report.violations
    assert host.results == [tap.idcode, 1, 0x3C, 0xA5, 1, 0b0110, 1, 0, value]
    assert tap.writes == [(2, 0xA5), (2, 0), (17, value), (17, 0)]
    assert len(report.scans) == 9


def test_a_slow_device():
    host = JtagHost(10e6)
    host.reset()
    host.dr(0, 32)
    assert check(Bench(host, JtagTap(tdo_ns=48)).run(10_000), 4, setup_ns=5).rules == {"jtag.setup"}


@pytest.mark.parametrize("ones", ["", "1"])
def test_an_instruction_scan_that_does_not_fill_the_register(ones):
    """The rest of the instruction is what Capture-IR loaded, and the device chooses all of that but the two lowest bits."""
    port = start().tms("1101") if not ones else start().scan(TO_IR, "1", "1")
    port = port.tms("10") if not ones else port
    report = check(port.scan(TO_DR, "1011", "0110").scan(TO_DR, "0" * 32, bits(ID, 32)).draw(), 4, idcode_instruction=15)
    assert report.rules == ({"jtag.ir_length"} if ones else set()), report.violations
    assert [s.instruction for s in report.scans if s.kind == "dr"] == [UNKNOWN, UNKNOWN]


def test_a_free_sequence_of_clocks():
    """raw() through the pause of a data scan, by figure 3-3: three bits, a pause, one bit more."""
    tap, host = JtagTap(4, registers={2: (4, 0b1001)}), JtagHost()
    host.reset()
    host.ir(2, 4)
    host.raw([(1, 0), (0, 0), (0, 0), (0, 1), (0, 0), (1, 1), (0, 0), (0, 0), (1, 0), (0, 0), (1, 0), (1, 0), (0, 0)])
    host.dr(0, 4)
    report = check(Bench(host, tap).run(100_000), 4)
    assert report.ok, report.violations
    assert tap.writes == [(2, 0b0101), (2, 0)] and host.results == [1, 0b0101] and tap.state == "Run-Test/Idle"
