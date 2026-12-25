"""Vectors: figures B4-1 to B4-5 and B4-8 of Arm IHI 0031G, the switching sequence of B5.2.2,
and the shift register of figure B5-10."""
import random

import pytest

from ..bench import Bench
from ..models.swd import SwdHost, SwdTarget
from ..swd import ALERT, FAULT, OK, RULES, WAIT, check
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

T = 100.0
RESET = "1" * 50 + "00"
READ_ID = "10100101"                    # figure B4-8: start, APnDP, RnW, A[2:3], parity, stop, park
WRITE_ABORT = "10000001"
READ_CTRL = "10110001"                  # RnW and A[2] are 1, so the parity bit is 0
WRITE_SELECT = "10001101"
READ_AP = "11100001"
SWITCH = "0111100111100111"             # B5.2.2: 0b0111 1001 1110 0111, high bit first
ID = 0x2BA01477
IDLE = "0" * 8


def data(value, wrong=False):
    text = "".join(str(value >> i & 1) for i in range(32))
    return text + str(text.count("1") % 2 ^ int(wrong))


def read(request, value, ack="100", **args):
    """Host, one clock of turnaround, target, one clock of turnaround. Nobody drives the turnaround, the line is high."""
    return request + "1" + ack + (data(value, **args) if ack == "100" else "") + "1"


def write(request, value, ack="100", **args):
    return request + "1" + ack + "1" + (data(value, **args) if ack == "100" else "")


def draw(*parts, setup=None, hold=None, stop=None, tail=8):
    """SWDIO changes on the falling edge. setup / hold = (bit, ns), stop = (bit, clocks) is a pause behind that bit."""
    bits = "".join(parts).replace(" ", "")
    waves, t = {"swclk": [(0.0, 0)], "swdio": [(0.0, 1)]}, 100.0
    for n, ch in enumerate(bits):
        at = t
        if setup and setup[0] == n:
            at = t + T / 2 - setup[1]
        if hold and hold[0] == n - 1:
            at = t - T / 2 + hold[1]
        waves["swdio"].append((at, int(ch)))
        waves["swclk"] += [(t, 0), (t + T / 2, 1)]
        t += T * (1 + (stop[1] if stop and stop[0] == n else 0))
    waves["swclk"].append((t, 0))
    return Trace.merge(waves, t + tail * T)


START = RESET + read(READ_ID, ID)


def test_figure_b4_8():
    report = check(draw(START, IDLE))
    assert report.ok, report.violations
    assert report.done == [(False, True, 0, ID)] and len(report.resets) == 1


def test_switch_from_jtag():
    report = check(draw("1" * 50, SWITCH, START, IDLE))
    assert report.ok and report.done == [(False, True, 0, ID)], report.violations


def alert():
    """Figure B5-10: a zero, then the output of a shift register with feedback from bits 6, 5, 3 and 0 that starts as 1001001.

    The text calls the output bit 0, but only with the output as bit 6 does the register give the sequence that B5.3.4 prints in
    binary and twice in hexadecimal. So the taps are counted from the other end here.
    """
    state, bits = 0b1001001, "0"
    for _ in range(127):
        bits += str(state & 1)
        state = state >> 1 | ((state >> 6 ^ state >> 3 ^ state >> 1 ^ state) & 1) << 6
    return bits


def test_out_of_the_dormant_state():
    assert "".join(map(str, ALERT)) == alert()
    report = check(draw("1" * 8, alert(), "0000", "01011000", START, IDLE))
    assert report.ok and report.done == [(False, True, 0, ID)], report.violations
    # The activation code leaves the target in the protocol error state, a line reset has to follow. B5.3.4, step 5
    assert check(draw("1" * 8, alert(), "0000", "01011000", "00", read(READ_ID, ID), IDLE)).rules == {"swd.connect"}


def test_the_answers():
    trace = draw(START, write(WRITE_SELECT, 0x12345678), "00", read(READ_AP, 0, "010"), read(READ_AP, 0, "001"),
                 write(WRITE_SELECT, 0, "010"), read(READ_AP, 0xCAFEF00D), IDLE)
    report = check(trace)
    assert report.ok, report.violations
    assert [t.ack for t in report.transfers] == [OK, OK, WAIT, FAULT, WAIT, OK]
    assert report.done[1:] == [(False, False, 8, 0x12345678), (True, True, 0, 0xCAFEF00D)]


def test_overrun_detection_needs_a_data_phase():
    """B4.2.6: with ORUNDETECT the data phase follows WAIT and FAULT as well."""
    trace = draw(START, READ_AP, "1", "010", "1" * 33, "1", WRITE_SELECT, "1", "001", "1", data(5), IDLE)
    report = check(trace, overrun=True)
    assert report.ok and [t.ack for t in report.transfers] == [OK, WAIT, FAULT], report.violations


def test_target_selection():
    """B4.3.4: a line reset, a write of TARGETSEL that nobody answers, then a read of DPIDR."""
    trace = draw(RESET, "10011001", "1", "111", "1", data(0x01002927), read(READ_ID, ID), IDLE)
    report = check(trace)
    assert report.ok and report.transfers[0].data == 0x01002927, report.violations


def test_recovery_after_a_wrong_request():
    """B4.2.5: no answer, then the host makes a line reset."""
    trace = draw(START, "10100001", "1" * 40, START, IDLE)
    assert check(trace).rules == {"swd.parity"}


SILENT = "1" + "111"
BAD = {
    "swd.connect": (draw("000", read(READ_ID, ID), IDLE), {}, ()),
    "swd.reset_ones": (draw("1" * 40, "00", START, IDLE), {}, ()),
    "swd.reset_idle": (draw("1" * 50, "0", read(READ_ID, ID), IDLE), {}, ()),
    "swd.wake": (draw("1" * 8, alert(), "0000", "01010000", START, IDLE), {}, ()),       # the code of a JTAG debug port
    "swd.first": (draw(RESET, read(READ_CTRL, 0), IDLE), {}, ()),
    "swd.parity": (draw(START, "10100001", SILENT, "1" * 34, START, IDLE), {}, ()),
    "swd.stop_bit": (draw(START, "10100111", SILENT, "1" * 34, START, IDLE), {}, ()),
    "swd.park": (draw(START, "10100100", SILENT, "1" * 34, START, IDLE), {}, ()),
    "swd.reply": (draw(START, read("10100001", ID), IDLE), {}, ("swd.parity",)),
    "swd.silent": (draw(START, READ_CTRL, SILENT, "1" * 34, START, IDLE), {}, ()),
    "swd.ack": (draw(START, READ_CTRL, "1", "110", "1", START, IDLE), {}, ()),
    "swd.wait": (draw(START, read(READ_ID, 0, "010"), IDLE), {}, ()),
    "swd.write_parity": (draw(START, write(WRITE_SELECT, 1, wrong=True), IDLE), {}, ()),
    "swd.read_parity": (draw(START, read(READ_CTRL, 1, wrong=True), IDLE), {}, ()),
    "swd.recover": (draw(START, "10100001", SILENT, "1" * 34, "00", read(READ_CTRL, 0), IDLE), {}, ("swd.parity",)),
    "swd.clock_stop": (draw(START, "000"), {}, ()),
    "swd.setup": (draw(START, IDLE, setup=(53, 5)), dict(setup_ns=10), ()),
    "swd.hold": (draw(START, IDLE, hold=(52, 3)), dict(hold_ns=5), ()),
    "swd.cut": (draw(START[:-20]), {}, ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, args, also = BAD[rule]
    assert_rejected(check(trace, **args), rule, also)


@pytest.mark.parametrize("rule, trace, also", [
    ("swd.wait", draw(START, read(READ_CTRL, 0, "010"), IDLE), ()),
    ("swd.wait", draw(START, write(WRITE_ABORT, 0, "010"), IDLE), ()),
    ("swd.clock_stop", draw(START, read(READ_CTRL, 0), IDLE, stop=(len(START) + 5, 10)), ()),
    ("swd.clock_stop", draw(START, "00000", read(READ_CTRL, 0), IDLE, stop=(len(START) + 4, 10)), ()),
    ("swd.recover", draw(START, READ_CTRL, SILENT, "00", read(READ_CTRL, 0), IDLE), ("swd.silent",)),
])
def test_more_bad_traces(rule, trace, also):
    assert_rejected(check(trace), rule, also)


def test_the_clock_may_stop_after_eight_idle_cycles():
    assert check(draw(START, IDLE, read(READ_CTRL, 0), IDLE, stop=(len(START) + 7, 100))).ok


def test_the_target_may_change_the_line_on_the_rising_edge():
    """B4.3.1. The hold time is only for what the host drives."""
    host, target = SwdHost(), SwdTarget(delay_ns=0.5)
    host.connect()
    host.read(False, 0)
    assert check(Bench(host, target).run(50_000), hold_ns=5).ok


# models

def test_memory_access():
    generator = random.Random(7)
    words = [generator.randrange(1 << 32) for _ in range(8)]
    host, target = SwdHost(), SwdTarget(memory={0x20000000 + 4 * n: w for n, w in enumerate(words)})
    host.connect()
    host.read(False, 0x0)
    host.write(False, 0x4, 0x50000000)          # power up, then look at the acknowledge bits
    host.read(False, 0x4)
    host.write(True, 0x0, 0x12)                 # CSW: words, with address increment
    host.write(True, 0x4, 0x20000000)
    for _ in range(9):
        host.read(True, 0xC)                    # posted: each read gives the value of the one before
    host.write(True, 0x4, 0x20000100)
    host.write(True, 0xC, 0xDEADBEEF)
    target.waits = [2]
    trace = Bench(host, target).run(200_000)
    report = check(trace)
    assert report.ok, report.violations[:5]
    good = [d for ack, d in host.results if ack == OK]
    assert good[0] == ID and good[2] == 0xF0000000 and good[6:14] == words
    assert target.memory[0x20000100] == 0xDEADBEEF
    assert [ack for ack, _ in host.results].count(WAIT) == 2
    assert [t[3] for t in report.done if t[1]] == [d for d in good if d is not None]


def test_a_write_with_wrong_parity():
    host, target = SwdHost(), SwdTarget()
    host.connect()
    host.read(False, 0x0)
    host.write(True, 0x4, 0x1000, wrong_parity=True)
    host.read(False, 0x4)
    host.read(True, 0x4)
    host.write(False, 0x0, 0x8)                 # ABORT.WDERRCLR
    host.read(True, 0x4)
    report = check(Bench(host, target).run(100_000))
    assert report.rules == {"swd.write_parity"}, report.violations
    assert [ack for ack, _ in host.results] == [OK, OK, OK, FAULT, OK, OK]
    assert host.results[2][1] == 0x80 and target.tar == 0


def test_a_wrong_request():
    host, target = SwdHost(tamper=lambda bits: bits[:5] + [1 - bits[5]] + bits[6:]), SwdTarget()
    host.connect()
    host.read(False, 0x0)
    host.connect()
    report = check(Bench(host, target).run(100_000))
    assert report.rules == {"swd.parity"} and host.results == [(7, None)], report.violations


def test_a_dormant_target():
    for wake in (False, True):
        host, target = SwdHost(), SwdTarget(dormant=True)
        host.connect(wake)
        host.read(False, 0x0)
        report = check(Bench(host, target).run(100_000))
        assert host.results == [(OK, ID) if wake else (7, None)]
        assert report.rules == (set() if wake else {"swd.silent"}), report.violations


def test_a_host_that_stops_too_early():
    host = SwdHost(idles=2)
    host.connect()
    host.read(False, 0x0)
    assert check(Bench(host, SwdTarget()).run(100_000)).rules == {"swd.clock_stop"}


@pytest.mark.parametrize("ack, name", [("100", OK), ("001", FAULT)])
def test_a_write_to_register_c_in_protocol_version_1(ack, name):
    """Table B4-3: version 1 has no TARGETSEL, so the target answers, and FAULT has no data phase."""
    trace = draw(START, write("10011001", 5, ack=ack), read(READ_CTRL, 0x80), IDLE)
    report = check(trace, protocol=1)
    assert report.ok, report.violations
    assert [(t.read, t.address, t.ack) for t in report.transfers[1:]] == [(False, 0xC, name), (True, 4, OK)]
    assert_rejected(check(draw(RESET + write("10011001", 5), IDLE), protocol=1), "swd.first")
