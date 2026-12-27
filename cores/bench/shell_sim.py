"""Runs one shell of the pool in a simulator against the device models and checkers. Started by run.py, not by hand.

This tests the open core and its shell, not the chip. The same bench can be used on the chip later: only `Pins` knows how the
pins are reached.
"""
import heapq
import os
import random
import sys
from collections import Counter
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[2])]

import fetch                                                        # noqa: E402
from can_sim import test_can_node                                   # noqa: E402
import line_sim                                                     # noqa: E402
import usb_traffic                                                  # noqa: E402
from usb_packets import UsbPackets                                  # noqa: E402
from checkers import can, i2c, i2s, jtag, onewire, ps2, spi, swd, uart, usb, ws2812       # noqa: E402
from checkers.models import (CanNode, ClockStretcher, Eeprom, I2cController, I2sClock, I2sReceiver, I2sTransmitter,      # noqa: E402
                             JtagHost, JtagTap, OneWireThermometer, Ps2Device, SpiController, SpiPeer, SwdHost, UartPeer, UsbDevice,
                             Ws2812Chain)
from checkers.models.base import Model                              # noqa: E402
from checkers.models.can import CanMessage, stuff                   # noqa: E402
from checkers.trace import Trace, bits_lsb, from_lsb, from_msb      # noqa: E402

CORE = dict(next(c for c in fetch.load_all() if c["name"] == os.environ["CORE"]))
VARIANT = int(os.environ.get("VARIANT", "0"))
PARAMETERS = CORE["variants"][VARIANT] if "variants" in CORE else {}        # run.py builds the core with these
if "variant_hz" in CORE:
    CORE["virtual_clock_hz"] = CORE["variant_hz"][VARIANT]
STEPS = 8       # the models are called this many times in each virtual clock
# How many bytes the link between this bench and the design holds, each way. 0 in an ordinary simulator, 16 on the chip, SPEC.md section 5.
LINK = int(os.environ.get("LINK", "0"))
# The clock that the other side makes for a shell whose clk is a pin. With `clock_pin` in the entry that pin is looked at once in every virtual clock,
# and must hold each level for at least one (SPEC.md section 5). A quarter of the virtual clock is two of them for each level.
PIN_HZ = CORE["virtual_clock_hz"] / 4 if "clock_pin" in CORE else 1e6


class Bench:
    """Drives the clock, both byte links and the pins of a shell, and records the pins by their protocol names."""

    def __init__(self, dut, models=(), controls=None, rest=None, echo=None):
        """`controls` sets pins that belong to no model: {pin name of the pool entry: level}. `rest` is the level of a wire that
        nobody drives, 1 if it is not given. echo = {input: output} makes the input 0 whenever that output is 0, as on a CAN bus.
        A model that makes the clock of the shell, for shells whose clk is a pin, runs at PIN_HZ."""
        self.dut, self.models = dut, list(models)
        self.pins = {name: self._place(where) for name, where in CORE["pins"].items()}
        self.clock_pin = next((name for name, (port, _) in self.pins.items() if port == "clk"), None)
        hz = PIN_HZ if "clock_pin" in CORE or CORE["virtual_clock_hz"] == "pin" else CORE["virtual_clock_hz"]
        self.period = round(1e12 / hz / STEPS) * STEPS       # ps
        self.clk = 0                # the level of that pin
        # `lock_on` of the entry: the clock starts anew at these edges of a pin. LOCK=0 leaves it running freely, to show what that breaks.
        lock = CORE.get("lock_on") if int(os.environ.get("LOCK", "1")) else None
        self.lock = lock and (next(name for name, place in self.pins.items() if place == self._place(lock["pin"])),
                              {"rise": (1,), "fall": (0,), "both": (0, 1)}[lock["edges"]], round(lock["after"] * STEPS))
        self.restarts = []          # (ns, step of the clock) of each such edge. Step 0 is the same instant as an edge of the clock
        self.rest = {**{name: 1 for name in self.pins}, **(rest or {})}
        self.echo = echo or {}
        self.level = dict(self.rest)
        self.level.update(controls or {})
        self.both = []              # (ns, uio pin) where the shell and a model drive a wire at once, also if they agree
        self.time = 0               # ps
        self.to_send, self.got = [], []
        self.accept = True          # out_ready. False is a host that does not take its bytes
        self.outputs = []           # (ns, uio pin, 0, 1 or None): what the shell itself drives, each time that changes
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
            self.dut._log.warning(f"measured {name} without a known value after reset ({self.time / 1000:.0f} ns)")

    def _settle(self):
        """Step the models and work out every wire. An undriven wire keeps what `controls` gave, or rests."""
        now = self.time / 1000
        own = self._outputs()
        for name, value in own.items():
            if self.pins[name][0] == "uio" and next((v for _, n, v in reversed(self.outputs) if n == name), "none yet") != value:
                self.outputs.append((now, name, value))
        drives = [own] + [m.step(now, self.level) for m in self.models]
        self.both += [(now, name) for name, value in own.items() if value is not None and any(d.get(name) is not None for d in drives[1:])]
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
        self.dut.out_ready.value = int(self.accept)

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
        """Run whole virtual clocks. The rising edge comes first, then the models see the pins STEPS times. At an edge of `lock` the
        clock starts anew: its next rising edge comes the given time later. If that edge comes at the same instant as a rising edge of
        the clock, the core has seen the level from before."""
        slice_ps = self.period // STEPS
        if self.clock_pin:
            await self._follow_pin(count)
        for _ in range(0 if self.clock_pin else count):
            dut = self.dut
            await self._edge()
            n, spent = 0, 1
            while n < STEPS:
                if n >= STEPS // 2:
                    dut.clk.value = 0
                before = self.level
                self._settle()
                if self.lock:
                    pin, values, after = self.lock
                    if self.level[pin] != before[pin] and self.level[pin] in values:
                        self.restarts.append((self.time / 1000, n))
                        n = STEPS - after
                await self._wait(slice_ps - spent)
                n, spent = n + 1, 0
        self.trace.end = self.time / 1000

    def unused(self, expected):
        """Whether the design has used up none of the bytes `expected`. The link takes LINK bytes ahead of the design, so behind it only the
        rest can be seen here. Each test that asks this also needs the next answer on the wire, where a byte that was used up is missing."""
        return self.to_send == expected[LINK:]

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


def explain(bench, report, before, after, count=2):
    """Put the wires around the first violations in the log, times from the violation: the levels on the wires, then what the shell
    itself drives (None is released)."""
    for v in report.violations[:count]:
        own = [(round(t - v.time), pin, level) for t, pin, level in bench.outputs if v.time - before <= t <= v.time + after]
        bench.dut._log.info(f"result: {v.time:.0f} ns {v.rule}: {v.text}. Wires {around(bench.trace, v.time, before, after)}. Shell {own}")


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
    except AssertionError as err:
        if not can_send:
            raise
        raise AssertionError(f"{err}. The other side heard {peer.received} and {len(peer.errors)} broken characters") from None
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
        # A sender at exactly the right speed asks for nothing: a receiver may then look anywhere in a bit. So the characters come again without a
        # pause, from the slowest and from the fastest sender of ITU-T V.14, section 3 b.
        for error in uart.SENDER_RANGE:
            start = len(bench.got)
            peer.send(BYTES, speed_error=error)
            await bench.clock(round((10 * len(BYTES) / (1 + error) + 6) * bit))
            assert bench.got[start:] == BYTES, f"from a sender that is {100 * error:+.1f} % off: {bench.got[start:]}"
        dut._log.info(f"measured right bytes from senders that are {' and '.join(f'{100 * e:+.1f} %' for e in uart.SENDER_RANGE)} off")


async def test_spi_controller(dut, hz, **limits):
    """These controllers send one byte for each select. A flash answers from the second byte on, so with one the controller only ever hears a wire
    that nobody drives. The other side here is a microcontroller in slave mode, which sends while it listens. A core with variants has its mode from
    there, all others run in mode 0. The mode says at which level SCK rests and at which edge both sides take a bit, for the other side and for the
    checker. The shortest select times are the same in all modes. They are those of a flash, which itself knows only the modes 0 and 3."""
    mode = PARAMETERS.get("MODE", 0)
    replies = [0x2C, *BYTES[::-1]]
    peer = SpiPeer(mode, replies)
    bench = Bench(dut, [peer])
    await bench.reset()
    await bench.clock(10)
    bench.to_send = [0x9F, *BYTES]
    await bench.until(lambda: len(bench.got) == 1 + len(BYTES), 100 * (1 + len(BYTES)))
    await bench.clock(20)
    report = spi.check(bench.trace, mode, **limits)
    report_ok(report)
    assert report.mosi == [0x9F, *BYTES]
    assert peer.received == report.mosi and not peer.cut, f"the other side took {peer.received} and {peer.cut} cut bytes, on the wire was {report.mosi}"
    assert report.miso == replies, f"MISO had {report.miso}, need {replies}"
    assert bench.got == replies, f"received {bench.got}, the other side sent {replies}"
    assert report.clock_hz > 0.99 * hz
    # One select without a clock edge is allowed before the first byte, and nowhere else. checkers/DISPUTES.md, 1.
    transfers = spi.used_transfers(report, bench.trace)
    assert [len(t.mosi) for t in transfers] == [1] * (1 + len(BYTES))

    # A byte may also come when the controller has been at rest, in any clock. If a divider makes SCK and never stops, the byte finds it in any of
    # its phases, and the target needs its lead time in all of them. SCK is a quarter of the clock here, so there are four phases. The bytes are
    # offered 129, 130, 131 ... clocks after each other: that meets each phase of a divider that runs since the reset and of one that starts
    # anew with each byte. Every reply but the second starts with a 0, and MISO rests at 1, so a bit that is taken too early is seen.
    late, answers = BYTES[:8], BYTES[5:]
    peer.replies += answers
    offered = []
    for n, byte in enumerate(late):
        offered.append(round(bench.time / 1000))
        bench.to_send = [byte]
        await bench.clock(129 + n)
    report = spi.check(bench.trace, mode, **limits)
    dut._log.info(f"result: after a pause {late} were offered at {offered} ns, received {bench.got[len(replies):]}")
    clock_ns = 1e9 / CORE["virtual_clock_hz"]
    explain(bench, report, 4 * clock_ns, 4 * clock_ns)
    report_ok(report)
    sent = [0x9F, *BYTES, *late]
    assert report.mosi == sent, f"after a pause: on the wire was {report.mosi}, need {sent}"
    assert peer.received == sent and not peer.cut, f"after a pause: the other side took {peer.received} and {peer.cut} cut bytes, need {sent}"
    assert bench.got == replies + answers, f"after a pause: received {bench.got}, the other side sent {replies + answers}"
    transfers = spi.used_transfers(report, bench.trace)
    assert [len(t.mosi) for t in transfers] == [1] * len(sent), "after a pause: not one byte for each select"
    edges = [[t for t, _ in bench.trace.wave("sck").edges(s.start, s.end)] for s in transfers]
    dut._log.info(f"measured mode {mode}, half a period of SCK is {5e8 / report.clock_hz:.0f} ns. The select falls {min(e[0] - s.start for e, s in zip(edges, transfers)):.0f} ns "
                  f"before the first edge, rises {min(s.end - e[-1] for e, s in zip(edges, transfers)):.0f} ns after the last one, and is 1 for "
                  f"{min(b.start - a.end for a, b in zip(transfers, transfers[1:])):.0f} ns or more")


async def test_spi_target(dut, hz, frames, expect_out, expect_miso, preload=()):
    host = SpiController(0, hz, gap=8)
    bench = Bench(dut, [host])
    await bench.reset()
    await bench.clock(20)
    bench.to_send = list(preload)
    await bench.clock(20)
    for frame in frames:
        host.transfer(frame)
    # Then a select that ends inside a byte. Its bits are lost, and all goes on as before.
    host.transfer([0xFF], bits=3)
    for frame in frames:
        host.transfer(frame)
    await bench.until(lambda: len(host.results) == 2 * len(frames) + 1, 100_000)
    await bench.clock(20)
    assert bench.got == 2 * expect_out, bench.got
    assert [r.received for r in host.results] == [*expect_miso, [], *expect_miso], host.results
    report = spi.check(bench.trace, 0)
    assert [v.rule for v in report.violations].count("spi.word") == 1, "the select that ends inside a byte"
    report.violations = [v for v in report.violations if v.rule != "spi.word"]
    report_ok(report)
    if bench.pins["miso"][0] == "uio":          # an output that is always driven cannot let go of the wire
        clock_ns = 1e9 / CORE["virtual_clock_hz"]
        check_driven(bench, "miso", "cs_n", clock_ns * (1 + 1 / STEPS) + 1)
    dut._log.info("measured the right bytes both ways")


async def test_i2c_target(dut, speed, f_scl=None):
    host = I2cController(speed, f_scl)
    bench = Bench(dut, [host])
    await bench.reset()
    await bench.clock(20)
    bench.to_send = [0x12, 0xED]
    host.write(0x50, [0x35, 0xC8, 0x00])            # no byte but the last is the same backwards
    host.read(0x51, 1)
    host.read(0x50, 2)
    await bench.until(lambda: len(host.results) == 3, 20_000)
    await bench.clock(20)
    assert [r.ok for r in host.results] == [True, False, True], host.results
    assert host.results[2].data == [0x12, 0xED]
    assert bench.got == [0x35, 0xC8, 0x00], bench.got
    bench.to_send = [0x2F, 0x9B]
    host.write_read(0x50, [0x6B], 2)                # a repeated START between the two parts, UM10204 3.1.10
    await bench.until(lambda: len(host.results) == 4, 20_000)
    await bench.clock(20)
    assert host.results[3].ok and host.results[3].data == [0x2F, 0x9B] and bench.got[3:] == [0x6B], \
        f"a repeated START: {host.results[3]}, received {bench.got[3:]}"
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
    await bench.clock(400 * (LINK + 1))         # each byte is one message, and LINK more of them can still wait in the link
    report = i2c.check(bench.trace, speed)
    periods = [b - a for (a, _), (b, _) in zip(*[list(bench.trace.wave("scl").edges(value=1))[i:] for i in (0, 1)])]
    dut._log.info(f"SCL runs at {1e6 / min(periods):.1f} kHz")
    report_ok(report)
    if read:
        assert [m.data for m in report.messages] == [[0x5A], [0x81], [0x00], [0xFF]], report.messages
        assert bench.got == [0x5A, 0x81, 0x00, 0xFF]
    else:
        assert [m.data for m in report.messages] == [[3], [1], [2], [0]], report.messages


async def test_i2c_registers(dut):
    """The bytes of a message are those of the comment in shells/i2c_master_chance189.v, two of data each way. The bus is judged by UM10204: what a
    controller does with a target that acknowledges, and then, UM10204 3.1.6, with one that does not."""
    clocks = 500                    # of the shell in one of SCL
    rom = AwkwardEeprom(write_ns=0)
    rom.memory[0x22] = 0x4F
    bench = Bench(dut, [rom])
    await bench.reset()
    await bench.clock(20)

    async def play(*messages):
        """Each is (address, place, two bytes to write or none, the bytes that have to come back). Gives what was on the bus."""
        begin, since = len(bench.got), len(i2c.check(bench.trace).messages)
        bench.to_send = [value for address, place, data, _ in messages for value in (address << 1 | (not data), place, *data)]
        need = [value for *_, replies in messages for value in replies]
        await bench.until(lambda: len(bench.got) >= begin + len(need), 60 * clocks * len(messages))
        await bench.clock(clocks)
        assert bench.got[begin:] == need, f"came back: {bench.got[begin:]}, need {need}"
        assert not any(value == 1 for _, _, value in bench.outputs), "a line of the bus is driven to 1"
        report = i2c.check(bench.trace)
        explain(bench, report, 1e6, 1e6)
        report_ok(report)
        return [(m.address, m.read, m.ack, m.data, m.stop) for m in report.messages[since:]]

    seen = await play((0x50, 0x20, [0x35, 0xC8], [0]), (0x50, 0x21, [], [0xC8, 0x4F, 0]), (0x50, 0x22, [0x00, 0xFF], [0]), (0x50, 0x22, [], [0x00, 0xFF, 0]))
    need = [(0x50, False, True, [0x20, 0x35, 0xC8], True),
            (0x50, False, True, [0x21], False), (0x50, True, True, [0xC8, 0x4F], True),        # the place, a repeated START, the data
            (0x50, False, True, [0x22, 0x00, 0xFF], True),
            (0x50, False, True, [0x22], False), (0x50, True, True, [0x00, 0xFF], True)]
    assert seen == need, f"on the bus were {seen}, need {need}"
    rises = [t for t, _ in bench.trace.wave("scl").edges(value=1)]
    dut._log.info(f"measured SCL at {1e9 / min(b - a for a, b in zip(rises, rises[1:])):.0f} Hz")

    # Nobody at that address, and a target that refuses the first byte of data. The bytes that are left over must not turn up in the message after.
    seen = await play((NOBODY, 0x20, [0x01, 0x02], [1]), (0x50, 0x24, [REFUSED, 0x03], [1]), (0x50, 0x20, [], [0x35, 0xC8, 0]))
    need = [(NOBODY, False, False, []), (0x50, False, True, [0x24, REFUSED]), (0x50, False, True, [0x20]), (0x50, True, True, [0x35, 0xC8])]
    assert [m[:4] for m in seen] == need, f"on the bus were {seen}, need {need}"        # after a refusal a STOP or a repeated START, as the controller likes
    dut._log.info(f"measured {len(bench.got)} replies")


# Commands of own/i2c_controller.v, from the comment at its top
START, READ, STOP, LAST = 1, 2, 4, 8
NOBODY, REFUSED = 0x42, 0xEE


class AwkwardEeprom(Eeprom):
    """Does not acknowledge the data byte REFUSED. A target may do that, UM10204 3.1.6.

    With `holds` it also stretches every LOW of SCL, for those times in turn, and moves SDA only early_ns before it lets go of SCL.
    Table 10, note 4, allows that, down to the set-up time. The signal `hold` in the trace is 0 while it holds SCL."""
    holds, early_ns, trace, turn = (), 0.0, None, 0

    def _accept(self, value):
        return (self._state == "address" or value != REFUSED) and super()._accept(value)

    def on_change(self, old, new):
        if old["scl"] and not new["scl"] and self.holds:
            hold = self.holds[self.turn % len(self.holds)]
            self.turn += 1
            self.data_ns = hold - self.early_ns
            self.drive("scl", 0)
            self.drive("scl", None, hold)
            self.trace.add(self.now, "hold", 0)
            self.at(self.now + hold, lambda: self.trace.add(self.now, "hold", 1))
        super().on_change(old, new)


def i2c_write(address, data, end=STOP):
    """(command, byte to write) for the address and each byte. `end` goes with the last one, 0 leaves the message open."""
    out = [(START, address << 1), *((0, value) for value in data)]
    return [*out[:-1], (out[-1][0] | end, out[-1][1])]


def i2c_read(address, count, end=STOP):
    return [(START, address << 1 | 1), *[(READ, None)] * (count - 1), (READ | LAST | end, None)]


def i2c_script(first):
    """[(commands, replies, messages on the bus)], a message is (address, read, acknowledged, bytes, ended by a STOP)."""
    data = [first, 0x00, 0xFF, 0x55]
    nobody = (NOBODY, False, False, [], True)
    return [
        (i2c_write(0x50, [0x20, *data]), [0] * 6, [(0x50, False, True, [0x20, *data], True)]),
        # a random read of the memory: write the pointer, repeated START, read. The last byte is not acknowledged
        (i2c_write(0x50, [0x20], 0) + i2c_read(0x50, 4), [0, 0, 0, *data],
         [(0x50, False, True, [0x20], False), (0x50, True, True, data, True)]),
        (i2c_read(0x50, 1), [0, 0xA5], [(0x50, True, True, [0xA5], True)]),
        (i2c_read(0x50, 2, 0) + i2c_write(0x50, [0x24, 0xA5]), [0, 0x01, 0x80, 0, 0, 0],
         [(0x50, True, True, [0x01, 0x80], False), (0x50, False, True, [0x24, 0xA5], True)]),
        # nobody there, with a STOP asked for and without
        (i2c_write(NOBODY, []), [1], [nobody]),
        (i2c_write(NOBODY, [], 0), [1], [nobody]),
        ([(START, NOBODY << 1 | 1)], [1], [(NOBODY, True, False, [], True)]),
        (i2c_write(0x50, [0x30, 0x01, REFUSED], 0), [0, 0, 0, 1], [(0x50, False, True, [0x30, 0x01, REFUSED], True)]),
    ]


async def test_i2c_commands(dut):
    """The commands, the replies and the clock that restarts at SCL are those of the comment in own/i2c_controller.v. The bus is judged by
    UM10204."""
    speed = "fast" if PARAMETERS["FAST"] else "standard"
    limits, clock_ns = i2c.LIMITS[speed], 1e9 / CORE["virtual_clock_hz"]
    # The slowest data that the mode allows. The model sees SCL and acts on whole steps of the bench, so up to two of them later.
    rom = AwkwardEeprom(write_ns=0, data_ns=limits.vd_dat - 2 * clock_ns / STEPS)
    rom.memory[0x24:0x27] = b"\xa5\x01\x80"
    holder = ClockStretcher()
    bench = Bench(dut, [rom, holder])
    rom.trace = bench.trace
    bench.trace.add(0.0, "hold", 1)
    await bench.reset()
    await bench.clock(20)
    expected = []

    async def play(first, apart=0):
        """All commands at once, or each byte only `apart` clocks after the reply before it."""
        script = i2c_script(first)
        commands = [c for part, _, _ in script for c in part]
        replies = [r for _, part, _ in script for r in part]
        expected.extend(m for _, _, part in script for m in part)
        start = len(bench.got)
        if apart:
            for n, command in enumerate(commands, 1):
                for value in command:
                    bench.to_send += [] if value is None else [value]
                    await bench.clock(apart)
                await bench.until(lambda: len(bench.got) >= start + n, 5000)
        else:
            bench.to_send = [value for command in commands for value in command if value is not None]
            await bench.until(lambda: len(bench.got) >= start + len(commands), 5000 * len(commands))
        await bench.clock(20)
        dut._log.info(f"result: {bench.got[start:]}, holds {holder.holds[:3]}, {bench.time / 1e6:.0f} us")
        for n, (reply, need) in enumerate(zip(bench.got[start:], replies, strict=True)):
            assert reply == need, f"reply {n} is {reply:#x}, need {need:#x}"
        assert list(rom.memory[0x20:0x24]) == [first, 0x00, 0xFF, 0x55]

    await play(0x5A)
    rises = [t for t, _ in bench.trace.wave("scl").edges(value=1)]
    periods = sorted(b - a for a, b in zip(rises, rises[1:]))
    dut._log.info(f"measured SCL at {1e6 / periods[len(periods) // 2]:.1f} kHz")
    assert periods[len(periods) // 2] <= 1.01e9 / limits.f_scl, "slower than the speed that the core promises"
    await play(0x81, apart=7)

    # A host that takes no reply. The link holds LINK of them, the one after that waits in the core with the same value, and the next byte
    # does not begin: LINK + 1 bytes go over the wire, and then SCL stands still. The host reads again, and every reply is there in order.
    data = bytes([0x77, 0x01, 0xFE, 0x80, 0x3C, 0xC3, 0x0F, 0xF0, *(0x91 + 7 * n for n in range(LINK))])
    rom.memory[0x28:0x28 + len(data)] = data
    first, count = len(bench.got), LINK + 2
    bench.to_send = [value for command in i2c_write(0x50, [0x28]) for value in command]
    await bench.until(lambda: len(bench.got) >= first + 2, 5000)
    await bench.clock(20)
    bench.accept = False
    bench.to_send = [value for command in i2c_read(0x50, count) for value in command if value is not None]
    rises = len(list(bench.trace.wave("scl").edges(value=1)))
    offered = []
    for _ in range(300 * (LINK + 1)):
        await bench.clock()
        if str(dut.out_valid.value) == "1" or offered:
            offered.append((str(dut.out_valid.value), str(dut.out_data.value)))
    assert offered and set(offered) == {("1", "00000000")}, f"the reply does not wait: {sorted(set(offered))}"
    clocks = len(list(bench.trace.wave("scl").edges(value=1))) - rises
    assert clocks == 9 * (LINK + 1), f"the host takes no reply, and {clocks} clocks of SCL came, need {9 * (LINK + 1)}: 9 for each reply that has a place"
    bench.accept = True
    await bench.until(lambda: len(bench.got) >= first + 3 + count, 5000)
    await bench.clock(20)
    assert bench.got[first:] == [0, 0, 0, *data[:count]], f"after a wait the replies are {bench.got[first:]}, need {[0, 0, 0, *data[:count]]}"
    expected += [(0x50, False, True, [0x28], True), (0x50, True, True, list(data[:count]), True)]

    # Another device holds SCL low after every fall: from one clock less than the core's own LOW to three clocks more, in steps of an
    # eighth, so that it lets go at every point between two clocks of the core. Then much longer, then now and then for 1 ms.
    stretched = bench.time / 1000
    wave = bench.trace.wave("scl")
    low = sorted(wave.next_edge(t, 1) - t for t, _ in list(wave.edges(value=0))[:20])[10]
    holder.holds = [low + (n / STEPS - 1) * clock_ns for n in range(4 * STEPS + 1)]
    await play(0x3C)
    if bench.lock:
        own = {time for time, pin, value in bench.outputs if pin == "scl" and value is None}
        steps = Counter(n for time, n in bench.restarts if time not in own)
        assert set(steps) == set(range(STEPS)), f"SCL did not rise at every step of a clock: {steps}"
    holder.holds = [low + 20 * clock_ns]
    await play(0xC3)
    holder.holds = [0] * 60 + [1e6]
    await play(0x18)
    holder.holds = []

    # The target itself stretches, over the same range, and its data come as late as they may.
    usual, rom.early_ns = rom.data_ns, limits.su_dat + clock_ns / STEPS
    rom.holds = [low + n / STEPS * clock_ns for n in range(3 * STEPS + 1)]
    await play(0x24)
    rom.holds, rom.data_ns = [], usual
    await play(0x01)

    assert not any(value == 1 for _, _, value in bench.outputs), "a line of the bus is driven to 1"
    report = i2c.check(bench.trace, speed, stretch="hold")
    explain(bench, report, 4 * clock_ns, clock_ns)
    dut._log.info(f"result: {len(report.violations)} violations of {sorted(report.rules)}, "
                  f"{sum(v.time < stretched for v in report.violations)} of them before a device held SCL")
    seen = [(m.address, m.read, m.ack, m.data, m.stop) for m in report.messages]
    assert seen == expected, next((n, a, b) for n, (a, b) in enumerate(zip(seen + [None], expected + [None])) if a != b)
    report_ok(report)


def check_driven(bench, name, select, late_ns):
    """The shell drives `name` while `select` is 0 and not otherwise, each at most late_ns after select changes."""
    wave = bench.trace.wave(select)
    states = [(time, value is not None) for time, pin, value in bench.outputs if pin == name]
    changes = [b for a, b in zip(states, states[1:]) if a[1] != b[1]]
    for time, driven in changes:
        edge = wave.last_edge(time)
        assert edge is not None and time - edge <= late_ns and driven == (wave.at(time) == 0), \
            f"{name} {'driven' if driven else 'released'} at {time:.0f} ns, last change of {select} at {edge} ns"
    for edge, level in wave.edges(stop=bench.trace.end - late_ns):
        state = [driven for time, driven in states if time <= edge + late_ns][-1]
        assert state == (level == 0), f"{name} is {'driven' if state else 'not driven'} {late_ns:.0f} ns after {select} became {level} at {edge:.0f} ns"


async def test_spi_four_modes(dut):
    """A target with a byte link, as in the comment of own/spi_target.v. The shortest lead, trail and idle times are those of the
    Block Guide, half a clock cycle."""
    mode, clock_ns = PARAMETERS["MODE"], 1e9 / CORE["virtual_clock_hz"]
    host = SpiController(mode, 1e6)
    bench = Bench(dut, [host])
    await bench.reset()
    await bench.clock(10)
    sent = []               # the bytes that must come out on out_*
    selects = []            # for each result of the host: did it have a select?

    def queue(words, bits=None, select=True, taken=True):
        host.transfer(words, bits, select)
        selects.append(select)
        if select and taken and bits is None:
            sent.extend(words)

    async def finish():
        await bench.until(lambda: len(host.results) == len(selects), 100_000)
        await bench.clock(4)

    async def run(*frames):
        """Each frame is the words of one select. Returns what came back in each."""
        for words in frames:
            queue(words)
        await finish()
        return [r.received for r in host.results[-len(frames):]]

    assert await run(BYTES) == [[0] * len(BYTES)], "nothing was offered, so zeros go back"

    back = [0x81, 0x00, 0xFF, 0x7E, 0x01, 0x80, 0x55, 0xAA, 0x3C, 0xC3]
    bench.to_send = back.copy()
    await bench.clock(2)
    got = await run(BYTES[:3], BYTES[3:4], BYTES[4:9])
    assert got == [back[:3], back[3:4], back[4:9]], f"went back: {got}"
    assert bench.unused(back[9:]), "a byte whose first bit was not clocked is used up"
    queue([])                               # a select without a clock edge
    queue([0x12, 0x34], select=False)       # a clock for another target
    await finish()
    assert bench.unused(back[9:]), "a byte is used up without a clock edge in a select"
    got = await run([0x99])
    assert got == [back[9:]], f"a byte was used up without need: the next answer is {got}, need {[back[9:]]}"

    # A select that ends inside a byte: the bits are dropped, and the next select starts with a whole byte.
    for bits in range(1, 8):
        bench.to_send = [0xF0 | bits, 0x20 | bits]
        await bench.clock(2)
        queue([0xFF], bits)
        got = await run([0xA0 | bits])
        assert got == [[0x20 | bits]], f"after a select of {bits} bits: {got}"

    # One byte, offered later and later during a select of two bytes. It goes back whole, once, in this select or the next.
    for late in range(56):
        value = late * 37 % 255 + 1
        queue([0x11, 0x22])
        await bench.clock(late)
        offered = bench.time / 1000
        bench.to_send = [value]
        await finish()
        now = host.results[-1]
        after = (await run([0x33, 0x44]))[0]
        assert [b for b in now.received + after if b] == [value], \
            f"offered {offered - now.time:.0f} ns after select fell: {value:#x} came back as {now.received} and {after}"
        if offered < now.time + 15 * host.half - 2 * clock_ns:
            assert value in now.received, f"offered {offered - now.time:.0f} ns after select fell, only sent in the next select"
        assert not bench.to_send

    for rate in (130e3, 330e3):
        host.half = 5e8 / rate
        bench.to_send = back.copy()
        await bench.clock(2)
        assert await run(BYTES[:4], BYTES[4:10]) == [back[:4], back[4:]]
    host.half = 500.0

    assert bench.got == sent, f"came out: {bench.got[:4]}, need {sent[:4]}"
    # A host that does not take its bytes: each is offered for one clock and is lost. Behind a link the first LINK bytes wait for the host.
    bench.accept, valid = False, 0
    words = [n + 1 for n in range(LINK + 3)]
    queue(words, taken=False)
    sent.extend(words[:LINK])
    for _ in range(round((8 * len(words) + 6) * 1e3 / clock_ns)):       # bits of 1 us, and some more
        await bench.clock()
        valid += str(dut.out_valid.value) == "1"
    assert len(host.results) == len(selects)
    bench.accept = True
    await run([0x04])
    assert LINK or valid == 3, f"out_valid was 1 for {valid} clocks, for 3 bytes"
    assert bench.got == sent, f"after a host that takes nothing: {bench.got[-9:]}, need {sent[-9:]}"

    report = spi.check(bench.trace, mode, shared_bus=True)
    cut = [v for v in report.violations if v.rule == "spi.word"]
    assert len(cut) == 7, "the seven selects that end inside a byte"
    report.violations = [v for v in report.violations if v not in cut]
    explain(bench, report, 2 * clock_ns, clock_ns)
    report_ok(report)
    assert [t.miso for t in report.transfers] == [r.received for r, select in zip(host.results, selects) if select]
    check_driven(bench, "miso", "cs_n", clock_ns * (1 + 1 / STEPS) + 1)
    dut._log.info(f"measured {len(report.transfers)} selects in mode {mode}, SCK up to {report.clock_hz / 1e6:.2f} MHz")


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
    # Two words without a pause between them are the data of two LEDs, and the core does not know where a refresh ends. So the pause, 50 us or more, is
    # kept here: the second colour is offered when the LED has taken the first one over. checkers/DISPUTES.md, 16
    colours = [(0x12, 0xFF, 0x00), (0x80, 0x01, 0xA5)]
    for n, (red, green, blue) in enumerate(colours, 1):
        bench.to_send += [green, red, blue]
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
    # Four more words, and one for each byte that can still wait in the link. A sample has two words, left and right.
    await bench.clock(round((4 + LINK) / 2 * CORE["virtual_clock_hz"] / rate))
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
    # The link does not say which word is the left one. Its place does: the shell promises left and right in turn.
    first = next(n for n in range(len(bench.got)) if bench.got[n:n + 12] == BYTES[:12])
    assert first % 2 == 0, f"left and right have changed places: the first left word is number {first} of {bench.got}"
    report_ok(report)


async def test_jtag(dut, idcode):
    host = JtagHost(PIN_HZ)
    bench = Bench(dut, [host])
    await bench.reset()
    bench.to_send = [0x96]                  # nothing takes it, so it stays on in_data
    host.reset()
    host.dr(0, 32)
    for code, value in ((0xF, 0xB2), (0x8, 0x3C), (0x9, 0x35)):         # 0x35 is another byte if it is read backwards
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
    assert bench.got == [0x35], bench.got
    dut._log.info(f"measured {len(host.results)} scans, TCK at {PIN_HZ / 1000:.0f} kHz")


def quiet(host):
    """The host has nothing left to do."""
    return not host._queue and host.next_time is None


class ShadowTap(JtagTap):
    """Follows the pins with the model of a test access port and compares TDO at every rising edge of TCK in a Shift state.
    `offered` is the byte that Capture-DR takes with the instruction DATA, None if the bench does not know it."""
    inputs = ("tck", "tms", "tdi", "tdo")
    outputs = {}

    def __init__(self, idcode, data):
        super().__init__(4, idcode, 1, {data: [8, 0]})
        self.data, self.offered = data, None
        self.samples, self.wrong = [], []       # (ns, state) of each rising edge, (ns, state, wanted, seen) of each wrong bit

    def drive(self, pin, level, delay=0.0):
        pass

    def _capture(self):
        if self.state == "Capture-DR" and self.instruction == self.data:
            return [None] * 8 if self.offered is None else bits_lsb(self.offered, 8)
        return super()._capture()

    def on_change(self, old, new):
        if new["tck"] and not old["tck"]:
            self.samples.append((self.now, self.state))
            if self.state.startswith("Shift") and self._shift[0] not in (None, old["tdo"]):
                self.wrong.append((round(self.now), self.state, self._shift[0], old["tdo"]))
        super().on_change(old, new)


def way_to(state):
    """The shortest TMS sequence from Run-Test/Idle to a state."""
    ways = {"Run-Test/Idle": []}
    while state not in ways:
        for known, way in list(ways.items()):
            for tms in (0, 1):
                ways.setdefault(jtag.STATES[known][tms], [*way, tms])
    return ways[state]


async def test_jtag_target(dut):
    """The interface is that of own/README.md. The wire is judged by TI SSYA002C, the primer on IEEE 1149.1, because the text of the
    standard is not free. So nothing here says that the core follows a clause of the standard which the primer leaves out."""
    idcode, data = PARAMETERS.get("IDCODE", 0x10A1_1001), 2
    host, shadow = JtagHost(5e5), ShadowTap(idcode, data)
    bench = Bench(dut, [host, shadow])
    await bench.reset()
    await bench.clock(10)

    async def run():
        """Do what was queued. Returns what the scans read."""
        start = len(host.results)
        await bench.until(lambda: quiet(host), 200_000)
        await bench.clock(10)
        assert not shadow.wrong, f"(ns, state, wanted, seen): {shadow.wrong[:3]}"
        return host.results[start:]

    host.raw([(0, 1)])                      # it starts in Test-Logic-Reset, so IDCODE is there without a reset
    host.dr(0, 32)
    assert await run() == [idcode]
    begin = bench.time / 1000

    host.reset()
    host.dr(0x5A << 32 | 0x1234_5678, 40)   # behind the 32 bits comes what was shifted in first
    assert await run() == [0x78 << 32 | idcode]
    for code in [n for n in range(16) if n != data]:
        host.ir(code, 4)
        host.dr(0xB2, 8)
        captured, read = await run()
        assert captured == 1, f"the instruction register reads {captured:04b}"
        assert read == (idcode & 0xFF if code == 1 else 0xB2 << 1 & 0xFF), f"instruction {code:04b} reads {read:#x}"

    # DATA: a byte each way for every scan. A byte that comes after Capture-DR waits for the next scan.
    assert not bench.got
    bench.to_send = [0x96, 0x00, 0xFF, 0x01]
    host.ir(15, 4)
    host.dr(0, 16)
    host.ir(data, 4)
    await run()
    assert bench.unused([0x96, 0x00, 0xFF, 0x01]), "a byte is used up without Capture-DR of the instruction DATA"
    for pause, write, read in ((0, 0x3C, 0x96), (3, 0x80, 0x00), (0, 0x01, 0xFF), (1, 0xFF, 0x01), (0, 0x00, 0x00)):
        host.pause = pause
        host.dr(write, 8)
        assert await run() == [read] and bench.got[-1:] == [write], \
            f"the scan read {host.results[-1]:#x}, need {read:#x}. {write:#x} went in, and {bench.got} came out"
    host.pause = 0
    host.dr(0xA53, 12)                      # longer than the register: the last eight bits stay
    await bench.clock(30)                   # 25 us, which is inside the scan
    bench.to_send = [0x69]
    assert await run() == [0x300] and bench.got[-1] == 0xA5 and bench.unused([0x69]), (host.results[-1], bench.got)
    host.dr(0x11, 8)
    assert await run() == [0x69]
    assert bench.got == [0x3C, 0x80, 0x01, 0xFF, 0x00, 0xA5, 0x11], bench.got

    # Five clocks with TMS at 1 reset it from every state.
    for state in jtag.STATES:
        host.ir(15, 4)
        host.raw([(tms, 1) for tms in way_to(state)])
        await run()
        assert shadow.state == state
        host.reset()
        host.dr(0, 32)
        assert await run() == [idcode], f"after a reset from {state}"

    # A walk through all states. The shadow compares each bit of TDO, and what leaves on out_*.
    draw, before = random.Random(1), len(bench.got)
    shadow.offered, shadow.writes = 0, []
    host.raw([(int(draw.random() < 0.4), draw.getrandbits(1)) for _ in range(6000)])
    host.raw([(1, 1)] * 5 + [(0, 1)])
    await run()
    assert {state for _, state in shadow.samples} == set(jtag.STATES)
    assert bench.got[before:] == [value for _, value in shadow.writes], (bench.got[before:], shadow.writes)

    # TDO is driven at each edge that shifts, at no other, and it is switched on and off only behind a falling edge.
    clock, late = bench.trace.wave("tck"), 1e9 / CORE["virtual_clock_hz"] * (1 + 1 / STEPS) + 1
    states = [(time, value is not None) for time, pin, value in bench.outputs if pin == "tdo"]
    for time, state in shadow.samples:
        driven = [on for at, on in states if at < time][-1:]
        assert driven == [state.startswith("Shift")], f"TDO is {'driven' if driven == [True] else 'released'} at {time:.0f} ns in {state}"
    for (_, was), (time, driven) in zip(states, states[1:]):
        edge = clock.last_edge(time)
        assert was == driven or (clock.at(time) == 0 and time - edge <= late), \
            f"TDO {'driven' if driven else 'released'} at {time:.0f} ns, last edge of TCK at {edge:.0f} ns to {clock.at(time)}"

    report = jtag.check(cut(bench.trace, begin), 4, idcode=idcode, idcode_instruction=1)
    # The reset out of Shift-IR and the walk make instruction scans of the wrong length. That is the host and not the core.
    report.violations = [v for v in report.violations if v.rule != "jtag.ir_length"]
    explain(bench, report, 4000, 1000)
    report_ok(report)
    dut._log.info(f"measured {len(report.scans)} scans, {len(shadow.writes)} random bytes, {len(shadow.samples)} clocks of TCK")


def cut(trace, start):
    """The trace from `start` on, with the levels of that time."""
    out = Trace()
    for name in {c.signal for c in trace.changes}:
        out.add(start, name, trace.wave(name).at(start))
    for change in trace.changes:
        if change.time > start:
            out.add(*change)
    out.end = trace.end
    return out


async def test_can(dut, rate, own_id, other_id):
    node = CanNode(rate, pins={"tx": "can_rx", "rx": "can_rx"})
    bench = Bench(dut, [node], echo={"can_rx": "can_tx"})
    await bench.reset()
    bit = round(CORE["virtual_clock_hz"] / rate)
    await bench.clock(20 * bit)
    bench.to_send = [0x4F, 0x00, 0xFF, 0x55]
    await bench.until(lambda: node.received, 500 * bit)
    await bench.clock(20 * bit)
    node.send(other_id, b"\x35\x00\xc8")
    await bench.until(lambda: node.sent and len(bench.got) >= 3, 500 * bit)
    await bench.clock(20 * bit)
    dut._log.info(f"result: {node.received}, received {bench.got}, errors {node.errors}")
    report = can.check(bench.trace, rate, "can_rx", node="can_tx")
    report_ok(report)
    assert report.data == [(own_id, b"\x4f\x00\xff\x55"), (other_id, b"\x35\x00\xc8")], report.data
    assert bench.got == [0x35, 0x00, 0xC8] and not node.errors, (bench.got, node.errors)


class BitSender(Model):
    """Another CAN node, reduced to its bits. It sends at its own speed and follows nobody, and it reads the bus at its own sample points."""
    inputs = ("rx",)
    outputs = {"tx": 1}

    def __init__(self, bit_ns, pins):
        super().__init__(pins)
        self.bit, self.read = bit_ns, []

    def send(self, start, bits, speed=0.0, shape=None):
        """`shape(bit, before)` gives the levels of a bit as [(part of the bit at which it begins, level)]. Without it a bit has one level."""
        bit, before, self.read = self.bit / (1 + speed), 1, []
        for n, value in enumerate(bits):
            for part, level in shape(value, before) if shape else [(0, value)]:
                self.at(start + (n + part) * bit, lambda level=level: self.drive("tx", level))
            self.at(start + (n + 0.8) * bit, lambda: self.read.append(self.pins["rx"]))
            before = value


# What a bit may look like on the wire with a receiver that reads it once, at 0.8, and synchronises by the rules of clause 10. (bit, bit before it) -> levels
SHAPES = {
    "bits that are right only from 0.6 to 0.94": lambda bit, before: [(0, 0), (0.94, 1)] if not bit else [(0, 0), (0.6, 1)] if not before else [(0, 1)],
    "an edge after a bit that was 0 already (rule 2)": lambda bit, before: [(0, 1), (0.6, 0)] if not bit and not before else [(0, bit)],
    "two edges at the start of a bit (rule 1)": lambda bit, before: [(0, 0), (0.1, 1), (0.2, 0)] if before and not bit else [(0, bit)],
}


def same_bits(what, heard, sent):
    if heard != sent:
        n = next((n for n, (a, b) in enumerate(zip(heard, sent)) if a != b), min(len(heard), len(sent)))
        first = max(0, n - 4)
        raise AssertionError(f"{what}: bit {n} of {len(sent)} is wrong. From bit {first} on {heard[first:n + 8]}, need {sent[first:n + 8]}")


async def test_can_bits(dut, rate):
    """The bit level of a CAN node: it gives each bit that it reads and takes each bit that it sends, and knows nothing of frames. Bosch CAN Specification
    2.0, part B, clauses 9 and 10. The bit of this shell has ten quanta: SYNC_SEG 1, PROP_SEG 5, PHASE_SEG1 2, the sample point, PHASE_SEG2 2.

    The interface does not say when in a bit a byte moves, so only the order of the bytes is judged, and the wire. SJW is not known either. The bench
    asks for nothing that needs more than 1, and does not test that the core jumps no further than its SJW."""
    clocks, clock = round(CORE["virtual_clock_hz"] / rate), 1e9 / CORE["virtual_clock_hz"]
    peer = BitSender(1e9 / rate, {"tx": "can_rx", "rx": "can_rx"})
    bench = Bench(dut, [peer], echo={"can_rx": "can_tx"})
    got = bench.got
    await bench.reset()
    await bench.clock(40 * clocks)
    assert abs(len(got) - 40) < 3 and all(got), f"a bus at rest for 40 bits gave {len(got)}: {got}"

    def frame(message, ack):
        """Its bits, then the CRC delimiter, the ACK slot and its delimiter, the end of frame and the intermission."""
        return stuff(message.bits()) + [1, ack, 1] + [1] * 10
    short, long = CanMessage(0x2B5), CanMessage(0x456, b"\x35\x83\xe0\xf8\x3e\x0f\xc8")        # in the long one ten bits lie between two falling edges

    async def hear(what, bits, wait, speed=0.0, shape=None):
        """The other node sends `bits` after `wait` clocks. All before the start of frame is rest."""
        begin = len(got)
        peer.send(bench.time / 1000 + wait * clock, bits, speed, shape)
        await bench.clock(round(wait + len(bits) * clocks / (1 + speed)) + 3 * clocks)
        heard = got[begin:]
        same_bits(what, heard[heard.index(0) if 0 in heard else len(heard):][:len(bits)], bits)

    # Each frame begins a clock later in a bit of the core, which has followed the one before it.
    for n in range(10):
        await hear(f"frame {n + 1} after a pause", frame(short, 0), 120 + n + 0.3 * (n % 2))
    # Rule 4: there are at most ten bits between two falling edges. A jump of one quantum in that time follows a node that is up to 1 % off. 0.8 %
    # leaves room for the place of the edge between two clocks. Without a jump a bit would be lost or read twice after some thirty bits.
    for speed in (-0.008, 0.008):
        for wait in (120, 120.5):
            await hear(f"from a node that is {100 * speed:+.1f} % off", frame(long, 0), wait, speed)
    # An edge that just missed a clock, and one that came shortly before one.
    for what, shape in SHAPES.items():
        for wait in (120, 120.7):
            await hear(what, frame(short, 0), wait, shape=shape)
    # Rule 3: a start of frame on an idle bus synchronises hard, wherever the core is in its own bit, so the first sample point is already at its place.
    # Bits that are right from end to end do not show that: a core that follows by one quantum at each edge reads them right from any place.
    for n in range(10):
        await hear(f"a frame that begins {n} quanta into a bit (rule 3)", frame(short, 0), 120 + n + 0.7 * (n % 2), shape=next(iter(SHAPES.values())))

    # It sends alone. Its own edges come back late, and a sender must not follow them, or its bits get longer (rule 4). The start of frame may do that,
    # because a falling edge on an idle bus is one for a hard synchronisation, by up to two quanta. So the places are counted from the next edge.
    async def next_bit():
        count = len(got)
        await bench.until(lambda: len(got) > count, 3 * clocks)
    await next_bit()
    begin, start, bits = len(got), bench.time / 1000, frame(long, 0)
    bench.to_send = bits.copy()
    await bench.clock((len(bits) + 6) * clocks)
    edges = list(bench.trace.wave("can_tx").edges(start))
    need = [(n, bit) for n, (before, bit) in enumerate(zip([1] + bits, bits)) if bit != before]
    zero = edges[1][0] - need[1][0] * clocks * clock if len(edges) > 1 else 0
    places = [(round((time - zero) / clocks / clock, 2), level) for time, level in edges]
    good = [level for _, level in places] == [bit for _, bit in need] and -0.21 < places[0][0] < 0.03
    wrong = next((n for n, (a, b) in enumerate(zip(places, need)) if n and abs(a[0] - b[0]) > 0.02), None)
    assert good and wrong is None, f"can_tx changes at the bits {places[:wrong and wrong + 1][-12:]}, need {need[:wrong and wrong + 1][-12:]}"
    heard = got[begin:]
    behind = heard.index(0) if 0 in heard else len(heard)               # so many bits later it reads a bit that it was given
    same_bits("reads its own bits", heard[behind:][:len(bits)], bits)

    # It acknowledges a node that is a little too slow or too fast: a 0 in the one bit after the CRC delimiter.
    for speed in (-0.008, 0.008):
        since, bits, slot = bench.time / 1000, frame(long, 1), len(frame(long, 1)) - 12
        peer.send(since + 120 * clock, bits, speed)
        begin = len(got)
        await bench.until(lambda: 0 in got[begin:], 16 * clocks)
        begin = len(got) - 1
        bench.to_send = [1] * (slot - 1 - behind) + [0]
        await bench.clock((len(bits) + 4) * clocks)
        what, bits[slot] = f"acknowledges a node that is {100 * speed:+.1f} % off", 0
        same_bits(f"{what}, which reads", peer.read, bits)
        same_bits(f"{what}, and reads", got[begin:][:len(bits)], bits)
        report = can.check(cut(bench.trace, since), rate, "can_rx", node="can_tx")
        report_ok(report)
        assert report.data == [(long.id, long.data)], report.data
    dut._log.info(f"measured {len(got)} bits, a bit that is given is read back {behind} bits later")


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
    sensor = OneWireThermometer(hold_us=15)     # a bit that is read has to be there for 15 us from the start of the slot. DS18B20, Read Time Slots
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
    bench.models.remove(sensor)
    bench.to_send = [0x0A]
    await bench.until(lambda: len(bench.got) == count + 1, 2000)
    assert bench.got[-1] & 1, "a presence pulse is told although nobody is there"


async def test_swd_gateway(dut, dpidr, ap_idr, magic):
    """The registers behind the access port are those of docs/info.md in the repository of the core."""
    host = SwdHost(1e6)
    bench = Bench(dut, [host])
    await bench.reset()
    await bench.clock(20)
    bench.to_send = [0x35]                  # nothing takes it, so it stays on in_data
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
    assert (done[0], done[4], done[7], done[10]) == (dpidr, ap_idr, magic, 0x35)
    assert int(dut.uo_out.value) == 0xA5 & 0x3F

    async def finish():
        await bench.until(lambda: quiet(host), 40_000)
        await bench.clock(200)

    # A request with a wrong parity has no answer, IHI 0031 B4.2.5. After a line reset the target answers again.
    host.tamper = lambda bits: [b ^ (n == 5) for n, b in enumerate(bits)]
    host.read(False, 0x0)
    await finish()
    host.tamper = None
    assert host.results[-1] == (7, None), f"a request with a wrong parity has the answer {host.results[-1]}"
    host.connect()
    host.read(False, 0x0)
    await finish()
    assert host.results[-1] == (swd.OK, dpidr), f"after a request with a wrong parity and a line reset: {host.results[-1]}"
    # A write with a wrong data parity is not carried out, and WDATAERR, bit 7 of CTRL/STAT, tells it. B4.2.4 and B2.2.2
    host.write(True, 0x8, 0x1A, wrong_parity=True)
    host.read(False, ctrl)
    await finish()
    status = host.results[-1]
    assert int(dut.uo_out.value) == 0xA5 & 0x3F, f"a write with a wrong parity is carried out: the outputs are {dut.uo_out.value}"
    assert status[0] == swd.OK and status[1] >> 7 & 1, f"a write with a wrong parity, and CTRL/STAT is {status}"
    report = swd.check(bench.trace)
    wanted = Counter({"swd.parity": 1, "swd.write_parity": 1})
    rules = Counter(v.rule for v in report.violations)
    report.violations = [v for v in report.violations if rules[v.rule] != wanted[v.rule]]
    report_ok(report)
    assert rules == wanted, (rules - wanted, wanted - rules)


async def test_swd_target(dut):
    counts = [await swd_session(dut, rate) for rate in (500e3, 1e6)]
    dut._log.info("measured " + ", then ".join(counts))


async def swd_session(dut, rate):
    """The interface is that of own/README.md, the rules are those of IHI 0031G: tables B4-2 to B4-5 for the answers, B2.2.2 for
    CTRL/STAT, B2.2.8 for RESEND. `rate` is that of SWCLK in Hz. It begins with a reset of the core."""
    dpidr = PARAMETERS.get("DPIDR", 0x0BC1_1001)
    host = SwdHost(rate)
    bench = Bench(dut, [host])
    await bench.reset()
    await bench.clock(20)
    dp, ap = False, True
    ident, ctrl, select, last = 0x0, 0x4, 0x8, 0xC      # DP registers. A write to 0x0 is ABORT, a read of 0x8 is RESEND
    error, readok, nobody, unknown = 0x80, 0x40, (7, None), "unknown"
    ok, fault = (swd.OK, None), (swd.FAULT, None)

    async def run(*steps):
        """(expected answer, read or write, access port?, register, value to write, wrong data parity?)"""
        start = len(host.results)
        for _, what, *arguments in steps:
            what(*arguments)
        await bench.until(lambda: quiet(host), 1000 + 200 * len(steps))
        await bench.clock(10)
        for n, (step, result) in enumerate(zip(steps, host.results[start:], strict=True), 1):
            if step[0] != (swd.OK, unknown):
                name = f"{step[1].__name__} of {'AP' if step[2] else 'DP'} {step[3]:#x}" + "".join(f" {x:#x}" for x in step[4:])
                assert result == step[0], f"step {n}, {name}: got {show(result)}, need {show(step[0])}"

    def show(result):
        return f"{result[0]:03b} {'-' if result[1] is None else hex(result[1])}"

    async def connect():
        host.connect()
        await run(((swd.OK, dpidr), read, dp, ident))

    read, write = host.read, host.write
    await connect()
    await run(((swd.OK, 0), read, dp, ctrl),
              (ok, write, dp, ctrl, 0x5000_0000), ((swd.OK, 0xF000_0000), read, dp, ctrl),
              (ok, write, dp, ctrl, 0xAFFF_FFFF), ((swd.OK, 0), read, dp, ctrl),
              (ok, write, dp, ctrl, 0x4000_0000), ((swd.OK, 0xC000_0000), read, dp, ctrl),
              (ok, write, dp, ctrl, 0x1000_0000), ((swd.OK, 0x3000_0000), read, dp, ctrl),
              (ok, write, dp, ctrl, 0), ((swd.OK, 0), read, dp, ctrl), (ok, write, dp, select, 0))

    # Reads of the access port are posted: each returns the result of the one before. RDBUFF returns the last and starts none.
    bench.to_send = [0xA5, 0x00, 0xFF]
    await run(((swd.OK, unknown), read, ap, 0x0), ((swd.OK, readok), read, dp, ctrl),
              ((swd.OK, 0x8000_00A5), read, dp, last), ((swd.OK, 0x8000_00A5), read, dp, last))
    assert bench.unused([0x00, 0xFF]), bench.to_send
    await run(((swd.OK, 0x8000_00A5), read, ap, 0x4), ((swd.OK, 0x8000_0000), read, ap, 0x8), ((swd.OK, 0x8000_00FF), read, ap, 0xC),
              ((swd.OK, 0), read, dp, last), (ok, write, dp, last, 5))
    assert not bench.got
    await run(*((ok, write, ap, 4 * n, 0xDEAD_BE00 | value) for n, value in enumerate((0x4F, 0x00, 0xFF, 0x81))))
    assert bench.got == [0x4F, 0x00, 0xFF, 0x81], bench.got

    # Another access port, or another bank of registers: nothing is there.
    bench.to_send = [0x77]
    for value in (0xF0, 0x0100_0000):
        await run((ok, write, dp, select, value), ((swd.OK, unknown), read, ap, 0xC), ((swd.OK, 0), read, dp, last), (ok, write, ap, 0xC, 0x99))
    assert bench.unused([0x77]) and len(bench.got) == 4, (bench.to_send, bench.got)
    await run((ok, write, dp, select, 0), ((swd.OK, 0), read, ap, 0x0), ((swd.OK, 0x8000_0077), read, dp, last))

    # A wrong request has no answer and no effect. Without a line reset the next one has none either.
    bench.to_send = [0x55]
    for bit in (5, 6, 7):                                                       # parity, stop, park
        host.tamper = lambda bits: [b ^ (n == bit) for n, b in enumerate(bits)]
        await run((nobody, read, ap, 0x4))
        host.tamper = None
        if bit == 5:
            await run((nobody, read, ap, 0x4))
        await connect()
        await run(((swd.OK, 0x8000_0077), read, dp, last))
    await run((nobody, read, dp, select))                                       # RESEND
    await connect()
    assert bench.unused([0x55])

    # A write with a wrong data parity does nothing but set WDATAERR. Until that is cleared, FAULT for all but three requests. B4.2.4
    await run((ok, write, ap, 0x0, 0x12, True), ((swd.OK, error | readok), read, dp, ctrl),
              (fault, read, ap, 0x0), ((swd.OK, error), read, dp, ctrl),
              (fault, read, dp, last), (fault, write, dp, ctrl, 0x5000_0000), (fault, write, dp, select, 0xF0), (fault, write, dp, last, 0),
              (fault, write, ap, 0x0, 0x34), ((swd.OK, dpidr), read, dp, ident),
              (ok, write, dp, ident, 0x17), ((swd.OK, error), read, dp, ctrl),      # every bit of ABORT but WDERRCLR
              (ok, write, dp, ident, 0x08, True), ((swd.OK, error), read, dp, ctrl),
              (ok, write, dp, ident, 0x08), ((swd.OK, 0), read, dp, ctrl))
    assert bench.unused([0x55]) and len(bench.got) == 4, (bench.to_send, bench.got)
    await run((ok, write, ap, 0x0, 0x44), ((swd.OK, 0x8000_0077), read, ap, 0x0), ((swd.OK, 0x8000_0055), read, dp, last),
              (ok, write, dp, ctrl, 0x5000_0000, True), ((swd.OK, error | readok), read, dp, ctrl), (ok, write, dp, ident, 0x08),
              (ok, write, dp, select, 0xF0, True), (ok, write, dp, ident, 0x08), (ok, write, ap, 0x0, 0x45))
    assert bench.got[4:] == [0x44, 0x45], bench.got

    report = swd.check(bench.trace, protocol=1)
    # What this host did wrong on purpose, and the request without an answer that B2.2.8 allows.
    wanted = Counter({"swd.parity": 1, "swd.stop_bit": 1, "swd.park": 1, "swd.write_parity": 4, "swd.recover": 1, "swd.silent": 2})
    rules = Counter(v.rule for v in report.violations)
    report.violations = [v for v in report.violations if rules[v.rule] != wanted[v.rule]]
    explain(bench, report, 4000, 4000)
    assert rules == wanted, (rules - wanted, wanted - rules)
    assert not bench.both, f"two drivers on SWDIO at {bench.both[0][0]:.0f} ns, {len(bench.both)} times"
    # The target drives the answer and the data of a read, and lets go before the next rising edge: nobody drives a turnaround. B4.1.3
    rises = [t for t, _ in bench.trace.wave("swclk").edges(value=1)]
    own = set()
    for transfer in report.transfers:
        first = rises.index(transfer.time) + 9                  # 8 bits of request and the turnaround come before
        if transfer.ack is not None:
            own.update(range(first, first + 3 + (33 if transfer.read and transfer.ack == swd.OK else 0)))
    states = [(time, value is not None) for time, pin, value in bench.outputs if pin == "swdio"]
    for n, rise in enumerate(rises):
        driven = [on for at, on in states if at < rise][-1:] == [True]
        assert driven == (n in own), f"SWDIO is {'driven' if driven else 'not driven'} by the target at clock {n}, {rise:.0f} ns"

    # A line reset inside a request. The checker above has no part in this: these bits are no request.
    host.raw([1, 0, 1, 1])
    await connect()
    return f"{len(report.transfers)} transfers and {len(report.resets)} line resets at {rate / 1e3:.0f} kHz"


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


FREE_NS = 97.3      # the clk of a USB receiver on the chip: about 10 MHz, and in no step with the bus


async def listen(dut, trace, start=0.0, ready=lambda now: 1):
    """Play the levels of `trace` on the pins from `start` on. The levels change when they change on the bus, whatever the clock does.
    In the ordinary simulator clk is the recovered clock. On the chip (LINK) the sheet recovers its clock by itself, and clk only moves the
    bytes of the link: there it is a free clock. `ready` gives out_ready for each clock from the time in ns.
    Returns ([(clock number, byte)], times of the clocks). The bytes are those of each clock with out_valid, on the chip those that the
    host took. A receiver only listens, so all its other outputs are 0 at each clock."""
    if LINK:
        clocks, high = [start + (n + 0.4) * FREE_NS for n in range(int((trace.end - start) / FREE_NS))], FREE_NS / 2
    else:
        clocks, high = usb_traffic.recovered_clock(trace, start), usb.BIT / 4
    place = {name: Bench._place(where)[1] for name, where in CORE["pins"].items()}
    level = {name: trace.wave(name).at(start) for name in place}
    events = heapq.merge(((t, 0, 1) for t in clocks), ((t + high, 1, 0) for t in clocks),
                         ((c.time, 2, c) for c in trace.changes if c.time > start), [(trace.end, 3, None)], key=lambda e: e[:2])
    got, count, now = [], 0, 0          # now in ps from `start`

    def pins():
        dut.ui_in.value = sum(level[name] << bit for name, bit in place.items())

    dut.clk.value = dut.in_valid.value = dut.in_data.value = 0
    dut.uio_in.value = 0xFF
    # Reset takes two clocks, as in section 5 of SPEC.md. On the chip these are clocks of the sheet, so there it lasts 5 us.
    dut.rst.value = 1
    accept = ready(start)
    dut.out_ready.value = accept
    pins()
    for value in (0, 1) * (25 if LINK else 2) + (0,):
        dut.clk.value = value
        await Timer(100, "ns")
    dut.rst.value = 0
    await Timer(1, "ns")
    for when, what, value in events:
        due = round((when - start) * 1000)
        if due > now:
            await Timer(due - now, "ps")
            now = due
        if what == 0:
            valid, pins_out, enables = str(dut.out_valid.value), str(dut.uo_out.value), str(dut.uio_oe.value)
            assert valid in "01", f"no known value at clock {count}: out_valid {valid}"
            assert set(pins_out + enables) == {"0"}, f"a receiver drives a pin at {when:.0f} ns: uo_out {pins_out}, uio_oe {enables}"
            if valid == "1" and (accept or not LINK):
                got.append((count, int(dut.out_data.value)))
            dut.clk.value = 1
            await Timer(1, "ps")
            now += 1
            count += 1
            accept = ready(when)
            dut.out_ready.value = accept
        elif what == 1:
            dut.clk.value = 0
        elif what == 2:
            level[value.signal] = value.value
            pins()
    return got, clocks


def words(bits):
    return "broken" if bits is None else "".join(map(str, bits)) or "none"


def judge_packets(name, bus, got, clocks):
    """Compare what the shell gave with what was on the bus. A failure names the packet, its time and its levels. On the chip only the order
    and the content count."""
    found, rest = usb_traffic.unpack(got)
    host = UsbPackets()
    packets = [packet for packet in map(host.take, (byte for _, byte in got)) if packet]
    for n, sent in enumerate(bus.sent):
        def fail(text):
            return f"{name}: packet {n}, {sent.what}, {text}. Levels: {bus.show(sent)}"

        assert n < len(found), fail("nothing came out")
        clock, bits = found[n]
        at = clocks[clock]
        after = bus.sent[n + 1].start if n + 1 < len(bus.sent) else bus.trace.end
        assert at > (sent.pid if bits is None else sent.se0), fail(f"an end came at {at:.0f} ns, too early")
        assert LINK or at < after + 8 * usb.BIT, fail(f"its end came only at {at:.0f} ns")
        assert bits in sent.fine if LINK else bits == sent.bits, fail(f"bits {words(bits)}, need {words(sent.bits)}")
        packet = packets[n]
        assert packet.good == sent.ok, fail(f"for the host it is {packet}")
        assert not sent.ok or packet[:4] == usb_traffic.fields(sent.bits)[:4], fail(f"for the host it is {packet}")
    assert len(found) == len(bus.sent), f"{name}: {len(found) - len(bus.sent)} packets that nobody sent, the first ends at {clocks[found[len(bus.sent)][0]]:.0f} ns"
    assert not rest, f"{name}: {rest} bytes without an end"


def at_times(times):
    """A host that is ready for one clock at each of these times."""
    left = iter(sorted(times))
    due = [next(left)]

    def ready(now):
        if now < due[0]:
            return 0
        due[0] = next(left, float("inf"))
        return 1
    return ready


async def host_deadline(dut):
    """On the chip: how late may a host take its bytes? Returns (us that a byte may wait, us between two bytes of a host that takes one
    byte at a time from a long transfer)."""
    bus = usb_traffic.fast_bytes()
    got, clocks = await listen(dut, bus.trace)
    judge_packets("many bytes in a short time", bus, got, clocks)
    came, data = [clocks[n] for n, _ in got], [byte for _, byte in got]
    wait = min(later - time for time, later in zip(came, came[LINK:]))          # then the link is full and one more byte comes
    for late, good in ((wait - 300, True), (wait + 300, False)):
        slow, _ = await listen(dut, bus.trace, ready=at_times(time + late for time in came))
        assert ([byte for _, byte in slow] == data) == good, \
            f"a host that takes each byte {late / 1000:.2f} us after it came {'loses some' if good else 'loses none, so the link is longer than it should be'}"

    bus = usb_traffic.long_transfer()
    got, clocks = await listen(dut, bus.trace)
    judge_packets("long transfer", bus, got, clocks)
    fine, lost = 2.0, 20.0
    while lost - fine > 0.1:
        every = (fine + lost) / 2
        slow, _ = await listen(dut, bus.trace, ready=at_times(n * every * 1000 for n in range(int(bus.trace.end / every / 1000))))
        whole = [byte for _, byte in slow] == [byte for _, byte in got]
        fine, lost = (every, lost) if whole else (fine, every)
    return wait / 1000, fine


def link_full(got):
    """The fewest clocks between a byte and the sixteenth one after it. The link of sixteen bytes gives the host that time."""
    return min((later - clock for (clock, _), (later, _) in zip(got, got[16:])), default=1000)


async def test_usb_receiver(dut):
    """The interface is that of own/usb_receiver.v, the rules are those of USB 2.0. usb_traffic.py makes the signals and names the
    clauses, usb_packets.py is the host."""
    count, clocks_run, shortest, chance = 0, 0, 1000, random.Random(1)
    for name, make in {**usb_traffic.GOOD, **usb_traffic.BAD}.items():
        bus = make()
        bus.hold("J", 20 * usb.BIT)
        got, clocks = await listen(dut, bus.trace)
        dut._log.info(f"result: {name}, {len(bus.sent)} packets, {len(got)} bytes, {len(clocks)} clocks, {link_full(got)} between a byte and the sixteenth one after it")
        judge_packets(name, bus, got, clocks)
        if name in usb_traffic.GOOD and not LINK:       # the core never waits: one clock with out_valid for each byte, whatever out_ready is
            for text, ready in (("at 0", lambda now: 0), ("at random", lambda now: chance.randrange(2))):
                offered, _ = await listen(dut, bus.trace, ready=ready)
                n = next((n for n, (a, b) in enumerate(zip(got, offered)) if a != b), min(len(got), len(offered)))
                assert offered == got, f"{name}: with out_ready {text} the bytes from number {n} on, as (clock, byte), are not the same: " \
                    f"it gave {offered[n:n + 4]}, need {got[n:n + 4]}"
        shortest = min(shortest, link_full(got))
        count, clocks_run = count + len(bus.sent), clocks_run + len(clocks)
        if LINK:
            dut._log.info(f"progress: {name} is right")

    bus = usb_traffic.two_packets()
    bus.hold("J", 20 * usb.BIT)
    first, second = bus.sent
    for n in range(int((first.end - first.start) / usb.BIT)):       # switched on in each bit of a packet: the next one is right
        got, _ = await listen(dut, bus.trace, first.start + (n + 0.3) * usb.BIT)
        found, rest = usb_traffic.unpack(got)
        assert found and found[-1][1] == second.bits and not rest, \
            f"switched on {n} bits behind the start of a packet: the next one gave {words(found[-1][1]) if found else 'nothing'}"
    if LINK:
        wait, every = await host_deadline(dut)
        dut._log.info(f"measured {count} packets right, a byte may wait {wait:.1f} us for the host, one byte every {every:.1f} us is enough")
        return
    bus = usb_traffic.fast_bytes()
    got, clocks = await listen(dut, bus.trace)
    judge_packets("many bytes in a short time", bus, got, clocks)
    dut._log.info(f"measured {count} packets right in {clocks_run} clocks, a byte and the sixteenth one after it are {shortest} clocks apart or more, "
                  f"{link_full(got)} in the trace for the deadline of the host")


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
    # The select of this shell rises with the last clock edge, see its notes and details in pool.json.
    "spi_master_nandland": lambda dut: test_spi_controller(dut, 500e3, **{**FLASH, "trail_ns": 0}),
    "spi_master_cs_nandland": lambda dut: test_spi_controller(dut, 500e3, **FLASH),
    "spi_module_janschiefer": lambda dut: test_spi_controller(dut, 500e3, **FLASH),
    "spi_slave_nandland": lambda dut: test_spi_target(dut, 500e3, [[0x35], [0xC8]], [0x35, 0xC8], [[0x96], [0x96]], [0x96]),
    # Write 0x35 and 0xC8 to registers 2 and 3 (command 10aaaaaa), then read (00aaaaaa).
    "spireg_opensatellite": lambda dut: test_spi_target(dut, 250e3, [[0x82, 0x35, 0xC8], [0x02, 0x00]], [0x35, 0xC8],
                                                        [[0, 0, 0], [0, 0x77]], [0x77]),
    "ws2812_sequence_splinedrive": lambda dut: test_ws2812(dut),
    "i2s_top_tx_matejgomboc": lambda dut: test_i2s_transmit(dut, 7812.5),
    "i2s_top_rx_matejgomboc": lambda dut: test_i2s_receive(dut, 8000),
    "jtaglet_chrispville": lambda dut: test_jtag(dut, 0x10A1_1001),
    "can_top_wangxuan": lambda dut: test_can(dut, 125e3, 0x456, 0x123),
    "can_level_bit_wangxuan": lambda dut: test_can_bits(dut, 125e3),
    "ps2_controller_jku": lambda dut: test_ps2_host(dut),
    "sockit_owm_freecores": lambda dut: test_onewire_master(dut),
    "swdcap_disdi": lambda dut: test_swd_gateway(dut, 0x0BA1_1AAB, 0x7472_6976, 0x4344_5753),
    "usb_hid_host_min_nand2mario": lambda dut: test_usb_host(dut),
    "i2c_controller": lambda dut: test_i2c_commands(dut),
    "spi_target": lambda dut: test_spi_four_modes(dut),
    "jtag_target": lambda dut: test_jtag_target(dut),
    "swd_target": lambda dut: test_swd_target(dut),
    "usb_receiver": lambda dut: test_usb_receiver(dut),
    "can_node": lambda dut: test_can_node(dut, LINK, int(os.environ.get("LOCK", "1")),
                                           "short" if os.environ.get("SHORT") == "1" else "rest" if os.environ.get("REST") == "1" else ""),
    "mdio_master_alexforencich": lambda dut: line_sim.test_mdio_master(dut, CORE, LINK),
    "tm1637_alangarf": lambda dut: line_sim.test_tm1637(dut, CORE, LINK),
    "ir_remote_matthewpoh": lambda dut: line_sim.test_ir_remote(dut, CORE, LINK),
    "diff_manchester_encoder_alxlcv": lambda dut: line_sim.test_diff_manchester_encoder(dut, CORE, LINK),
    "diff_manchester_decoder_alxlcv": lambda dut: line_sim.test_diff_manchester_decoder(dut, CORE, LINK),
    "spdif_rx_benpayne": lambda dut: line_sim.test_spdif_receiver(dut, CORE, LINK),
    "servo_pwm_ch_ghlhub": lambda dut: line_sim.test_servo(dut, CORE, LINK),
    "quad_decoder_swaathir": lambda dut: line_sim.test_quadrature(dut, CORE, LINK),
    "i2c_slave_alexforencich": lambda dut: test_i2c_target(dut, "standard"),
    "i2c_master_chance189": lambda dut: test_i2c_registers(dut),
    "i2c_master_alexforencich": lambda dut: test_i2c_controller(dut, "standard", int(os.environ.get("READ", "0"))),
}


@cocotb.test(timeout_time=2, timeout_unit="sec")
async def shell(dut):
    await TESTS[CORE["name"]](dut)
