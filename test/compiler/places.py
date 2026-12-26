"""Does the scheduler cope with a sheet that has few places left for values on the way, and is what it makes right?

    python test/compiler/places.py [SECONDS]

A sheet has 183 bits for the registers of a design and for every value that one word makes and a later one reads. schedule() in origami/compile.py has two orders.
The first goes for the longest way through the logic, and drowns in half finished values if there are few places. The second finishes one result after the other, and
if all places are taken it gives up a value and computes it again later.

First it schedules invented programs with 5 to 15 places, runs the words with symbols in place of bits, and compares what each bit holds in the end with what the
operations say. No Yosys is needed for this. Three faults planted in schedule() must be noticed. Then crowded.v, a design with 172 bits of registers, is compiled and proved. With the first order alone there must be no program for it.
"""
import os
import random
import sys
import time
from types import ModuleType, SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from origami import compile as compiler                                               # noqa: E402
from origami.build import build                                                       # noqa: E402
from origami.compile import Op, schedule                                              # noqa: E402

TABLE, BYTE = 64, 320                           # the first bit that tables change, and the first that byte operations change


def invented(rng):
    """Tables that need each other, results in bits, and byte operations with a guard, which has to be in a flag."""
    results, ops, pool = rng.choice((6, 12, 16)), [], []
    old = lambda: (('s', BYTE + rng.randrange(8 * results) if rng.random() < 0.3 else TABLE + rng.randrange(24)), 0)
    value = lambda: (('o', rng.choice(pool)), 0)
    for _ in range(rng.choice((4, 10)) + 3 * results):
        ops.append(Op('lut', ('temp',), ins=[value() if pool and rng.random() < 0.5 else old() for _ in range(3)], tt=rng.randrange(256))); pool.append(ops[-1])
    for k in range(results): ops.append(Op('lut', ('bit', TABLE + k), ins=[value(), value(), old()], tt=rng.randrange(256), writes={TABLE + k}, note='q'))
    for k in range(results // rng.choice((1, 2))):
        flag = Op('lut', ('flag',), ins=[value(), old()], tt=rng.randrange(16)); ops.append(flag); before = None
        for wrong in range(rng.choice((1, 2))):
            source = rng.randrange(12, 20)
            o = Op('byte', ('byte', BYTE // 8 + k), guard=(('o', flag), wrong), fields={'op': 'mov', 'B': source}, writes={BYTE + 8 * k + i for i in range(8)}, reads={8 * source + i for i in range(8)})
            o.deps = [(before, 1)] if before else []; before = o; ops.append(o)
    used, todo = set(), [o for o in ops if o.dest[0] in ('bit', 'byte')]
    while todo:
        o = todo.pop()
        if o.id not in used: used.add(o.id); todo += [v[1] for v in o.values() if v[0] == 'o']
    ops = [o for o in ops if o.id in used]
    for o in ops: o.reads |= {v[1] for v in o.values() if v[0] == 's'}; o.deps += [(v[1], 1) for v in o.values() if v[0] == 'o']
    pools = [(list(range(1, 1 + rng.choice((1, 2, 3, 7)))), list(range(200, 200 + rng.choice((4, 5, 6, 8)))), [])]
    return SimpleNamespace(ops=ops, p=SimpleNamespace(out={}, after=False, loose=set()), port_ops=[], after_commit=[], push=None, pools=pools)


def table(tt, ins): return ins[0] if len(ins) == 1 and tt == 0b10 else (tt, *ins)        # a copy of a value is the value


def moved(o, guard, get):
    """What a byte operation leaves in its eight bits."""
    to, source = 8 * o.dest[1], 8 * o.fields['B']
    return {to + i: ('if', o.guard[1], guard, get(source + i), get(to + i)) for i in range(8)}


def meant(prog):
    """{bit: what it has to hold in the end}"""
    memo, now = {}, {}

    def of(v):
        if v[0] == 's': return 'old', v[1]
        o = v[1]
        if o.id not in memo: memo[o.id] = table(o.tt, [of(x) for x, _ in o.ins])
        return memo[o.id]
    out = {o.dest[1]: of(('o', o)) for o in prog.ops if o.dest[0] == 'bit'}
    for o in prog.ops:
        if o.kind == 'byte': now.update(moved(o, of(o.guard[0]), lambda a: now.get(a, ('old', a))))
    return {**out, **now}


def run(s):
    """The words of the schedule s, one after the other. All that a word reads is from before it."""
    m = {}
    get = lambda a: m.get(a, ('old', a))
    at = lambda v: v[1] if v[0] == 's' else s.loc[v[1].id] if v[1].id in s.loc else v[1].dest[1]
    for w in s.words:
        new = {}
        for o in w.values():
            if o.kind == 'byte': new.update(moved(o, get(at(o.guard[0])), get))
            else: new[at(('o', o))] = table(o.tt, [get(at(v)) for v, _ in o.ins])
        m.update(new)
    return m


PLANTED = [('a value is computed again from a bit that has changed', ' or o.reads & written or depth', ' or depth'),
           ('a bit is changed although a value that is computed again still needs it', "        for a in n.reads: readers.setdefault(a, set()).add(n.id)\n", ''),
           ('a place is given away while the second reader of its value still waits', "        for i in list(loc):\n            if not left_users.get(i) and", "        for i in list(loc):\n            if len(left_users.get(i, ())) < 2 and")]


def notices(old, new):
    """Does the comparison see this change in compile.py? Returns the number of schedules that it took."""
    text = open(compiler.__file__).read(); assert text.count(old) == 1, old
    changed = ModuleType('origami.changed'); changed.__package__ = 'origami'; changed.__file__ = compiler.__file__
    exec(compile(text.replace(old, new), compiler.__file__, 'exec'), changed.__dict__); tried = 0
    for k in range(400):
        prog = invented(random.Random(k)); want = meant(prog)
        for seed in range(3):
            try: s = changed.schedule(prog, random.Random(seed), None, limit=300, deep=True)
            except (KeyError, ValueError): continue                     # it may also stumble over its own fault, and that does not count
            tried += bool(s)
            if s and any(x != run(s).get(a, ('old', a)) for a, x in want.items()): return tried
    return 0


def main():
    end, programs, found, right, repeats, wrong = time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 90), 0, {False: 0, True: 0}, 0, 0, 0
    while time.time() < end and not wrong:
        prog = invented(random.Random(programs)); want = meant(prog); programs += 1
        for deep in (False, True):
            made = [s for s in (schedule(prog, random.Random(k), None, limit=300, deep=deep) for k in range(6)) if s]
            found[deep] += bool(made)
            for s in made:
                m = run(s); bad = [a for a, x in want.items() if m.get(a, ('old', a)) != x]
                right += not bad; wrong += bool(bad); repeats += any(o.note == 'again' for w in s.words for o in w.values())
                if bad: print(f'WRONG program {programs - 1}, {"one result after the other" if deep else "the longest way first"}: bits {bad[:5]}')
    ok = not wrong and found[True] > found[False] and repeats > 0
    print(f'{"ok   " if ok else "WRONG"} {programs} invented programs: a schedule for {found[False]} with the first order and for {found[True]} with the second. {right} schedules right, {wrong} wrong, {repeats} compute a value again', flush=True)
    wrong += not ok
    for what, old, new in PLANTED:
        n = notices(old, new); wrong += not n
        print(f'{"ok   " if n else "WRONG"} planted, {what}: ' + (f'rejected after {n} schedules' if n else 'accepted'), flush=True)
    both = compiler.deep
    for what, order, wanted in (('the first order alone', lambda j, r: False, False), ('both orders', both, True)):
        compiler.deep = order
        try: r, _, proof = build([os.path.join(HERE, 'crowded.v')], 'crowded', do_prove=wanted, shrinks=1, tries=20, log=lambda *_: None); got, text = True, f'{r.n} words' + ', proved' * bool(wanted and proof['proved'])
        except Exception as e: got, text = False, f'{type(e).__name__}: {str(e)[-200:]}'
        ok = got == wanted and (not wanted or proof['proved']); wrong += not ok
        print(f'{"ok   " if ok else "WRONG"} crowded, {what}: {text}', flush=True)
    return wrong


if __name__ == '__main__': sys.exit(1 if main() else 0)
