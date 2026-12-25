"""Which settings does the test `settings_alone` keep apart? Replays its record in the model of the chip, where the write of one setting also changes
another one. A change that gives the same pins, answers and interrupts as the right model gets through the test, and is printed.

    cross.py ROOT RECORD [SETTING,...]          ROOT is the repository. The settings whose write has the effect, without them all of 1 to 16 and 0
"""
import pickle
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from checkers.chip.model import Chip, settled

programs, transfers, inputs, end, begin, shown, lines = pickle.loads(Path(sys.argv[2]).read_bytes())


class Found(Exception):
    pass


class Faulty(Chip):
    """After the write of setting `cause` on a sheet the setting `victim` of the same or the other sheet is `how`(its value, the value written)."""
    reference = None

    def __init__(self, cause=None, victim=None, how=None, across=False):
        super().__init__(programs)
        self.fault = cause, victim, how, across

    def set(self, sheet, address, value):
        super().set(sheet, address, value)
        cause, victim, how, across = self.fault
        if address == cause and (sheet or cause == 16):
            for number in ((0, 1) if sheet is None else (1 - sheet.number if across else sheet.number,)):
                target = self.sheets[number]
                new = how(target.settings[victim], value) & 255
                if new != target.settings[victim]:
                    self.changed = True
                    super().set(target, victim, new)

    def compare(self, transfer, what, seen, *need):
        super().compare(transfer, what, seen, *need)
        if self.wrong:
            raise Found

    def note(self):
        before = len(self.shown)
        super().note()
        if self.reference and len(self.shown) > max(1, before):         # as in the test: the changes are compared, not the levels at the start
            right = self.reference[0]
            if len(self.shown) > len(right) or self.shown[-1] != right[len(self.shown) - 1]:
                raise Found


def lives(**fault):
    chip = Faulty(**fault)
    chip.changed = False
    try:
        chip.run(transfers, inputs, end, begin)
    except Found:
        return None
    except IndexError:                      # a state that the model does not have, such as a sheet that is not there. That finds nothing
        return "stops the model"
    seen, need = settled(chip.lines[1:], Faulty.reference[1][1:])       # the interrupt line may differ by three clocks, as in the test
    if len(chip.shown) != len(Faulty.reference[0]) or seen != need:
        return None
    return "gets through" if chip.changed else "never changed anything"


right = Chip(programs)
right.run(transfers, inputs, end, begin)
assert not right.wrong
Faulty.reference = right.shown, right.lines
assert lives(cause=None, victim=None, how=None) == "never changed anything"

NAMES = [*range(1, 11), 12, 13]
USED = {2: 1, 13: 1, 7: 31, 9: 63, 10: 5, 12: 5}            # the bits of a victim that the test gives a meaning. Only the sheets that are there
tried = missed = 0
causes = [int(n) for n in sys.argv[3].split(",")] if len(sys.argv) > 3 else [*NAMES, 0, 11, 14, 15, 16]
for cause in causes:
    for across in (False, True):
        for victim in NAMES:
            if cause == victim and not across:
                continue
            bits = [1 << n for n in range(8) if USED.get(victim, 255) >> n & 1]
            hows = [("cleared", lambda old, new: 0), ("copied", lambda old, new, m=USED.get(victim, 255): new & m)]
            one = bits[(cause + victim) % len(bits)]
            hows += [(f"bits {one:#x} turned", lambda old, new, b=one: old ^ b)]
            for name, how in hows:
                tried += 1
                result = lives(cause=cause, victim=victim, how=how, across=across)
                if result:
                    missed += 1
                    print(f"setting {cause} -> {victim}{' of the other sheet' if across else ''}, {name}: {result}", flush=True)
print(f"{tried} tried, {missed} not found", flush=True)
