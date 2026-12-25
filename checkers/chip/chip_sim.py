"""Tests of the whole chip through its 24 pins, against SPEC.md and nothing else. Started by run.py."""
import os
import pickle
import random
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import Timer, ValueChange

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from checkers.chip.model import Chip, Transfer, known, settled      # noqa: E402
from checkers.chip.port import Port                                 # noqa: E402
from checkers.chip.programs import page, program, random_word     # noqa: E402
from checkers.chip.words import END, ldi, look, word                # noqa: E402

CLOCK = 16_666          # ps, twice HALF of board.v
FIRST = 8_333           # ps of the first rising edge of the clock
SEED, LONG = int(os.environ.get("SEED", "1")), int(os.environ.get("LONG", "1"))

WIRES = {"seen": "the protocol pins (uo[7:2], uio_oe, uio_out where it is driven)", "irq": "uo[1]", "oe": "uio_oe"}       # of board.v


def on_wires(signal):
    """The number on wires of the board. After the first reset each bit has to be 0 or 1."""
    text = str(signal.value)
    assert not text.strip("01"), f"an undefined level at {WIRES[signal._name]} in clock {(Port.time() - FIRST) / CLOCK:.2f}: {text}"
    return int(text, 2)


class Board:
    """The chip on a table: the host port, the levels that others put on its pins, and a record of everything that happens on them."""

    def __init__(self, dut, half=4 * CLOCK):
        self.dut, self.port = dut, Port(dut, half)
        self.inputs, self.shown, self.lines, self.watched = [], [], [], False

    @staticmethod
    async def _watch(signal, record):
        while True:
            await ValueChange(signal)
            clock, value = round((Port.time() - FIRST) / CLOCK, 2), on_wires(signal)
            if record and record[-1][0] == clock:
                record.pop()
            record.append((clock, value))

    async def start(self):
        """Reset. All that follows is changed in the middle of a clock, so the clocks can be counted. Before the first reset the pins may be undefined.
        They are 0 as soon as rst_n falls, without an edge of the clock, and from then on an undefined level is an error."""
        await Timer(1, "ps")
        self.dut.rst_n.value = 0
        await Timer(1, "ps")
        pins = f"{self.dut.uo.value} {self.dut.oe.value}"
        assert pins == f"{0:08b} {0:08b}", f"uo (MISO is bit 0, the interrupt bit 1) and uio_oe right after rst_n fell: {pins}"
        if not self.watched:
            self.watched = True
            cocotb.start_soon(self._watch(self.dut.seen, self.shown))
            cocotb.start_soon(self._watch(self.dut.irq, self.lines))
        await Timer(10 * CLOCK - 2, "ps")
        self.dut.rst_n.value = 1
        await self.rest(10)
        self.begin = self.clock()
        for record in (self.shown, self.lines, self.port.log):
            record.clear()
        ui, other = self.inputs[-1][1:] if self.inputs else (0, 255)
        self.inputs.clear()
        self.drive(ui, other)

    async def rest(self, clocks):
        if clocks > 0:
            await Timer(round(clocks * CLOCK), "ps")

    def drive(self, ui, other):
        """ui[3..7], and the levels on the uio pins that the chip does not drive."""
        self.dut.inputs.value, self.dut.other.value = ui, other
        self.inputs.append((self.clock(), ui, other))

    @staticmethod
    def clock():
        return (Port.time() - FIRST) / CLOCK

    def check(self, what="", programs=None):
        """Compare the record since the last reset with the model. `programs` is what the memories held then, if they were written before."""
        at = lambda ps: (ps - FIRST) / CLOCK
        transfers = [Transfer(at(fall), [at(r) for r in rises], sent, back, at(rise)) for fall, rises, sent, back, rise in self.port.log]
        if "RECORD" in os.environ:          # to replay it without the simulator. Each comparison writes a file of its own
            Path(f"{os.environ['RECORD']}.{Port.time()}").write_bytes(
                pickle.dumps((programs, transfers, self.inputs, self.clock(), self.begin, self.shown, self.lines)))
        chip = Chip(programs)
        shown = chip.run(transfers, self.inputs, self.clock(), self.begin)
        need = [(clock, uo << 16 | enable << 8 | level) for clock, uo, enable, level in shown][1:]
        self.differs(what + "pins (uo, enables, levels)", self.shown, need, lambda v: f"{v >> 16:02x} {v >> 8 & 255:02x} {v & 255:02x}")
        assert not chip.wrong, (f"{what}{len(chip.wrong)} of {chip.asked} answers are wrong: {chip.wrong[:3]}. "
                                f"The host before it: {self.story(int(chip.wrong[0].split()[1][:-1]))}")
        # SPEC.md does not say how fast the interrupt line is. Three clocks are allowed.
        self.differs(what + "interrupt", *settled(self.lines, chip.lines[1:]), str)
        return chip, len(need)

    def differs(self, what, seen, need, text):
        for n, (a, b) in enumerate(zip(seen + [None], need + [None])):
            if a != b:
                line = lambda some: [(clock, text(v)) for clock, v in some[max(0, n - 3):n + 4]]
                clock = min(entry[0] for entry in (a, b) if entry)
                raise AssertionError(f"{what}, change {n} of {len(need)}: seen {line(seen)}, need {line(need)}. The host before it: {self.story(clock)}")

    def story(self, clock, count=int(os.environ.get("STORY", "5"))):
        """The last transfers before a clock: when each began and ended, and its bytes."""
        at = lambda ps: round((ps - FIRST) / CLOCK)
        some = [entry for entry in self.port.log if at(entry[0]) <= clock][-count:]
        whole = lambda bits: bytes(sum(bit << 7 - n for n, bit in enumerate(bits[k:k + 8])) for k in range(0, len(bits) - 7, 8)).hex(" ")
        return "; ".join(f"{at(begin)} to {at(end)}: {whole(bits)}" for begin, _, bits, _, end in some)

async def fill_state(port, sheet, r):
    """Every byte that a program can write gets a random value, by operation 2."""
    await port.run(sheet, *[ldi(n, r.randrange(256)) for n in [*range(24), 28, 29, 30, 31]])


async def read_state(port, sheet):
    out = []
    for n in range(32):
        await port.run(sheet, look(n))
        out.append(await port.look(sheet, n))
    return out


def low_high(value):
    return value & 255, value >> 8


FREE, EDGES, LOCK, RISE, FALL = 2, 4, 8, 16, 32         # bits of the mode, and 1 to run
MODES = [FREE, FREE, EDGES, FREE | LOCK, FREE | EDGES, FREE | EDGES | LOCK]


async def any_clock(port, sheet, r, shortest):
    """Settings for a random clock. Returns the mode to start it with."""
    period = r.choice((0, 5, shortest - 2, shortest - 1, shortest, shortest + 7, 3 * shortest, 300))
    await port.set(sheet, 1, *low_high(max(0, period)), r.choice((0, 1, 128, 255, r.randrange(256))),
                   delay := r.choice((0, 1, 5, 20, 255)), r.choice((255, 255, 0, 1, 7, 254)), *low_high(r.getrandbits(13) & r.getrandbits(13)))
    await port.set(sheet, 13, int(delay == 5 and r.random() < 0.5))
    return 1 | r.choice(MODES) | r.choice((RISE, FALL, RISE | FALL))


class Noise:
    """All inputs change at random times, from every clock to every 1000."""

    def __init__(self, board, r):
        self.on = True
        cocotb.start_soon(self._run(board, r))

    async def _run(self, board, r):
        while True:
            pace = r.choice((1, 3, 10, 40, 200))
            for _ in range(r.randint(1, 20)):
                await board.rest(pace * r.randint(1, 5))
                if self.on:
                    board.drive(r.randrange(32), r.randrange(256))


@cocotb.test()
async def after_reset(dut):
    """Nothing is driven, every setting and byte is 0, and what the chip does not have does nothing."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    assert on_wires(dut.seen) == 0 and on_wires(dut.irq) == 0
    for sheet in (0, 1):
        assert await read_state(port, sheet) == [1] + [0] * 31, "a byte is not 0 after reset"
    kept = {sheet: [r.getrandbits(64) for _ in range(6)] for sheet in (0, 1)}
    for sheet, words in kept.items():
        await port.write(sheet, words, 253)                 # the address counts from 255 to 0
        await port.set(sheet, 8, 0xFF * (1 - sheet), 0x3F * sheet)
        await fill_state(port, sheet, r)
        await port.run(sheet, word(invert=1, commit=1))
        await port.send(sheet, 1, 2, 3)
    states = [await read_state(port, sheet) for sheet in (0, 1)]
    ones = bytes([255] * 16)
    for sheet in range(4):
        for operation in range(16):
            if sheet > 1 or operation == 0 or operation > 7:
                await port.command(operation, sheet, 0, ones if operation != 3 else ones[:14])
        await port.set(sheet, 14, 255, 255)
        for address in range(17, 256, 14):
            await port.set(sheet, address, *ones[:min(14, 256 - address)])
    for sheet, words in kept.items():
        assert await port.read(sheet, 6, 253) == words
        assert await read_state(port, sheet) == states[sheet], f"the state of sheet {sheet} has changed"
        assert (port.status.into, port.status.out) == (3, 0)
    for high in (4, 8, 12):                                 # bits 3 and 2 of the command byte are ignored
        await port.run(1 | high, ldi(5, high))
        await port.run(1, look(5))
        assert await port.look(1 | high) == high
    for sheet in range(4):                                  # setting 16 is the same for every sheet number, link in has room
        await port.set(sheet, 16, 16 << (sheet & 1))
        assert on_wires(dut.irq) == 1
        await port.set(sheet ^ 1, 16, 0)
        assert on_wires(dut.irq) == 0
    # Short programs at last, which would show a clock or a neighbour that one of these transfers has set.
    for sheet in (0, 1):
        await port.write(sheet, page(r, 16, still=True))
        await port.run(sheet, ldi(1, 0))
        await port.set(sheet, 0, 1 | FREE)
        await board.rest(200)
        await port.set(sheet, 0, 0)
    chip, changes = board.check()
    dut._log.info(f"measured {chip.asked} answers")


@cocotb.test()
async def end_of_reset(dut):
    """The reset ends at the second clock edge after rst_n rises. A transfer that begins behind that edge is right, and one whose first clock pulse
    was over before the first edge has lost it. The text does not say what becomes of the starts in between, so they are only counted."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    await port.write(0, [0] * 256)
    right, wrong = [], []
    for early in 2 * list(range(-44, 9)):                   # quarters of a clock from the second edge to the fall of select
        value = r.getrandbits(64) | 1
        await port.set(0, 8, 0xFF, 0x3F)
        dut.rst_n.value = 0
        rise = FIRST + (int(board.clock()) + 16) * CLOCK + r.randrange(100, CLOCK - 100)        # anywhere in a clock, but not on its edge
        first = rise + CLOCK - (rise - FIRST) % CLOCK
        begin = first + CLOCK + early * CLOCK // 4 + CLOCK // 8

        async def release():
            await Timer(rise - Port.time(), "ps")
            dut.rst_n.value = 1
        cocotb.start_soon(release())
        await Timer(begin - Port.time(), "ps")
        await port.write(0, [value], 5)
        same = await port.read(0, 1, 5) == [value]
        (right if same else wrong).append(early / 4)
        where = f"rst_n rose {(first - rise) / CLOCK:.2f} clocks before an edge, and select fell {(begin - first) / CLOCK - 1:+.2f} clocks from the one after it"
        assert same or early < 0, f"the first transfer after a reset is lost: {where}"
        assert not same or begin + port.lead + port.half >= first, f"a clock pulse in the reset counts: {where}"
        if early >= 0:
            assert on_wires(dut.oe) == 0 and await read_state(port, 0) == [1] + [0] * 31, f"the state after a reset: {where}"
    await Timer(-Port.time() % CLOCK, "ps")                 # back to the middle of a clock, as start() wants it
    dut._log.info(f"measured {len(right)} right and {len(wrong)} lost transfers, the last one lost began {max(wrong, default=None)} clocks "
                  f"from the second edge, the first right one {min(right, default=None)}")


@cocotb.test()
async def cut_off(dut):
    """Every operation, cut off behind every bit. What was complete is done, the rest is thrown away."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    await port.set(0, 8, 0xFF, 0x3F)
    old, cases = [r.getrandbits(64) for _ in range(3)], 0
    for bits in range(16 + 128 + 1):
        new = [r.getrandbits(64) for _ in range(2)]
        if bits % 8 in (0, 1, 7):
            await port.write(0, old, 7)
            await port.transfer([0x10, 8, *b"".join(w.to_bytes(8, "big") for w in new)], bits)
            assert await port.read(0, 3, 7) == [old[0], *new[:max(0, bits - 16) // 64], *old[1 + max(0, bits - 16) // 64:]], f"a program cut after {bits} bits"
            cases += 1
        await port.run(0, ldi(2, 1), ldi(3, 2))
        await port.transfer([0x20, 0, *ldi(2, 100).to_bytes(8, "big"), *ldi(3, 200).to_bytes(8, "big")], bits)
        for n in (2, 3):
            await port.run(0, look(n))
            assert await port.look(0) == (100 * (n - 1) if bits >= 16 + 64 * (n - 1) else n - 1), f"operation 2 cut after {bits} bits"
        cases += 1
    toggle = [word(commit=1, table=0b01010101, a=240, b=240, c=240, d=240), END]
    await port.write(0, toggle)
    await port.run(0, ldi(1, 0))
    for bits in range(16 + 24 + 1):
        await port.set(0, 1, 40, 0, 0)                      # a period of 41 clocks
        await port.transfer([0x30, 1, 7, 1, 128], bits)
        await port.set(0, 0, 1 | FREE)
        await board.rest(900)
        await port.set(0, 0, 0)
        await board.rest(400)
        times = [int(t) for t, _ in board.shown[-3:]]
        assert len(times) == 3, f"passes that never came: settings cut after {bits} bits, {len(times)} changes at the pins"
        period = 41 if bits < 24 else 8 if bits < 32 else 264
        assert times[2] - times[1] - period in ((0, 1) if bits == 40 else (0,)), f"settings cut after {bits} bits: {times}, need {period}"
        cases += 1
    for bits in range(16 + 24 + 1):
        await port.set(0, 11, 4)
        await port.transfer([0x40, 0, 11, 22, 33], bits)
        assert (await port.ask()).into == max(0, bits - 16) // 8, f"link in after {bits} bits"
        await port.write(0, [ldi(31, n) if k == 0 else word("ldi", 30, 4) for n in range(1, 4) for k in range(2)] + [END])
        await port.run(0, ldi(1, 0))
        await port.set(0, 11, 1)
        await port.transfer([0x60, 0, 0, 0, 0], bits)
        left = 3 - (max(0, bits - 16) + 7) // 8             # taken at the first rising edge of each byte
        assert (await port.ask()).out == left, f"{port.status.out} bytes left in link out after {bits} bits, need {left}"
        assert await port.take(0, left) == [3 - k for k in range(left)][::-1]
        cases += 2
    for operation in (5, 7):
        for bits in range(41):
            await port.transfer([operation << 4, 0, 0, 0, 0], bits)
    board.check()
    dut._log.info(f"measured {cases} transfers cut off")


@cocotb.test()
async def host_speed(dut):
    """8 MHz and no longer pauses than SPEC.md asks for, in every phase to the clock of the chip. Data in is right only for a clock before and after the edge."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    port.half, port.lead, port.tail, port.gap, port.valid = 62_500, 3 * CLOCK + 50, 2 * CLOCK + 50, 4 * CLOCK + 50, CLOCK + 50
    words = {sheet: [r.getrandbits(64) for _ in range(256)] for sheet in (0, 1)}
    for sheet in (0, 1):
        for at in range(0, 256, 8):
            await Timer(r.randrange(CLOCK), "ps")
            await port.write(sheet, words[sheet][at:at + 8], at)
    for sheet in (0, 1):
        for at in range(0, 256, 16):
            await Timer(r.randrange(CLOCK), "ps")
            assert await port.read(sheet, 16, at) == words[sheet][at:at + 16], f"the program from word {at} on, read back"
    for _ in range(60):
        await Timer(r.randrange(CLOCK), "ps")
        sheet, value, data = r.randrange(2), r.randrange(256), r.randbytes(r.randint(1, 12))
        await port.send(sheet, *data)
        await port.run(sheet, ldi(9, value), look(9))
        assert await port.look(sheet) == value
        assert (await port.ask(), port.status.into)[1] == (len(data) if sheet == 0 else port.status.into)
        await port.set(sheet, 11, 4)
    chip, _ = board.check()
    dut._log.info(f"measured {chip.asked} answers at 8 MHz")


@cocotb.test()
async def settings_alone(dut):
    """Every setting is written by itself, one byte in a transfer and in random order. It changes its own bits and nothing else: not the other byte of
    a pair, no other setting, and nothing of the other sheet. The host cannot read settings back, so after each round all of them have to show at the
    pins, and the model has the need for that."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    held, levels = [[0] * 256, [0] * 256], 255                      # what each sheet was given, and the 13 inputs

    async def write(sheet, address):
        """One byte. The values are random as far as SPEC.md says what follows, whatever the other settings are."""
        other = 1 - sheet
        some = {2: (0, 1), 13: (0, 1, 1), 5: (255, 255, 255, 3, 40, 200), 7: range(32), 10: (0, 1, 4, 5), 11: (0, 1, 2, 4),
                9: range(1 << sheet, 64, 4),                        # uo[2] shows the passes of sheet 0 only, uo[3] those of sheet 1
                12: (0, 1) if held[other][12] & 4 else (0, 1, 4 | other)}       # two that follow each other have no clock
        held[sheet][address] = value = r.choice(some.get(address, range(256)))
        await port.set(sheet, address, value)

    async def start(mode):
        for sheet in r.sample((0, 1), 2):
            await port.set(sheet, 0, 1 | mode | r.choice((RISE, FALL, RISE | FALL)))

    async def stop():
        for sheet in r.sample((0, 1), 2):
            await port.set(sheet, 0, 0)
        await board.rest(30)

    def turn(pin):
        nonlocal levels
        levels ^= 1 << pin
        board.drive(levels >> 8, levels & 255)

    for sheet in (0, 1):
        # A pass shows that it began, then byte 23 of the neighbour, and puts a byte into link out.
        shows = 240 + sheet
        await port.write(sheet, [word(commit=1, table=0b01010101, a=shows, b=shows, c=shows, d=shows), word("mov", 28, 0, 27, commit=1, table=255, d=247), END])
        await port.run(sheet, ldi(1, 0), ldi(23, (0xA5, 0x5A)[sheet]), ldi(31, 0x60 + sheet))
    alone = [(sheet, address) for sheet in (0, 1) for address in (*range(1, 11), 12, 13)]
    for _ in range(12 * LONG):
        rest = [(sheet, address) for sheet in (0, 1) for address in (11, 14, 15, 16, r.randrange(17, 256))]
        everything = alone + rest
        for sheet, address in r.sample(everything, len(everything)):
            await write(sheet, address)
        # The watched pins: each input changes alone, twice. Some more settings are written between two passes. Here and below the two sheets give
        # uo[4..7] opposite levels, and change them.
        for sheet in (0, 1):
            await port.run(sheet, ldi(30, 60 * sheet), ldi(29, 0, commit=1))        # the uio pins are inputs
        await start(EDGES)
        for n, pin in enumerate(r.sample(2 * list(range(13)), 26)):
            if n in (7, 14, 20):
                await write(*r.choice(alone))
            turn(pin)
            await board.rest(r.randint(20, 30))
        await stop()
        # The clock: period, fraction, delay and window. The addresses that hold no setting of a sheet have to leave them alone.
        for sheet, address in r.sample(rest, len(rest)):
            await write(sheet, address)
        period, delay = ([given[low] | given[high] << 8 for given in held] for low, high in ((1, 2), (4, 13)))
        await start(FREE | LOCK | r.choice((0, EDGES)))
        for sheet in (0, 1, 0, 1):
            pin = r.choice([pin for pin in range(13) if (held[sheet][6] | held[sheet][7] << 8) >> pin & 1] or [0])
            for _ in range(2):                                      # one of the two edges counts, whatever the mode is
                turn(pin)
                await board.rest(r.randrange(1, period[sheet] + delay[sheet] + 20))
        await board.rest(max(delay) + 2 * max(period))
        await stop()
        # The owners, the neighbour and the source of link in.
        for sheet in (0, 1):
            await port.set(sheet, 11, 4)
            await port.send(sheet, 1, 2)
            await port.run(sheet, ldi(30, 60 - 60 * sheet), ldi(29, 255, commit=1))
        await start(FREE)
        await board.rest(4 * max(period) + 50)
        await stop()
        for sheet in (0, 1):
            await port.command(4, sheet)
    chip, changes = board.check()
    dut._log.info(f"measured {12 * LONG} rounds of {len(everything)} settings, {changes} changes at the pins, {chip.asked} answers, {board.clock():.0f} clocks")


@cocotb.test()
async def clocks(dut):
    """Every way to start a pass, with random settings and random edges. Each pass shows that it began and which pins it saw."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    Noise(board, r)
    for sheet in (0, 1):
        # A counter of passes in 28 or 30, the samples in 28 and 30, and a page of another length for every second pass.
        wait = r.randint(1, 9)
        page = [word("mov", 28, 0, 24, commit=1), word("mov", 30, 0, 25, commit=1), word("addi", 2, 2, 1), word("mov", 28, 0, 2, commit=1),
                word(commit=1, invert=1, table=0b01010101, a=15, b=15, c=15, d=15)]
        await port.write(sheet, [*page, END])
        await port.write(sheet, [*page, *[look(0)] * wait, END], 128)
        await port.run(sheet, ldi(29, 255), ldi(1, 0), ldi(30, 0))
        await port.set(sheet, 8, 0x0F << 4 * sheet, 7 << 3 * sheet)
    kinds = 60 * LONG
    for n in range(kinds):
        if n == kinds // 2:                                         # both sheets rest. From now on each one shows the other half of the pins
            for sheet in (0, 1):
                await port.set(sheet, 8, 0xF0 >> 4 * sheet, 0x38 >> 3 * sheet)
        modes = [await any_clock(port, sheet, r, 7) for sheet in (0, 1)]
        for sheet in r.sample((0, 1), 2):
            await port.set(sheet, 0, modes[sheet])
        await board.rest(r.choice((300, 800, 1500)))
        if r.random() < 0.3:
            await port.set(r.randrange(2), 11, r.choice((1, 2, 3)))         # a pass for the host, or the late flag, in between
        for sheet in r.sample((0, 1), 2):
            await port.set(sheet, 0, 0)
        await board.rest(60)
        await port.ask()
        await port.set(r.randrange(2), 11, 2)
    chip, changes = board.check()
    dut._log.info(f"measured {2 * kinds} settings of the clock, {changes} changes at the pins")


@cocotb.test()
async def lock(dut):
    """The numbers of SPEC.md for a clock that edges pull into step, worked out here and not by the model."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    await port.write(0, [word(commit=1, table=0b01010101, a=240, b=240, c=240, d=240), END])
    await port.set(0, 8, 0, 1)
    count = 0
    for period, delay, window in ((40, 7, 255), (40, 25, 3), (40, 0, 0), (300, 299, 200), (600, 258, 254), (33, 16, 32), (50, 90, 10)):
        await port.set(0, 1, *low_high(period - 1), 0, delay & 255, window, 0, 1)      # watches ui[3]
        await port.set(0, 13, delay >> 8)
        board.drive(0, 255)
        await port.set(0, 0, 1 | FREE | LOCK | RISE)
        await board.rest(20)
        for _ in range(12 * LONG):
            await board.rest(3 * period + r.randrange(1, period))
            seen, begin = [int(t) for t, _ in board.shown], int(board.clock() + 1)
            board.drive(1, 255)
            await board.rest(delay + 3 * period)
            board.drive(0, 255)
            edge = begin + 1                                    # when the chip sees it: 1 to 2 clocks after the change
            before = [t - 3 for t in seen if t - 3 < edge]      # word 0 shows its pin 3 clocks after the start
            assert before, f"passes that never came: period {period}, delay {delay}, window {window}, none before clock {edge}"
            following = before[-1] + period
            while following < edge:
                following += period
            if window == 255 or following - edge <= window:
                following = edge + delay + 1
            need = [following + 3, following + 3 + period, following + 3 + 2 * period]
            got = [int(t) for t, _ in board.shown if t - 3 >= edge][:3]
            assert got[:2] == need[:2], f"period {period}, delay {delay}, window {window}: edge seen at {edge}, passes shown at {got}, need {need}"
            count += 1
        await port.set(0, 0, 0)
    board.check()
    dut._log.info(f"measured {count} edges")


@cocotb.test()
async def far_ticks(dut):
    """Periods and lock delays of up to 65,536 clocks, so that each of their 16 bits decides something. On the way to a far tick come edges that are 256, 512,
    ... 32,768 clocks before it and a few more, but never more than the window. None of them may count. The last two edges are one clock outside the window
    and right at its border. Only that one counts."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    short, count, levels = 500, 0, 0

    def passes(sheet):
        """The clocks at which the passes of a sheet began: each one changes the four pins of its sheet."""
        shown = [(int(t) - 3, v >> 4 * sheet & 15) for t, v in board.shown]
        return [t for (_, before), (t, now) in zip(shown, shown[1:]) if now != before]

    async def edges(sheet, start, length, delay, window):
        """The clock of the next pass and of the one after it, worked out from SPEC.md."""
        nonlocal count, levels
        far = [(1 << n) + r.randint(0, window) for n in range(15, 7, -1)]
        following = start + length
        for distances in (far + [window + 1, window], far):
            for distance in distances:
                if following - distance > start:
                    edge = following - distance
                    await board.rest(edge - 1.5 - board.clock())    # the chip sees it 1 to 2 clocks after the change
                    levels ^= 1 << sheet
                    board.drive(levels, 255)
                    count += 1
            if distances is not far:
                start, following = edge, edge + delay + 1
        await board.rest(following + 10.5 - board.clock())          # the middle of a clock, as in start(). On the edge itself nobody says which clock
        return following                                            # sees what the host does next

    for sheet in (0, 1):
        await port.write(sheet, [word("addi", 28, 28, 1 << 4 * sheet, commit=1), END])
        await port.run(sheet, ldi(1, 0), ldi(28, 0), ldi(29, 255))
        await port.set(sheet, 8, 15 << 4 * sheet)
    top, one, two = 0x8000 | r.randrange(256), 0x5500 | r.randrange(256), 0x2A00 | r.randrange(256)
    # Setting 3 in SPEC.md: the fraction must be 0 if the period is set to 65535. So the longest periods are 65535 without one and 65534 with one.
    rounds = LONG * ((0, ((0xFFFF, top), (top, 0xFFFF))), (255, ((top, 0xFFFF), (0xFFFE, top))), (255, ((one, two), (two, one))),
                     (0, ((two, one), (one, two))))
    for n, (part, values) in enumerate(rounds):
        windows, tasks = [2 * r.randrange(4, 127) + n % 2 for _ in values], []         # even and odd ones, so that the lowest bit decides too
        more = int(part > 0)                                        # from the second pass on a fraction of 255 adds a clock to each period
        for sheet, (period, delay) in enumerate(values):
            await port.set(sheet, 1, *low_high(short - 1), part, delay & 255, windows[sheet], 0, 1 << sheet)     # watches ui[3] or ui[4]
            await port.set(sheet, 13, delay >> 8)
            await port.set(sheet, 0, 1 | FREE | LOCK | RISE | FALL)
        await board.rest(3 * short)
        for sheet, (period, delay) in enumerate(values):
            assert passes(sheet), f"passes that never came: sheet {sheet} with a period of {short}"
            start = passes(sheet)[-1]
            while start + 10 < board.clock():
                start += short + more
            await board.rest(start + 10.5 - board.clock())
            await port.set(sheet, 1, *low_high(period))             # between two passes, so the next one begins a long period
            start += short + more
            tasks.append((start, cocotb.start_soon(edges(sheet, start, period + 1 + more, delay, windows[sheet]))))
        for sheet, (start, task) in enumerate(tasks):
            need = [start, await task]
            got = [t for t in passes(sheet) if t >= start][:2]
            assert got == need, f"sheet {sheet}: period and delay {values[sheet]}, window {windows[sheet]}: passes at {got}, need {need}"
        for sheet in (0, 1):
            await port.set(sheet, 0, 0)
        await board.rest(40)
    board.check()
    dut._log.info(f"measured {count} edges in {board.clock():.0f} clocks")


@cocotb.test()
async def fractions(dut):
    """The mean period is right to 1/256 of a clock, and no pass is a clock or more away from its place."""
    board = Board(dut)
    port = board.port
    await board.start()
    await port.write(0, [word(commit=1, table=0b01010101, a=240, b=240, c=240, d=240), END])
    await port.set(0, 8, 0, 1)
    for period, part in ((10, 1), (10, 85), (7, 128), (260, 255), (2, 200)):
        await port.set(0, 1, *low_high(period - 1), part)
        before = len(board.shown)
        await port.set(0, 0, 1 | FREE)
        await board.rest((258 if part in (1, 85) else 40) * (period + 1))
        await port.set(0, 0, 0)
        await board.rest(2 * period + 10)
        times = [int(t) for t, _ in board.shown[before:]]
        for n, time in enumerate(times):
            assert 0 <= time - times[0] - n * (period + part / 256) + 1 - 1e-9 < 2, f"pass {n} with a period of {period} + {part}/256 at {time - times[0]}"
        if len(times) > 256:
            assert times[256] - times[0] == 256 * period + part, f"256 passes take {times[256] - times[0]} clocks"
    chip, changes = board.check()
    dut._log.info(f"measured {changes} passes")


@cocotb.test()
async def links(dut):
    """Bytes in order and none lost, up to 16 in each link: from the host, to the host, from sheet to sheet, and from a sheet to itself."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    copy = [word(table=0b10001000, a=205, b=206, d=1), word("mov", 31, 0, 26, flag=1), word("ldi", 30, 6, 0, flag=1), END]      # pop and push together
    for sheet in (0, 1):
        await port.write(sheet, copy)
        await port.set(sheet, 1, 39)
    for count in (15, 16, 17, 20):                              # more than there is room for are lost
        await port.set(0, 11, 4)
        data = r.randbytes(count)
        await port.send(0, *data)
        assert (await port.ask()).into == 15, "15 stands for 15 and 16"
        await port.set(0, 0, 1 | FREE)
        await board.rest(1000)
        await port.set(0, 0, 0)
        assert (await port.ask()).out == min(count, 15) and port.status.ready == {0} and port.status.into == 0
        assert known("link out of sheet 0", await port.take(0, min(count, 16))) == data[:16]
        assert (await port.ask()).out == 0 and port.status.ready == set()
    # The host to sheet 0, to sheet 1, to the host. 80 bytes through 4 links that hold 16 each, while the host waits, and after.
    for first, second in ((0, 1), (1, 0)):
        await port.set(second, 10, 4 | first)
        await port.set(first, 0, 1 | FREE)
        await port.set(second, 0, 1 | FREE)
        data, got = r.randbytes(80), []
        for n in range(0, 60, 6):
            await port.send(first, *data[n:n + 6])
            await board.rest(300)
        for n in range(60, 80, 2):
            await port.command(4, second)
            got += await port.take(second, 2 if n < 78 else 3)
            await port.send(first, *data[n:n + 2])
            await board.rest(200)
        for _ in range(100):
            await port.command(4, second)
            if not port.status.out:
                break
            got += await port.take(second, port.status.out)
        assert known(f"link out of sheet {second}", got) == data, f"{len(got)} of 80 bytes: {got}"
        await port.set(second, 10, 0)
        await port.set(first, 0, 0)
        await port.set(second, 0, 0)
    # A sheet that feeds itself, and one that is emptied.
    await port.send(1, 1, 2, 3)
    await port.set(1, 10, 4 | 1)
    await port.send(1, 4)                                       # its link in does not listen to the host now
    await port.set(1, 0, 1 | FREE)
    await board.rest(1000)
    await port.set(1, 0, 0)
    await port.command(4, 1)
    assert port.status.into + port.status.out == 3, f"{port.status}"
    await port.set(1, 11, 4)
    await port.command(4, 1)
    assert port.status.into + port.status.out == 0 and port.status.ready == set()
    chip, _ = board.check()
    dut._log.info(f"measured {chip.asked} answers")


@cocotb.test()
async def one_link_for_two(dut):
    """Both sheets take their bytes from the link out of one of them. A byte leaves it as soon as one of the two has room, and goes to each one that has
    room in that clock. So a sheet that is full misses bytes. Who gets what is worked out here, from this sentence and not by the model."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    missed = 0
    for giver in (0, 1):
        await board.start()
        other = 1 - giver
        for sheet, push, pop in ((giver, 200, 201), (other, 204, 202)):         # ui[3]: give a byte. ui[4] and ui[5]: the giver and the other take one
            both = dict(table=0b10000000)                                       # the bit slot writes a and b, c is always 1
            await port.write(sheet, [word(a=push, b=206, d=1, **both), word("addi", 31, 31, 1, flag=1, a=pop, b=205, d=2, **both), ldi(30, 128, flag=1),
                                     word("mov", 28, 0, 26, flag=2), word("mov", 30, 0, 26, flag=2, commit=1), word(a=2, d=246, **both), END])
            await port.run(sheet, ldi(1, 0), ldi(29, 255), ldi(31, 0))
            await port.set(sheet, 10, 4 | giver)
        await port.set(giver, 8, 255, 0)                                        # the giver shows its byte on uio, the other one on uo
        await port.set(other, 8, 0, 63)
        await port.set(other, 12, 4 | giver)                                    # one strobe starts both passes in the same clock
        link, into, shown, count = [], {giver: [], other: []}, {giver: 0, other: 0}, 0

        def move():
            nonlocal missed
            while link and any(len(have) < 16 for have in into.values()):
                byte = link.pop(0)
                for have in into.values():
                    if len(have) < 16:
                        have.append(byte)
                    else:
                        missed += 1

        # How often each pass gives a byte and takes one: both sheets fill up, then only one is emptied, then only the other, then all at once.
        for steps, give, first, second in ((20, 1, 0, 0), (14, 0.6, 0, 1), (14, 0.6, 1, 0), (30, 0.5, 0.6, 0.6), (20, 0, 0.7, 0.9)):
            for _ in range(steps):
                gives, takes = r.random() < give and count < 63, {giver: r.random() < first, other: r.random() < second}
                board.drive(gives | takes[giver] << 1 | takes[other] << 2, 255)
                await board.rest(4)
                await port.set(giver, 11, 1)
                await board.rest(30)
                gives, takes = gives and len(link) < 16, {sheet: takes[sheet] and len(into[sheet]) > 0 for sheet in into}
                if gives:
                    count += 1
                    link.append(count)
                    move()
                for sheet in into:
                    if takes[sheet]:
                        shown[sheet] = into[sheet].pop(0)
                move()
                seen = on_wires(dut.seen)
                seen = {giver: seen & 255, other: seen >> 16}
                assert seen == shown, f"the last byte that each sheet took is {seen}, need {shown}. Sheet {giver} gave {count}, both take from its link out"
                await port.command(4, giver)
                have = len(into[giver]), len(link)
                assert (port.status.into, port.status.out) == (min(15, have[0]), min(15, have[1])), f"{port.status}, need {have}, and 15 stands for 16"
        board.check()
    assert missed > 10
    dut._log.info(f"measured 196 passes, {missed} bytes that a full sheet missed")


@cocotb.test()
async def interrupt(dut):
    """Each of the four conditions of two sheets by itself, and all masks."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    for sheet in (0, 1):
        await port.write(sheet, [word("mov", 31, 0, 26), word("ldi", 30, 6, 0), END])           # one byte from link in to link out
    for sheet in (0, 1):
        for full in (False, True):
            for ready in (False, True):
                await port.set(sheet, 11, 4)
                await port.send(sheet, 1)
                if ready:
                    await port.run(sheet, ldi(1, 0))
                    await port.set(sheet, 11, 1)
                if full:
                    await port.send(sheet, *range(16))
                for bit in range(8):
                    await port.set(0, 16, 1 << bit)
                    need = {sheet: ready, 4 + sheet: not full, 5 - sheet: True}.get(bit, False)
                    assert on_wires(dut.irq) == need, f"mask bit {bit}, sheet {sheet}: ready {ready}, full {full}"
        await port.set(sheet, 11, 4)
    for _ in range(40):
        await port.set(0, 16, r.randrange(256))
        sheet = r.randrange(2)
        await (port.send(sheet, *r.randbytes(r.randint(1, 16))) if r.random() < 0.6 else port.set(sheet, 11, r.choice((1, 4))))
    chip, _ = board.check()
    dut._log.info(f"measured {len(chip.lines) - 1} changes of the interrupt line")


@cocotb.test()
async def owners(dut):
    """Every pin with each owner, with two and with none."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    for pin in range(14):
        for sheet in (0, 1):
            await port.set(sheet, 8, *low_high(1 << pin))
            await port.set(1 - sheet, 8, 0, 0)
            for level in (1, 0):
                for writer in (1 - sheet, sheet):
                    await port.run(writer, ldi(28, 255 * level), ldi(29, 255), ldi(30, 63 * level, commit=1))
                    seen = on_wires(dut.seen)
                    if writer == sheet:
                        assert (seen >> 16 >> pin - 8 if pin > 7 else seen >> pin) & 1 == level
    for _ in range(40):
        for sheet in (0, 1):
            await port.set(sheet, 8, *low_high(r.getrandbits(14)))
        await port.run(r.randrange(2), ldi(28, r.randrange(256)), ldi(29, r.randrange(256)), ldi(30, r.randrange(64), commit=r.randrange(2)))
    # Two owners in the same clock: the higher sheet wins.
    for sheet in (0, 1):
        await port.set(sheet, 8, 255, 63)
        await port.write(sheet, [ldi(28, 0x33 << sheet), ldi(30, 0x15 << sheet), ldi(29, 0xF0 | sheet, commit=1), END])
        await port.run(sheet, ldi(1, 0))
    await port.set(1, 0, 1)
    await port.set(1, 12, 4)
    await port.set(0, 11, 1)
    assert on_wires(dut.seen) == 0x2A << 16 | 0xF1 << 8 | 0x66 & 0xF1, f"both commit in one clock: {on_wires(dut.seen):06x}"
    _, changes = board.check()
    dut._log.info(f"measured {changes} changes at the pins")


@cocotb.test()
async def pairs(dut):
    """Two sheets in step with random programs, each reading byte 23 of the other. Also a sheet that is its own neighbour."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    Noise(board, r)
    for n in range(10 * LONG):
        leader, length = n % 2, r.choice((2, 5, 12, 30))
        for sheet in (0, 1):
            await port.write(sheet, page(r, length, still=True))
            await fill_state(port, sheet, r)
            await port.run(sheet, ldi(1, 0))
            await port.set(sheet, 8, *low_high(r.getrandbits(14)))
            await port.set(sheet, 12, 1 - sheet if n % 5 else sheet)
        mode = await any_clock(port, leader, r, length)
        await port.set(1 - leader, 12, 4 | leader)
        own = r.random() < 0.3                                  # a clock of its own, which starts nothing
        await port.set(1 - leader, 0, 1 | FREE * own)
        await port.set(leader, 0, mode)
        await board.rest(700)
        await port.set(leader, 0, 0)
        await port.set(1 - leader, 0, 0)
        await board.rest(100)
        for sheet in (0, 1):
            await port.run(sheet, look(23))
            await port.look(sheet)
            await port.set(sheet, 11, 2)
            await port.set(sheet, 12, 0)
    chip, changes = board.check()
    dut._log.info(f"measured {changes} changes at the pins")


@cocotb.test()
async def a_follower_alone(dut):
    """A sheet that follows makes no pass of its own, not for its clock, its edges or the strobe, and none later, when it follows no more."""
    board = Board(dut)
    port = board.port
    await board.start()
    count = [word("addi", 28, 28, 1, commit=1), END]
    for sheet in (0, 1):
        other = 1 - sheet
        for n in (sheet, other):
            await port.write(n, count)
            await port.run(n, ldi(1, 0), ldi(28, 0), ldi(29, 255, commit=1))
        await port.set(other, 8, 0)
        await port.set(sheet, 8, 255)
        await port.run(sheet, word(invert=1, commit=1))
        for mode in (0, 1 | FREE, 1 | EDGES | RISE | FALL, 1 | FREE | LOCK | RISE):
            for first in ("the run bit", "setting 12"):         # what the host clears first
                await port.set(sheet, 1, 99, 0, 0, 5, 255, 0, 1)
                await port.set(sheet, 12, 4 | other)
                before = len(board.shown)
                await port.set(sheet, 0, mode)
                for level in (1, 0, 1, 0):
                    board.drive(level, 255)
                    await board.rest(130)
                await port.set(sheet, 11, 1)
                await board.rest(20)
                assert len(board.shown) == before, f"sheet {sheet} follows and has made a pass of its own, mode {mode:#x}"
                await port.set(other, 11, 1)
                await board.rest(20)
                assert len(board.shown) == before + 1, f"sheet {sheet} has not followed, mode {mode:#x}"
                if first == "the run bit":
                    await port.set(sheet, 0, 0)
                await port.set(sheet, 12, 0)
                if mode & FREE and first == "setting 12":
                    await board.rest(300)                       # now its own clock counts again
                    assert len(board.shown) > before + 2
                    await port.set(sheet, 0, 0)
                else:
                    await board.rest(300)
                    assert len(board.shown) == before + 1, f"sheet {sheet} makes a pass that nobody asked for, mode {mode:#x}"
                assert (await port.ask()).late == set(), f"mode {mode:#x}"
    board.check()
    dut._log.info("measured 16 ways to follow")


@cocotb.test()
async def late_and_cleared(dut):
    """The host clears the late flag in every clock around one in which a tick is late: the first one, which waits, and a second one, which is lost."""
    board = Board(dut)
    port = board.port
    await board.start()
    await port.set(1, 6, 0, 1)
    await port.write(1, [look(0)] * 249 + [END])
    await port.run(1, ldi(1, 0))
    await port.set(1, 0, 1 | EDGES | RISE)

    async def edge():
        board.drive(1, 255)
        await board.rest(1)
        board.drive(0, 255)

    for lost in (False, True):
        seen = {}
        for shift in range(-6, 7):
            await edge()                                    # a pass of 250 words begins
            await board.rest(10)
            if lost:
                await edge()
            await board.rest(8)
            clear = board.clock() + 4 + 8 * 23 + 0.5 + 3    # when a setting written now acts: 3 clocks after the one that sees its last bit
            cocotb.start_soon(port.set(1, 11, 2))
            await board.rest(clear + shift - 1.5 - board.clock())
            await edge()                                    # seen first in clock + shift - 1, so its tick is in clock + shift
            await board.rest(600)
            seen[shift] = 1 in (await port.ask()).late
            await port.set(1, 11, 2)
            assert (await port.ask()).late == set()
        need = {shift: shift >= 0 for shift in seen}
        assert seen == need, f"late flag after a clear, by the clocks from the clear to a tick that {'is lost' if lost else 'waits'}: {seen}"
    await port.set(1, 0, 0)
    board.check()
    dut._log.info(f"measured {2 * len(seen)} distances")


@cocotb.test()
async def strobes(dut):
    """The strobe for one pass is a tick too, also while the sheet runs, and ticks that fall in the same clock make one pass. A counter at the pins shows
    every pass. The strobes come 231 clocks apart, ten periods and one clock, so in one round they meet each clock of a period of 23 once."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    period, apart, level, count = 23, 231, 0, 0

    async def strobe(sheet, shift=None):
        """With `shift` there is an edge of ui[3] too, and its tick comes so many clocks after the one of the strobe."""
        nonlocal level, count
        begin = board.clock()
        acts = begin + 4 + 8 * 23 + 0.5 + 3                         # as in late_and_cleared
        task = cocotb.start_soon(port.set(sheet, 11, 1))
        if shift is not None:
            await board.rest(acts + shift - 1.5 - board.clock())
            level ^= 1
            board.drive(level, 255)
        await task
        await board.rest(begin + apart - board.clock())
        count += 1

    for sheet in (0, 1):
        await port.write(sheet, [word("addi", 28, 28, 1, commit=1), END])
        await port.run(sheet, ldi(1, 0), ldi(29, 255))
        await port.set(1 - sheet, 8, 0)
        await port.set(sheet, 8, 255)
        await port.set(sheet, 1, period - 1, 0, 0, 5, 255, 0, 1)    # watches ui[3]
        for what, mode, shift in (("strobes", FREE, None), ("strobes, each in the clock of an edge,", FREE | EDGES, 0)):
            before = len(board.shown)
            await port.set(sheet, 0, 1 | mode | RISE | FALL)
            await board.rest(100)
            for _ in range(period):
                await strobe(sheet, shift)
            await board.rest(100)
            await port.set(sheet, 0, 0)
            await board.rest(40)
            times = [int(t) for t, _ in board.shown[before:]]
            assert times, f"passes that never came: sheet {sheet}, {what}"
            ticks = (times[-1] - times[0]) / period + 1             # the first and the last pass are of the free-running clock
            assert len(times) - ticks == period - 1, (f"sheet {sheet}: {period} {what} have added {len(times) - ticks} passes to {ticks} of the "
                                                      f"free-running clock, need {period - 1}: one of them falls on a tick")
        await port.set(sheet, 0, 1 | EDGES | RISE | FALL)
        for shift in range(-6, 7):
            before = len(board.shown)
            await strobe(sheet, shift)
            passes = len(board.shown) - before
            assert passes == (2 if shift else 1), f"sheet {sheet}: a strobe, and an edge {shift} clocks after it, make {passes} passes"
        await port.set(sheet, 0, 0)
        for mode in (FREE | LOCK, FREE | LOCK | EDGES):             # here an edge moves the clock. The model has the need
            await port.set(sheet, 0, 1 | mode | RISE | FALL)
            for _ in range(period):
                await strobe(sheet, r.choice((-7, -6, -1, 0, 0, 1)))
            await port.set(sheet, 0, 0)
            await board.rest(40)
    board.check()
    dut._log.info(f"measured {count} strobes, {len(board.shown)} passes")


@cocotb.test()
async def pins_change_hands(dut):
    """A uio pin without an owner is released for good: no new owner drives it before its own first commit. A uo pin keeps its level."""
    board = Board(dut)
    port = board.port
    await board.start()
    seen = lambda: (on_wires(dut.seen) >> 16, on_wires(dut.seen) >> 8 & 255, on_wires(dut.seen) & 255)
    commit = word(invert=1, commit=1)
    for first in (0, 1):
        for second in (0, 1):                               # also the same sheet again
            for level in (0, 255):
                await port.set(1 - first, 8, 0, 0)
                await port.set(first, 8, 255, 63)
                await port.run(first, ldi(28, level), ldi(30, level & 63), ldi(29, 255, commit=1))
                assert seen() == (level & 63, 255, level)
                await port.set(first, 8, 0x0F, 0)
                assert seen() == (level & 63, 0x0F, level & 0x0F), "half of the pins without an owner"
                await port.set(first, 8, 0)
                assert seen() == (level & 63, 0, 0), "pins without an owner"
                await port.run(second, ldi(28, 0x5A), ldi(30, 0x15), ldi(29, 0xC3))
                await port.set(second, 8, 255, 63)
                assert seen() == (level & 63, 0, 0), f"sheet {second} drives before its first commit what sheet {first} has left"
                await port.run(second, commit)
                assert seen() == (0x15, 0xC3, 0x5A & 0xC3)
                # From hand to hand, without a moment between: the level stays until the new owner commits.
                await port.set(1 - second, 8, 255, 63)
                await port.set(second, 8, 0, 0)
                assert seen() == (0x15, 0xC3, 0x5A & 0xC3)
                await port.run(1 - second, ldi(28, 0xA5), ldi(30, 0x2A), ldi(29, 0x3C, commit=1))
                assert seen() == (0x2A, 0x3C, 0xA5 & 0x3C)
                await port.set(1 - second, 8, 0, 0)
    board.check()
    dut._log.info("measured 8 changes of the owner")


@cocotb.test()
async def reset_in_a_pass(dut):
    """rst_n in the middle of a pass and of a transfer, and a program without an end mark, which nothing else stops."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    programs = {}
    for sheet in (0, 1):
        programs[sheet] = [w if n % 9 < 8 else ldi(r.choice((28, 29, 30)), r.randrange(64), commit=1) for n, w in enumerate(page(r, 257, still=True)[:256])]
        await port.write(sheet, programs[sheet])
    kept = None
    for n in range(6):
        for sheet in (0, 1):
            await port.set(sheet, 8, 0xFF * (sheet == n % 2), 0x3F * (sheet == n % 2))
            await port.set(sheet, 0, 1 | FREE)
        await board.rest(r.randint(20, 600))
        for sheet in (0, 1):
            await port.set(sheet, 0, 0)
        await board.rest(600)
        await port.run(n % 2, ldi(5, 77))                       # lost, for the pass goes on
        await board.rest(r.randint(1, 300))
        chip, changes = board.check(programs=kept)
        kept = [sheet.program for sheet in chip.sheets]
        assert changes > 100 and all(sheet.passes for sheet in chip.sheets)
        if n % 2:
            cocotb.start_soon(port.transfer([0x30, 0, 1, 1, 1, 1, 1, 1], 40))
            await board.rest(200)
        dut.rst_n.value = 0
        await board.rest(2)
        assert on_wires(dut.seen) == 0 and on_wires(dut.irq) == 0, "the pins during reset"
        await board.rest(400)
        await board.start()
        for sheet in (0, 1):
            assert await read_state(port, sheet) == [1] + [0] * 31, "a byte is not 0 after reset"
            assert port.status == (set(), set(), 0, 0)
            assert await port.read(sheet, 4, 64 * r.randrange(4)) and True
        board.check(programs=kept)
        await board.start()
    dut._log.info("measured 6 resets")


@cocotb.test()
async def while_it_runs(dut):
    """What the host may do to a sheet that runs, and what it should not. Reading never disturbs a pass, and a write goes to a wrong place."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    await port.set(0, 8, 255, 63)
    await port.set(0, 1, 199)
    await port.write(0, page(r, 150, still=True))
    await port.run(0, ldi(1, 0), ldi(9, 0x5A), look(9))
    await port.set(0, 0, 1 | FREE)
    for _ in range(10):
        await port.read(0, r.randint(1, 5), r.randrange(256))
        assert await port.look(0) == 0x5A, "operation 5 gives the value from before the start"
    await port.set(0, 0, 0)
    await board.rest(300)
    chip, changes = board.check()
    assert changes > 1000
    # Operation 2: a short pass every 4000 clocks leaves room for it, and a pass that never ends does not.
    await board.start()
    await port.write(0, [word("addi", 2, 2, 1), END])
    await port.set(0, 1, *low_high(3999))
    await port.set(0, 0, 1 | FREE)
    for n in range(4):
        await board.rest(4000 - board.clock() % 4000 + 2000 - 660)
        await port.run(0, word("addi", 3, 3, 1))
    await port.set(0, 0, 0)
    await port.run(0, look(3))
    done = await port.look(0)
    await port.write(0, [look(0)] * 256)
    await port.set(0, 0, 1 | FREE)
    await port.run(0, word("addi", 3, 3, 1))
    # A word that is written during a pass: the program differs in one place, which is not the one that was meant.
    new = r.getrandbits(64)
    await port.write(0, [new], 9)
    dut.rst_n.value = 0
    await board.rest(5)
    await board.start()
    back = await port.read(0, 256)
    assert [w for w in back if w != look(0)] == [new], "a word that was written during a pass"
    dut._log.info(f"measured {changes} changes at the pins, operation 2 between passes ran {done} of 4 times, the word for 9 went to {back.index(new)}")


@cocotb.test()
async def random_programs(dut):
    """Both sheets run random words at once, with random clocks, owners, neighbours and links, while the host moves bytes and all inputs change."""
    r = random.Random(SEED)
    board = Board(dut)
    port = board.port
    await board.start()
    Noise(board, r)
    for sheet in (0, 1):
        await port.write(sheet, words := program(r, 256, 30))
        assert await port.read(sheet, 30, at := r.randrange(256)) == (words + words)[at:at + 30]
        await fill_state(port, sheet, r)
    for _ in range(8 * LONG):
        linked = r.choice((None, None, 0, 1))                       # this sheet takes its bytes from the other one
        for sheet in (0, 1):
            await port.set(sheet, 8, *low_high(r.getrandbits(14)), 4 | 1 - sheet if sheet == linked else 0)
            await port.set(sheet, 12, r.randrange(2))
        await port.set(0, 16, r.randrange(256))
        modes = [await any_clock(port, sheet, r, 30) for sheet in (0, 1)]
        for sheet in r.sample((0, 1), 2):
            await port.set(sheet, 0, modes[sheet])
        for _ in range(10):
            sheet = r.randrange(2)
            await port.send(sheet, *r.randbytes(r.randint(1, 9)))
            sheet = 1 - sheet
            await port.command(6, sheet)
            if port.status.out and linked != 1 - sheet:
                await port.take(sheet, r.randint(1, port.status.out))
            await board.rest(r.randrange(300))
        for sheet in (0, 1):
            await port.set(sheet, 0, 0)
        await board.rest(600)
        for sheet in (0, 1):
            await port.set(sheet, 11, 2)
            await port.run(sheet, *[random_word(r, port=True) for _ in range(4)], look(r.randrange(24)))        # by the host: also pops and pushes
            await port.look(sheet)
    for sheet in (0, 1):
        await read_state(port, sheet)
    chip, changes = board.check()
    dut._log.info(f"measured {changes} changes at the pins, {chip.asked} answers, {board.clock():.0f} clocks")
