"""JTAG: a device with a test access port, and a host. Source: see checkers/jtag.py."""
from ..jtag import STATES
from ..trace import bits_lsb, from_lsb
from .base import Model, Wait


class JtagTap(Model):
    """`registers` maps instructions to [length, value]: a scan captures the value and writes the new one. idcode=None is a device
    without an identification register, which is in bypass after a reset. `writes` has (instruction, value) of each update."""
    inputs = ("tck", "tms", "tdi")
    outputs = {"tdo": 1}

    def __init__(self, ir_length=4, idcode=0x1234_5AB1, idcode_instruction=1, registers=None, tdo_ns=5.0, pins=None):
        super().__init__(pins)
        self.ir_length, self.idcode, self.idcode_instruction = ir_length, idcode, idcode_instruction
        self.registers = {code: list(entry) for code, entry in (registers or {}).items()}
        self.tdo_ns = tdo_ns
        self.state = "Test-Logic-Reset"
        self.writes = []
        self._shift = []
        self._reset()

    def _reset(self):
        self.instruction = (1 << self.ir_length) - 1 if self.idcode is None else self.idcode_instruction

    def _capture(self):
        if self.state == "Capture-IR":
            return bits_lsb(1, self.ir_length)
        if self.idcode is not None and self.instruction == self.idcode_instruction:
            return bits_lsb(self.idcode, 32)
        if self.instruction in self.registers:
            length, value = self.registers[self.instruction]
            return bits_lsb(value, length)
        return [0]                              # bypass, also for instructions that the device does not know

    def on_change(self, old, new):
        if new["tck"] and not old["tck"]:
            if self.state.startswith("Capture"):
                self._shift = self._capture()
            elif self.state.startswith("Shift"):
                self._shift = self._shift[1:] + [old["tdi"]]
            self.state = STATES[self.state][old["tms"]]
            if self.state == "Test-Logic-Reset":
                self._reset()
        elif old["tck"] and not new["tck"]:
            if self.state.startswith("Shift"):
                self.drive("tdo", self._shift[0], self.tdo_ns)
            elif self.state == "Update-IR":
                self.instruction = from_lsb(self._shift)
            elif self.state == "Update-DR" and self.instruction in self.registers:
                self.registers[self.instruction][1] = from_lsb(self._shift)
                self.writes.append((self.instruction, from_lsb(self._shift)))


class JtagHost(Model):
    """Queues of reset(), idle(clocks), ir(value, length) and dr(value, length). `results` has the value read by each scan.
    `pause` puts that many clocks in a Pause state into the middle of every scan. The lines change on the falling edge."""
    inputs = ("tdo",)
    outputs = {"tck": 0, "tms": 1, "tdi": 1}

    def __init__(self, clock_hz=10e6, pause=0, pins=None):
        super().__init__(pins)
        self.half, self.pause = 5e8 / clock_hz, pause
        self.results = []
        self._queue = []
        self.spawn(self._run())

    def reset(self):
        self._queue.append(("reset", 0, 5))

    def idle(self, clocks):
        self._queue.append(("idle", 0, clocks))

    def ir(self, value, length):
        self._queue.append(("ir", value, length))

    def dr(self, value, length):
        self._queue.append(("dr", value, length))

    def raw(self, bits):
        """Clocks with these (TMS, TDI). The other calls start and end in Run-Test/Idle, so the last of these has to lead there."""
        self._queue.append(("raw", bits, 0))

    def _clock(self, tms, tdi=1):
        self.drives.update(tck=0, tms=tms, tdi=tdi)
        yield Wait(until=self.now + self.half)
        seen = self.pins["tdo"]
        self.drives["tck"] = 1
        yield Wait(until=self.now + self.half)
        return seen

    def _run(self):
        while True:
            yield Wait(when=lambda pins: self._queue)
            kind, value, count = self._queue.pop(0)
            if kind in ("reset", "idle"):
                for _ in range(count):
                    yield from self._clock(int(kind == "reset"))
                if kind == "reset":
                    yield from self._clock(0)
            elif kind == "raw":
                for tms, tdi in value:
                    yield from self._clock(tms, tdi)
            else:
                for tms in (1, 1, 0, 0) if kind == "ir" else (1, 0, 0):
                    yield from self._clock(tms)
                seen = []
                for n, bit in enumerate(bits_lsb(value, count)):
                    last = n == count - 1
                    stop = self.pause and n == count // 2 and not last
                    seen.append((yield from self._clock(int(last or stop), bit)))
                    if stop:
                        for tms in [0] * self.pause + [1, 0]:
                            yield from self._clock(tms)
                self.results.append(from_lsb(seen))
                yield from self._clock(1)
                yield from self._clock(0)
            self.drives["tck"] = 0
