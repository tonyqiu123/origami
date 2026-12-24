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
from checkers import i2c, spi, uart                                 # noqa: E402
from checkers.models import Eeprom, I2cController, SpiController, SpiFlash, UartPeer      # noqa: E402
from checkers.trace import Trace                                    # noqa: E402

CORE = next(c for c in fetch.load_pool() if c["name"] == os.environ["CORE"])
STEPS = 8       # the models are called this many times in each virtual clock


class Bench:
    """Drives the clock, both byte links and the pins of a shell, and records the pins by their protocol names."""

    def __init__(self, dut, models=(), controls=None):
        """`controls` sets pins that belong to no model: {pin name of the pool entry: level}."""
        self.dut, self.models = dut, list(models)
        self.period = round(1e12 / CORE["virtual_clock_hz"] / STEPS) * STEPS       # ps
        self.pins = {name: self._place(where) for name, where in CORE["pins"].items()}
        self.level = {name: 1 for name in self.pins}
        self.level.update(controls or {})
        self.time = 0               # ps
        self.to_send, self.got = [], []
        self.trace = Trace()
        self.seen = {}
        self.unknown = set()        # outputs that were seen without a value after reset

    @staticmethod
    def _place(where):
        port, bit = where.rstrip("]").split("[")
        return port, int(bit)

    def _outputs(self):
        """What the shell drives now: {pin name: 0, 1 or None}."""
        out = {}
        for name, (port, bit) in self.pins.items():
            if port == "uo_out":
                value = str(self.dut.uo_out.value[bit])
                if value not in "01":       # a register with no reset: keep the resting level, but say so
                    self._note_unknown(name)
                    value = self.level[name]
                out[name] = int(value)
            elif port == "uio":
                enabled = str(self.dut.uio_oe.value[bit]) == "1"
                out[name] = int(self.dut.uio_out.value[bit]) if enabled else None
        return out

    def _note_unknown(self, name):
        if name not in self.unknown:
            self.unknown.add(name)
            self.dut._log.warning(f"measured {name} without a known value after reset")

    def _settle(self):
        """Step the models and work out every wire. An undriven wire keeps what `controls` gave, or 1."""
        now = self.time / 1000
        drives = [self._outputs()] + [m.step(now, self.level) for m in self.models]
        level = dict(self.level)
        for name in self.pins:
            values = {d[name] for d in drives if d.get(name) is not None}
            assert len(values) < 2, f"two drivers on {name} at {now} ns"
            if values:
                level[name] = values.pop()
            elif any(name in d for d in drives):
                level[name] = 1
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

    async def clock(self, count=1):
        """Run whole virtual clocks. The rising edge comes first, then the models see the pins STEPS times."""
        slice_ps = self.period // STEPS
        for _ in range(count):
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
            dut.in_valid.value = int(bool(self.to_send))
            dut.in_data.value = self.to_send[0] if self.to_send else 0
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
        dut.rst.value = 0

    async def until(self, done, clocks):
        """Run until done() is true, at most `clocks` virtual clocks."""
        for _ in range(clocks):
            if done():
                return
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
    "i2c_slave_alexforencich": lambda dut: test_i2c_target(dut, "standard"),
    "i2c_master_alexforencich": lambda dut: test_i2c_controller(dut, "standard", int(os.environ.get("READ", "0"))),
}


@cocotb.test(timeout_time=2, timeout_unit="sec")
async def shell(dut):
    await TESTS[CORE["name"]](dut)
