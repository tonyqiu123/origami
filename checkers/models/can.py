"""A CAN node: sends, receives, acknowledges, loses arbitration, signals errors and counts them.

Source: Robert Bosch GmbH, CAN Specification, version 2.0, September 1991, part B.

On a wire that all nodes share, use pins={"tx": "can", "rx": "can"}. For a node with its own output pin, push_pull=True drives 1 as
well, and the bus is the AND of all outputs.
"""
from typing import NamedTuple

from ..can import SAMPLE, crc15
from ..trace import bits_msb, from_msb
from .base import Model, Wait


class CanMessage(NamedTuple):
    id: int
    data: bytes = b""
    extended: bool = False
    remote: bool = False
    dlc: int = None             # only for remote frames, else it is len(data)

    def bits(self):
        """From the start of frame to the end of the CRC sequence, without stuff bits. 3.2.1, 3.2.2"""
        dlc = len(self.data) if self.dlc is None else self.dlc
        if self.extended:
            head = [0] + bits_msb(self.id >> 18, 11) + [1, 1] + bits_msb(self.id & 0x3FFFF, 18) + [int(self.remote), 0, 0]
        else:
            head = [0] + bits_msb(self.id, 11) + [int(self.remote), 0, 0]
        body = head + bits_msb(dlc, 4) + [b for byte in self.data for b in bits_msb(byte, 8)]
        return body + crc15(body)


def stuff(bits):
    """Insert the opposite bit after five equal ones, stuff bits count as well. 6"""
    out, run = [], 0
    for bit in bits:
        run = run + 1 if out and out[-1] == bit else 1
        out.append(bit)
        if run == 5:
            out.append(1 - bit)
            run = 1
    return out


class CanNode(Model):
    """`received` has the messages of others, `sent` its own that were acknowledged, `errors` (time, kind) of what it saw, with
    kind "bit", "stuff", "crc", "form" or "ack".

    jam: numbers of the raw bits of the next frame during which this node drives dominant, to disturb it.
    acknowledge=False makes it a silent listener.
    """
    inputs = ("rx",)

    def __init__(self, bit_rate, speed_error=0.0, jump=0.1, acknowledge=True, push_pull=False, attempts=None, pins=None):
        """jump: resynchronisation jump width in bits. attempts: give up a message after so many tries, None for never."""
        self.recessive = 1 if push_pull else None
        self.outputs = {"tx": self.recessive}
        super().__init__(pins)
        self.bit = 1e9 / bit_rate / (1 + speed_error)
        self.jump, self.acknowledge, self.attempts = jump * self.bit, acknowledge, attempts
        self.received, self.sent, self.errors, self.given_up = [], [], [], []
        self.lost = 0               # how often it lost arbitration
        self.overload = 0           # overload frames to send after the next frames
        self.jam = ()
        self.transmit_errors = self.receive_errors = 0
        self._queue = []            # [message, change, tries]
        self._t = 0.0               # start of the current bit
        self._last = 1              # the level at the last sample point
        self.spawn(self._run())

    def send(self, id, data=b"", extended=False, remote=False, dlc=None, tamper=None):
        """Queue a message. tamper(bits) may change the stuffed bits that are sent, on the first try only."""
        self._queue.append([CanMessage(id, bytes(data), extended, remote, dlc), tamper, 0])

    @property
    def state(self):
        """Clause 8, rules 9 to 11."""
        if self.transmit_errors >= 256:
            return "bus off"
        return "error passive" if max(self.transmit_errors, self.receive_errors) >= 128 else "error active"

    @property
    def idle(self):
        return not self._queue and self.next_time is None

    def _bit(self, level):
        """One bit time with synchronisation, 10. Returns the level at the sample point."""
        start, synced = self._t, False
        self.drives["tx"] = 0 if level == 0 else self.recessive
        falls = self._last == 1

        def edge(pins):
            return falls and not synced and pins["rx"] == 0
        while True:
            yield Wait(until=start + SAMPLE * self.bit, when=edge)
            if not edge(self.pins) or self.now >= start + SAMPLE * self.bit:
                break
            synced = True
            if level:                                   # a node that sends dominant does not follow a late edge, rule 4
                start += min(self.now - start, self.jump)
        value = self._last = self.pins["rx"]
        end = start + self.bit
        yield Wait(until=end, when=lambda pins: value == 1 and pins["rx"] == 0)
        if self.now < end:
            end = max(self.now, end - self.jump)
            yield Wait(until=end)
        self._t = end
        return value

    def _run(self):
        while True:
            yield Wait(when=lambda pins: pins["rx"] == 0 or (self._queue and self.state != "bus off"))
            self._t = self.now                          # hard synchronisation, 10
            follow = self.pins["rx"] == 1               # whether to send, else another node was first
            begun = False                               # the start of frame was seen in the intermission
            while True:
                mine = self._queue[0] if self._queue and follow and self.state != "bus off" else None
                sent = yield from self._frame(mine, begun)
                begun = yield from self._intermission()
                if not begun and sent and self.state == "error passive":
                    begun = yield from self._suspend()
                follow = True
                if not begun and (not self._queue or self.state == "bus off"):
                    break
            self.drives["tx"] = self.recessive

    def _suspend(self):
        """Eight recessive bits before an error passive node sends again. 3.2.5"""
        for _ in range(8):
            if (yield from self._bit(1)) == 0:
                return True
        return False

    def _intermission(self):
        """Three bits, or overload frames. Returns True if a frame of another node began in the third bit. 3.2.4, 3.2.5"""
        while True:
            level = 1
            if self.overload:
                self.overload -= 1
                level = 0
            for n in range(3):
                got = yield from self._bit(level)
                if got == 0:
                    if n == 2:
                        return True
                    yield from self._flag(5 if level == 0 else 6)
                    break
            else:
                return False

    def _flag(self, count):
        """Send an active flag with `count` more bits, then the delimiter. 3.2.3, 3.2.4"""
        while True:
            for _ in range(count):
                yield from self._bit(0)
            while (yield from self._bit(1)) == 0:
                pass
            for n in range(2, 9):
                if (yield from self._bit(1)) == 0:
                    break
            else:
                return
            count = 6                                   # a dominant bit inside the delimiter

    def _error(self, kind, sending):
        self.errors.append((self.now, kind))
        passive = self.state != "error active"
        quiet = True
        if passive:
            run, last = 0, None
            while run < 6:                              # wait for six equal bits, 3.2.3
                got = yield from self._bit(1)
                quiet &= got == 1
                run, last = run + 1 if got == last else 1, got
        else:
            for _ in range(6):
                yield from self._bit(0)
        if not sending:
            self.receive_errors += 1
        elif not (passive and kind == "ack" and quiet):
            self.transmit_errors += 8
        first = yield from self._bit(1)
        if first == 0:
            if not sending:
                self.receive_errors += 8
            while (yield from self._bit(1)) == 0:
                pass
        for n in range(2, 9):
            if (yield from self._bit(1)) == 0:
                yield from self._flag(6)
                break
        if sending and self.attempts is not None and self._queue[0][2] >= self.attempts:
            self.given_up.append(self._queue.pop(0)[0])
        return sending

    def _frame(self, mine, begun):
        """Take part in one frame, as its sender if `mine` is an entry of the queue. Returns True if it stayed the sender."""
        bits = []
        if mine:
            bits = stuff(mine[0].bits())
            if mine[1]:
                bits, mine[1] = list(mine[1](bits)), None
            mine[2] += 1
        sending, jam, self.jam = mine is not None, self.jam, ()
        body, run, last, n, need = [], 0, None, 0, None
        if begun:
            body, run, last, n = [0], 1, 0, 1
        while need is None or len(body) < need or run == 5:
            level = bits[n] if sending and n < len(bits) else 1
            got = yield from self._bit(0 if n in jam else level)
            n += 1
            if sending and got != level:
                if level == 1 and len(body) < (33 if mine[0].extended else 13):
                    sending = False
                    self.lost += 1
                else:
                    return (yield from self._error("bit", sending))
            if run == 5:
                if got == last:
                    return (yield from self._error("stuff", sending))
                run, last = 1, got
                continue
            body.append(got)
            run, last = run + 1 if got == last else 1, got
            head = 39 if len(body) > 13 and body[13] else 19
            if need is None and len(body) >= head:
                remote, dlc = body[32 if head == 39 else 12], from_msb(body[head - 4:head])
                need = head + (0 if remote else 8 * min(dlc, 8)) + 15
        good = crc15(body[:-15]) == body[-15:]
        if (yield from self._bit(0 if n in jam else 1)) == 0:
            return (yield from self._error("form", sending))
        acknowledged = yield from self._bit(0 if not sending and good and self.acknowledge else 1)
        if sending and acknowledged == 1:
            return (yield from self._error("ack", sending))
        if (yield from self._bit(1)) == 0:              # with a bad CRC this is the sender, which misses the acknowledge
            return (yield from self._error("form" if good else "crc", sending))
        if not good:
            return (yield from self._error("crc", sending))
        for k in range(7):
            if k == 6 and not sending:
                self.receive_errors = max(min(self.receive_errors, 128) - 1, 0)
                self.received.append(self._message(body, head, dlc))
            if (yield from self._bit(1)) == 0:
                if k == 6 and not sending:
                    yield from self._flag(6)            # only an overload condition for a receiver. 5, 7.1
                    return False
                return (yield from self._error("form", sending))
        if sending:
            self.transmit_errors = max(self.transmit_errors - 1, 0)
            self.sent.append(self._queue.pop(0)[0])
        return sending

    @staticmethod
    def _message(body, head, dlc):
        extended = head == 39
        identifier = from_msb(body[1:12] + body[14:32]) if extended else from_msb(body[1:12])
        remote = bool(body[32 if extended else 12])
        data = bytes(from_msb(body[i:i + 8]) for i in range(head, len(body) - 15, 8))
        return CanMessage(identifier, data, extended, remote, dlc if remote else None)
