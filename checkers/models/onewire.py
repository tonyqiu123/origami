"""1-Wire: a bus master, and a DS18B20 thermometer. Source: see checkers/onewire.py. Drives are 0 or None, the wire needs a pull-up."""
from ..onewire import crc8
from ..trace import bits_lsb, from_lsb
from .base import Model, Wait

US = 1000.0


class _Reset(Exception):
    pass


class OneWireThermometer(Model):
    """A DS18B20 with its own supply. `sample_us` is when it reads the wire in a slot, `hold_us` how long it gives a 0.
    `wrong_crc` breaks the CRC of the scratchpad."""
    inputs = ("dq",)
    outputs = {"dq": None}

    def __init__(self, serial=1, temperature=25.0, presence_us=(30, 120), sample_us=30, hold_us=20, convert_ns=750e6, wrong_crc=False,
                 pins=None):
        super().__init__(pins)
        rom = bytes([0x28]) + serial.to_bytes(6, "little")
        self.rom = rom + bytes([crc8(rom)])
        self.temperature = temperature
        self.presence, self.sample, self.hold = [t * US for t in presence_us], sample_us * US, hold_us * US
        self.convert_ns, self.wrong_crc = convert_ns, wrong_crc
        self.scratchpad = bytearray([0x50, 0x05, 0x4B, 0x46, 0x7F, 0xFF, 0x0C, 0x10])   # the power-on value is 85 degrees
        self.stored = bytes(self.scratchpad[2:5])
        self.busy_until = 0.0
        self.spawn(self._run())

    def _slot(self, send=1):
        yield Wait(when=lambda pins: pins["dq"])
        yield Wait(when=lambda pins: not pins["dq"])
        start = self.now
        if not send:
            self.drives["dq"] = 0
            yield Wait(until=start + self.hold)
            self.drives["dq"] = None
        yield Wait(until=start + self.sample)
        bit = self.pins["dq"]
        # A reset pulse of just 480 us is allowed, so the device has to know it before the wire goes up. A slot is low for 120 us at most.
        yield Wait(until=start + 479 * US, when=lambda pins: pins["dq"])
        if not self.pins["dq"]:
            raise _Reset
        return bit

    def _take(self, count):
        bits = []
        for _ in range(8 * count):
            bits.append((yield from self._slot()))
        return from_lsb(bits).to_bytes(count, "little")

    def _give(self, data):
        for byte in data:
            for bit in bits_lsb(byte, 8):
                yield from self._slot(bit)

    def _run(self):
        started = False
        while True:
            try:
                if started and (yield from self._selected()):
                    yield from self._function()
                while True:
                    yield from self._slot()
            except _Reset:
                yield Wait(when=lambda pins: pins["dq"])
                yield Wait(until=self.now + self.presence[0])
                self.drives["dq"] = 0
                yield Wait(until=self.now + self.presence[1])
                self.drives["dq"] = None
                yield Wait(until=self.now + 1)
                started = True

    def _selected(self):
        code = (yield from self._take(1))[0]
        if code == 0x33:
            yield from self._give(self.rom)
        elif code == 0x55:
            return (yield from self._take(8)) == self.rom
        elif code == 0xF0:
            for bit in (b for byte in self.rom for b in bits_lsb(byte, 8)):
                yield from self._slot(bit)
                yield from self._slot(1 - bit)
                if (yield from self._slot()) != bit:
                    return False
        elif code != 0xCC:
            return False
        return True

    def _function(self):
        code = (yield from self._take(1))[0]
        if code == 0x44:
            self.scratchpad[:2] = round(self.temperature * 16).to_bytes(2, "little", signed=True)
            self.busy_until = self.now + self.convert_ns
        elif code == 0x4E:
            for place in (2, 3, 4):
                self.scratchpad[place] = (yield from self._take(1))[0]
        elif code == 0x48:
            self.stored = bytes(self.scratchpad[2:5])
            self.busy_until = self.now + 10e6
        elif code == 0xB8:
            self.scratchpad[2:5] = self.stored
        elif code == 0xBE:
            yield from self._give(bytes(self.scratchpad) + bytes([crc8(self.scratchpad) ^ int(self.wrong_crc)]))
        while True:                                     # read slots after the others show 0 while the device is busy
            yield from self._slot(int(self.now >= self.busy_until))


class OneWireMaster(Model):
    """transact() queues one access, its result goes to `results` as (present, bytes read). search() queues a search for all
    devices, which fills `found`. Times are in us and may be changed to make a bad master."""
    inputs = ("dq",)
    outputs = {"dq": None}

    def __init__(self, reset=500, wait=500, low_1=6, low_0=65, slot=75, sample=13, pins=None):
        super().__init__(pins)
        self.t = dict(reset=reset, wait=wait, low_1=low_1, low_0=low_0, slot=slot, sample=sample)
        self.results, self.found = [], []
        self._queue = []
        self.spawn(self._run())

    def transact(self, rom=None, write=b"", read=0, wait_ns=0.0):
        """rom=None skips the ROM code, otherwise it is matched. wait_ns is a pause before the next access."""
        head = b"\xcc" if rom is None else b"\x55" + bytes(rom)
        self._queue.append((head + bytes(write), read, wait_ns))

    def raw(self, write, read=0, wait_ns=0.0):
        """An access with exactly these bytes after the reset pulse."""
        self._queue.append((bytes(write), read, wait_ns))

    def search(self):
        self._queue.append(None)

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._queue)
            item = self._queue.pop(0)
            if item is None:
                yield from self._search()
                continue
            write, read, wait_ns = item
            present = yield from self._reset()
            data = b""
            if present:
                for bit in (b for byte in write for b in bits_lsb(byte, 8)):
                    yield from self._slot(bit)
                for _ in range(read):
                    bits = []
                    for _ in range(8):
                        bits.append((yield from self._slot(1)))
                    data += bytes([from_lsb(bits)])
            self.results.append((present, data))
            yield Wait(until=self.now + wait_ns)

    def _reset(self):
        self.drives["dq"] = 0
        yield Wait(until=self.now + self.t["reset"] * US)
        self.drives["dq"] = None
        end = self.now
        yield Wait(until=end + 68 * US)                 # every presence pulse covers this time
        present = not self.pins["dq"]
        yield Wait(until=end + self.t["wait"] * US)
        return present

    def _slot(self, bit):
        """Writes a bit. Writing a 1 also reads one."""
        start = self.now
        self.drives["dq"] = 0
        yield Wait(until=start + self.t["low_1" if bit else "low_0"] * US)
        self.drives["dq"] = None
        if bit:
            yield Wait(until=start + self.t["sample"] * US)
        seen = self.pins["dq"]
        yield Wait(until=start + self.t["slot"] * US)
        return seen if bit else 0

    def _search(self):
        """The search of the ROM Functions section: at a conflict first 0, then in a later pass 1."""
        prefixes = [[]]
        while prefixes:
            path = prefixes.pop()
            if not (yield from self._reset()):
                return
            for bit in bits_lsb(0xF0, 8):
                yield from self._slot(bit)
            for n in range(64):
                pair = (yield from self._slot(1)), (yield from self._slot(1))
                if pair == (1, 1):
                    break
                if n < len(path):
                    bit = path[n]
                else:
                    bit = pair[0]
                    if pair == (0, 0):
                        prefixes.append(path + [1])
                    path = path + [bit]
                yield from self._slot(bit)
            else:
                self.found.append(from_lsb(path).to_bytes(8, "little"))
