"""SWD: a target with a debug port and one memory access port, and a host. Source: see checkers/swd.py, registers from B2 and C2."""
from ..swd import ABORT, ALERT, CTRL_STAT, DPIDR, FAULT, OK, RDBUFF, RESET_ONES, SELECT, WAIT, WAKE_SWD
from ..trace import bits_lsb, from_lsb
from .base import Model, Wait


def with_parity(value):
    data = bits_lsb(value, 32)
    return data + [sum(data) & 1]


def request(ap, read, address):
    """The 8 bits of a packet request, B4.2."""
    body = [int(ap), int(read), address >> 2 & 1, address >> 3 & 1]
    return [1, *body, sum(body) & 1, 0, 1]


class SwdTarget(Model):
    """`memory` maps word addresses to values, reached by the access port 0 with CSW, TAR, DRW and IDR. Reads of the access port are
    posted. `waits` is the number of WAIT answers before each of the next requests to the access port. dormant=True is a target that
    starts in the dormant state and has to be woken up, B5.3."""
    inputs = ("swclk", "swdio")
    outputs = {"swdio": None}

    def __init__(self, dpidr=0x2BA0_1477, memory=None, ap_idr=0x2477_0011, delay_ns=5.0, dormant=False, pins=None):
        super().__init__(pins)
        self.dormant = dormant
        self.dpidr, self.ap_idr, self.delay = dpidr, ap_idr, delay_ns
        self.memory = dict(memory or {})
        self.waits = []
        self.ctrl = self.select = self.posted = self.tar = 0
        self.csw = 0x02
        self.write_error = False
        self._ones = 0
        self.spawn(self._run())

    def _bit(self, drive=None):
        """One rising edge: takes the bit before it and drives the next one, None lets go of the line."""
        yield Wait(when=lambda pins: not pins["swclk"])
        yield Wait(when=lambda pins: pins["swclk"])
        bit = self.pins["swdio"]
        self.drive("swdio", drive, self.delay)
        self._ones = self._ones + 1 if bit else 0
        return bit

    def _run(self):
        connected = False
        seen, wake = (), ALERT + WAKE_SWD
        while self.dormant:
            seen = (*seen, (yield from self._bit()))[-len(wake):]
            if seen[:len(ALERT)] == ALERT and seen[-8:] == WAKE_SWD[-8:]:       # the four bits between are ignored
                self.dormant = False
        while True:
            while not connected:                    # wait for 50 ones and two zeros. B4.3.3
                before = self._ones
                if not (yield from self._bit()) and before >= RESET_ONES:
                    connected = not (yield from self._bit())
            bit = yield from self._bit()
            if not bit:
                continue
            head = [1]
            for _ in range(7):
                head.append((yield from self._bit()))
            _, ap, read, a2, a3, parity, stop, park = head
            if (ap + read + a2 + a3 + parity) % 2 or stop or not park:
                connected = False                   # protocol error: silent until a line reset. B4.2.5
                continue
            yield from self._serve(ap, read, a2 << 2 | a3 << 3)

    def _serve(self, ap, read, address):
        ack = OK
        if ap and self.waits:
            self.waits[0] -= 1
            ack = WAIT
            if self.waits[0] <= 0:
                self.waits.pop(0)
        elif ap and self.write_error:
            ack = FAULT
        reply = bits_lsb(ack, 3)
        if read and ack == OK:
            reply += with_parity(self._read(ap, address))
        for bit in reply:                           # the first one is driven after the edge that ends the turnaround
            yield from self._bit(bit)
        yield from self._bit(None)
        if not read and ack == OK:
            yield from self._bit()                  # the turnaround before the data of the host
            data = []
            for _ in range(33):
                data.append((yield from self._bit()))
            if sum(data) % 2:
                self.write_error = True
            else:
                self._write(ap, address, from_lsb(data[:32]))
        elif read or ack != OK:
            yield from self._bit()

    def _read(self, ap, address):
        if ap:
            result, self.posted = self.posted, self._ap_read(self.select & 0xF0 | address)
            return result
        if address == DPIDR:
            return self.dpidr
        if address == CTRL_STAT:
            return self.ctrl | (self.ctrl & 0x5000_0000) << 1 | int(self.write_error) << 7
        return self.posted if address == RDBUFF else 0

    def _ap_read(self, register):
        if register == 0x0C:
            value = self.memory.get(self.tar, 0)
            self._next()
            return value
        return {0x00: self.csw, 0x04: self.tar, 0xFC: self.ap_idr}.get(register, 0)

    def _next(self):
        if self.csw & 0x10:                         # AddrInc
            self.tar += 4

    def _write(self, ap, address, value):
        if ap:
            register = self.select & 0xF0 | address
            if register == 0x00:
                self.csw = value
            elif register == 0x04:
                self.tar = value
            elif register == 0x0C:
                self.memory[self.tar] = value
                self._next()
        elif address == ABORT:
            self.write_error = self.write_error and not value & 8
        elif address == CTRL_STAT:
            self.ctrl = value & 0x5000_0000
        elif address == SELECT:
            self.select = value


class SwdHost(Model):
    """Queues of connect(), read(ap, address), write(ap, address, value) and raw(bits). `results` has (ack, data) of each transfer.
    WAIT is tried again up to `retries` times. SWDIO changes on the falling edge. tamper = function on the bits of each request."""
    inputs = ("swdio",)
    outputs = {"swclk": 0, "swdio": 1}

    def __init__(self, clock_hz=10e6, retries=5, tamper=None, idles=8, from_jtag=True, pins=None):
        super().__init__(pins)
        self.half = 5e8 / clock_hz
        self.retries, self.tamper, self.idles, self.from_jtag = retries, tamper, idles, from_jtag
        self.results = []
        self._queue = []
        self.spawn(self._run())

    def connect(self, wake=False):
        """A line reset. wake=True first gets the target out of the dormant state."""
        self._queue.append(("connect", wake))

    def read(self, ap, address):
        self._queue.append(("transfer", ap, True, address, 0, False))

    def write(self, ap, address, value, wrong_parity=False):
        self._queue.append(("transfer", ap, False, address, value, wrong_parity))

    def raw(self, bits):
        self._queue.append(("raw", bits))

    def _clock(self, bit):
        """Drives one bit (None lets go of the line) and returns the level just before the rising edge."""
        self.drives.update(swclk=0, swdio=bit)
        yield Wait(until=self.now + self.half)
        seen = self.pins["swdio"]
        self.drives["swclk"] = 1
        yield Wait(until=self.now + self.half)
        return seen

    def _bits(self, bits):
        seen = []
        for bit in bits:
            seen.append((yield from self._clock(bit)))
        return seen

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._queue)
            kind, *rest = self._queue.pop(0)
            if kind == "connect":
                ones = [1] * RESET_ONES
                switch = ones + bits_lsb(0xE79E, 16) if self.from_jtag else []
                if rest[0]:
                    switch = [1] * 8 + list(ALERT + WAKE_SWD)
                yield from self._bits(switch + ones + [0, 0])
            elif kind == "raw":
                yield from self._bits(rest[0])
            else:
                for _ in range(self.retries + 1):
                    ack = yield from self._transfer(*rest)
                    if ack != WAIT:
                        break
            if not self._queue:
                yield from self._bits([0] * self.idles)
            self.drives["swclk"] = 0

    def _transfer(self, ap, read, address, value, wrong_parity):
        head = request(ap, read, address)
        yield from self._bits(self.tamper(head) if self.tamper else head)
        seen = yield from self._bits([None] * 4)
        ack, data = from_lsb(seen[1:]), None
        if ack == OK and read:
            bits = yield from self._bits([None] * 34)
            data = from_lsb(bits[:32]) if sum(bits[:33]) % 2 == 0 else None
        elif ack == OK:
            out = with_parity(value)
            yield from self._bits([None] + out[:32] + [out[32] ^ int(wrong_parity)])
        elif ack in (WAIT, FAULT):
            yield from self._bits([None])
        else:
            yield from self._bits([None] * 35)      # nobody answers: keep off the line for a whole data phase. B4.2.5
        self.results.append((ack, data))
        return ack
