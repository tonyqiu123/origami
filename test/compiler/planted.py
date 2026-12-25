"""Can the proof fail? Plants faults in a compiled program and asks the proof about each one.

  python test/compiler/planted.py CORE [COUNT]      COUNT random one-bit faults, 24 if not given

First come faults that the proof must reject: a second commit, a commit in the wrong word (in a page that changes a pin), a wrong next page, a page byte that is put right
too late, and a false fact about the core. Then two changes that do no harm, which it must accept. Then random bits of the program words are
flipped. A flipped bit can be harmless (an operand that is not used, a state that cannot happen), so the proof may accept some of them.
Those are run against the core on random states: one difference there means that the proof accepted a wrong program, and the test fails.
For a program on two sheets there are three faults more: one sheet a word longer, only one sheet on a wrong page, and the sheets exchanged.
"""
import collections
import json
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'programs')]
import build as programs                                                        # noqa: E402  programs/build.py
from origami import isa                                                         # noqa: E402
from origami.build import build                                              # noqa: E402
from origami.compile import check                                               # noqa: E402
from origami.prove import prove                                                 # noqa: E402
from origami.split import check_split                                           # noqa: E402


def word(op, y=0, a=0, b=0, flag=isa.ALWAYS):
    w = isa.Word.decode(isa.Word().encode())
    w.op, w.Y, w.A, w.B, w.fl = isa.OP[op], y, a, b, flag
    return w


PINS = {isa.OUT, isa.OE, isa.UO}


def ldi(y, value): return word('ldi', y, value >> 5, value & 31)
def flipped(w, mask): return isa.Word.decode(w.encode() ^ mask)


class Trials:
    def __init__(self, name):
        core = programs.cores()[name]
        settings = programs.options(core, json.load(open(os.path.join(ROOT, 'programs', 'settings.json')))[name]); settings.pop('virtual_clock_hz', None)
        self.top, self.files = programs.sources(core)
        self.keep = os.path.join(ROOT, 'build', 'planted', name)
        self.params = core['parameters']
        self.r = build(self.files, self.top, params=self.params, do_prove=False, **{'abc': False, **settings})[0]
        self.pair = hasattr(self.r, 'sheets')
        self.good = {page: [list(ws) for ws in (part[1] if self.pair else [part[1]])] for page, part in self.r.parts.items()}    # one list for each sheet
        self.wrong = 0

    def put(self, parts):
        self.r.parts = {page: (at, parts[page] if self.pair else parts[page][0], rest) for page, (at, _, rest) in self.r.parts.items()}
        loaded = [[w for page in self.r.parts for w in parts[page][s]] for s in range(1 + self.pair)]
        if self.pair: self.r.sheets = loaded
        else: self.r.words = loaded[0]

    def accepted(self):
        try: prove(self.r, self.files, self.top, self.params, keep=self.keep)
        except RuntimeError as e: return False, re.sub(r'\s+', ' ', str(e)).split(', see ')[0][:90]
        return True, ''

    def same(self):
        try: (check_split if self.pair else check)(self.r)
        except AssertionError: return False
        return True

    def trial(self, what, page, change, expect=None, sheets=None):
        """change: gets the words of one sheet in that page, for each of `sheets`, or of all sheets."""
        parts = {k: [list(ws) for ws in both] for k, both in self.good.items()}
        for s in range(1 + self.pair) if sheets is None else sheets: change(parts[page][s])
        self.put(parts)
        ok, why = self.accepted()
        same = self.same()
        self.put(self.good)
        bad = (expect is not None and ok != expect) or (ok and not same)
        self.wrong += bad
        print(f'{"WRONG  " if bad else "ok     "}{what}: {"accepted" if ok else "rejected"}, random states {"agree" if same else "differ"}{"  | " + why if why else ""}', flush=True)
        return ok, same


def main(name, count):
    t = Trials(name)
    page = max(t.r.parts, key=lambda v: t.r.parts[v][0])     # the last one in memory: words added here do not move another page
    single, after = len(t.good) == 1, t.r.p.after
    commit = next((k for k, w in enumerate(t.good[page][0]) if w.commit), 0)
    other = 9 if commit != 9 else 10
    bit = lambda k, b: lambda ws: ws.__setitem__(k, flipped(ws[k], 1 << b))
    t.trial('unchanged', page, lambda ws: None, True)
    t.trial(f'a second commit in word {other}', page, bit(other, 63), False)
    if after:                                       # pins that are ready may be shown later, but not before they are ready
        # In a state of the core that changes no pin, the last write to the pins writes what was there, and then too early is right. So every page is tried. At
        # least one must be rejected, and none may be accepted if the random states see a wrong pin.
        early = []
        for v, (ws, *_) in t.good.items():
            c = next(k for k, w in enumerate(ws) if w.commit)
            ready = max((k for k, w in enumerate(ws[:c + 1]) if w.d >> 3 in PINS or w.fl != isa.NEVER and w.Y in PINS), default=0)
            if ready: early.append(t.trial(f'page {v}, the commit in word {ready - 1}, before the last write to the pins in word {ready}', v, lambda ws: (bit(ready - 1, 63)(ws), bit(c, 63)(ws)))[0])
        if early and all(early):
            t.wrong += 1
            print('WRONG  a commit before the last write to the pins was accepted in every page', flush=True)
        end = len(t.good[page][0]) - 1
        if commit < end: t.trial(f'the commit in the last word and not in word {commit}', page, lambda ws: (bit(end, 63)(ws), bit(commit, 63)(ws)), True)
    else: t.trial(f'the commit in word {other} and not in word {commit}', page, lambda ws: (bit(other, 63)(ws), bit(commit, 63)(ws)), False)
    t.trial('a wrong next page', page, lambda ws: ws.__setitem__(slice(-1, -1), [ldi(1, 3), isa.Word()]), False)

    def late(ws):                                   # the next page is wrong while it is fetched and right after the last word
        ws[-1:-1] = [ldi(1, 1)]
        end = isa.Word.decode(ws[-1].encode())
        end.tt, end.d = 0, 8
        ws[-1] = end
    t.trial('the page byte put right only in the last word', page, late, False)
    t.trial('two idle words more', page, lambda ws: ws.__setitem__(slice(-1, -1), [isa.Word(), isa.Word()]), True)
    t.trial('the page byte wrong for one word, right in time', page, lambda ws: ws.__setitem__(slice(-1, -1), [ldi(1, 3), ldi(1, 0), isa.Word()]), single)      # a program with pages has more than one right value there

    if t.pair:
        t.trial('one sheet has a word more', page, lambda ws: ws.__setitem__(slice(-1, -1), [isa.Word()]), False, [1])
        a, b = t.good[page]
        t.trial('the sheets exchanged', page, lambda ws: ws.__setitem__(slice(None), b if ws == a else a), False)
        odd = lambda ws: ws.__setitem__(slice(-1, -1), [ldi(1, 3) if ws[:len(b)] == b else isa.Word(), isa.Word()])
        t.trial('the second sheet goes to a wrong page', page, odd, False)

    facts = t.r.p.facts.const
    live = next(b for b in (t.r.addr if t.pair else t.r.L.addr) if b not in facts)
    facts[live] = 0
    ok, why = t.accepted()
    del facts[live]
    t.wrong += ok
    print(f'{"WRONG  " if ok else "ok     "}a false fact, a live flip-flop said to be always 0: {"accepted" if ok else "rejected  | " + why}', flush=True)

    rng, tally = random.Random(5), collections.Counter()
    for _ in range(count):
        page = rng.choice(list(t.good)); s = rng.randrange(len(t.good[page])); k = rng.randrange(len(t.good[page][s])); b = rng.randrange(64)
        old = t.good[page][s][k]
        ok, same = t.trial(f'{f"sheet {s} " * t.pair}page {page} word {k} bit {b}, "{old.text()}" to "{flipped(old, 1 << b).text()}"', page, bit(k, b), None, [s])
        tally['rejected' if not ok else 'accepted, harmless on random states' if same else 'ACCEPTED BUT WRONG'] += 1
    print(f'{name}: {count} random one-bit faults: {dict(tally)}. {t.wrong} wrong verdicts.')
    return t.wrong


if __name__ == '__main__':
    sys.exit(1 if main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 24) else 0)
