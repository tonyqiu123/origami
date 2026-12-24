"""10BASE-T: a station that sends frames and link pulses on one pair and takes them from another.

Sources: see checkers/ethernet.py. A pair is two logic pins, silent when both are 0.
"""
from typing import NamedTuple

from ..ethernet import BIT, PREAMBLE, SPACING, crc32
from ..trace import bits_lsb, from_lsb
from .base import Model, Wait


def make_frame(destination, source, kind, data):
    """Addresses as bytes, `kind` is the type field. Short data is filled up with zeros to 46 octets. DIX 6.2"""
    return bytes(destination) + bytes(source) + kind.to_bytes(2, "big") + bytes(data).ljust(46, b"\0")


class Heard(NamedTuple):
    time: float
    data: bytes             # without the check sequence
    good: bool              # preamble, whole octets, size and check sequence are right


class EthernetPeer(Model):
    """Sends on rdp and rdn, listens on tdp and tdn (the names from the point of view of the chip).

    send() queues a frame, `received` has the frames heard, `pulses` the times of link pulses heard. Its own link pulses are
    `pulse_ns` apart, None sends none.
    """
    inputs = ("tdp", "tdn")
    outputs = {"rdp": 0, "rdn": 0}

    def __init__(self, pulse_ns=16e6, speed_error=0.0, pins=None):
        super().__init__(pins)
        self.bit = BIT / (1 + speed_error)
        self.pulse_ns = pulse_ns
        self.received, self.pulses, self.sent = [], [], 0
        self._queue = []
        self.spawn(self._sender())
        self.spawn(self._receiver())

    def send(self, frame, gap_ns=SPACING, check=None, preamble=None, extra_bits=()):
        """`frame` runs from the destination address to the last data octet. `check` replaces the right check sequence, `preamble`
        the 64 bits before the frame, `extra_bits` are added after the frame, to send wrong ones on purpose."""
        body = bytes(frame) + (crc32(bytes(frame)) if check is None else check)
        bits = list(PREAMBLE if preamble is None else preamble) + [b for octet in body for b in bits_lsb(octet, 8)] + list(extra_bits)
        self._queue.append((bits, gap_ns))

    @property
    def idle(self):
        return not self._queue

    def _put(self, level):
        self.drives["rdp"], self.drives["rdn"] = int(level == 1), int(level == -1)

    def _sender(self):
        while self.pins is None:
            yield Wait(until=self.now)
        last = self.now
        while True:
            yield Wait(until=None if self.pulse_ns is None else last + self.pulse_ns, when=lambda pins: self._queue)
            if self._queue:
                bits, gap = self._queue[0]
                if self.sent:
                    yield Wait(until=last + gap)
                yield from self._send(bits)
                self._queue.pop(0)
                self.sent += 1
            else:
                t = self.now
                self._put(1)
                yield Wait(until=t + BIT)
                self._put(0)
            last = self.now

    def _send(self, bits):
        """Manchester code, DIX 7.5.1.1: the complement in the first half of a cell, the bit in the second."""
        t, half = self.now, self.bit / 2
        for bit in bits:
            self._put(1 - 2 * bit)
            yield Wait(until=t + half)
            self._put(2 * bit - 1)
            t += self.bit
            yield Wait(until=t)
        self._put(1)                            # the start of TP_IDL, 802.3 figure 14-10
        yield Wait(until=t + 3 * BIT)
        self._put(0)

    def _level(self, pins=None):
        pins = pins or self.pins
        return pins["tdp"] - pins["tdn"]

    def _receiver(self):
        while True:
            yield Wait(when=lambda pins: self._level(pins) != 0)
            start = self.now
            if self._level() == 1:
                yield Wait(when=lambda pins: self._level(pins) != 1)
                if self._level() == 0 and self.now - start <= 2 * BIT:
                    self.pulses.append(start)
                    continue
            bits = []
            yield Wait(until=start + 2 * BIT, when=lambda pins: self._level(pins) == 1)
            while self._level() != 0:
                # An edge in the middle of a bit was just seen, or the end. The next one is half to one and a half bits away.
                level = self._level()
                bits.append(int(level == 1))
                yield Wait(until=self.now + 0.75 * BIT)
                level = self._level()
                yield Wait(until=self.now + 0.6 * BIT, when=lambda pins: self._level(pins) != level)
                if self._level() == level:
                    break
            yield Wait(when=lambda pins: self._level(pins) == 0)
            self._take(start, bits)

    def _take(self, start, bits):
        ends = [i + 1 for i in range(7, len(bits)) if bits[i - 7:i + 1] == [1, 0, 1, 0, 1, 0, 1, 1]]
        if not ends:
            self.received.append(Heard(start, b"", False))
            return
        rest = bits[ends[0]:]
        octets = bytes(from_lsb(rest[i:i + 8]) for i in range(0, len(rest) - 7, 8))
        good = len(rest) % 8 == 0 and 64 <= len(octets) <= 1518 and crc32(octets[:-4]) == octets[-4:]
        self.received.append(Heard(start, octets[:-4], good))
