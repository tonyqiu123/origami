"""The bench of own/can_node.v. can_scenes.py has the traffic and the ideal node, can_frames.py is the host.

The interface is that of the comment at the top of own/can_node.v, the rules are those of the Bosch CAN Specification 2.0, part B.
Time does not go in steps here: each edge comes when it comes, so that a sender 0.5 % off is really 0.5 % off.
"""
import itertools
import math
import os

from cocotb.triggers import First, Timer
from cocotb.utils import get_sim_time

import can_scenes as scenes
from can_frames import ERRORS, CanHost, frame_bytes
from can_scenes import BIT, RATE, SHORT
from checkers import can
from checkers.models.can import CanMessage

PS = round(BIT * 1000)          # ps in a bit
FREE_PS = int(os.environ.get("HOST_PS", "987700"))      # the clk of the host's side of the link on the chip, in no step with the bus


class Host:
    """Gives frames to the node, one after the other, and gives a frame again until it was sent. It does not look at the bus. With ahead=True it
    gives the next frame before it knows about the last one, which is only good where nothing goes wrong."""

    def __init__(self, ahead=False):
        self.ahead, self.handed = ahead, 0          # handed: how many frames of the queue the node has got or is getting
        self.given, self.first = [], False          # when the node got the first byte of each try, ns
        self.reader, self.frames, self.queue, self.bytes = CanHost(), [], [], []
        self.every = 0              # at least this many bits between two bytes
        self.stop_at = None         # number of a byte that comes 60 bits late, counted over all frames
        self.count, self.next = 0, 0
        self.accept = lambda now: True
        self.log = []               # (time in bits, "takes" or "gives", byte) of the last bytes of the link

    def send(self, id, data=b"", extended=False, remote=False, dlc=None):
        self.queue.append(list(frame_bytes(id, data, extended, remote, dlc)))

    @property
    def idle(self):
        return not self.queue and not self.bytes

    def offer(self, now):
        if not self.bytes and self.handed < (len(self.queue) if self.ahead else min(len(self.queue), 1)):
            self.bytes += self.queue[self.handed]
            self.handed, self.first = self.handed + 1, True
        if not self.bytes or now < self.next:
            return None
        if self.count == self.stop_at:
            self.stop_at, self.next = None, now + 60 * PS
            return None
        return self.bytes[0]

    def taken(self, now):
        self.log.append((now / PS, "gives", self.bytes.pop(0)))
        if self.first:
            self.given.append(now / 1000)
            self.first = False
        self.count += 1
        self.next = now + self.every * PS

    def got(self, byte, now=0):
        self.log.append((now / PS, "takes", byte))
        frame = self.reader.take(byte)
        if frame:
            self.frames.append(frame)
            if frame.mine or frame.lost:
                assert frame.good and frame.mine or not self.ahead, f"the node says {frame}, and nothing has disturbed it"
                self.handed -= 1
                if frame.good and frame.mine:
                    assert self.queue, f"the node says that it sent {frame}, and the host has given it nothing to send"
                    self.queue.pop(0)


async def play(dut, scene, link, lock, host=None, release=0, limit=60e6):
    """Play a scene with the core, at most `limit` ns. It leaves reset `release` ps after the start. Returns (stage, host)."""
    host = host or Host()
    stage = scenes.Stage(host.send)
    scene(stage)
    bus = stage.bus

    def txd():
        """The level that the core puts on the wire. The pull-up makes a 1 of a pin that is not driven."""
        enable, value = str(dut.uio_oe.value), str(dut.uio_out.value)
        assert enable[:7] == "0000000" and str(dut.uo_out.value) == "000000", f"the core drives other pins: uio_oe {enable}, uo_out {dut.uo_out.value}"
        level = value[7] if enable[7] == "1" else "1"
        assert level in "01", f"txd has no known value at {bus.now:.0f} ns"
        return int(level)

    dut.clk.value = dut.in_valid.value = dut.in_data.value = 0
    dut.ui_in.value, dut.uio_in.value, dut.out_ready.value, dut.rst.value = 0x1F, 0xFF, 1, 1
    for value in (0, 1) * (25 if link else 3) + (0,):       # 5 us on the chip
        dut.clk.value = value
        await Timer(100, "ns")
    begin, now = get_sim_time("ps"), 0
    edge, low, wire, last, offered, accept, still = PS * 3 // 10, None, [], 1, None, True, 0
    bus.settle(0.0, 1)                          # the scripts start here, as they do with the ideal node
    if not release:
        dut.rst.value = 0
    while not (stage.over and host.idle and now > release):
        planned = bus.next_time
        times = [edge, *([low] if low else []), *(t for t, _ in wire[:1]), *([release] if release > now else [])]
        woken = math.floor(planned * 1000) + 1 if planned is not None else None        # never too early, or it would stand still here
        times += [woken] if woken is not None else []
        due = max(min(times), now)
        still = still + 1 if due == now else 0
        assert still < 100, f"the bench stands still at {now} ps"
        if due > now:
            if link:
                await First(Timer(due - now, "ps"), dut.uio_out.value_change, dut.uio_oe.value_change)
                now = round(get_sim_time("ps") - begin)
            else:
                await Timer(due - now, "ps")
                now = due
        if now == release and release:
            dut.rst.value = 0
        if now == edge:                         # the core sees the level from before
            ready, valid = str(dut.in_ready.value), str(dut.out_valid.value)
            assert valid in "01" and ready in "01", f"no known value at {bus.now:.0f} ns: out_valid {valid}, in_ready {ready}"
            if valid == "1" and accept and now > release:
                host.got(int(dut.out_data.value), now)
            dut.clk.value = 1
            await Timer(1, "ps")
            if ready == "1" and offered is not None and now >= release:
                host.taken(now)
            offered = host.offer(now) if now >= release else None
            accept = host.accept(now)
            dut.in_valid.value, dut.in_data.value, dut.out_ready.value = int(offered is not None), offered or 0, int(accept)
            low = now + (FREE_PS // 2 if link else PS // 4)
            if not link:
                new = txd()
                if new != last:                 # the bit ends an eighth later, and there the level changes
                    wire.append((now + PS // 8, new))
                    last = new
            edge = now + (FREE_PS if link else PS)
            now += 1
        if low and now >= low:
            dut.clk.value = 0
            low = None
        level, own = bus.level, bus.txd
        if link:
            own = txd() if now > release else 1
        while wire and wire[0][0] <= now:
            own = wire.pop(0)[1]
        if own == bus.txd and (woken is None or woken > now) and bus.now:
            bus.now = now / 1000                # nothing has happened on the wire
        elif bus.settle(now / 1000, own) != level:
            dut.ui_in.value = 0x1E | bus.level
            if level == 1 and lock and not link:
                edge = now + PS * 7 // 8        # the clock of the core starts anew, on the chip the sheet does that
        if now > limit * 1000:                  # a node that does something wrong may do it for ever. The first wrong bit tells what
            break
    bus.trace.end = bus.now
    return stage, host


# What has to be right

def dominant(trace):
    """[(start, end)] of every time that the node under test drives a 0, in bits."""
    changes = [(t / BIT, value) for t, value in zip(trace.wave("txd").times, trace.wave("txd").values)] + [(trace.end / BIT, 1)]
    return [(a, b) for (a, value), (b, _) in zip(changes, changes[1:]) if value == 0]


def show(trace, bit):
    """The levels on the bus and of txd around a time in bits, one character for each bit."""
    start = max(math.floor(bit) - 30, 0)
    return ", ".join(f"{name} " + "".join(str(trace.wave(name).at((bit % 1 + n + 0.5) * BIT)) for n in range(start, start + 50)) for name in ("can", "txd")) \
        + f" from bit {start + bit % 1:.2f} on"


def same_levels(name, trace, ideal):
    """Returns how far an edge of txd is from its place at most, in bits. Others synchronise to the edges of this node, so a chip clock of delay
    in each frame adds up from frame to frame. `shift` follows that slowly, by at most two chip clocks at each 0."""
    mine, want, shift, away = dominant(trace), dominant(ideal), 0.0, 0.0
    for a, b in itertools.zip_longest(mine, want, fillvalue=(1e9, 1e9)):
        off = max(abs(a[0] - b[0] - shift), abs(a[1] - b[1] - shift))
        if off > can.EDGE_TOLERANCE:
            text = [f"0 from bit {x:.2f} for {y - x:.2f} bits" if x < 1e9 else "nothing more" for x, y in (a, b)]
            raise AssertionError(f"{name}: txd is {text[0]}, need {text[1]}. Levels: {show(trace, min(a[0], b[0]))}")
        away = max(away, off)
        shift += min(max(a[1] - b[1] - shift, -1 / 60), 1 / 60)
    return away


CODES = {"bit": (1,), "stuff": (2,), "form": (3,), "crc": (3, 4), "ack": (5,)}


def same_events(name, frames, events, exact=False):
    """What the host was told. Errors do not exclude each other, 7.1: a dominant bit in the fixed end of its own frame is a bit error and a form
    error, and a stuffed 1 of its own frame that reads 0 after five 0s is a bit error and a stuff error. With a wrong check sum
    and a dominant acknowledge delimiter both 3 and 4 are true, `exact` is for a scene where only one is."""
    for n, (frame, event) in enumerate(zip(frames, events)):
        where = f"{name}: frame {n}: the host reads {frame}, need {event}"
        assert frame.good == event.good, where
        if event.good:
            m = event.message
            assert frame[:5] == (m.id, m.extended, m.remote, len(m.data) if m.dlc is None else m.dlc, m.data), where
            assert (frame.mine, frame.lost) == (event.mine, event.lost), where
        else:
            codes = (1, 3) if event.mine and event.error == "form" else (1, 2) if event.six else \
                (4,) if exact and event.error == "crc" else CODES[event.error]
            assert frame.error in [ERRORS[c] for c in codes], where
            assert frame.mine == event.mine and frame.lost == event.lost or event.lost and (frame.mine or frame.lost), where
    assert len(frames) == len(events), f"{name}: the host was told of {len(frames)} frames, need {len(events)}"


def same_others(name, stage, ideal):
    for n, (a, b) in enumerate(zip(stage.nodes, ideal.nodes)):
        for what in ("received", "sent"):
            assert getattr(a, what) == getattr(b, what), f"{name}: node {n} has {what} {getattr(a, what)}, need {getattr(b, what)}"
        assert [k for _, k in a.errors] == [k for _, k in b.errors], f"{name}: node {n} saw the errors {a.errors[-5:]}, need {b.errors[-5:]}"


def no_new_violations(name, trace, ideal=None, since=0.0):
    """Before `since` the node under test does not take part, so it has nothing to acknowledge."""
    report = can.check(trace, RATE, "can", node="txd")
    usual = can.check(ideal, RATE, "can", node="txd").rules if ideal else set()
    new = [v for v in report.violations if v.rule not in usual and not (v.rule == "can.node_ack" and v.time < since)]
    assert not new, f"{name}: {new[0].time:.0f} ns {new[0].rule}: {new[0].text}. Levels: {show(trace, new[0].time / BIT)}"


def joined(trace, start, bits=11):
    """When a node that is switched on at `start` has seen eleven recessive bits in a row, in ns. A bit is what the bus is at its sample point, 10,
    so eleven of them can be seen in a little more than ten bit times, if the node is switched on just before a sample point."""
    wave = trace.wave("can")
    points = [start, *(t for t, _ in wave.edges(start)), trace.end]
    return next(a + bits * BIT for a, b in zip(points, points[1:]) if wave.at(a) and b - a > (bits - 0.1) * BIT)


def rest_before(trace, start):
    """The longest time in bits that the bus was recessive between `start` and the first 0 of the node under test."""
    first = next((t for t, _ in trace.wave("txd").edges(start, value=0)), None)
    if first is None:
        return None
    wave = trace.wave("can")
    points = [start, *(t for t, _ in wave.edges(start, first)), first]
    return max([(b - a) / BIT for a, b in zip(points, points[1:]) if wave.at(a)], default=0.0)


class Enough(Exception):
    """The one scene of ONLY is right."""


class Test:
    def __init__(self, dut, link, lock):
        self.dut, self.link, self.lock = dut, link, lock
        self.frames, self.away = 0, 0.0
        self.step = 5 if link else 1            # the chip's RTL is slow, so every fifth place there

    def done(self, name, stage, host, away=None):
        self.frames += len(host.frames)
        self.dut._log.info(f"progress: {name} is right, {len(host.frames)} frames, {stage.bus.now / 1e6:.1f} ms"
                           + (f", txd up to {away:.3f} bits away from its place" if away is not None else ""))

    async def strict(self, name, scene, host=None, exact=False):
        """The core does the same as the ideal node, bit by bit. ONLY=name in the environment plays this scene and no other, to look into it."""
        only = os.environ.get("ONLY")
        if only and only != name:
            return
        ideal, node = scenes.expected(scene)
        stage, host = await play(self.dut, scene, self.link, self.lock, host, limit=ideal.bus.now + 300 * BIT)
        if self.link and not host.ahead:        # what the node has to do depends on when it got its messages
            ideal, node = scenes.expected(scene, host.given, stage.bus.trace.wave("txd"))
        try:
            away = same_levels(name, stage.bus.trace, ideal.bus.trace)
        except AssertionError as wrong:
            place = float(str(wrong).split("from bit ")[-1].split()[0]) + 30
            raise AssertionError(f"{wrong}. The host near it: " + ", ".join(f"{t:.2f} {what} {byte:02x}" for t, what, byte in host.log if abs(t - place) < 12)) from None
        self.away = max(self.away, away)
        same_events(name, host.frames, node.events, exact)
        same_others(name, stage, ideal)
        no_new_violations(name, stage.bus.trace, ideal.bus.trace)
        self.done(name, stage, host, away)
        if only:
            self.dut._log.info("result: the host " + ", ".join(f"{t:.2f} {what} {byte:02x}" for t, what, byte in host.log[:80]))
            raise Enough

    def clean(self, name, stage, host, own, others, since=0.0):
        """No errors at all, and every frame has come to everybody else. `others` has the messages of each other node."""
        full = [m._replace(dlc=len(m.data) if m.dlc is None else m.dlc) for m in own]
        others = [[m._replace(dlc=len(m.data) if m.dlc is None else m.dlc) for m in part] for part in others]
        no_new_violations(name, stage.bus.trace, since=since)
        for n, node in enumerate(stage.nodes):
            assert not node.errors, f"{name}: node {n} saw errors {node.errors[:5]}"
            for part in [full, *others[:n], *others[n + 1:]]:
                got = [m for m in node.received if m in part]
                assert got == part, f"{name}: node {n} received {got}, need {part}"
        bad = [f for f in host.frames if not f.good]
        assert not bad, f"{name}: the host was told of {bad}"
        sent = [CanMessage(f.id, f.data, f.extended, f.remote, f.dlc) for f in host.frames if f.mine]
        assert sent == full, f"{name}: the host was told that it sent {sent}, need {full}"
        return [CanMessage(f.id, f.data, f.extended, f.remote, f.dlc) for f in host.frames if not f.mine]


def race(own, other, offsets):
    def scene(stage):
        """The host gives a frame at some time, and somebody else starts `offset` bits later, in no step with the clock of the core."""
        rival = stage.node()

        def process(me):
            yield scenes.Wait(until=40 * BIT)
            for offset in offsets:
                start = me.now
                stage.own(**scenes.message_args(own))
                yield scenes.Wait(until=start + offset * BIT)
                rival.send(**scenes.message_args(other))
                yield scenes.Wait(until=start + 260.37 * BIT)
        stage.script(process)
    return scene


async def short_form(test):
    """Everything that one of the faults of can_reference.v needs to be found, planted.py has them, and each kind of thing that a node does."""
    dut, link, lock, s, step = test.dut, test.link, test.lock, scenes, test.step
    await test.strict("every kind of frame", s.every_kind)
    await test.strict("lengths of 9 to 15", s.long_codes)
    await test.strict("a stuffed bit behind the check sum", s.end_with_stuffing)
    await test.strict("reserved bits", s.reserved_bits)
    await test.strict("pauses of two and three bits, a sender +0.0 % off", s.close_starts())
    await test.strict("a start at any time within a bit", s.any_phase(s.NEAR_TICK))
    await test.strict("a start right after a frame without data", s.after_remote)
    await test.strict("own frames right after a remote frame", s.own_after_remote)
    await test.strict("a start right after its own remote frame", s.start_after_own_remote)
    for error in (0.005, -0.005):
        await test.strict(f"a sender {100 * error:+.1f} % off", s.other_rate(error))
    await test.strict("arbitration at every place", s.arbitration(step))
    await test.strict("a 0 at each bit of a standard frame", s.disturbed(SHORT[0], 1, step))
    await test.strict("a 0 at each bit of its own standard frame", s.own_disturbed(SHORT[0], 0, step))
    await test.strict("a wrong check sum that somebody acknowledges", s.wrong_sum, exact=True)
    await test.strict("overload frames of others", s.overloads)
    await test.strict("nobody acknowledges", s.nobody_there)

    # The host does not have its next byte in time. The node breaks the frame off, and nobody takes it for a good one.
    own = CanMessage(0x0F1E2D3, b"\x12\x34\x56\x78", True)
    size = len(frame_bytes(**s.message_args(own)))
    for late in range(1, size, 3 if link else 1):
        def scene(stage):
            other = stage.node()

            def process(me):
                yield s.Wait(until=40 * BIT)
                stage.own(**s.message_args(own))
                yield s.Wait(when=lambda pins: other.received)
            stage.script(process)
        host = Host()
        host.stop_at = late
        stage, host = await play(dut, scene, link, lock, host)
        name = f"byte {late} of the host comes late"
        assert [(f.good, f.mine, f.error) for f in host.frames] == [(False, True, ERRORS[6]), (True, True, "")], f"{name}: the host reads {host.frames}"
        assert stage.nodes[0].received == [own._replace(dlc=4)], f"{name}: others received {stage.nodes[0].received}"
        times = [b - a for a, b in dominant(stage.bus.trace)]
        assert any(5.65 < t < 11.35 for t in times) and max(times) < 11.35, f"{name}: no error flag"
        test.done(name, stage, host)

    # It is switched on in the middle of the traffic of others, with and without a frame to send.
    r = s.random.Random(20)
    messages = [CanMessage(s.identifier(r, n % 2), r.randbytes(n % 5), bool(n % 2)) for n in range(6)]
    wish = CanMessage(0x7EF, b"\x99")
    # Then in small steps around the end of the first frame: it is over after the 0 of bit 103, and the next one starts at 115.
    times = [25 + n + 0.29 * (n % 7) for n in range(0, 260, 26 if link else 4)] + [103.51 + n / (2 if link else 8) for n in range(6 if link else 24)]
    for n, time in enumerate(times):
        release, waits = round(time * PS), n % 4 < 2

        def scene(stage):
            a, b = stage.node(), stage.node()
            for m in messages[:3]:
                a.send(**s.message_args(m))
            for m in messages[3:]:
                b.send(**s.message_args(m))
            if waits:
                stage.own(**s.message_args(wish))
        stage, host = await play(dut, scene, link, lock, release=release)
        name = f"switched on {release / PS:.2f} bits after the start, {'with' if waits else 'without'} a frame to send"
        since = joined(stage.bus.trace, release / 1000)
        read = test.clean(name, stage, host, [wish] * waits, [messages[:3], messages[3:]], since)
        # It has to read each frame that starts after eleven whole bits, and may read one that starts after ten and a part.
        others = [f for f in can.check(stage.bus.trace, RATE, "can").frames if f.id != wish.id]
        must, may = ([f.id for f in others if f.time > t - BIT / 5] for t in (since, joined(stage.bus.trace, release / 1000, 10.1)))
        assert [m.id for m in read] in (must, may), f"{name}: the host read {read}, need the last {len(must)} of six"
        rest = rest_before(stage.bus.trace, release / 1000)
        assert rest is None or rest > 9.8, f"{name}: it drives a 0 after at most {rest:.1f} recessive bits in a row"
        test.frames += len(host.frames)
    dut._log.info("progress: switched on in the middle of traffic is right")


async def the_rest(test):
    """The same things in other forms: other pauses, places and kinds of frames, random traffic, and the search for the largest error of a clock."""
    dut, link, lock, s, step = test.dut, test.link, test.lock, scenes, test.step
    for error in (0.005, -0.005):
        await test.strict(f"pauses of two and three bits, a sender {100 * error:+.1f} % off", s.close_starts(error))
    await test.strict("a start at any time within a bit, all of it", s.any_phase())
    await test.strict("own frames", s.own_frames(count=20 if link else 99), Host(ahead=bool(link)))
    if link:
        await test.strict("own frames, each one given when the last one was sent", s.own_frames(count=20))
    for error in (0.005, -0.005):
        await test.strict(f"own frames, others {100 * error:+.1f} % off", s.own_frames(error, 11, 8 if link else 20))
    host = Host()
    host.every = 6
    await test.strict("own frames from a host that takes its time", s.own_frames(seed=12, count=12), host)
    await test.strict("three at once", s.three_at_once)
    await test.strict("a 0 at each bit of an extended frame", s.disturbed(SHORT[1], 1, step, 1 + 2 * (step > 1)))
    await test.strict("a 0 at each bit of its own extended frame", s.own_disturbed(SHORT[1], 0, step))
    for m, kind in zip(SHORT, ("a standard", "an extended")):
        await test.strict(f"each bit of {kind} frame wrong", s.flipped(m, step))
        await test.strict(f"six 0s from each bit of {kind} frame on", s.disturbed(m, 6, step))
        await test.strict(f"the wire is cut at each bit of {kind} frame of its own", s.own_disturbed(m, 1, step))

    # A host that does not take its bytes for a while: nothing changes on the bus, and later frames are right again.
    host = Host()
    host.accept = lambda now: not 100 * PS < now < 700 * PS
    ideal, node = s.expected(s.every_kind)
    stage, host = await play(dut, s.every_kind, link, lock, host)
    same_levels("a host that does not read", stage.bus.trace, ideal.bus.trace)
    same_events("a host that does not read", host.frames[-40:], node.events[-40:])
    test.done("a host that does not read", stage, host)

    # The host gives a frame while somebody else starts, at any time between two bits.
    for own, other in ((CanMessage(0x100, b"\x01"), CanMessage(0x101, b"\x02")), (CanMessage(0x101, b"\x03"), CanMessage(0x100, b"\x04"))):
        offsets = [n / 4 for n in range(20)] if link else [n / 16 for n in range(56)]
        name = f"a frame of its own ({own.id:#x}) and one of somebody else ({other.id:#x}) at any time"
        stage, host = await play(dut, race(own, other, offsets), link, lock)
        read = test.clean(name, stage, host, [own] * len(offsets), [[other] * len(offsets)])
        assert read == [other._replace(dlc=1)] * len(offsets), f"{name}: the host read {read}"
        test.done(name, stage, host)

    # Everybody talks at random, with clocks 1 % apart.
    for seed in range(1 if link else 3):
        count = 20 if link else 60
        said = []

        def scene(stage):
            say = stage.own

            def own(**m):
                said[0].append(CanMessage(m["id"], m["data"], m["extended"], m["remote"], m["dlc"]))
                say(**m)
            stage.own = own
            said[:] = [[]]
            s.random_traffic(count=count, seed=30 + seed)(stage)
            for node in stage.nodes:
                said.append([])

                def send(node=node, mine=said[-1], inner=node.send, **m):
                    mine.append(CanMessage(m["id"], m["data"], m["extended"], m["remote"], m["dlc"]))
                    inner(**m)
                node.send = send
        stage, host = await play(dut, scene, link, lock)
        name = f"random traffic {seed}"
        test.clean(name, stage, host, said[0], said[1:])
        test.done(name, stage, host)

    # How far may the clock of a sender be off?
    limits = []
    for sign in (1, -1):
        good, bad = 0.005, 0.03
        while bad - good > 0.001:
            middle = (good + bad) / 2
            try:
                await test.strict(f"a sender {100 * sign * middle:+.2f} % off", s.other_rate(sign * middle))
                good = middle
            except AssertionError:
                bad = middle
        limits.append(100 * sign * good)
    return f", others may be {limits[1]:.1f} to {limits[0]:+.1f} % off"


async def test_can_node(dut, link, lock, form=""):
    """`form` is "short" or "rest" for one half of it. On the chip both together take longer than one run may."""
    test, text = Test(dut, link, lock), ""
    try:
        if form != "rest":
            await short_form(test)
        if form != "short":
            text = await the_rest(test)
    except Enough:
        text = f", nothing but {os.environ['ONLY']}"
    dut._log.info(f"measured {test.frames} frames right{form and ' in the form ' + form}, txd up to {test.away:.2f} bits away from its place{text}")
