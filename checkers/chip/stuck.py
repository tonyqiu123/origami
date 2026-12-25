"""Which bit of a setting, an address, an answer or a counter do the chip tests never need? Replays the records of the tests in the model of the chip with
one bit stuck at 0 or at 1. What gives the same pins, answers and interrupts in every record is printed.

    RECORD=folder/name run.py TEST              writes the records, folder/name.<ps>, one for each comparison
    stuck.py ROOT STATE SECONDS RECORD...       ROOT is the repository. STATE keeps what is done, so the same command goes on after a stop. Quick records first
"""
import pickle
import sys
import time
from collections import defaultdict, deque
from pathlib import Path

root, state = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(root))
text = (root / "checkers/chip/model.py").read_text().replace("from .words", "from checkers.chip.words")


def patch(a, b, times=1):
    global text
    assert text.count(a) == times, (text.count(a), a)
    text = text.replace(a, b)


patch("a=address + n & 255, v=value: self.set", "a=self.at(('address of settings',), address + n & 255), v=value: self.set")
patch("a=address + n // 8 & 255", "a=self.at(('address of operation 1',), address + n // 8 & 255)")
patch("place = address + (n - 1) // 8 & 255", "place = self.at(('address of operation 7',), address + (n - 1) // 8 & 255)")
patch("operation, number = whole[0] >> 4, whole[0] & 3", "first = self.at(('command',), whole[0]); operation, number = first >> 4, first & 3")
patch("sheet.program[address + clock - start - WORD_0 & 255]", "sheet.program[self.at(('address in a pass', sheet.number), address + clock - start - WORD_0 & 255)]")
patch("step(sheet.program[entry[1] + n & 255])", "step(self.at(('word', sheet.number), sheet.program[self.at(('address in a pass', sheet.number), entry[1] + n & 255)]))")
patch('        new = execute(state, value)\n', "        value = self.at(('word', sheet.number), value)\n        new = execute(state, value)\n")
patch("        self.asked += 1\n", "        self.asked += 1\n        what = what if not what.endswith('read back') else 'a byte of the program'\n        seen = self.at(('answer', what), seen)\n")
patch("append([clock, None, None, new])", "append([clock, None, None, self.at(('sampled pins', sheet.number), new)])")
patch("edges = new & ~old, old & ~new", "edges = self.at(('rising edges',), new & ~old), self.at(('falling edges',), old & ~new)")
patch("sheet.next_tick - self.clock <= sheet.settings[5]", "self.at(('distance and window', sheet.number), sheet.next_tick - self.clock) <= sheet.settings[5]")
patch("        return self.pair(1, 2) + 1 + more", "        return self.at(('period and carry', self.number), self.pair(1, 2) + more) + 1")
patch("more, self.fractions = self.fractions >> 8, self.fractions & 255", "more, self.fractions = self.fractions >> 8, self.at(('sum of fractions', self.number), self.fractions & 255)")
patch("state[NEIGHBOUR] = self.neighbours[sheet.settings[12] & 3] if sheet.settings[12] & 3 < SHEETS else 0",
      "state[NEIGHBOUR] = self.at(('neighbour', sheet.number), self.neighbours[sheet.settings[12] & 3] if sheet.settings[12] & 3 < SHEETS else 0)")
patch("show = self.uo, self.enable, self.level & self.enable", "show = self.at(('uo',), self.uo), self.at(('enables',), self.enable), self.at(('levels',), self.level) & self.enable")
space = {"__name__": "model"}
exec(compile(text, "model", "exec"), space)
Base, settled = space["Chip"], space["settled"]
MEANING = {0: 63, 7: 31, 9: 63, 10: 7, 11: 7, 12: 7, 16: 0x33}            # bits of a setting that SPEC.md gives a meaning, with two sheets
WIDTH = {"word": 64, "sampled pins": 13, "rising edges": 13, "falling edges": 13, "distance and window": 17, "period and carry": 17, "uo": 6}


class Found(Exception):
    pass


class Link(deque):
    def __init__(self, chip, name):
        super().__init__()
        self.chip, self.name, self.count = chip, name, 0

    def append(self, value):
        value = self.chip.at(("place in link", *self.name, self.count % 16), self.chip.at(("link", *self.name), value))
        self.count += 1
        super().append(value)

    def clear(self):
        self.count = 0
        super().clear()


class Chip(Base):
    reference = None

    def __init__(self, programs, fault=None):
        super().__init__(programs)
        self.key, self.one, self.stuck = fault or (None, 0, 0)
        self.ones, self.zeros = defaultdict(int), defaultdict(int)
        for sheet in self.sheets:
            sheet.at = self.at
            sheet.into, sheet.out = Link(self, ("in", sheet.number)), Link(self, ("out", sheet.number))
            for address in (*range(1, 11), 12, 13):
                sheet.settings[address] = self.at(("setting", address, sheet.number), 0)

    def at(self, key, value):
        if self.reference is None:
            self.ones[key] |= value
            self.zeros[key] |= ~value
        elif key == self.key:
            return value | self.one if self.stuck else value & ~self.one
        return value

    def set(self, sheet, address, value):
        super().set(sheet, address, self.at(("setting", address, sheet.number if sheet and address != 16 else "chip"), value) if address in (*range(14), 16) else value)

    def compare(self, transfer, what, seen, *need):
        super().compare(transfer, what, seen, *need)
        if self.wrong and self.reference:
            raise Found

    def note(self):
        before = len(self.shown)
        super().note()
        if self.reference and len(self.shown) > max(1, before):         # as in the test: the changes are compared, not the levels at the start
            right = self.reference[0]
            if len(self.shown) > len(right) or self.shown[-1] != right[len(self.shown) - 1]:
                raise Found


def found(record, fault):
    programs, transfers, inputs, end, begin, *_ = record
    chip = Chip(programs, fault)
    try:
        chip.run(transfers, inputs, end, begin)
    except Found:
        return True
    except (IndexError, TypeError, KeyError):           # a state that the model does not have, such as a sheet that is not there. That finds nothing
        stopped.add(fault)
        return False
    seen, need = settled(chip.lines[1:], Chip.reference[1][1:])         # the interrupt line may differ by three clocks, as in the test
    return len(chip.shown) != len(Chip.reference[0]) or seen != need


def every():
    out = []
    keys = [("setting", a, s) for a in (*range(14),) for s in (0, 1)] + [("setting", 16, "chip")]
    keys += [("address of settings",), ("address of operation 1",), ("address of operation 7",), ("command",), ("rising edges",), ("falling edges",)]
    keys += [(name, s) for name in ("address in a pass", "word", "sampled pins", "distance and window", "period and carry", "sum of fractions", "neighbour")
             for s in (0, 1)]
    keys += [("answer", w) for w in ("the late flags are", "the links out with data are", "bytes in link in", "bytes in link out", "operand A",
                                     "a byte of link out", "a byte of the program")]
    keys += [("uo",), ("enables",), ("levels",)] + [("link", side, s) for side in ("in", "out") for s in (0, 1)]
    for key in keys:
        width = 4 if key[0] == "answer" and (key[1].startswith("the l") or "bytes" in key[1]) else WIDTH.get(key[0], 8)
        meaning = MEANING.get(key[1], 255) if key[0] == "setting" else (1 << width) - 1
        out += [(key, 1 << n, v) for n in range(width) if meaning >> n & 1 for v in (0, 1)]
    out += [(("place in link", side, s, k), 1 << k % 8, v) for side in ("in", "out") for s in (0, 1) for k in range(16) for v in (0, 1)]
    return out


left, done, moved, stopped = pickle.loads(state.read_bytes()) if state.exists() else (every(), {}, set(), set())
stop = time.time() + float(sys.argv[3])
print(f"{len(left)} faults left", flush=True)
for name in sys.argv[4:]:
    path = Path(name)
    began = time.time()
    record = pickle.loads(path.read_bytes())
    Chip.reference = None
    right = Chip(record[0])
    right.run(record[1], record[2], record[3], record[4])
    assert not right.wrong, right.wrong[:2]
    Chip.reference = right.shown, right.lines
    alone, before = time.time() - began, len(left)
    acts = [f for f in left if (right.zeros if f[2] else right.ones)[f[0]] & f[1]]
    moved |= set(acts)
    gone, tried, cut = set(), done.setdefault(path.name, set()), False          # `tried`: what this record did not find, also in an earlier job
    for fault in acts:
        if fault not in tried:
            cut = time.time() > stop
            if cut:
                break
            (gone if found(record, fault) else tried).add(fault)
    left = [f for f in left if f not in gone]
    state.write_bytes(pickle.dumps((left, done, moved, stopped)))
    print(f"{path.name}: {record[3] - record[4]:.0f} clocks, once {alone:.1f} s, {len(acts)} of {before} act, {len(gone)} found, {len(left)} left, "
          f"{time.time() - began:.0f} s{', CUT' if cut else ''}", flush=True)
    if cut:
        break
else:
    print("finished")
    names = {}
    for key, one, v in left:
        why = "stops the model" if (key, one, v) in stopped else "gets through" if (key, one, v) in moved else f"never {1 - v} in any test"
        names.setdefault((key, v, why), []).append(one.bit_length() - 1)
    for (key, v, why), bits in names.items():
        print(f"{' '.join(map(str, key))}, bits {bits} stuck at {v}: {why}")
