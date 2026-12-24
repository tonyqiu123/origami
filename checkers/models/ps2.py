"""PS/2: a keyboard or mouse, and a host. Source: see checkers/ps2.py. Drives are 0 or None, both wires need a pull-up."""
from ..trace import bits_lsb, from_lsb
from .base import Model, Wait

US = 1000.0


def frame_bits(byte, wrong_parity=False):
    data = bits_lsb(byte, 8)
    return [0] + data + [1 ^ (sum(data) & 1) ^ int(wrong_parity), 1]


class Ps2Device(Model):
    """Sends the bytes given to send(), and takes bytes of the host into `received`. `answer(byte)` gives the list of bytes that
    follow a byte of the host, by default the acknowledge FAh. A packet that the host stops is sent again."""
    inputs = ("clk", "data")
    outputs = {"clk": None, "data": None}

    def __init__(self, half_us=40.0, setup_us=15.0, answer=lambda byte: [0xFA], acknowledge=True, pins=None):
        super().__init__(pins)
        self.half, self.setup = half_us * US, setup_us * US
        self.answer, self.acknowledge = answer, acknowledge
        self.received, self.errors, self.stopped = [], 0, 0
        self._queue = []
        self.spawn(self._run())

    def send(self, *data, wrong_parity=False):
        self._queue += [(byte, wrong_parity) for byte in data]

    def _low(self):
        """One low phase of the clock."""
        self.drives["clk"] = 0
        yield Wait(until=self.now + self.half)
        self.drives["clk"] = None

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._queue or not pins["clk"] or not pins["data"])
            yield Wait(when=lambda pins: pins["clk"])
            free = self.now + 50 * US
            yield Wait(until=free, when=lambda pins: not pins["clk"])
            if not self.pins["clk"]:
                continue
            if not self.pins["data"]:
                yield from self._take()
            elif self._queue:
                yield from self._give(*self._queue[0])

    def _give(self, byte, wrong_parity):
        for bit in frame_bits(byte, wrong_parity):
            self.drives["data"] = None if bit else 0
            yield Wait(until=self.now + self.setup, when=lambda pins: not pins["clk"])
            if not self.pins["clk"]:            # the host stops the packet before its 11th pulse
                self.drives["data"] = None
                self.stopped += 1
                return
            yield from self._low()
            yield Wait(until=self.now + self.half - self.setup)
        self.drives["data"] = None
        self._queue.pop(0)

    def _take(self):
        bits = []
        for _ in range(10):
            yield from self._low()
            yield Wait(until=self.now + self.half / 2)
            bits.append(self.pins["data"])
            yield Wait(until=self.now + self.half / 2)
        if self.acknowledge:
            self.drives["data"] = 0
        yield Wait(until=self.now + 5 * US)
        yield from self._low()
        self.drives["data"] = None
        if sum(bits[:9]) % 2 and bits[9]:
            byte = from_lsb(bits[:8])
            self.received.append(byte)
            self._queue[:0] = [(b, False) for b in self.answer(byte)]
        else:
            self.errors += 1


class Ps2Host(Model):
    """`received` has (byte, good) of the device. send() queues bytes for it, each is sent when the bus is idle. inhibit(time_ns)
    holds the clock low as soon as the bus is idle, stop(n) in the packet that comes, after n clock pulses. After a byte that the device
    took the host waits up to 20 ms for the answer before it sends the next one."""
    inputs = ("clk", "data")
    outputs = {"clk": None, "data": None}

    def __init__(self, inhibit_us=100.0, wrong_parity=False, pins=None):
        super().__init__(pins)
        self.inhibit_ns, self.wrong_parity = inhibit_us * US, wrong_parity
        self.received, self.failed = [], []
        self._queue, self._stop = [], None
        self.spawn(self._run())

    def send(self, *data):
        self._queue += data

    def inhibit(self, time_ns):
        self._queue.append(("inhibit", time_ns))

    def stop(self, pulses):
        self._stop = pulses

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._queue or not pins["clk"])
            if self.pins["clk"] and self._queue:
                yield Wait(until=self.now + 60 * US, when=lambda pins: not pins["clk"])     # let the bus get idle
            if not self.pins["clk"]:
                yield from self._listen()
                continue
            item = self._queue.pop(0)
            self.drives["clk"] = 0
            if isinstance(item, tuple):
                yield Wait(until=self.now + item[1])
                self.drives["clk"] = None
                yield Wait(until=self.now + 1)
            else:
                if (yield from self._send(item)):
                    yield Wait(until=self.now + 20e6, when=lambda pins: not pins["clk"])

    def _listen(self):
        bits = []
        for n in range(11):
            yield Wait(until=self.now + 100 * US, when=lambda pins: not pins["clk"])
            if self.pins["clk"]:
                self.received.append((None, False))
                return
            bits.append(self.pins["data"])
            yield Wait(when=lambda pins: pins["clk"])
            if self._stop is not None and n + 1 == self._stop:
                self._stop = None
                self.drives["clk"] = 0
                yield Wait(until=self.now + self.inhibit_ns)
                self.drives["clk"] = None
                yield Wait(until=self.now + 1)
                return
        self.received.append((from_lsb(bits[1:9]), bits[0] == 0 and bits[10] == 1 and sum(bits[1:10]) % 2 == 1))

    def _send(self, byte):
        yield Wait(until=self.now + self.inhibit_ns)        # steps 1 to 3 of the article
        self.drives["data"] = 0
        yield Wait(until=self.now + 5 * US)
        self.drives["clk"] = None
        yield Wait(until=self.now + 1)
        start = self.now
        for bit in frame_bits(byte, self.wrong_parity)[1:]:
            yield Wait(until=start + 15e6, when=lambda pins: not pins["clk"])
            if self.pins["clk"]:
                self.drives["data"] = None
                self.failed.append(byte)
                return
            yield Wait(until=self.now + 5 * US)
            self.drives["data"] = None if bit else 0
            yield Wait(when=lambda pins: pins["clk"])
        yield Wait(until=self.now + 1e6, when=lambda pins: not pins["clk"])
        taken = not self.pins["clk"] and not self.pins["data"]
        if not taken:
            self.failed.append(byte)
        yield Wait(until=self.now + 1e6, when=lambda pins: pins["clk"] and pins["data"])
        return taken
