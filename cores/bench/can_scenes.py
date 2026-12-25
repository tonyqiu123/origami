"""The traffic for the CAN node of our own, and what a node has to do in it. Clause numbers are those of the Bosch CAN Specification 2.0,
part B, September 1991.

Every scene is played twice: with the core, and in Python with `Ideal`, the CAN node of checkers/models/can.py. The core has to put the same
levels on the bus at the same times, tell its host the same, and leave the other nodes with the same frames and errors. checkers/can.py then
reads the bus on its own.
"""
import math
import random
from typing import NamedTuple

from checkers.can import crc15
from checkers.models import CanNode
from checkers.models.base import Model, Wait
from checkers.models.can import CanMessage, stuff
from checkers.trace import Trace

RATE = 500_000
BIT = 1e9 / RATE                # ns


class Active(CanNode):
    """A node that stays error active however often it is disturbed, so that every case of a scene begins alike. It starts after 20 bits, when
    the node under test has seen its eleven recessive ones."""
    state = "error active"

    def _run(self):
        yield Wait(until=20 * BIT)
        yield from super()._run()

    @staticmethod
    def _message(body, head, dlc):
        return CanNode._message(body, head, dlc)._replace(dlc=dlc)


class Event(NamedTuple):
    """What a node tells its host about one frame."""
    message: object             # None for a broken frame
    good: bool
    mine: bool
    lost: bool
    error: str
    six: bool = False           # the wrong bit was also the sixth equal one in a row, so it is a stuff error as well. 7.1


class Ideal(Active):
    """The node under test as it should be. It does what the comment at the top of own/can_node.v promises: it waits for eleven recessive bits
    (section 2; 8, rule 12), sends no overload frames, and only receives a frame that starts in the third bit of the pause.

    A message that is pending while another one is on the bus has to start in the first bit after the pause (3.2.5). Without `given` a message is
    pending from the moment on when the host wants to send it, also when it has to be sent again. Behind a link a node knows of it later:
    given[n] is when the host gave the first byte for the n-th try, in ns, and `real` is what the node under test then put on the wire.
    A message that came in the last half bit before a start may take that start or the next one, and here it does what the real one did.
    Up to there the way through the link counts, and no standard says how long that is."""

    def __init__(self, given=None, real=None, **options):
        super().__init__(RATE, pins={"tx": "txd", "rx": "can"}, **options)
        self.events, self.seen, self.six = [], [], False
        self.given, self.real, self.tries = given, real, 0
        self.held = []              # [message, time from which it is pending], not in the queue yet
        self.free = None            # since when the bus is free, None while there is a frame or a pause

    def send(self, *args, **options):
        super().send(*args, **options)
        if self.given is not None:
            self._hold()

    @property
    def idle(self):
        return super().idle and not self.held

    def _hold(self):
        """Takes the last message out of the queue until the host has given it."""
        self.held.append([self._queue.pop(), None])
        self._next()

    def _next(self):
        """Plans when the first message that is held is pending. Only one can be, since the host gives one after the other."""
        if not self.held or self._queue or self.held[0][1] is not None:
            return
        time = max(self.given[self.tries], self.now) if self.tries < len(self.given) else self.now
        self.tries += 1
        self.held[0][1] = time
        if self.free is not None:
            self._plan()
        elif time <= self.now:
            self._queue.append(self.held.pop(0)[0])

    def _plan(self):
        """The bus is free since `free`, and the bits are counted from there."""
        if self.held and self.held[0][1] is not None:
            time = self.held[0][1]
            start = self.free + max(math.ceil((time - self.free) / BIT - 1e-6), 0) * BIT
            if start - time < BIT / 2 and self.real.at(start + BIT / 2):
                start += BIT
            if start <= self.now:
                self._queue.append(self.held.pop(0)[0])
            else:
                self.at(start, lambda: self._queue.append(self.held.pop(0)[0]))

    def _intermission(self):
        begun = yield from super()._intermission()
        if self.given is not None and not begun:
            self.free = self._t
            self._plan()
        return begun

    def _bit(self, level):
        got = yield from super()._bit(level)
        self.seen = [*self.seen[-5:], got]
        return got

    def _error(self, kind, sending):
        self.six = kind == "bit" and len(self.seen) == 6 and len(set(self.seen)) == 1
        return (yield from super()._error(kind, sending))

    def _run(self):
        while True:
            yield Wait(when=lambda pins: pins["rx"] == 1)
            begin = self.now
            yield Wait(until=begin + 11 * self.bit, when=lambda pins: pins["rx"] == 0)
            if self.now >= begin + 11 * self.bit - 1:
                break
        yield from CanNode._run(self)

    def _flag(self, count):
        """No overload flag. It waits for the end of the flag of others and of its delimiter. 3.2.4"""
        while True:
            while (yield from self._bit(1)) == 0:
                pass
            for _ in range(2, 9):
                if (yield from self._bit(1)) == 0:
                    break
            else:
                return

    def _frame(self, mine, begun):
        self.free = None
        before = len(self.errors), len(self.received), len(self.sent), self.lost
        stayed = yield from super()._frame(None if begun else mine, begun)
        errors, received, sent = self.errors[before[0]:], self.received[before[1]:], self.sent[before[2]:]
        self.events.append(Event((received + sent + [None])[0], not errors, stayed, self.lost > before[3], errors[0][1] if errors else "", bool(errors) and self.six))
        if self.given is not None and mine and not begun:
            if not sent:                        # the host has to give it again
                self.held.insert(0, [self._queue.pop(0), None])
            self._next()
        return stayed


class Bus:
    """The wire, and all nodes on it but the one under test. Times in ns."""

    def __init__(self):
        self.models, self.level, self.txd, self.now, self.trace = [], 1, 1, 0.0, Trace()
        self.high = []              # (from, to) where the wire is cut and everybody sees a 1
        self.changed = 0.0
        self.trace.add(0.0, "can", 1)
        self.trace.add(0.0, "txd", 1)

    @property
    def next_time(self):
        times = [t for t in (m.next_time for m in self.models) if t is not None]
        times += [t for part in self.high for t in part if t > self.now]
        return min(times, default=None)

    def settle(self, now, txd):
        """All nodes see the wire until nothing changes any more, and at least twice, because a script may have given one of them something to
        send. Returns its level."""
        self.now = now
        level = self.level
        for turn in range(50):
            drives = [m.step(now, {"can": level}) for m in self.models]
            txd = next((1 if d["txd"] is None else d["txd"] for d in drives if "txd" in d), txd)
            new = 0 if txd == 0 or any(d.get("can") == 0 for d in drives) else 1
            if any(a <= now < b for a, b in self.high):
                new = 1
            if new == level and turn:
                break
            level = new
        else:
            raise AssertionError(f"the bus does not settle at {now} ns")
        if txd != self.txd:
            self.trace.add(now, "txd", txd)
        if level != self.level:
            self.trace.add(now, "can", level)
            self.changed = now
        self.txd, self.level = txd, level
        return level


class Later(Model):
    """Runs a generator of Wait objects that sees the bus as `pins["rx"]`."""
    inputs = ("rx",)
    outputs = {"tx": None}

    def __init__(self, process):
        super().__init__({"tx": "can", "rx": "can"})
        self.finished = False
        self.spawn(self._go(process))

    def _go(self, process):
        yield from process(self)
        self.finished = True


class Stage:
    """One scene. `own` gives a frame to the node under test. A scene adds nodes and scripts and is over when all of them are done."""

    def __init__(self, own):
        self.bus, self.own, self.nodes, self.scripts, self.player = Bus(), own, [], [], None

    def node(self, **options):
        node = Active(RATE, pins={"tx": "can", "rx": "can"}, **options)
        self.nodes.append(node)
        self.bus.models.append(node)
        return node

    def script(self, process):
        script = Later(process)
        self.scripts.append(script)
        self.bus.models.append(script)
        return script

    def play(self, levels, start, speed_error=0.0):
        """A sender that does not listen: it plays these levels, one a bit, from `start` ns on. One frame after the other."""
        if not self.player:
            self.player = Later(lambda me: iter(()))
            self.bus.models.append(self.player)
        for n, level in enumerate([*levels, 1]):
            if n == 0 or level != levels[n - 1]:
                self.player.at(start + n * BIT / (1 + speed_error), lambda value=level: self.player.drives.__setitem__("tx", None if value else 0))

    @property
    def over(self):
        return self.bus.level == 1 and self.bus.now - self.bus.changed > 14 * BIT and self.bus.next_time is None \
            and all(s.finished for s in self.scripts) and all(n.idle for n in self.nodes)


def expected(scene, given=None, real=None):
    """Play a scene with the ideal node, see there for `given` and `real`. Returns (stage, node)."""
    node = Ideal(given, real)
    stage = Stage(node.send)
    stage.bus.models.append(node)
    scene(stage)
    bus = stage.bus
    bus.settle(0.0, 1)
    while not (stage.over and node.idle):
        planned = bus.next_time
        bus.settle(bus.now + BIT if planned is None else max(planned, bus.now), 1)
        assert bus.now < 1e9, "the scene has no end"
    bus.trace.end = bus.now
    return stage, node


# The messages

def message_args(m):
    return dict(id=m.id, data=m.data, extended=m.extended, remote=m.remote, dlc=m.dlc)


def kinds(seed=1):
    """Every kind of frame: both lengths of the identifier, 0 to 8 bytes, remote frames with every length, and data full of stuffed bits."""
    r, out = random.Random(seed), []
    for extended in (False, True):
        for size in range(9):
            out.append(CanMessage(identifier(r, extended), r.randbytes(size), extended))
            out.append(CanMessage(identifier(r, extended), b"", extended, True, size))
        for data in (bytes(8), b"\xff" * 8, b"\x0f\x83\xe0\xf8\x3e\x0f\x83\xe0", b"\xf8\x3e\x0f\x83\xe0\xf8\x3e\x0f", b"\x55" * 8):
            out.append(CanMessage(identifier(r, extended), data, extended))
        for id in ((0, 0x7EF, 0x010, 0x555) if not extended else (0, 0x1FBFFFFF, 1, 0x0003FFFF)):
            out.append(CanMessage(id, b"\x01", extended))
    return out


def identifier(r, extended):
    """3.2.1: the seven highest bits are not all recessive."""
    while True:
        id = r.getrandbits(29 if extended else 11)
        if id >> (22 if extended else 4) != 127:
            return id


def stuffed_end(count=12):
    """Messages with a stuffed bit after the last bit of the check sum. 6"""
    r, out = random.Random(2), []
    while len(out) < count:
        m = CanMessage(identifier(r, len(out) % 2), r.randbytes(r.randrange(4)), bool(len(out) % 2))
        line = stuff(m.bits())
        if line[-6:-1] == [1 - line[-1]] * 5 and line[-1] == len(out) // 2 % 2:
            out.append(m)
    return out


def raw(m, change=None):
    """All bits of a frame for `play`, up to the end of the end of frame. The acknowledge slot is left to others."""
    bits = m.bits()
    if change:
        bits = change(bits)
    return stuff(bits) + [1] * 10


def with_reserved(m, *places):
    """The same frame with a 1 in reserved bits, and the check sum for that."""
    def change(bits):
        body = [bit | (n in places) for n, bit in enumerate(bits[:-15])]
        return body + crc15(body)
    return change


# The scenes. First what others send.

def every_kind(stage):
    """The node under test is the only one that can acknowledge."""
    sender = stage.node()
    for m in kinds():
        sender.send(**message_args(m))


def long_codes(stage):
    """A length of 9 to 15. The specification forbids to send it (3.2.1), ISO 11898-1 reads it as 8 bytes."""
    sender, r = stage.node(), random.Random(3)
    for dlc in range(9, 16):
        for extended in (False, True):
            sender.send(identifier(r, extended), r.randbytes(8), extended, dlc=dlc)
            sender.send(identifier(r, extended), b"", extended, True, dlc)


def end_with_stuffing(stage):
    sender = stage.node()
    for m in stuffed_end():
        sender.send(**message_args(m))


def reserved_bits(stage):
    """3.2.1: receivers accept dominant and recessive reserved bits in all combinations. r0 is bit 14 of a standard frame, counted with the
    start bit, and r1 and r0 are 33 and 34 of an extended one."""
    start = 20 * BIT
    for m, places in ((CanMessage(0x123, b"\x5a"), (14,)), (CanMessage(0x0123456, b"\x5a", True), (33,)), (CanMessage(0x0123456, b"\x5a", True), (34,)),
                      (CanMessage(0x0123456, b"\x5a", True), (33, 34))):
        levels = raw(m, with_reserved(m, *places))
        stage.play(levels, start)
        start += (len(levels) + 3) * BIT


def close_starts(speed_error=0.0):
    def close(stage):
        """Frames after a pause of three bits, and of two: a start in the third bit of the pause is a good one. 3.2.5"""
        start, r = 20 * BIT, random.Random(4)
        for n in range(24):
            extended = bool(n & 4)
            levels = raw(CanMessage(identifier(r, extended), r.randbytes(r.randrange(4)), extended)) + [1] * (3 if n % 3 == 0 else 2)
            stage.play(levels, start, speed_error)
            start += len(levels) * BIT / (1 + speed_error)
    return close


CLOCK = BIT / 120       # a chip clock
# A sheet ticks 80 chip clocks after an edge, or 105 in our model of it, and then once a bit. The start has to meet the one chip clock of that
# tick, and the edge before it is only known to one chip clock. Steps of a third of it meet it for sure, whole ones may miss it.
NEAR_TICK = [n / 3 for n in range(3 * 72, 3 * 90)]
ALL_PHASES = [*range(72), *NEAR_TICK, *range(90, 100), *(n / 3 for n in range(300, 330)), *range(110, 121)]


def any_phase(steps=ALL_PHASES):
    def scene(stage):
        """A frame on an idle bus, at each time within a bit. The clock of the node under test runs freely until the start bit comes, so once the
        start comes just as that clock ticks. The node must not take one start bit for two, or miss it."""
        start, r = 20 * BIT, random.Random(17)
        for n in steps:
            levels = raw(CanMessage(identifier(r, False)))
            stage.play(levels, start)
            start += (len(levels) + 4) * BIT + n * CLOCK
        stage.play(raw(CanMessage(0x2A5)), start)
    return scene


def after_remote(stage):
    """A start in the third bit of the pause, after frames without data: remote ones, whole or broken off by an error, and some of length 0."""
    start, r = 20 * BIT, random.Random(14)

    def message(n):
        extended = bool(n & 1)
        return CanMessage(identifier(r, extended), b"", extended, n % 8 != 6, r.randrange(9) if n % 8 != 6 else None)
    for n in range(32):
        levels = raw(message(n))
        if n & 2:                                       # a stuff error in the check sum: six 0s, and the flag that they start. 7.2
            cut = len(levels) - 17
            while levels[cut - 1] == 0:
                cut -= 1
            levels = levels[:cut] + [0] * 6 + [1] * 14
        levels += [1, 1] + raw(CanMessage(identifier(r, n & 4 > 0), r.randbytes(n % 3), n & 4 > 0)) + [1] * 3
        stage.play(levels, start)
        start += len(levels) * BIT


def own_after_remote(stage):
    """The node under test gets a frame to send while somebody else sends a remote frame, whole or with a wrong bit in the check sum."""
    other, r = stage.node(), random.Random(15)

    def process(me):
        for n in range(16):
            yield Wait(until=me.now + 20 * BIT)
            other.send(identifier(r, n & 1 > 0), b"", n & 1 > 0, True, r.randrange(9),
                       tamper=(lambda line: line[:-5] + [1 - line[-5]] + line[-4:]) if n & 2 else None)
            yield Wait(when=lambda pins: pins["rx"] == 0)
            yield Wait(until=me.now + 10 * BIT)
            stage.own(**message_args(CanMessage(identifier(r, n & 4 > 0), b"" if n & 8 else r.randbytes(n % 3), n & 4 > 0, n & 8 > 0)))
            yield Wait(until=me.now + 330 * BIT)
    stage.script(process)


def start_after_own_remote(stage):
    """Somebody starts in the third bit of the pause behind a remote frame of the node under test."""
    stage.node()
    start, r = 40 * BIT, random.Random(16)
    given = []
    for n in range(8):
        opener, extended = raw(CanMessage(0x700, b"")), n & 1 > 0
        own = CanMessage(identifier(r, extended), b"", extended, True, r.randrange(9))
        levels = opener + [1] * (3 + len(raw(own)) + 2) + raw(CanMessage(identifier(r, n & 2 > 0), r.randbytes(n % 3), n & 2 > 0)) + [1] * 20
        stage.play(levels, start)
        given.append((start + 20 * BIT, own))
        start += len(levels) * BIT

    def process(me):
        for time, own in given:
            yield Wait(until=time)
            stage.own(**message_args(own))
    stage.script(process)


def other_rate(speed_error, seed=5):
    def scene(stage):
        """One node with another clock."""
        sender = stage.node(speed_error=speed_error)
        for m in random.Random(seed).sample(kinds(seed), 24) + stuffed_end(4):
            sender.send(**message_args(m))
    return scene


SHORT = [CanMessage(0x2A5, b"\x47"), CanMessage(0x0F1E2D3, b"", True)]


def flipped(m, step=1):
    def scene(stage):
        """Each bit of a frame wrong once, up to the end of the check sum. The sender sees the flag and sends again."""
        sender = stage.node()
        for n in range(1, len(stuff(m.bits())), step):
            sender.send(**message_args(m), tamper=lambda line, n=n: [bit ^ (k == n) for k, bit in enumerate(line)])
    return scene


def places(m, first, step):
    """Every `step`-th bit of a frame, and each of the ten behind the check sum, because each of those has a rule of its own."""
    end = len(stuff(m.bits()))
    return sorted({*range(first, end, step), *range(end, end + 10)})


def disturbed(m, count, step=1, first=1):
    def scene(stage):
        """A third node drives 0 for `count` bits, from each bit of a frame on. The end of the frame is ten bits longer than the check sum."""
        sender, bits = stage.node(), places(m, first, step)

        def process(me):
            for bit in bits:
                yield Wait(until=me.now + 20 * BIT)
                sender.send(**message_args(m))
                yield Wait(when=lambda pins: pins["rx"] == 0)
                start = me.now
                yield Wait(until=start + bit * BIT)
                me.drives["tx"] = 0
                yield Wait(until=start + (bit + count) * BIT)
                me.drives["tx"] = None
                yield Wait(when=lambda pins: sender.idle)
        stage.script(process)
    return scene


def wrong_sum(stage):
    """A wrong check sum that a third node acknowledges all the same. The flag comes after the acknowledge delimiter. 7.2"""
    start = 20 * BIT
    for m in SHORT + kinds(6)[4:8]:
        levels = stuff(m.bits()[:-15] + [bit ^ (n in (3, 8)) for n, bit in enumerate(m.bits()[-15:])]) + [1, 0] + [1] * 30
        stage.play(levels, start)
        start += len(levels) * BIT
        stage.play(raw(m) + [1] * 6, start)
        start += (len(raw(m)) + 6) * BIT


def overloads(stage):
    """Another node asks for one or two overload frames, after a frame of somebody else and after one of the node under test. 3.2.4"""
    sender, busy = stage.node(), stage.node()

    def process(me):
        for n in (1, 2, 1):
            yield Wait(until=me.now + 40 * BIT)
            for own in (False, True):
                sender.send(**message_args(SHORT[1]))
                yield Wait(when=lambda pins: pins["rx"] == 0)
                yield Wait(until=me.now + 20 * BIT)
                busy.overload = n
                if own:
                    stage.own(**message_args(SHORT[0]))
                yield Wait(when=lambda pins, k=len(sender.sent): len(sender.sent) > k)   # in the last bit of its frame
                yield Wait(until=me.now + (14 * n + 30 if own else 60) * BIT)
            busy.overload = n                   # and now the frame of the node under test is on the bus
            yield Wait(until=me.now + 120 * BIT)
    stage.script(process)


# What the node under test sends.

def own_frames(speed_error=0.0, seed=7, count=99):
    def scene(stage):
        stage.node(speed_error=speed_error).send(0x700)          # so that the first own frame comes at a known time

        def process(me):
            yield Wait(until=30 * BIT)
            for m in kinds(seed)[:count] + stuffed_end():
                stage.own(**message_args(m))
        stage.script(process)
    return scene


def together(pairs):
    def scene(stage):
        """The node under test and others start in the same bit, after a frame of somebody else. `pairs` is [(own message, messages of others)]."""
        opener = stage.node()
        rivals = [stage.node() for _ in range(max(len(others) for _, others in pairs))]

        def process(me):
            for own, others in pairs:
                yield Wait(until=me.now + 16 * BIT)
                opener.send(0x700, b"")
                yield Wait(when=lambda pins: pins["rx"] == 0)
                yield Wait(until=me.now + 20 * BIT)
                stage.own(**message_args(own))
                for rival, m in zip(rivals, others):
                    rival.send(**message_args(m))
                yield Wait(until=me.now + 60 * BIT)
                count = 0
                while count < 14:                       # until nobody has anything to send any more
                    begin = me.now
                    yield Wait(until=begin + BIT, when=lambda pins: pins["rx"] == 0)
                    count = count + 1 if me.pins["rx"] else 0
                    if not me.pins["rx"]:
                        yield Wait(when=lambda pins: pins["rx"] == 1)
        stage.script(process)
    return scene


def arbitration_pairs():
    """Frames that are equal up to one place, for each place of the arbitration field. The dominant bit wins. 2, 3.2.1"""
    r, pairs = random.Random(8), []
    for bit in range(11):
        while True:
            a = identifier(r, False)
            b = (a ^ 1 << bit) & ~((1 << bit) - 1) | r.getrandbits(bit)
            if b >> 4 != 127:
                break
        pairs.append((CanMessage(a, r.randbytes(2)), CanMessage(b, r.randbytes(1))))
    for bit in range(18):
        a = identifier(r, True)
        b = (a ^ 1 << bit) & ~((1 << bit) - 1) | r.getrandbits(bit)
        pairs.append((CanMessage(a, r.randbytes(1), True), CanMessage(b, r.randbytes(2), True)))
    base = 0x1A5
    pairs += [(CanMessage(base, b"\x11"), CanMessage(base, b"", False, True, 1)),                                   # RTR
              (CanMessage(base << 18 | 0x155, b"\x11", True), CanMessage(base << 18 | 0x155, b"", True, True, 1)),  # RTR of an extended frame
              (CanMessage(base, b"\x11"), CanMessage(base << 18 | 0x155, b"\x22", True)),                           # RTR against SRR
              (CanMessage(base, b"", False, True, 1), CanMessage(base << 18 | 0x155, b"\x22", True))]               # IDE
    return pairs


def arbitration(step=1):
    pairs = arbitration_pairs()[::step]
    return together([(a, [b]) for a, b in pairs] + [(b, [a]) for a, b in pairs])


def three_at_once(stage):
    r, cases = random.Random(9), []
    for _ in range(16):
        base = identifier(r, True)
        three = []
        while len({m.id for m in three}) < 3:
            three = [CanMessage(base ^ r.getrandbits(r.choice([3, 9, 18, 21])), r.randbytes(r.randrange(3)), True) for _ in range(3)]
        if any(m.id >> 22 == 127 for m in three):
            continue
        cases.append((three[0], three[1:]))
    together(cases)(stage)


def own_disturbed(m, level=0, step=1, first=0):
    def scene(stage):
        """The same for a frame of the node under test: 0 on the wire at each bit, or with level=1 a cut wire there. An opener frame makes it start at a known time."""
        other, bits = stage.node(), range(first, len(stuff(m.bits())), step) if level else places(m, first, step)

        def process(me):
            for bit in bits:
                yield Wait(until=me.now + 40 * BIT)
                other.send(0x700, b"")
                yield Wait(when=lambda pins: pins["rx"] == 0)
                yield Wait(until=me.now + 20 * BIT)
                stage.own(**message_args(m))
                yield Wait(when=lambda pins, n=len(other.sent): len(other.sent) > n)     # in the last bit of its frame
                yield Wait(when=lambda pins: pins["rx"] == 1)
                yield Wait(when=lambda pins: pins["rx"] == 0)
                start = me.now
                if level:
                    stage.bus.high.append((start + bit * BIT + (bit == 0) * 0.01 * BIT, start + (bit + 1) * BIT))
                else:
                    yield Wait(until=start + bit * BIT)
                    me.drives["tx"] = 0
                    yield Wait(until=start + (bit + 1) * BIT)
                    me.drives["tx"] = None
                yield Wait(until=start + 210 * BIT)
        stage.script(process)
    return scene


def nobody_there(stage):
    """Nobody acknowledges, until another node comes. 7.1"""
    other = stage.node(acknowledge=False)
    other.send(0x700, b"")

    def process(me):
        yield Wait(until=30 * BIT)
        for m in SHORT:
            stage.own(**message_args(m))
        yield Wait(until=me.now + 500 * BIT)
        other.acknowledge = True
    # `other` gets no acknowledge for its own first frame either, but from the node under test it does
    stage.script(process)


def random_traffic(speeds=(0.005, -0.005), count=60, seed=10):
    def scene(stage):
        r = random.Random(seed)
        nodes = [stage.node(speed_error=s) for s in speeds]

        def talk(node, low):
            def process(me):
                yield Wait(until=30 * BIT)
                for n in range(count):
                    yield Wait(until=me.now + r.choice([0, 0, r.uniform(0, 400)]) * BIT)
                    extended, remote = r.random() < 0.5, r.random() < 0.2
                    # two lowest bits of the identifier: every node has its own
                    id = identifier(r, extended) & ~3 | low
                    size = r.randrange(9)
                    m = dict(id=id, data=b"" if remote else r.randbytes(size), extended=extended, remote=remote, dlc=size)
                    node(**m)
            return process
        for low, send in enumerate([stage.own, *(n.send for n in nodes)]):
            stage.script(talk(send, low))
    return scene
