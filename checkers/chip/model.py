"""A model of the whole chip at its pins, clock by clock, written from SPEC.md alone.

It reads what the bench did to the pins and says what the chip must show. Times are chip clocks: clock n is the rising edge with that number.
Four numbers of clocks are in SPEC.md: a pin change arrives one clock after the one that first sees it, word k of a pass that starts at clock t
runs in clock t + 3 + k, its pins show in that same clock, and the next pass reads its address in clock t + 1. The rest of the constants say how
long the host port takes. SPEC.md does not name them, so the bench measures them once and then wants them to be the same everywhere.
"""
import heapq
import itertools
from bisect import bisect_right
from collections import deque, namedtuple
from functools import lru_cache

from .words import IN, NEIGHBOUR, OUT, OUT_ENABLE, OUT_UO, OUT_VALUE, UI, UIO, execute, is_end

SHEETS, ROOM, WORDS = 2, 16, 256
ARRIVES = 1             # a pin that has changed before clock n is seen in clock n + 1
WORD_0 = 3              # word 0 runs this many clocks after the start of its pass
HOST = 3                # what the host has written acts this many clocks after the first clock that sees the rising edge of the last bit
RUN = 1                 # and a word of operation 2 runs one clock after that
UNKNOWN = 1 << 16       # stands for x in the simulator: a word of the memory that was never written. A byte with such a bit is equal to nothing
Transfer = namedtuple("Transfer", "fall rises bits back rise")          # clocks of the edges, not whole numbers. `back` is what the chip answered
step = lru_cache(maxsize=None)(is_end)


def known(what, answer):
    """The bytes of an answer that has a meaning. Each of their bits has to be 0 or 1."""
    for n, byte in enumerate(answer):
        assert byte < UNKNOWN, f"undefined bits in an answer: {what}, byte {n + 1} of {len(answer)}"
    return bytes(answer)


def half(byte, move):
    """Four bits of a byte of an answer. One with undefined bits stays as it is, equal to nothing."""
    return byte if byte >= UNKNOWN else byte >> move & 15


def settled(seen, need, clocks=3):
    """Both records of a line without the pulses that are shorter than that, and with the times of `seen` where they differ by no more."""
    def long(record):
        out = []
        for (clock, level), (end, _) in zip(record, record[1:] + [(float("inf"), 0)]):
            if end - clock > clocks and (not out or out[-1][1] != level):
                out.append((clock, level))
        return out
    seen, need = long(seen), long(need)
    return seen, [(a[0] if abs(a[0] - b[0]) <= clocks else b[0], b[1]) for a, b in zip(seen, need)] + need[len(seen):]


class Sheet:
    def __init__(self, number):
        self.number = number
        self.state = [0] * 32
        self.state[0] = 1
        self.program = [0] * WORDS
        self.settings = [0] * 16
        self.into, self.out = deque(), deque()
        self.late = False
        self.passes = []                # [start, address or None, clock of its last word or None, pins], the running one first
        self.waiting = False
        self.next_tick = None           # of the free-running clock
        self.fractions = 0
        self.looked = 0                 # operand A of the last word of operation 2

    def pair(self, low, high):
        return self.settings[low] | self.settings[high] << 8

    @property
    def mode(self):
        return self.settings[0]

    def busy(self, clock):
        """Whether a pass that would start in this clock has to wait for the one before."""
        return bool(self.passes) and (self.passes[-1][2] is None or self.passes[-1][2] > clock + WORD_0 - 1)

    def period(self):
        self.fractions += self.settings[3]
        more, self.fractions = self.fractions >> 8, self.fractions & 255
        return self.pair(1, 2) + 1 + more


class Chip:
    """run(...) returns the list of (clock, uo, enables, levels) at which the protocol pins change. `wrong` collects every answer of the host port
    that is not the one of the model."""

    def __init__(self, programs=None):
        self.sheets = [Sheet(n) for n in range(SHEETS)]
        for sheet, words in zip(self.sheets, programs or ()):       # the memory keeps them when the chip is reset
            sheet.program = list(words)
        self.interrupts = 0
        self.uo = self.level = self.enable = 0          # what the last commits left, as registers
        self.shown, self.lines, self.wrong = [], [], []
        self.history = []               # (clock, late and ready nibbles, [(into, out) of each sheet])
        self.actions, self.count = [], itertools.count()        # heap of (clock, number, function)
        self.asked = 0                  # how many answers were compared

    # The host port
    def later(self, clock, function):
        heapq.heappush(self.actions, (clock, next(self.count), function))

    def host(self, transfer):
        """Cut a transfer into what it does and when, and compare its answers."""
        clock = [int(-(-t // 1)) for t in transfer.rises]
        bits = transfer.bits
        whole = [sum(bit << 7 - n for n, bit in enumerate(bits[k:k + 8])) for k in range(0, len(bits) - 7, 8)]
        back = [sum(bit << 7 - n for n, bit in enumerate(transfer.back[k:k + 8])) for k in range(0, len(bits) - 7, 8)]
        if not whole:
            return
        operation, number = whole[0] >> 4, whole[0] & 3
        self.later(clock[7] + HOST, lambda: self.check_status(transfer, back[0], int(transfer.fall) - 1, clock[7]))
        sheet = self.sheets[number] if number < SHEETS else None
        if len(whole) < 2:
            return
        if sheet:
            self.later(clock[15] + HOST, lambda: self.check_counts(transfer, back[1], sheet, clock[7], clock[8] + HOST))
        if sheet is None and not (operation == 3 and whole[1] == 16):
            return
        address, data = whole[1], whole[2:]
        last = [clock[8 * k + 7] + HOST for k in range(2, len(whole))]
        for n, value in enumerate(data):
            if operation == 3:
                self.later(last[n], lambda a=address + n & 255, v=value: self.set(sheet, a, v))
            elif operation == 4:
                self.later(last[n], lambda v=value: len(sheet.into) < ROOM and not sheet.settings[10] & 4 and sheet.into.append(v))
            elif operation in (1, 2) and n % 8 == 7:
                value = int.from_bytes(bytes(data[n - 7:n + 1]), "big")
                if operation == 1:
                    self.later(last[n], lambda a=address + n // 8 & 255, v=value: sheet.program.__setitem__(a, v))
                else:
                    self.later(last[n] + RUN, lambda v=value: self.one_word(sheet, v))
            elif operation == 5 and n == 0:
                self.later(last[0], lambda: sheet.looked is None or self.compare(transfer, "operand A", back[2], sheet.looked))
            elif operation == 7 and n > 0:
                place = address + (n - 1) // 8 & 255
                self.later(last[n], lambda a=place, n=n: self.read_back(transfer, sheet, n, back[2 + n], a))
        if operation == 6:
            for n in range(2, (len(clock) + 7) // 8):           # also a byte that was only begun
                self.later(clock[8 * n] + HOST, lambda n=n: self.taken(transfer, sheet, back[n] if n < len(back) else None))

    def read_back(self, transfer, sheet, n, seen, address):
        if not sheet.passes and not sheet.mode & 1:         # during a pass the word can be a wrong one
            self.compare(transfer, f"byte {n} of the program read back", seen, sheet.program[address] >> 56 - 8 * ((n - 1) % 8) & 255)

    def taken(self, transfer, sheet, seen):
        if sheet.out:
            value = sheet.out.popleft()
            if seen is not None:
                self.compare(transfer, "a byte of link out", seen, value)

    def compare(self, transfer, what, seen, *need):
        self.asked += 1
        if seen not in need:
            self.wrong.append(f"clock {transfer.fall:.0f}: {what} is {'undefined' if seen >= UNKNOWN else f'{seen:#04x}'}, "
                              f"need {' or '.join(sorted({hex(n) for n in need}))}")

    def between(self, begin, end):
        """The states of `history` that held at some time from one clock to the other."""
        first, last = (bisect_right(self.history, at, key=lambda entry: entry[0]) for at in (begin, end))
        return self.history[max(0, first - 1):last]

    def check_status(self, transfer, seen, begin, end):
        """The late flags and the links with data, each as it was at some time during the first byte."""
        for name, move in (("the late flags are", 4), ("the links out with data are", 0)):
            self.compare(transfer, name, half(seen, move), *{entry[1] >> move & 15 for entry in self.between(begin, end)})

    def check_counts(self, transfer, seen, sheet, begin, end):
        entries = self.between(begin, end)
        for name, move, side in (("bytes in link in", 4, 0), ("bytes in link out", 0, 1)):
            self.compare(transfer, name, half(seen, move), *{min(15, entry[2][sheet.number][side]) for entry in entries})

    def set(self, sheet, address, value):
        if address == 16:
            self.interrupts = value
        elif address == 11:
            if value & 1:
                self.strobe.add(sheet.number)
            if value & 2:
                sheet.late = False              # before a tick of this clock is looked at, so that one that is late sets it again
            if value & 4:
                sheet.into.clear()
                sheet.out.clear()
        elif address < 16:
            before, sheet.settings[address] = sheet.settings[address], value
            if address == 8:
                self.release()
            if address == 0 and value & 1 and not before & 1:
                sheet.next_tick, sheet.fractions = self.clock, 0        # the free-running clock starts with a pass at once

    def release(self):
        """A uio pin that has lost its last owner is not driven any more, until the next owner commits."""
        self.enable &= self.sheets[0].settings[8] | self.sheets[1].settings[8]

    def one_word(self, sheet, value):
        if not sheet.passes:
            place = value >> 5 & 31
            if not sheet.mode & 1:              # operation 5 does not follow a running sheet. An empty link has no byte with a meaning
                sheet.looked = None if place == IN and not sheet.into else self.whole_state(sheet)[place]
            self.word(sheet, value, self.whole_state(sheet))

    # The sheets
    def whole_state(self, sheet):
        """The 32 bytes as a word sees them in this clock."""
        state = list(sheet.state)
        state[IN] = sheet.into[0] if sheet.into else 0
        state[NEIGHBOUR] = self.neighbours[sheet.settings[12] & 3] if sheet.settings[12] & 3 < SHEETS else 0
        return state

    def word(self, sheet, value, state):
        """One word of a sheet: its state, both links and the pins."""
        new = execute(state, value)
        pop, push = new[OUT_UO] & 64 and state[UI] & 32, new[OUT_UO] & 128 and state[UI] & 64
        new[OUT_UO] &= 63
        sheet.state = new
        if pop and sheet.into:
            self.pops.append(sheet)
        if push and len(sheet.out) < ROOM:
            self.pushes.append((sheet, new[OUT]))
        if value >> 63:
            mine, uo = sheet.settings[8], sheet.settings[9] & 63
            self.level = self.level & ~mine | new[OUT_VALUE] & mine
            self.enable = self.enable & ~mine | new[OUT_ENABLE] & mine
            self.uo = self.uo & ~uo | new[OUT_UO] & uo

    def tick(self, sheet, edges):
        """Whether a pass of this sheet is asked for in this clock, by its own clock or by the host."""
        wanted, mode = sheet.number in self.strobe, sheet.mode
        edge = bool(((edges[0] if mode & 16 else 0) | (edges[1] if mode & 32 else 0)) & sheet.pair(6, 7))
        if not mode & 1:
            return wanted
        if mode & 2:
            free = sheet.next_tick == self.clock
            if edge and mode & 8 and (sheet.settings[5] == 255 or sheet.next_tick - self.clock <= sheet.settings[5]):
                if free:                    # the tick that this edge replaces adds its fraction all the same
                    sheet.period()
                sheet.next_tick = self.clock + sheet.pair(4, 13) + 1
                free = False
            elif free:
                sheet.next_tick = self.clock + sheet.period()
            wanted |= free
        return wanted or edge and bool(mode & 4)

    def one_clock(self, pins):
        """`pins` has the levels of the 13 inputs that this clock and the three before it see, newest first."""
        clock = self.clock
        self.pops, self.pushes, self.strobe = [], [], set()
        takers = lambda source: [sheet for sheet in self.sheets if self.source(sheet) is source and len(sheet.into) < ROOM]
        moves = [(source, some) for source in self.sheets if source.out and (some := takers(source))]
        self.neighbours = [sheet.state[23] for sheet in self.sheets]
        while self.actions and self.actions[0][0] == clock:
            heapq.heappop(self.actions)[2]()
        for sheet in self.sheets:
            if sheet.passes and clock >= sheet.passes[0][0] + WORD_0:
                start, address, last, _ = sheet.passes[0]
                self.word(sheet, sheet.program[address + clock - start - WORD_0 & 255], self.whole_state(sheet))
                if clock == last:
                    sheet.passes.pop(0)
        for sheet in self.pops:
            sheet.into.popleft()
        for sheet, value in self.pushes:
            sheet.out.append(value)
        for source, some in moves:              # a byte goes to each sheet that takes from this link and has room now
            value = source.out.popleft()
            for sheet in some:
                sheet.into.append(value)
        for sheet in self.sheets:
            for entry in sheet.passes:
                if clock == entry[0] + 1:
                    entry[1] = sheet.state[1]
                    length = next((n + 1 for n in range(WORDS) if step(sheet.program[entry[1] + n & 255])), None)
                    entry[2] = length and entry[0] + WORD_0 + length - 1
                if clock == entry[0] + 2:
                    sheet.state[UIO] = entry[3] & 255
                    sheet.state[UI] = sheet.state[UI] & 128 | entry[3] >> 8 | bool(sheet.into) << 5 | (len(sheet.out) < ROOM) << 6
        new, old = pins[ARRIVES], pins[ARRIVES + 1]
        edges = new & ~old, old & ~new
        wanted = [self.tick(sheet, edges) for sheet in self.sheets]
        begins = [False] * SHEETS
        for sheet in sorted(self.sheets, key=lambda s: s.settings[12] >> 2 & 1):        # those that follow come last
            asked, n = wanted[sheet.number] or sheet.waiting, sheet.number
            if sheet.settings[12] & 4:          # it follows, with or without its run bit, and what itself asks for is not kept
                begins[n] = begins[sheet.settings[12] & 3]
            elif sheet.busy(clock):
                sheet.late |= wanted[n]
                sheet.waiting |= wanted[n]
            else:
                begins[n], sheet.waiting = asked, False
            if begins[n]:
                sheet.passes.append([clock, None, None, new])
        self.note()

    def source(self, sheet):
        link = sheet.settings[10]
        return self.sheets[link & 3] if link & 4 and link & 3 < SHEETS else None

    def note(self):
        """Write down what the outside can see, if it has changed."""
        flags = sum(s.late << 4 + s.number | bool(s.out) << s.number for s in self.sheets)
        entry = flags, [(len(s.into), len(s.out)) for s in self.sheets]
        if not self.history or self.history[-1][1:] != entry:
            self.history.append((self.clock, *entry))
        room = sum((len(s.into) < ROOM - 1) << 4 + s.number for s in self.sheets)
        line = int(bool(self.interrupts & (flags & 15 | room)))
        if not self.lines or self.lines[-1][1] != line:
            self.lines.append((self.clock, line))
        show = self.uo, self.enable, self.level & self.enable
        if not self.shown or self.shown[-1][1:] != show:
            self.shown.append((self.clock, *show))

    def quiet(self):
        return not any(s.passes or s.waiting or s.mode & 1 or self.source(s) for s in self.sheets)

    def run(self, transfers, inputs, end, begin=0):
        """`inputs` is a list of (clock, ui[3..7], level that the other side gives the uio pins), each from that time on."""
        for transfer in transfers:
            self.host(transfer)
        self.clock, at = int(begin), 0
        inputs = sorted(inputs)
        ui, other = 0, 255
        wires = deque([255] * 4, 4)
        self.pops, self.pushes, self.strobe = [], [], set()
        self.note()
        while self.clock < end:
            if self.quiet() and len(set(wires)) == 1:
                following = min([end, *(a[0] for a in self.actions[:1]), *(int(-(-time // 1)) for time, _, _ in inputs[at:at + 1])])
                if following > self.clock:
                    self.clock = following
                    continue
            while at < len(inputs) and inputs[at][0] <= self.clock:
                ui, other = inputs[at][1:]
                at += 1
            # What this clock finds on the pins is what they were just before it.
            wires.appendleft(ui << 8 | self.level & self.enable | other & ~self.enable & 255)
            self.one_clock(wires)
            self.clock += 1
        return self.shown
