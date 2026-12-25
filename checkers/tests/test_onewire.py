"""Vectors: the check value of CRC-8/MAXIM-DOW in the catalogue of parametrised CRC algorithms (reveng), the ROM search example and
the times of the DS18B20 data sheet."""
import pytest

from ..bench import Bench
from ..models.onewire import OneWireMaster, OneWireThermometer
from ..onewire import RULES, check, crc8
from ..trace import Trace
from .common import assert_all_rules_have_a_bad_trace, assert_rejected

US = 1000.0


def divide(data):
    """X8 + X5 + X4 + 1 as a polynomial division, the first bit sent has the highest power."""
    value = int("".join(str(byte >> i & 1) for byte in data for i in range(8)) + "0" * 8, 2)
    for place in reversed(range(8, 8 * len(data) + 8)):
        if value >> place & 1:
            value ^= 0b100110001 << place - 8
    return int(f"{value:08b}"[::-1], 2)


def test_crc_check_value():
    # reveng catalogue, CRC-8/MAXIM-DOW: the check value for the ASCII digits 1 to 9 is 0xa1.
    assert crc8(b"123456789") == 0xA1 == divide(b"123456789")


class Line:
    """Draws the wire from low and high times in us."""

    def __init__(self, level=1):
        self.changes, self.t = [(0.0, "dq", level)], 1000.0

    def low(self, low, high):
        self.changes += [(self.t * US, "dq", 0), ((self.t + low) * US, "dq", 1)]
        self.t += low + high
        return self

    def reset(self, low=480, delay=30, presence=100, wait=480):
        """A reset pulse, a presence pulse unless presence is 0, and the pause up to `wait` after the release."""
        if not presence:
            return self.low(low, wait)
        return self.low(low, delay).low(presence, wait - delay - presence)

    def bits(self, text, one=6, zero=60, slot=70):
        for ch in text.replace(" ", ""):
            low = one if ch == "1" else zero
            self.low(low, slot - low)
        return self

    def bytes(self, data, **times):
        return self.bits("".join(str(byte >> i & 1) for byte in data for i in range(8)), **times)

    def read(self, data):
        """Bits from the slave: a 0 lasts 25 us."""
        return self.bytes(data, zero=25)

    def done(self, rest=100):
        return Trace(self.changes, (self.t + rest) * US)


ROM = bytes([0x28, 1, 2, 3, 4, 5, 6])
ROM += bytes([divide(ROM)])
PAD = bytes([0x91, 0x01, 0x4B, 0x46, 0x7F, 0xFF, 0x0C, 0x10])       # 25.0625 degrees, table 2 of the data sheet
PAD += bytes([divide(PAD)])


def test_read_scratchpad():
    report = check(Line().reset().bytes([0xCC, 0xBE]).read(PAD).done())
    assert report.ok, report.violations
    access, = report.accesses
    assert (access.present, access.rom_command, access.command, access.read) == (True, 0xCC, 0xBE, PAD)


def test_rom_commands():
    trace = (Line().reset().bytes([0x33]).read(ROM).reset().bytes([0x55, *ROM, 0x4E, 1, 2, 0x7F])
             .reset().bytes([0xCC, 0x44]).read(b"\0\xff").done())
    report = check(trace)
    assert report.ok, report.violations
    assert [(a.rom, a.written, a.read) for a in report.accesses] == [(ROM, b"", b""), (ROM, b"\1\2\x7f", b""), (None, b"", b"\0\xff")]


def search_bits(rom):
    """Three slots for each bit: the bit, its complement, and the choice of the master."""
    line = Line().reset().bytes([0xF0])
    for bit in (byte >> i & 1 for byte in rom for i in range(8)):
        line.bits(f"{bit}{1 - bit}", zero=25).bits(str(bit))
    return line


def test_search():
    report = check(search_bits(ROM).done())
    assert report.ok and report.accesses[0].rom == ROM, report.violations
    # 11 means that no slave is left, the master stops there.
    report = check(Line().reset().bytes([0xF0]).bits("11").reset().done())
    assert report.ok and report.accesses[0].rom is None, report.violations


@pytest.mark.parametrize("args", [dict(one=1), dict(one=15), dict(slot=61), dict(zero=120, slot=121)])
def test_limits_that_are_still_good(args):
    report = check(Line().reset(delay=15, presence=60).reset(delay=60, presence=240).bytes([0xCC, 0x4E, 0, 0xFF, 0x55], **args).done())
    assert report.ok, (args, report.violations)
    assert report.accesses[1].written == b"\x00\xff\x55"


BAD = {
    "ow.idle": (Trace([(0, "dq", 0), (1000, "dq", 1)], 1e6), ()),
    "ow.order": (Line().bytes([0xCC]).done(), ()),
    "ow.low": (Line().reset().low(200, 300).done(), ("ow.cut",)),
    "ow.presence_delay": (Line().reset(delay=80).done(), ()),
    "ow.presence_low": (Line().reset(presence=40).done(), ()),
    "ow.absent": (Line().reset(presence=0).low(6, 64).done(), ("ow.cut",)),
    "ow.reset_high": (Line().reset(wait=400).bytes([0xCC]).done(), ()),
    "ow.start": (Line().reset().bytes([0xCC], one=0.5).done(), ()),
    "ow.write": (Line().reset().bytes([0xCC], zero=40).done(), ()),
    "ow.slot": (Line().reset().bytes([0xCC], one=6, zero=60, slot=60.9).bytes([0xBE], slot=62).done(), ("ow.recovery",)),
    "ow.recovery": (Line().reset().bytes([0xCC], one=6, zero=70, slot=70.5).done(), ()),
    "ow.command": (Line().reset().bytes([0xCD]).done(), ()),
    "ow.whole": (Line().reset().bytes([0xCC, 0x4E, 1]).reset().done(), ()),
    "ow.rom_crc": (Line().reset().bytes([0x33]).read(ROM[:7] + bytes([ROM[7] ^ 1])).done(), ()),
    "ow.data_crc": (Line().reset().bytes([0xCC, 0xBE]).read(PAD[:8] + bytes([PAD[8] ^ 1])).done(), ()),
    "ow.cut": (Line().reset().bits("0011").done(), ()),
}


def test_every_rule_has_a_bad_trace():
    assert_all_rules_have_a_bad_trace(RULES, BAD)


@pytest.mark.parametrize("rule", BAD)
def test_bad(rule):
    trace, also = BAD[rule]
    assert_rejected(check(trace), rule, also)


@pytest.mark.parametrize("rule, trace, also", [
    ("ow.presence_delay", Line().reset(delay=10).done(), ()),
    ("ow.presence_low", Line().reset(presence=250).done(), ()),
    ("ow.command", Line().reset().bytes([0xCC, 0x45]).done(), ()),
    ("ow.write", Line().reset().bytes([0xCC], one=20).done(), ()),
    ("ow.slot", Line().reset().bits("0011 0011", slot=65).bits("1", slot=40).bits("1111110").done(), ("ow.command",)),
    ("ow.low", Line().reset(low=400).done(), ("ow.order",)),
    ("ow.whole", Line().reset().bits("0011").reset().done(), ()),
    ("ow.rom_crc", search_bits(ROM[:7] + bytes([ROM[7] ^ 0x80])).done(), ()),
    ("ow.cut", Line().reset().low(6, 64).done(-50), ()),
])
def test_more_bad_traces(rule, trace, also):
    assert_rejected(check(trace), rule, also)


def test_the_presence_pulses_of_several_slaves_overlap():
    trace = Line().reset(delay=15, presence=280).done()
    assert check(trace).rules == {"ow.presence_low"} and check(trace, multidrop=True).ok


# models

def test_thermometer():
    master, device = OneWireMaster(), OneWireThermometer(0xA1B2C3, -10.125, convert_ns=2e6)
    master.raw([0x33], read=8)
    master.transact(write=[0x44], read=1, wait_ns=2e6)
    master.transact(device.rom, write=[0xBE], read=9)
    trace = Bench(master, device).run(60e6)
    report = check(trace)
    assert report.ok, report.violations
    assert master.results[0] == (True, device.rom) and master.results[1] == (True, b"\0")
    # Table 2 of the data sheet: -10.125 degrees is FF5Eh.
    assert master.results[2][1][:2] == bytes([0x5E, 0xFF])
    assert [a.read for a in report.accesses] == [b"", b"\0", master.results[2][1]] and report.accesses[2].rom == device.rom


def test_scratchpad_and_memory():
    master, device = OneWireMaster(), OneWireThermometer()
    master.transact(write=[0x4E, 0x11, 0x22, 0x3F])
    master.transact(write=[0x48], wait_ns=10e6)
    master.transact(write=[0x4E, 0, 0, 0x7F])
    master.transact(write=[0xB8])
    master.transact(write=[0xBE], read=9)
    report = check(Bench(master, device).run(100e6))
    assert report.ok and master.results[-1][1][2:5] == bytes([0x11, 0x22, 0x3F]), report.violations


def test_search_of_the_models():
    """The first bits of the four ROM codes are those of the example in the data sheet as far as the family code allows it."""
    devices = [OneWireThermometer(serial, presence_us=(15 + 9 * n, 60 + 40 * n)) for n, serial in enumerate((0xAC, 0x55, 0xAF, 0x88))]
    master = OneWireMaster()
    master.search()
    trace = Bench(master, *devices).run(100e6)
    assert sorted(master.found) == sorted(d.rom for d in devices)
    report = check(trace, multidrop=True)
    assert report.ok, report.violations
    assert [a.rom for a in report.accesses] == master.found


def test_nobody_there():
    master = OneWireMaster()
    master.transact(write=[0xBE], read=9)
    report = check(Bench(master).run(5e6))
    assert report.ok and master.results == [(False, b"")] and not report.accesses[0].present


@pytest.mark.parametrize("start", [0.0, 0.1, 1000.001])
def test_the_shortest_times(start):
    """The limits of the AC table are allowed, also when the times of the trace are no round numbers."""
    master, device = OneWireMaster(reset=480, wait=480, low_1=1, low_0=60, slot=61), OneWireThermometer()
    master.transact(write=[0xBE], read=9)
    report = check(Bench(master, device, start_ns=start).run(20e6))
    assert report.ok, report.violations
    assert master.results == [(True, bytes(device.scratchpad) + bytes([crc8(device.scratchpad)]))]


@pytest.mark.parametrize("times, rule", [
    (dict(reset=400), "ow.low"), (dict(wait=300), "ow.reset_high"), (dict(low_0=50), "ow.write"),
    (dict(slot=60, low_0=59.5), "ow.recovery"),
])
def test_bad_masters(times, rule):
    master = OneWireMaster(**times)
    master.transact(write=[0xBE], read=9)
    assert rule in check(Bench(master, OneWireThermometer()).run(20e6)).rules


def test_a_slave_with_a_wrong_crc():
    master = OneWireMaster()
    master.transact(write=[0xBE], read=9)
    assert check(Bench(master, OneWireThermometer(wrong_crc=True)).run(20e6)).rules == {"ow.data_crc"}
