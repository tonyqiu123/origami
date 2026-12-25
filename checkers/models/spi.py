"""An SPI flash target and an SPI controller.

Flash behaviour: Winbond W25Q128JV data sheet, revision F, section 8.2. Modes: Motorola SPI Block Guide V03.06, section 4.4.
A target that answers at once: the same guide, V02.07, sections 4.1 and 4.4.2, with times of the nRF24L01+ product specification 1.0.
"""
from typing import NamedTuple

from ..trace import bits_lsb, bits_msb, from_lsb, from_msb
from .base import Model, Wait


class SpiFlash(Model):
    """Modes 0 and 3. Instructions: 9F, 05, 06, 04, 03, 0B, 02, 20, C7 and 60. Others are ignored, as is everything but 05
    while it is busy. The array is smaller than in the real part: address bits above it are ignored."""
    inputs = ("cs_n", "sck", "mosi")
    outputs = {"miso": None}

    def __init__(self, size=65536, jedec_id=(0xEF, 0x40, 0x18), output_ns=6.0, disable_ns=7.0,
                 program_ns=400_000.0, erase_ns=45_000_000.0, pins=None):
        super().__init__(pins)
        self.memory = bytearray(b"\xff" * size)
        self.jedec_id = bytes(jedec_id)
        self.output_ns, self.disable_ns = output_ns, disable_ns
        self.program_ns, self.erase_ns = program_ns, erase_ns
        self.write_enabled = False
        self.busy_until = 0.0
        self.log = []               # instruction codes that were carried out
        self._start()

    def _start(self):
        self._bits, self._bytes, self._out = [], [], []
        self._deaf = False

    @property
    def busy(self):
        return self.now < self.busy_until

    def on_change(self, old, new):
        if old["cs_n"] and not new["cs_n"]:
            self._start()
        elif new["cs_n"]:
            if not old["cs_n"]:
                self._finish()
                self.drive("miso", None, self.disable_ns)
        elif not old["sck"] and new["sck"]:                 # data in on the rising edge
            self._bits.append(new["mosi"])
            if len(self._bits) == 8:
                self._bytes.append(from_msb(self._bits))
                self._bits = []
                reply = self._reply()
                self._out = [] if reply is None else bits_msb(reply, 8)
        elif old["sck"] and not new["sck"] and self._out:   # data out on the falling edge
            self.drive("miso", self._out.pop(0), self.output_ns)

    def _address(self):
        return int.from_bytes(self._bytes[1:4], "big") % len(self.memory)

    def _reply(self):
        """The byte to send during the next eight clocks, or None."""
        code, count = self._bytes[0], len(self._bytes)
        if count == 1:
            self._deaf = self.busy and code != 0x05
        if self._deaf:
            return None
        if code == 0x9F and count <= len(self.jedec_id):
            return self.jedec_id[count - 1]
        if code == 0x05:
            return self.busy | self.write_enabled << 1
        first = {0x03: 4, 0x0B: 5}.get(code)                # fast read has one dummy byte after the address
        if first and count >= first:
            return self.memory[(self._address() + count - first) % len(self.memory)]
        return None

    def _finish(self):
        """Select went high. Writing instructions start here, and only on a byte boundary."""
        if not self._bytes or self._deaf:
            return
        code, count, whole = self._bytes[0], len(self._bytes), not self._bits
        if code == 0x06 and count == 1 and whole:
            self.write_enabled = True
        elif code == 0x04 and count == 1 and whole:
            self.write_enabled = False
        elif code == 0x02 and count > 4 and whole and self.write_enabled:
            page = self._address() & ~0xFF
            for n, value in enumerate(self._bytes[4:]):
                self.memory[page | (self._address() + n) & 0xFF] &= value       # wraps inside the page
            self._work(self.program_ns)
        elif code == 0x20 and count == 4 and whole and self.write_enabled:
            sector = self._address() & ~0xFFF
            self.memory[sector:sector + 4096] = b"\xff" * 4096
            self._work(self.erase_ns)
        elif code in (0xC7, 0x60) and count == 1 and whole and self.write_enabled:
            self.memory[:] = b"\xff" * len(self.memory)
            self._work(self.erase_ns)
        elif code not in (0x9F, 0x05, 0x03, 0x0B):
            return
        self.log.append(code)

    def _work(self, time):
        self.write_enabled = False
        self.busy_until = self.now + time


class SpiPeer(Model):
    """A target that sends while it listens, as the SPI module of a microcontroller in slave mode does: the shift registers of the two sides form
    a ring, so a byte goes back in the same eight clocks in which one comes (Block Guide 4.1). With CPHA = 0 its first bit is there as soon as it
    is selected (4.4.2). `replies` are the bytes that it sends in turn, 0 when it has none left. A reply of which no bit was clocked stays for
    the next select. `received` has the bytes that came, `cut` counts the selects that ended inside a byte.

    The times are Tcsd, Tcd and Tcdz of the nRF24L01+, table 22. That radio answers in the first byte too: its STATUS register is "serially
    shifted out on the MISO pin simultaneously to the SPI command word", section 8.3.1."""
    inputs = ("cs_n", "sck", "mosi")
    outputs = {"miso": None}

    def __init__(self, mode=0, replies=(), select_ns=38.0, output_ns=55.0, disable_ns=38.0, pins=None):
        super().__init__(pins)
        self.cpol, self.cpha = mode >> 1, mode & 1
        self.replies, self.received, self.cut, self.sent = list(replies), [], 0, 0
        self.select_ns, self.output_ns, self.disable_ns = select_ns, output_ns, disable_ns
        self._bits, self._out = [], []

    def _load(self):
        self._out = bits_msb(self.replies[self.sent] if self.sent < len(self.replies) else 0, 8)

    def _shift(self, delay):
        self.drive("miso", self._out.pop(0) if self._out else 0, delay)     # a clock of another mode can ask for a ninth bit

    def on_change(self, old, new):
        if old["cs_n"] != new["cs_n"]:
            if new["cs_n"]:
                self.cut += bool(self._bits)
                self.drive("miso", None, self.disable_ns)
            else:
                self._bits = []
                self._load()
                if not self.cpha:
                    self._shift(self.select_ns)
        elif not new["cs_n"] and old["sck"] != new["sck"]:
            leading = new["sck"] != self.cpol
            if leading == bool(self.cpha):                      # the edge on which data moves
                self._shift(self.output_ns)
                return
            self.sent += not self._bits                         # the first bit of a byte is taken by both sides
            self._bits.append(old["mosi"])                      # the level from before the edge
            if len(self._bits) == 8:
                self.received.append(from_msb(self._bits))
                self._bits = []
                self._load()


class SpiResult(NamedTuple):
    time: float     # when select fell
    sent: list
    received: list


class SpiController(Model):
    """Queue words with `transfer`, one call for each select. Results come in order in `results`."""
    inputs = ("miso",)

    def __init__(self, mode=0, hz=1e6, word_bits=8, msb_first=True, lead=1.0, trail=1.0, gap=1.0, pins=None):
        """lead, trail and gap are tL, tT and tI in half clock cycles."""
        self.cpol, self.cpha = mode >> 1, mode & 1
        self.outputs = {"cs_n": 1, "sck": self.cpol, "mosi": 0}
        super().__init__(pins)
        self.half = 5e8 / hz
        self.word_bits, self.msb_first = word_bits, msb_first
        self.lead, self.trail, self.gap = lead, trail, gap
        self.results = []
        self._queue = []
        self.spawn(self._run())

    def transfer(self, words, bits=None, select=True):
        """One select. Without words it has no clock edge. `bits` ends it after that many bits, also inside a word. select=False
        leaves cs_n high while the clock runs, as for another target on the same wires."""
        self._queue.append((list(words), bits, select))

    @property
    def idle(self):
        return not self._queue and self.next_time is None

    def _run(self):
        split, join = (bits_msb, from_msb) if self.msb_first else (bits_lsb, from_lsb)
        size = self.word_bits
        while True:
            yield Wait(when=lambda pins: self._queue)
            t = begin = self.now
            words, bits, select = self._queue.pop(0)
            out = [b for w in words for b in split(w, size)][:bits]
            got = []
            self.drives["cs_n"] = int(not select)
            if out and not self.cpha:
                self.drives["mosi"] = out[0]
            t += self.lead * self.half
            for n in range(len(out)):
                yield Wait(until=t)                         # leading edge
                if self.cpha:
                    self.drives["mosi"] = out[n]
                else:
                    got.append(self.pins["miso"])
                self.drives["sck"] = 1 - self.cpol
                t += self.half
                yield Wait(until=t)                         # trailing edge
                if self.cpha:
                    got.append(self.pins["miso"])
                elif n + 1 < len(out):
                    self.drives["mosi"] = out[n + 1]
                self.drives["sck"] = self.cpol
                t += self.half
            t += (self.trail - 1) * self.half
            yield Wait(until=t)
            self.drives["cs_n"] = 1
            self.results.append(SpiResult(begin, words, [join(got[i:i + size]) for i in range(0, len(got) - size + 1, size)]))
            t += self.gap * self.half
            yield Wait(until=t)
