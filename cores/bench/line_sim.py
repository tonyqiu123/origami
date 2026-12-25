"""Benches of the pool cores for MDIO, TM1637, infrared NEC, differential Manchester, S/PDIF, servo pulses and quadrature.

What is right comes from the standards, through checkers/ and its models. `Wires` is an event driven bench: Python only runs when a pin changes or a
model has planned something, because an infrared frame takes 100 ms and most of that time nothing happens.
"""
import math
import random

from cocotb import start_soon
from cocotb.triggers import Event, FallingEdge, First, RisingEdge, Timer
from cocotb.utils import get_sim_time

from checkers import diff_manchester, mdio, nec, quadrature, servo, spdif, tm1637
from checkers.models.diff_manchester import DiffManchesterSource
from checkers.models.mdio import MdioPhy
from checkers.models.quadrature import QuadratureEncoder
from checkers.models.spdif import SpdifSource
from checkers.models.tm1637 import Tm1637
from checkers.trace import Trace


running = []            # the tasks of the bench that drives the shell now


class Wires:
    """Joins the pins of a shell and the models, and moves the bytes of both links. `core` is the entry of the pool. A wire that nobody drives is 1,
    `controls` has the levels of the pins that belong to no model. `floats` = {output that can be high impedance: the level of its resistor}."""

    def __init__(self, dut, core, models=(), controls=None, floats=None):
        self.dut, self.models, self.controls, self.floats = dut, list(models), dict(controls or {}), floats or {}
        self.period = round(1e12 / core["virtual_clock_hz"] / 2) * 2        # ps
        self.pins = {}
        for name, where in core["pins"].items():
            port, _, bit = where.rstrip("]").partition("[")
            self.pins[name] = (port, int(bit or 0))
        self.level = {name: self.controls.get(name, 1) for name in self.pins}
        self.trace, self.drives = Trace(), {}
        self.to_send, self.got, self.took = [], [], []      # took: when the shell or the link took each byte, ns
        self.woken, self.failed = Event(), None

    @property
    def now(self):
        return (get_sim_time("ps") - self.begin) / 1000     # ns

    def _own(self):
        """What the shell drives: {pin: 0, 1 or None}."""
        out = {}
        for name, (port, bit) in self.pins.items():
            if port == "uio" and str(self.dut.uio_oe.value[bit]) != "1":
                out[name] = None
            elif port in ("uo_out", "uio"):
                value = str((self.dut.uo_out if port == "uo_out" else self.dut.uio_out).value[bit])
                if value == "Z" and name in self.floats:
                    value = str(self.floats[name])
                assert value in "01", f"{name} has no known value at {self.now:.0f} ns"
                out[name] = int(value)
        return out

    def _settle(self):
        now, own = self.now, self._own()
        for name, value in own.items():
            if self.pins[name][0] == "uio" and self.drives.get(name, "none yet") != value:
                self.trace.add(now, name + " driven", int(value is not None))      # by the shell
                self.trace.add(now, name + " given", 1 if value is None else value)
                self.drives[name] = value
        for _ in range(20):
            drives = [own] + [m.step(now, self.level) for m in self.models]
            level = {}
            for name in self.pins:
                values = {d[name] for d in drives if d.get(name) is not None}
                assert len(values) < 2, f"two drivers on {name} at {now:.0f} ns"
                level[name] = values.pop() if values else self.controls.get(name, 1)
            if level == self.level:
                break
            self.level = level
        else:
            raise AssertionError(f"the wires do not settle at {now:.0f} ns")
        ports = {"ui_in": 0, "uio": 0}
        for name, (port, bit) in self.pins.items():
            if port in ports:
                ports[port] |= level[name] << bit
            if self.shown.get(name) != level[name]:
                self.trace.add(now, name, level[name])
                self.shown[name] = level[name]
        self.dut.ui_in.value, self.dut.uio_in.value = ports["ui_in"], ports["uio"]

    async def _follow(self):
        dut = self.dut
        while True:
            try:
                self._settle()
            except AssertionError as wrong:
                self.failed = wrong
                return
            times = [t for t in (m.next_time for m in self.models) if t is not None]
            waits = [dut.uo_out.value_change, dut.uio_out.value_change, dut.uio_oe.value_change, self.woken.wait()]
            if times:
                waits.append(Timer(max(round((min(times) - self.now) * 1000) + 1, 1), "ps"))
            await First(*waits)
            self.woken.clear()

    async def _tick(self):
        while True:
            self.dut.clk.value = 1
            await Timer(self.period // 2, "ps")
            self.dut.clk.value = 0
            await Timer(self.period // 2, "ps")

    async def _give(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.clk)
            dut.in_valid.value, dut.in_data.value = int(bool(self.to_send)), self.to_send[0] if self.to_send else 0
            if not self.to_send:
                self.more.clear()
                await self.more.wait()
                continue
            await RisingEdge(dut.clk)
            if str(dut.in_ready.value) == "1":
                self.to_send.pop(0)
                self.took.append(self.now)

    # A byte moves when valid and ready are both 1 at an edge of the clock (SPEC.md section 5). Both tasks look at that edge, where a value is still the one
    # from before it. On the chip a byte can come, and a place in the link can get free, at any time in the virtual clock.
    async def _take(self):
        dut = self.dut
        while True:
            if str(dut.out_valid.value) != "1":
                await dut.out_valid.value_change
                continue
            await RisingEdge(dut.clk)
            if str(dut.out_valid.value) == "1":
                self.got.append(int(dut.out_data.value))

    async def start(self):
        dut, self.begin, self.more, self.shown = self.dut, 0, Event(), {}
        while running:                                      # a bench before this one must not go on driving the clock
            running.pop().cancel()
        dut.in_valid.value, dut.in_data.value, dut.out_ready.value, dut.rst.value = 0, 0, 1, 1
        ports = {"ui_in": 0x1F, "uio": 0xFF}
        for name, level in self.controls.items():
            port, bit = self.pins[name]
            ports[port] &= ~(1 << bit) | level << bit
        dut.ui_in.value, dut.uio_in.value = ports["ui_in"], ports["uio"]
        running.append(start_soon(self._tick()))
        await Timer(max(20 * self.period, 10_000_000), "ps")
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        self.begin = get_sim_time("ps")
        self.level.update({name: value for name, value in self._own().items() if value is not None})        # the models see no edge here
        running.extend(start_soon(task) for task in (self._follow(), self._give(), self._take()))

    def send(self, *data):
        self.to_send += data
        self.more.set()

    def control(self, name, level):
        self.controls[name] = level
        self.woken.set()

    async def wait(self, ns):
        await Timer(round(ns * 1000), "ps")
        self.trace.end = self.now
        if self.failed:
            raise self.failed

    async def until(self, done, what, limit, step=None):
        """Wait until done() is true, looking every `step` ns, at most `limit` ns."""
        end, step = self.now + limit, step or self.period / 1000
        while not done():
            assert self.now < end, f"{what} is not done after {limit / 1e6:.1f} ms. Received {self.got}, not taken {self.to_send}"
            await self.wait(step)


def right(report, where=""):
    assert report.ok, where + "\n".join(f"{v.time:.0f} ns {v.rule}: {v.text}" for v in report.violations[:10])


async def test_mdio_master(dut, core, link):
    """Two transceivers on one bus, writes and reads of both, and a read of an address where there is none."""
    r = random.Random(1)
    # The answers come 295 ns after MDC rises, 300 is the most. They are not at 300 because that is where the core has an edge of its clock.
    first, second = MdioPhy(1, {2: 0x0007, 3: 0xC0F1}, 295.0), MdioPhy(30, {2: 0x1234}, 0.0)
    wires = Wires(dut, core, [first, second])
    await wires.start()
    todo = [(0, 1, 4, 0x01E1), (1, 1, 4, 0), (1, 1, 2, 0), (1, 30, 2, 0), (0, 30, 31, 0xFFFF), (0, 30, 0, 0x0000), (1, 30, 31, 0), (1, 30, 0, 0xFFFF), (1, 9, 21, 0)]
    todo += [(r.randrange(2), r.choice((1, 30)), r.randrange(32), r.randrange(65536)) for _ in range(6 if link else 40)] + [(1, 1, 3, 0x5555)]
    want, writes, known = [], {1: [], 30: []}, {1: dict(first.registers), 30: dict(second.registers)}
    for read, phy, register, value in todo:
        if read:
            want.append(known.get(phy, {}).get(register, 0xFFFF))
        else:
            known[phy][register] = value
            writes[phy].append((register, value))
        wires.send((2 if read else 1) << 6 | phy << 1, register << 3, value >> 8, value & 0xFF)
    await wires.until(lambda: len(wires.got) >= 2 * len(want), "the last read", 1000 * wires.period / 1000 * (len(todo) + 2))
    await wires.wait(300 * wires.period / 1000)
    got = [a << 8 | b for a, b in zip(wires.got[::2], wires.got[1::2])]
    # The rules of the wire first: a transceiver that did not understand a frame gives wrong data too, and that does not say why.
    report = mdio.check(wires.trace, drive="mdio driven")
    alone, after = next(((f.time, g.time) for f, g in zip(report.frames, report.frames[1:]) if f.phy == 9), (0.0, 0.0))
    report.violations = [v for v in report.violations if not (v.rule == "mdio.answer" and alone < v.time < after)]
    right(report)
    assert [(int(f.read), f.phy, f.register) for f in report.frames] == [t[:3] for t in todo], f"frames {[f[1:] for f in report.frames]}, need {todo}"
    assert got == want and len(wires.got) == 2 * len(want), f"read {[hex(v) for v in got]}, need {[hex(v) for v in want]}"
    assert (first.writes, second.writes) == (writes[1], writes[30]), f"written {first.writes} and {second.writes}, need {writes}"
    rises = [t for t, _ in wires.trace.wave("mdc").edges(value=1)]
    dut._log.info(f"measured {len(todo)} frames right, MDC at {1e6 / min(b - a for a, b in zip(rises, rises[1:])):.0f} kHz")


async def test_tm1637(dut, core, link):
    """The sequence of the data sheet with growing addresses, then a fixed address and the switch of the display. A STOP follows the last byte of
    each transfer: the pin `stop` has to be right for the byte that is on the wire, so each byte waits for the one before it."""
    chip = Tm1637()
    wires = Wires(dut, core, [chip], {"stop": 0})
    await wires.start()
    await wires.wait(100_000)
    transfers = [[0x40], [0xC0, 0x06, 0x5B, 0xFF, 0x00, 0xA5, 0x81], [0x8A], [0x44], [0xC4, 0x3C], [0x87]]
    if link:
        transfers = [[0x40], [0xC0, 0x06, 0xA5], [0x8A], [0x44], [0xC4, 0x81]]
    for transfer in transfers:
        for n, value in enumerate(transfer):
            count, stops, last = chip.count, chip.stops, n == len(transfer) - 1
            wires.control("stop", int(last))
            await wires.wait(2_000)
            wires.send(value)
            await wires.until(lambda: chip.count > count and (chip.stops > stops or not last), f"byte {n} of {transfer}", 12e6, 50_000)
            await wires.wait(1_500_000)         # the ninth clock
    report = tm1637.check(wires.trace, host="dio given")
    assert report.bytes == transfers == chip.taken, f"{report.bytes} on the wires, need {transfers}. {report.violations[:3]}"
    right(report)
    shown = {(first & 7) + (n if transfers[0] == [0x40] and k < 4 else 0): value
             for k, (first, *rest) in enumerate(transfers) if first >> 6 == 3 for n, value in enumerate(rest)}
    assert chip.registers == [shown.get(n, 0) for n in range(6)], f"the display has {chip.registers}, need {shown}"
    assert ("dio driven" not in wires.trace.signals) or not any(
        wires.trace.wave(pin + " given").at(t) and level for pin in ("clk", "dio") for t, level in wires.trace.wave(pin + " driven").edges()), "an output drives a 1"
    dut._log.info(f"measured {sum(map(len, transfers))} bytes right, display on is {chip.on}, clock {1e6 / wires.period:.1f} MHz")


async def test_ir_remote(dut, core, link):
    """An address, two commands with it, and another address with one command."""
    wires = Wires(dut, core, (), {"set_address": 1})
    await wires.start()
    todo = [(0x59, (0x16, 0xE0)), (0x80, (0x01,))][:1 if link else 2]
    want = []
    for address, commands in todo:
        wires.control("set_address", 1)
        await wires.wait(20_000)
        wires.send(address)
        await wires.wait(200_000)
        assert not wires.level["busy"], "a frame starts after an address, and no command was given"
        wires.control("set_address", 0)
        await wires.wait(20_000)
        for command in commands:
            begun = wires.now
            wires.send(command)
            await wires.until(lambda: wires.level["busy"], "the start of a frame", 5e6, 10_000)
            await wires.until(lambda: not wires.level["busy"], "a frame", 200e6, 100_000)
            want.append((address, command))
            dut._log.info(f"progress: a frame, busy for {(wires.now - begun) / 1e6:.1f} ms")
    await wires.wait(1e6)
    ends = [t for t, _ in wires.trace.wave("ir").edges(value=0)]
    assert ends, "no light"
    quiet = (wires.now - ends[-1]) / 1e6
    await wires.wait(max(20.0 - quiet, 0.001) * 1e6)
    # The light is on for half of each period. SB calls 1/4 or 1/3 "recommended", and no source forbids 1/2: it costs current and no range.
    report = nec.check(wires.trace, "ir", duty=(1 / 4, 1 / 2))
    dut._log.info(f"result: {[f[1:] for f in report.frames]}, carrier {report.carrier:.0f} Hz, light on for {report.duty:.3f} of it, busy ends {quiet:.1f} ms after the last burst")
    right(report)
    assert [(f.address, f.command) for f in report.frames] == want, f"{report.frames}, need {want}"
    assert not any(f.repeats for f in report.frames), "a repeat code, and no key is held down"
    dut._log.info(f"measured {len(want)} frames right, carrier {report.carrier / 1000:.2f} kHz, light on for {report.duty:.2f} of it")


async def test_diff_manchester_encoder(dut, core, link, rate=62_500):
    r = random.Random(2)
    bits = [1, 0, 1, 1, 0] + [r.randrange(2) for _ in range(60 if link else 400)] + [1]
    wires = Wires(dut, core)
    await wires.start()
    await wires.wait(20 * 1e9 / rate)
    wires.send(*bits)
    await wires.until(lambda: not wires.to_send, "the bits", (len(bits) + 20) * 1e9 / rate)
    await wires.wait((8 + link) * 1e9 / rate)
    report = diff_manchester.check(wires.trace, rate, "txd")
    right(report)
    text, need = report.symbols.strip("0"), "".join(map(str, bits))
    assert text == need, f"the wire has {text}, need {need}"
    dut._log.info(f"measured {len(bits)} bits right, {report.bit_rate:.0f} bit/s, a transition is up to {report.jitter:.3f} bits off its place")


async def test_diff_manchester_decoder(dut, core, link, rate=62_500):
    """Both polarities, a sender with the largest jitter and an error of its clock of 0.01 %, either way."""
    r = random.Random(3)
    bits = "".join(r.choice("01") for _ in range(100 if link else 600)) + "1"
    text = {}
    for level, error in ((0, 1e-4),) if link else ((0, 1e-4), (1, -1e-4)):
        source = DiffManchesterSource("0" * 40 + bits, 1e9 / rate / (1 + error), level=level,
                                      shift=lambda n: r.uniform(-1, 1) * diff_manchester.JITTER * 0.9)
        wires = Wires(dut, core, [source])
        source._names["txd"] = "rxd"
        await wires.start()
        await wires.until(lambda: source.sent >= 40 + len(bits) + 8 + link, "the bits", (80 + len(bits)) * 1e9 / rate, 1e9 / rate)
        text[level] = "".join(str(b & 1) for b in wires.got)
        dut._log.info(f"result: with the level {level} first {text[level][:60]}..., upper bits {sorted({b >> 1 for b in wires.got})}")
        assert bits.strip("0") in text[level], f"received {text[level]}, need {bits}"
    dut._log.info(f"measured {len(bits)} bits right for {len(text)} polarities")


async def test_spdif_receiver(dut, core, link, rate=48_000):
    """200 frames, so a block begins in the middle. The core gives the upper 8 bits of each left sample. Both polarities (EBU 3250 2.4), the second one
    with the jitter that a receiver has to take: 0.25 UI from one end to the other (6.3.6, above 8 kHz)."""
    r, counts = random.Random(4), []
    for level, jitter in ((0, 0.0), (1, 0.125)):
        samples = [(r.getrandbits(24) - (1 << 23), r.getrandbits(24) - (1 << 23)) for _ in range(200)]
        source = SpdifSource(samples, rate, level=level, status=[0, 1, 1], user=lambda n: n % 3 == 0,
                             shift=lambda n: jitter * math.sin(2 * math.pi * n / 91))        # 67 kHz
        wires = Wires(dut, core, [source])
        await wires.start()
        await wires.until(lambda: source.sent == len(samples), "the samples", 210 * 1e9 / rate, 10_000)
        await wires.wait(100_000)
        right(spdif.check(wires.trace, rate=rate, jitter=jitter + 0.025), "the source: ")
        want = [left >> 16 & 0xFF for left, _ in samples]
        dut._log.info(f"result: {wires.got[:12]}... of {len(wires.got)}, need {want[:12]}...")
        # It may miss a few samples until it has found its place, and the last one, which has no subframe behind it. Every byte that it gives is right.
        count = len(wires.got)
        assert count >= 190 and wires.got in (want[-count - 1:-1], want[-count:]), f"received {wires.got}, need {want}"
        counts.append(count)
    dut._log.info(f"measured {counts[0]} of {len(samples)} left samples given and right, with the other polarity and jitter {counts[1]}")


async def test_servo(dut, core, link):
    """The middle, both ends of what a servo takes, and then the largest width of the core, 2,040 us. A 0 stops the pulses. The output buffer of the
    core lets go of the pin when there is no pulse to send, so the wire needs a resistor to ground."""
    wires = Wires(dut, core, floats={"pwm": 0})
    await wires.start()
    asked = []
    for value in (188, 255) if link else (188, 113, 255, 189, 188):
        asked.append(wires.now)
        wires.send(value)
        await wires.wait(35e6 if link else 65e6)
        report = servo.check(wires.trace, asked=asked)
        right(report, f"after {value}: ")
        # A servo does not see a difference below its dead band of 5 us, and the core's pulse is one clock longer than its number.
        width = report.pulses[-1][1]
        assert abs(width - value * 8000) <= servo.DEAD_BAND, f"a pulse of {width / 1000} us after {value}, need {value * 8}"
    stopped = wires.now
    wires.send(0)
    await wires.wait(45e6)
    late = [t for t, _ in servo.check(wires.trace).pulses if t > stopped + 1e6]
    assert not late, f"a pulse {(late[0] - stopped) / 1e6:.1f} ms after a 0"
    dut._log.info(f"measured {len(report.pulses)} pulses right")


async def test_quadrature(dut, core, link, state_ns=5000.0):
    """Both ways, back and forth, with states of S/2 to 3S/2. Then the encoder jumps over a state, and the core has to say that it has lost its place.
    It starts at A = B = 0. The core takes that for granted after reset: from A = B = 1 its first step has the wrong direction, see pool.json."""
    r = random.Random(5)
    encoder = QuadratureEncoder(state_ns, lambda n: r.uniform(0.5, 1.5))
    wires = Wires(dut, core, [encoder])
    await wires.start()

    async def turn(*steps):
        before, done = len(wires.got), encoder.done + len(steps)
        encoder.turn(*steps)
        wires.woken.set()
        await wires.until(lambda: encoder.done == done, "the steps", (len(steps) + 2) * 1.5 * state_ns)
        await wires.wait(2 * state_ns + (8 + 4 * link) * wires.period / 1000)
        return wires.got[before:]
    steps = [1] * 9 + [-1] * 9 + [r.choice((1, -1)) for _ in range(40 if link else 400)]
    got = await turn(*steps)
    dut._log.info(f"result: {len(got)} bytes for {len(steps)} steps, {got[:24]} for {steps[:24]}")
    ahead = got[0] & 1 if got else 0                    # the shell does not say which value means that A leads
    assert got == [ahead if s == 1 else 1 - ahead for s in steps], f"received {got}, need one byte for each of {steps}"
    jump = await turn(2)
    lost = await turn(1, 1, -1)
    assert [b >> 1 for b in lost] == [1, 1, 1], f"received {jump} and {lost} after a jump over a state, and the fault flag is not there"
    wires.send(0)
    await wires.wait((8 + 4 * link) * wires.period / 1000)
    again = await turn(1, -1, -1)
    assert again == [ahead, 1 - ahead, 1 - ahead], f"received {again} after the fault flag was cleared"
    report = quadrature.check(wires.trace)
    assert [v.rule for v in report.violations] == ["quad.both"], f"the encoder: {report.violations}"
    dut._log.info(f"measured {len(steps)} steps right, and a fault that is seen and cleared. Bit 0 is {ahead} while A leads")
