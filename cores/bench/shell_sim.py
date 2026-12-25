"""Runs one shell of the pool in a simulator against the device models and checkers. Started by run.py, not by hand.

This tests the open core and its shell, not the chip. The same bench can be used on the chip later: only `Pins` knows how the
pins are reached.
"""
import os
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[2])]

import fetch                                                        # noqa: E402
from checkers import can, i2c, i2s, jtag, onewire, ps2, spi, swd, uart, usb, ws2812       # noqa: E402
from checkers.models import (CanNode, Eeprom, I2cController, I2sClock, I2sReceiver, I2sTransmitter, JtagHost,      # noqa: E402
                             OneWireThermometer, Ps2Device, SpiController, SpiFlash, SwdHost, UartPeer, UsbDevice, Ws2812Chain)
from checkers.trace import Trace, bits_lsb, from_lsb, from_msb      # noqa: E402

CORE = next(c for c in fetch.load_pool() if c["name"] == os.environ["CORE"])
STEPS = 8       # the models are called this many times in each virtual clock


class Bench:
    """Drives the clock, both byte links and the pins of a shell, and records the pins by their protocol names."""

    def __init__(self, dut, models=(), controls=None, rest=None, echo=None, pin_hz=1e6):
        """`controls` sets pins that belong to no model: {pin name of the pool entry: level}. `rest` is the level of a wire that
        nobody drives, 1 if it is not given. echo = {input: output} makes the input 0 whenever that output is 0, as on a CAN bus.
        `pin_hz` is the rate of a model that makes the clock of the shell, for shells whose clk is a pin."""
        self.dut, self.models = dut, list(models)
        hz = CORE["virtual_clock_hz"]
        self.period = round(1e12 / (pin_hz if hz == "pin" else hz) / STEPS) * STEPS       # ps
        self.pins = {name: self._place(where) for name, where in CORE["pins"].items()}
        self.clock_pin = next((name for name, (port, _) in self.pins.items() if port == "clk"), None)
        self.clk = 0                # the level of that pin
        self.rest = {**{name: 1 for name in self.pins}, **(rest or {})}
        self.echo = echo or {}
        self.level = dict(self.rest)
        self.level.update(controls or {})
        self.time = 0               # ps
        self.to_send, self.got = [], []
        self.trace = Trace()
        self.seen = {}
        self.unknown = set()        # outputs that were seen without a value after reset

    @staticmethod
    def _place(where):
        port, _, bit = where.rstrip("]").partition("[")
        return port, int(bit or 0)

    def _outputs(self):
        """What the shell drives now: {pin name: 0, 1 or None}."""
        out = {}
        for name, (port, bit) in self.pins.items():
            if port == "uio" and str(self.dut.uio_oe.value[bit]) != "1":
                out[name] = None
            elif port in ("uo_out", "uio"):
                value = str(self.dut.uo_out.value[bit] if port == "uo_out" else self.dut.uio_out.value[bit])
                if value not in "01":       # a register with no reset: keep the resting level, but say so
                    self._note_unknown(name)
                    value = self.level[name]
                out[name] = int(value)
        return out

    def _note_unknown(self, name):
        if name not in self.unknown:
            self.unknown.add(name)
            self.dut._log.warning(f"measured {name} without a known value after reset")

    def _settle(self):
        """Step the models and work out every wire. An undriven wire keeps what `controls` gave, or rests."""
        now = self.time / 1000
        drives = [self._outputs()] + [m.step(now, self.level) for m in self.models]
        level = dict(self.level)
        for name in self.pins:
            values = {d[name] for d in drives if d.get(name) is not None}
            assert len(values) < 2, f"two drivers on {name} at {now} ns"
            if values:
                level[name] = values.pop()
            elif any(name in d for d in drives):
                level[name] = self.rest[name]
        for name, output in self.echo.items():
            level[name] &= level[output]
        self.level = level
        ports = {"ui_in": 0, "uio": 0}
        for name, (port, bit) in self.pins.items():
            if port in ports:
                ports[port] |= level[name] << bit
            if self.seen.get(name) != level[name]:
                self.trace.add(now, name, level[name])
                self.seen[name] = level[name]
        self.dut.ui_in.value = ports["ui_in"]
        self.dut.uio_in.value = ports["uio"]

    async def _wait(self, ps):
        await Timer(ps, "ps")
        self.time += ps

    async def _edge(self):
        """The rising edge of the clock, with the bytes that the two links move in it. Takes 1 ps."""
        dut = self.dut
        taken = str(dut.in_ready.value) == "1" and str(dut.in_valid.value) == "1"
        for name in ("in_ready", "out_valid"):
            if str(getattr(dut, name).value) not in "01":
                self._note_unknown(name)
        if str(dut.out_valid.value) == "1" and str(dut.out_ready.value) == "1":
            self.got.append(int(dut.out_data.value))
        dut.clk.value = 1
        await self._wait(1)
        if taken:
            self.to_send.pop(0)
        self._offer()

    def _offer(self):
        self.dut.in_valid.value = int(bool(self.to_send))
        self.dut.in_data.value = self.to_send[0] if self.to_send else 0

    async def _follow_pin(self, count):
        """The clock of the shell is a pin that a model drives. `count` periods of its rate, also while it stands still."""
        for _ in range(count * STEPS):
            self._settle()
            before, self.clk = self.clk, self.level[self.clock_pin]
            if self.clk and not before:
                await self._edge()
            else:
                self.dut.clk.value = self.clk
                self._offer()
                await self._wait(1)
            await self._wait(self.period // STEPS - 1)

    async def clock(self, count=1):
        """Run whole virtual clocks. The rising edge comes first, then the models see the pins STEPS times."""
        slice_ps = self.period // STEPS
        if self.clock_pin:
            await self._follow_pin(count)
        for _ in range(0 if self.clock_pin else count):
            dut = self.dut
            await self._edge()
            for n in range(STEPS):
                if n == STEPS // 2:
                    dut.clk.value = 0
                self._settle()
                await self._wait(slice_ps - (n == 0))
        self.trace.end = self.time / 1000

    async def reset(self, clocks=20):
        dut = self.dut
        for port in ("clk", "in_valid", "in_data"):
            getattr(dut, port).value = 0
        dut.out_ready.value = 1
        dut.ui_in.value = 0x1F
        dut.uio_in.value = 0xFF
        dut.rst.value = 1
        await self._wait(1000)
        dut.rst.value = 1
        for _ in range(clocks):
            dut.clk.value = 1
            await self._wait(self.period // 2)
            dut.clk.value = 0
            await self._wait(self.period // 2)
        # The models start with the levels that the shell drives now, or they would see an edge that is on no wire.
        self.level.update({name: value for name, value in self._outputs().items() if value is not None})
        dut.rst.value = 0

    async def until(self, done, clocks):
        """Run until done() is true, at most `clocks` virtual clocks."""
        for n in range(clocks):
            if done():
                return
            if n and n % 10_000 == 0:
                self.dut._log.info(f"progress: {n} clocks, at most {clocks}, {len(self.got)} bytes received, {len(self.to_send)} to send")
            await self.clock()
        raise AssertionError(f"not done after {clocks} clocks: got {self.got}, left to send {self.to_send}")


def report_ok(report):
    assert report.ok, "\n".join(f"{v.time:.0f} ns {v.rule}: {v.text}" for v in report.violations[:10])


# The first byte is not 0: a plain always @(*) block does not run before one of its inputs changes, so a core that copies its data
# register that way shows unknown bits for a first 0 in simulation only.
BYTES = [0x4F, 0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x72, 0x69, 0x67, 0x61, 0x6D, 0x69]
# Shortest select times of a real SPI flash, W25Q128JV data sheet rev F, AC table: tSLCH 3, tCHSH 3, tSHSL2 50 ns.
FLASH = {"lead_ns": 3, "trail_ns": 3, "deselect_ns": 50}


async def test_uart(dut, baud):
    can_send, can_receive = "txd" in CORE["pins"], "rxd" in CORE["pins"]
    names = {"rx": "txd", "tx": "rxd"}
    peer = UartPeer(baud, pins=names)
    bench = Bench(dut)
    if not can_send:
        bench.level["txd"] = 1              # the peer listens to a line that nobody uses
    bench.models.append(peer)
    await bench.reset()
    bit = CORE["virtual_clock_hz"] / baud
    await bench.clock(round(20 * bit))
    if can_send:
        bench.to_send = BYTES.copy()
    if can_receive:
        peer.send(BYTES[:6], gap_bits=1.3)
        peer.send(BYTES[6:])
    try:
        await bench.until(lambda: not (can_send and len(peer.received) < len(BYTES))
                          and not (can_receive and len(bench.got) < len(BYTES)), round(20 * bit * len(BYTES)))
    finally:
        dut._log.info(f"result: sent {peer.received if can_send else '-'}, received {bench.got if can_receive else '-'}")
    await bench.clock(round(4 * bit))
    assert not peer.errors, peer.errors
    if can_send:
        assert peer.received == BYTES
        report = uart.check(bench.trace, baud, "txd")
        report_ok(report)
        assert report.data == BYTES
        dut._log.info(f"measured {1e9 / report.bit_ns:.0f} baud for {baud}")
    if can_receive:
        assert bench.got == BYTES


async def test_spi_controller(dut, hz, **limits):
    flash = SpiFlash()
    bench = Bench(dut, [flash])
    await bench.reset()
    await bench.clock(10)
    bench.to_send = [0x9F, *BYTES]
    await bench.until(lambda: len(bench.got) == 1 + len(BYTES), 100 * (1 + len(BYTES)))
    await bench.clock(20)
    report = spi.check(bench.trace, 0, **limits)
    report_ok(report)
    assert report.mosi == [0x9F, *BYTES]
    assert report.miso == bench.got
    assert report.clock_hz > 0.99 * hz
    # One select without a clock edge is allowed before the first byte, and nowhere else. checkers/DISPUTES.md, 1.
    transfers = spi.used_transfers(report, bench.trace)
    assert [len(t.mosi) for t in transfers] == [1] * (1 + len(BYTES))


async def test_spi_target(dut, hz, frames, expect_out, expect_miso, preload=()):
    host = SpiController(0, hz, gap=8)
    bench = Bench(dut, [host])
    await bench.reset()
    await bench.clock(20)
    bench.to_send = list(preload)
    await bench.clock(20)
    for frame in frames:
        host.transfer(frame)
    await bench.until(lambda: len(host.results) == len(frames), 100_000)
    await bench.clock(20)
    assert bench.got == expect_out, bench.got
    assert [r.received for r in host.results] == expect_miso, host.results
    dut._log.info("measured the right bytes both ways")
    report_ok(spi.check(bench.trace, 0))


async def test_i2c_target(dut, speed, f_scl=None):
    host = I2cController(speed, f_scl)
    bench = Bench(dut, [host])
    await bench.reset()
    await bench.clock(20)
    bench.to_send = [0x12, 0xED]
    host.write(0x50, [0xA5, 0x3C, 0x00])
    host.read(0x51, 1)
    host.read(0x50, 2)
    await bench.until(lambda: len(host.results) == 3, 20_000)
    await bench.clock(20)
    assert [r.ok for r in host.results] == [True, False, True], host.results
    assert host.results[2].data == [0x12, 0xED]
    assert bench.got == [0xA5, 0x3C, 0x00], bench.got
    report = i2c.check(bench.trace, speed)
    report_ok(report)


async def test_i2c_controller(dut, speed, read):
    rom = Eeprom(write_ns=0, stretch_ns=20_000)
    rom.memory[:4] = b"\x5a\x81\x00\xff"
    bench = Bench(dut, [rom], {"read": read})
    await bench.reset()
    await bench.clock(20)
    bench.to_send = [3, 1, 2, 0]
    await bench.until(lambda: not bench.to_send, 20_000)
    await bench.clock(400)
    report = i2c.check(bench.trace, speed)
    periods = [b - a for (a, _), (b, _) in zip(*[list(bench.trace.wave("scl").edges(value=1))[i:] for i in (0, 1)])]
    dut._log.info(f"SCL runs at {1e6 / min(periods):.1f} kHz")
    report_ok(report)
    if read:
        assert [m.data for m in report.messages] == [[0x5A], [0x81], [0x00], [0xFF]], report.messages
        assert bench.got == [0x5A, 0x81, 0x00, 0xFF]
    else:
        assert [m.data for m in report.messages] == [[3], [1], [2], [0]], report.messages


def around(trace, time, before, after):
    """The changes near a time, for the log: [(ns from there, signal, level)]."""
    return [(round(c.time - time), c.signal, c.value) for c in trace.changes if time - before <= c.time <= time + after]


def within(part, whole):
    """True if the list `part` is somewhere in `whole` without a gap."""
    return any(whole[i:i + len(part)] == part for i in range(len(whole)))


async def test_ws2812(dut):
    led = Ws2812Chain(1, pins={"din": "dout", "dout": "next"})
    bench = Bench(dut, [led])
    await bench.reset()
    await bench.clock(20)
    colours = [(0x12, 0xFF, 0x00), (0x80, 0x01, 0xA5)]
    for n, (red, green, blue) in enumerate(colours, 1):
        bench.to_send = [green, red, blue]
        await bench.until(lambda: len(led.frames) == n, 5000)
    report = ws2812.check(bench.trace, "dout")
    report_ok(report)
    assert led.frames == report.frames == [[c] for c in colours], (led.frames, report.frames)


async def test_i2s_transmit(dut, rate):
    source, receiver = I2sClock(rate, 8), I2sReceiver(8)
    bench = Bench(dut, [source, receiver])
    await bench.reset()
    # A word begins one clock after WS changes (I2S bus specification, section 3.1), so a word before the first change is lost.
    await bench.clock(round(2 * CORE["virtual_clock_hz"] / rate))
    bench.to_send = BYTES.copy()
    await bench.until(lambda: not bench.to_send, 20_000)
    await bench.clock(round(2 * CORE["virtual_clock_hz"] / rate))
    report = i2s.check(bench.trace, word_bits=8, sample_rate=rate)
    words = [from_msb(w.bits) for w in report.words]
    dut._log.info(f"result: {words}, first channel {report.words[0].channel}")
    assert within(BYTES, words), words
    report_ok(report)


async def test_i2s_receive(dut, rate):
    pairs = list(zip(BYTES[:12:2], BYTES[1:12:2]))
    bench = Bench(dut, [I2sTransmitter(pairs, 8)])
    await bench.reset()
    await bench.clock(16 * 2 * (len(pairs) + 4))
    report = i2s.check(bench.trace, word_bits=8, sample_rate=rate)
    dut._log.info(f"result: {bench.got}")
    assert within(BYTES[:12], bench.got), bench.got
    report_ok(report)


async def test_jtag(dut, idcode):
    host = JtagHost(1e6)
    bench = Bench(dut, [host], pin_hz=1e6)
    await bench.reset()
    bench.to_send = [0x96]                  # nothing takes it, so it stays on in_data
    host.reset()
    host.dr(0, 32)
    for code, value in ((0xF, 0xB2), (0x8, 0x3C), (0x9, 0x5A)):
        host.ir(code, 4)
        host.dr(value, 8)
    host.idle(4)
    await bench.until(lambda: len(host.results) == 7, 1000)
    await bench.clock(10)
    dut._log.info(f"result: {[hex(r) for r in host.results]}, received {bench.got}")
    assert host.results[0] == idcode
    assert host.results[2] == 0xB2 << 1 & 0xFF, "BYPASS is one bit long"
    assert host.results[4] == 0x96
    report_ok(jtag.check(bench.trace, 4, idcode=idcode, idcode_instruction=0xE))
    assert bench.got == [0x5A], bench.got


async def test_can(dut, rate, own_id, other_id):
    node = CanNode(rate, pins={"tx": "can_rx", "rx": "can_rx"})
    bench = Bench(dut, [node], echo={"can_rx": "can_tx"})
    await bench.reset()
    bit = round(CORE["virtual_clock_hz"] / rate)
    await bench.clock(20 * bit)
    bench.to_send = [0x4F, 0x00, 0xFF, 0x55]
    await bench.until(lambda: node.received, 500 * bit)
    await bench.clock(20 * bit)
    node.send(other_id, b"\xa5\x00\xff")
    await bench.until(lambda: node.sent and len(bench.got) >= 3, 500 * bit)
    await bench.clock(20 * bit)
    dut._log.info(f"result: {node.received}, received {bench.got}, errors {node.errors}")
    report = can.check(bench.trace, rate, "can_rx", node="can_tx")
    report_ok(report)
    assert report.data == [(own_id, b"\x4f\x00\xff\x55"), (other_id, b"\xa5\x00\xff")], report.data
    assert bench.got == [0xA5, 0x00, 0xFF] and not node.errors


async def test_ps2_host(dut):
    keyboard = Ps2Device()
    bench = Bench(dut, [keyboard])
    await bench.reset()
    await bench.clock(200)
    keyboard.send(*BYTES)
    await bench.until(lambda: len(bench.got) == len(BYTES), 40_000)
    await bench.clock(500)
    report = ps2.check(bench.trace)
    report_ok(report)
    assert report.to_host == BYTES == bench.got, bench.got


async def test_onewire_master(dut):
    """Skip ROM and Read Scratchpad, with the commands of the shell: 0Ah reset, 08h and 09h a time slot."""
    sensor = OneWireThermometer()
    bench = Bench(dut, [sensor])
    await bench.reset()
    await bench.clock(20)
    bench.to_send = [0x0A, *(8 | bit for code in (0xCC, 0xBE) for bit in bits_lsb(code, 8)), *[0x09] * 72]
    count = len(bench.to_send)
    await bench.until(lambda: len(bench.got) == count, 200 * count)
    await bench.clock(100)
    bits = [reply & 1 for reply in bench.got]
    data = bytes(from_lsb(bits[i:i + 8]) for i in range(17, count, 8))
    dut._log.info(f"result: presence {bits[0]}, read {data.hex()}")
    report = onewire.check(bench.trace)
    report_ok(report)
    assert bits[0] == 0, "no presence pulse seen"
    assert data == bytes(sensor.scratchpad) + bytes([onewire.crc8(sensor.scratchpad)])
    assert [a.read for a in report.accesses] == [data]


async def test_swd_gateway(dut, dpidr, ap_idr, magic):
    """The registers behind the access port are those of docs/info.md in the repository of the core."""
    host = SwdHost(1e6)
    bench = Bench(dut, [host])
    await bench.reset()
    await bench.clock(20)
    bench.to_send = [0x5A]                  # nothing takes it, so it stays on in_data
    ctrl, select, last = 0x4, 0x8, 0xC
    host.connect()
    host.read(False, 0x0)
    host.write(False, ctrl, 0x5000_0000)
    host.write(False, select, 0)
    host.read(True, 0x0)                    # the answer comes with the next read
    host.read(False, last)
    for address in (0x100, 0x200):
        host.write(True, 0x4, address)
        host.read(True, 0x8)
        host.read(False, last)
    host.write(True, 0x4, 0x201)
    host.write(True, 0x8, 0xA5)
    host.read(False, last)
    await bench.until(lambda: not host._queue and len([r for r in host.results if r[0] != swd.WAIT]) >= 14, 40_000)
    await bench.clock(200)
    dut._log.info(f"result: {[(a, None if d is None else hex(d)) for a, d in host.results]}, uo_out {dut.uo_out.value}")
    done = [data for ack, data in host.results if ack == swd.OK]
    assert len(done) == 14, host.results
    assert (done[0], done[4], done[7], done[10]) == (dpidr, ap_idr, magic, 0x5A)
    assert int(dut.uo_out.value) == 0xA5 & 0x3F
    report_ok(swd.check(bench.trace))


# USB 1.1 table 9-8, and the boot keyboard of appendix E in the HID class definition 1.11
DEVICE = bytes([18, 1, 0x10, 0x01, 0, 0, 0, 8, 0x34, 0x12, 0x78, 0x56, 0, 1, 0, 0, 0, 1])
KEYBOARD = bytes([9, 2, 34, 0, 1, 1, 0, 0xA0, 50, 9, 4, 0, 0, 1, 3, 1, 1, 0, 9, 0x21, 0x11, 0x01, 0, 1, 0x22, 63, 0,
                  7, 5, 0x81, 3, 8, 0, 10])


async def test_usb_host(dut):
    keyboard = UsbDevice({(1, 0): DEVICE, (2, 0): KEYBOARD})
    bench = Bench(dut, [keyboard], rest={"dp": 0, "dm": 1})
    await bench.reset()
    keys = [0x04, 0x1D]
    keyboard.reports[1] += [bytes([0, 0, key, 0, 0, 0, 0, 0]) for key in keys]
    try:
        await bench.until(lambda: len(bench.got) == len(keys), 150_000)
        await bench.clock(2000)
        for _ in range(100):            # end while the line rests, not inside a packet or a keep-alive
            start = bench.time / 1000
            await bench.clock(24)
            if not any(c.time > start for c in bench.trace.changes[-4:]) and bench.level == bench.rest:
                break
    finally:
        # The resets are shorter with SIM_FAST, so their length is not judged.
        report = usb.check(bench.trace, reset_ns=2500)
        dut._log.info(f"result: received {bench.got}, configuration {keyboard.configuration}, address {keyboard.address}")
        dut._log.info(f"result: {[(t.kind, t.result) for t in report.transactions][:40]}")
        for v in report.violations[:10]:
            dut._log.info(f"result: {v.time:.0f} {v.rule} {v.text}, wire {around(bench.trace, v.time, 12e3, 6e3)}")
    assert bench.got == keys, bench.got
    report_ok(report)


TESTS = {
    "uart_alexforencich": lambda dut: test_uart(dut, 115200),
    "simpleuart_picorv32": lambda dut: test_uart(dut, 115200),
    "rxuartlite_zipcpu": lambda dut: test_uart(dut, 115200),
    "txuartlite_zipcpu": lambda dut: test_uart(dut, 115200),
    "uart_rx_ben_marshall": lambda dut: test_uart(dut, 9600),
    "uart_tx_ben_marshall": lambda dut: test_uart(dut, 9600),
    "uart_rx_wangxuan": lambda dut: test_uart(dut, 9600),
    "uart_tx_wangxuan": lambda dut: test_uart(dut, 9600),
    "uart8_hell03end": lambda dut: test_uart(dut, 1200),
    # The select of this shell rises with the last clock edge, see the notes in pool.json.
    "spi_master_nandland": lambda dut: test_spi_controller(dut, 500e3, **{**FLASH, "trail_ns": 0}),
    "spi_master_cs_nandland": lambda dut: test_spi_controller(dut, 500e3, **FLASH),
    "spi_module_janschiefer": lambda dut: test_spi_controller(dut, 500e3, **FLASH),
    "spi_slave_nandland": lambda dut: test_spi_target(dut, 500e3, [[0xA5], [0x3C]], [0xA5, 0x3C], [[0x96], [0x96]], [0x96]),
    # Write 0x5A and 0xC3 to registers 2 and 3 (command 10aaaaaa), then read (00aaaaaa).
    "spireg_opensatellite": lambda dut: test_spi_target(dut, 250e3, [[0x82, 0x5A, 0xC3], [0x02, 0x00]], [0x5A, 0xC3],
                                                        [[0, 0, 0], [0, 0x77]], [0x77]),
    "ws2812_sequence_splinedrive": lambda dut: test_ws2812(dut),
    "i2s_top_tx_matejgomboc": lambda dut: test_i2s_transmit(dut, 7812.5),
    "i2s_top_rx_matejgomboc": lambda dut: test_i2s_receive(dut, 8000),
    "jtaglet_chrispville": lambda dut: test_jtag(dut, 0x10A1_1001),
    "can_top_wangxuan": lambda dut: test_can(dut, 125e3, 0x456, 0x123),
    "ps2_controller_jku": lambda dut: test_ps2_host(dut),
    "sockit_owm_freecores": lambda dut: test_onewire_master(dut),
    "swdcap_disdi": lambda dut: test_swd_gateway(dut, 0x0BA1_1AAB, 0x7472_6976, 0x4344_5753),
    "usb_hid_host_min_nand2mario": lambda dut: test_usb_host(dut),
    "i2c_slave_alexforencich": lambda dut: test_i2c_target(dut, "standard"),
    "i2c_master_alexforencich": lambda dut: test_i2c_controller(dut, "standard", int(os.environ.get("READ", "0"))),
}


@cocotb.test(timeout_time=2, timeout_unit="sec")
async def shell(dut):
    await TESTS[CORE["name"]](dut)
