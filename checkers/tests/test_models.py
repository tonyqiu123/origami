"""The device models against each other and against the checkers. Behaviour of the memories: the data sheets named in the models."""
import random

import pytest

from .. import i2c, spi, uart
from ..bench import Bench, Contention
from ..models import ClockStretcher, Eeprom, I2cController, Model, SpiController, SpiFlash, SpiPeer, UartPeer

MS = 1e6


# UART

def pair(baud=115200, pins_a=None, **settings):
    a = UartPeer(baud, pins={"tx": "x", "rx": "y"}, **{**settings, **(pins_a or {})})
    b = UartPeer(baud, pins={"tx": "y", "rx": "x"}, **settings)
    return a, b


@pytest.mark.parametrize("settings", [{}, dict(parity="even", data_bits=7), dict(parity="odd", stop_bits=2)])
def test_uart_both_ways(settings):
    a, b = pair(**settings)
    there, back = list(b"Hello, world"), list(b"\x00\x7f\x55")
    a.send(there)
    b.send(back, gap_bits=2.5)
    trace = Bench(a, b).run(5 * MS)
    assert (b.received, a.received, a.errors, b.errors) == (there, back, [], [])
    for signal, data in (("x", there), ("y", back)):
        report = uart.check(trace, 115200, signal, **settings)
        assert report.ok and report.data == data


def test_uart_tolerates_two_percent():
    for error in (-0.02, 0.02):
        a, b = pair(pins_a=dict(speed_error=error))
        a.send(range(256))
        trace = Bench(a, b).run(40 * MS)
        assert b.received == list(range(256)) and not b.errors
        assert uart.check(trace, 115200, "x", speed_tolerance=0.021).ok


def test_uart_a_speed_for_some_characters():
    a, b = pair()
    data = [0x4F, 0x00, 0xFF, 0x55, 0x80]
    for error in (0.0, *uart.SENDER_RANGE):
        a.send(data, gap_bits=1, speed_error=error)
    trace = Bench(a, b).run(5 * MS)
    assert b.received == 3 * data and not b.errors
    starts = [f.time for f in uart.check(trace, 115200, "x", speed_tolerance=0.03).frames]
    bits = [(starts[n + 1] - starts[n]) / 11 for n in (0, 5, 10)]
    assert bits == pytest.approx([1e9 / 115200 / (1 + error) for error in (0.0, *uart.SENDER_RANGE)], rel=1e-6)


@pytest.mark.parametrize("fault, rule, seen", [
    (dict(flip_parity=True), "uart.parity", "parity"),
    (dict(bad_stop=True), "uart.stop", "stop"),
])
def test_uart_faults_are_seen(fault, rule, seen):
    a, b = pair(parity="even")
    a.send([0x31], **fault)
    a.send([0x32], gap_bits=1)
    trace = Bench(a, b).run(MS)
    assert b.received == [0x32] and [e for _, e in b.errors] == [seen]
    assert uart.check(trace, 115200, "x", parity="even").rules == {rule}


def test_uart_break():
    a, b = pair()
    a.send_break()
    a.send(b"A")
    trace = Bench(a, b).run(MS)
    assert b.received == [0x41] and [e for _, e in b.errors] == ["break"]
    assert uart.check(trace, 115200, "x").rules == {"uart.break"}


# SPI

@pytest.mark.parametrize("mode", range(4))
def test_spi_peer_answers_in_the_same_byte(mode):
    there, back = [0x4F, 0x01, 0x80, 0x72, 0x35], [0x2C, 0xFF, 0x00, 0x96, 0x13, 0x77]
    host, peer = SpiController(mode, 5e6), SpiPeer(mode, back)
    for words in (there[:1], there[1:4], [], there[4:]):
        host.transfer(words)
    trace = Bench(host, peer).run(10_000)
    assert peer.received == there and not peer.cut
    assert [r.received for r in host.results] == [back[:1], back[1:4], [], back[4:5]]
    report = spi.check(trace, mode)
    assert report.ok and [t.miso for t in report.transfers if t.mosi] == [back[:1], back[1:4], back[4:5]]
    assert peer.drives["miso"] is None


@pytest.mark.parametrize("mode", range(4))
def test_spi_peer_and_a_cut_select(mode):
    host, peer = SpiController(mode, 5e6), SpiPeer(mode, [0x2C, 0x96])
    host.transfer([0xFF], bits=3)
    host.transfer([0x4F, 0x80])
    Bench(host, peer).run(10_000)
    assert peer.received == [0x4F, 0x80] and peer.cut == 1
    assert host.results[1].received == [0x96, 0x00]         # the byte that was begun is gone, and without a reply it sends 0


@pytest.mark.parametrize("wrong", [1, 2])
def test_spi_peer_sees_a_controller_of_another_mode(wrong):
    host, peer = SpiController(wrong, 5e6), SpiPeer(0, [0x2C, 0x96])
    host.transfer([0x4F, 0x81])
    Bench(host, peer).run(10_000)
    assert peer.received != [0x4F, 0x81] or host.results[0].received != [0x2C, 0x96]


def spi_run(mode, transfers, until, flash=None, hz=10e6, **settings):
    flash = flash or SpiFlash()
    begin = flash.now       # a flash that was used before goes on at its own time
    host = SpiController(mode, hz, **settings)
    for words in transfers:
        host.transfer(words)
    trace = Bench(host, flash, start_ns=begin).run(begin + until)
    report = spi.check(trace, mode)
    assert report.ok, report.violations
    assert len(host.results) == len(transfers)
    assert [t.miso for t in report.transfers] == [r.received for r in host.results]
    return flash, [r.received for r in host.results]


@pytest.mark.parametrize("mode", [0, 3])
def test_flash_id(mode):
    _, got = spi_run(mode, [[0x9F, 0, 0, 0]], MS)
    assert got[0][1:] == [0xEF, 0x40, 0x18]


@pytest.mark.parametrize("mode", [0, 3])
def test_flash_program_read_erase(mode):
    flash = SpiFlash(program_ns=2000, erase_ns=5000)
    data = list(b"origami")
    _, got = spi_run(mode, [[0x02, 0, 0x12, 0x34, *data]], 0.1 * MS, flash)     # no write enable: nothing happens
    assert set(flash.memory) == {0xFF}
    flash, got = spi_run(mode, [[0x06], [0x05, 0], [0x02, 0, 0x12, 0x34, *data], [0x05, 0, 0, 0, 0, 0]], 0.1 * MS, flash)
    assert got[1][1] == 0x02            # write enable latch
    assert got[3][1] == 0x01 and got[3][-1] == 0x00     # busy, then done
    assert flash.memory[0x1234:0x123B] == b"origami"
    _, got = spi_run(mode, [[0x03, 0, 0x12, 0x34, *[0] * 7], [0x0B, 0, 0x12, 0x34, 0, *[0] * 7]], 0.1 * MS, flash)
    assert got[0][4:] == data and got[1][5:] == data
    spi_run(mode, [[0x06], [0x20, 0, 0x12, 0]], 0.1 * MS, flash)
    assert set(flash.memory) == {0xFF}


def test_flash_page_wraps_and_bits_only_clear():
    flash = SpiFlash(program_ns=100)
    spi_run(0, [[0x06], [0x02, 0, 0, 0xFE, 0x11, 0x22, 0x33]], MS, flash)
    assert (flash.memory[0xFE], flash.memory[0xFF], flash.memory[0x00], flash.memory[0x100]) == (0x11, 0x22, 0x33, 0xFF)
    spi_run(0, [[0x06], [0x02, 0, 0, 0xFE, 0xF0]], MS, flash)
    assert flash.memory[0xFE] == 0x10


def test_flash_ignores_a_program_that_ends_inside_a_byte():
    flash = SpiFlash()
    host = SpiController(0, 1e6, word_bits=1)
    host.transfer([0, 0, 0, 0, 0, 1, 1, 0])
    host.transfer([int(b) for b in f"{0x02:08b}{0:024b}{0x55:08b}101"])
    Bench(host, flash).run(MS)
    assert flash.write_enabled and set(flash.memory) == {0xFF}


def test_flash_is_deaf_while_busy():
    flash = SpiFlash(erase_ns=MS)
    spi_run(0, [[0x06], [0xC7], [0x9F, 0, 0, 0]], 0.5 * MS, flash)
    assert flash.log == [0x06, 0xC7]


@pytest.mark.parametrize("mode", range(4))
def test_controller_with_an_empty_a_cut_and_a_missing_select(mode):
    host = SpiController(mode, 1e6)
    host.transfer([])
    host.transfer([0xA5, 0x3C], bits=11)
    host.transfer([0x5A], select=False)
    host.transfer([0x81])
    trace = Bench(host).run(MS)
    assert [len(r.received) for r in host.results] == [0, 1, 1, 1]
    report = spi.check(trace, mode, miso=None, shared_bus=True)
    assert [t.mosi for t in report.transfers] == [[], [0xA5], [0x81]]
    assert [v.rule for v in report.violations] == ["spi.word"] and "11 bits" in report.violations[0].text
    assert "spi.unselected" in spi.check(trace, mode, miso=None).rules


@pytest.mark.parametrize("mode", range(4))
def test_controller_modes_with_a_wire_loop(mode):
    class Loop(Model):
        """A target that shows every bit it gets, with no delay of its own."""
        inputs, outputs = ("mosi",), {"miso": 0}

        def on_change(self, old, new):
            self.drives["miso"] = new["mosi"]

    host = SpiController(mode, 2e6, msb_first=False)
    host.transfer([1, 2, 0xC4])
    host.transfer([0x80])
    trace = Bench(host, Loop()).run(MS)
    report = spi.check(trace, mode, msb_first=False)
    assert report.ok, report.violations
    assert report.mosi == report.miso == [1, 2, 0xC4, 0x80] == [w for r in host.results for w in r.received]
    assert report.clock_hz == pytest.approx(2e6)
    for other in range(4):
        assert other == mode or not spi.check(trace, other, msb_first=False).ok


@pytest.mark.parametrize("short, rule", [("lead", "spi.lead"), ("trail", "spi.trail"), ("gap", "spi.deselect")])
def test_controller_that_hurries_is_caught(short, rule):
    host = SpiController(0, 1e6, **{short: 0.8})
    host.transfer([0x55])
    host.transfer([0x55])
    assert spi.check(Bench(host, SpiFlash()).run(MS), 0).rules == {rule}


# I2C

def i2c_run(controller, *targets, until=50 * MS, **settings):
    bench = Bench(controller, *targets)
    trace = bench.run(until)
    report = i2c.check(trace, **settings)
    return report, controller.results


@pytest.mark.parametrize("speed, data_ns", [("standard", 3000), ("fast", 850), ("fast+", 400)])
def test_eeprom_write_and_random_read(speed, data_ns):
    controller, rom = I2cController(speed), Eeprom(data_ns=data_ns, write_ns=1000)
    controller.write(0x50, [0x20, 1, 2, 3])
    controller.write_read(0x50, [0x20], 4)
    controller.read(0x50, 1)
    report, results = i2c_run(controller, rom, speed=speed)
    assert report.ok, report.violations
    assert [r.data for r in results] == [[], [1, 2, 3, 0xFF], [0xFF]]
    assert all(r.ok for r in results) and rom.memory[0x20:0x23] == b"\1\2\3"


def test_eeprom_page_wraps():
    controller, rom = I2cController("fast"), Eeprom()
    controller.write(0x50, [0x06, *range(10, 15)])      # pages of 8: 06, 07, then 00
    report, _ = i2c_run(controller, rom, speed="fast")
    assert report.ok and rom.memory[:8] == bytes([12, 13, 14, 255, 255, 255, 10, 11])


def test_eeprom_is_silent_while_it_writes():
    controller, rom = I2cController("fast"), Eeprom(write_ns=0.1 * MS)
    for _ in range(8):
        controller.write(0x50, [0, 7])
    report, results = i2c_run(controller, rom, speed="fast")
    assert report.ok
    assert results[0].ok and results[1].error == "nack" and any(r.ok for r in results[1:])


def test_wrong_address():
    controller = I2cController()
    controller.read(0x51, 1)
    report, results = i2c_run(controller, Eeprom())
    assert report.ok and results[0].error == "nack" and results[0].data == []


@pytest.mark.parametrize("speed", ["standard", "fast"])
def test_stretching(speed):
    controller, rom = I2cController(speed), Eeprom(stretch_ns=30_000, write_ns=0)
    controller.write(0x50, [0, 0xAA, 0x55])
    controller.write_read(0x50, [0], 2)
    report, results = i2c_run(controller, rom, speed=speed)
    assert report.ok, report.violations
    assert results[1].data == [0xAA, 0x55]
    # Every byte of the first message is followed by a stretch, so the message takes at least that much longer.
    first = report.messages[0]
    assert first.end - first.start > 4 * 30_000


def test_a_device_that_stretches_every_bit():
    controller, rom, holder = I2cController("fast"), Eeprom(write_ns=0), ClockStretcher([1000, 9000, 2000])
    controller.write(0x50, [0, 0xAA])
    controller.write_read(0x50, [0], 1)
    trace = Bench(controller, rom, holder).run(5 * MS)
    report = i2c.check(trace, "fast")
    assert report.ok, report.violations
    assert controller.results[1].data == [0xAA]
    wave = trace.wave("scl")
    lows = [wave.next_edge(t, 1) - t for t, _ in wave.edges(value=0)]
    assert [round(t) for t in lows[1:4]] == [9000, 2000, round(controller.low)]     # 1000 ns is less than the controller's own LOW


def test_clock_that_never_comes_back():
    controller = I2cController(timeout_ns=MS)
    controller.write(0x50, [0])
    _, results = i2c_run(controller, Eeprom(stretch_ns=1e9), until=5 * MS)
    assert results[0].error == "timeout"


@pytest.mark.parametrize("data_ns, rules", [(3500, {"i2c.tVD_ACK", "i2c.tVD_DAT"}), (100, {"i2c.tHD_DAT"})])
def test_target_with_bad_timing_is_caught(data_ns, rules):
    controller = I2cController()
    controller.write_read(0x50, [0], 2)
    rom = Eeprom(data_ns=data_ns)
    rom.memory[0:2] = b"\x5a\xa5"
    report, _ = i2c_run(controller, rom)
    assert report.rules == rules


def test_controller_that_is_too_fast_is_caught():
    controller = I2cController("fast")
    controller.write_read(0x50, [0], 2)
    report, _ = i2c_run(controller, Eeprom(), speed="standard")
    assert {"i2c.fSCL", "i2c.tLOW", "i2c.tHIGH", "i2c.tHD_STA", "i2c.tSU_STA", "i2c.tSU_STO"} <= report.rules


# The bench and the interface

def test_two_drivers_are_a_fault():
    a, b = UartPeer(9600, pins={"tx": "x"}), UartPeer(9600, pins={"tx": "x"})
    b.send([0])
    with pytest.raises(Contention):
        Bench(a, b).run(MS)


@pytest.mark.parametrize("grid", [50.0, 333.0])
def test_models_also_work_on_a_fixed_grid(grid):
    """A clocked simulator calls step once a clock and never looks at next_time."""
    rng = random.Random(4)
    controller, rom = I2cController("standard"), Eeprom(write_ns=0)
    data = [rng.randrange(256) for _ in range(6)]
    controller.write(0x50, [8, *data])
    controller.write_read(0x50, [8], 6)
    drives, now = [controller.drives, rom.drives], 0.0
    while len(controller.results) < 2 and now < 5 * MS:
        pins = {p: 0 if any(d[p] == 0 for d in drives) else 1 for p in ("scl", "sda")}
        drives = [controller.step(now, pins), rom.step(now, pins)]
        now += grid
    assert [r.ok for r in controller.results] == [True, True] and controller.results[1].data == data
