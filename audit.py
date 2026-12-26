"""Follows every value through the words of each schedule and prints the first read that finds something else. python audit.py NAME [SHEETS]"""
import collections, os, sys
ROOT = os.getcwd(); sys.path[:0] = [ROOT, ROOT + '/programs']
import build as B
import origami.compile as C, origami.split as Sp
from origami.compile import Problem, compile_design
from origami.split import compile_split
from origami.front import Design
names, count, shown = {}, collections.Counter(), collections.Counter()
def intern(k): return names.setdefault(k, len(names))
def table(tt, ins): return ins[0] if len(ins) == 1 and tt == 0b10 else intern((tt, *ins))
def tell(o): return f"#{o.id} s{o.sheet} {o.kind} {o.note!r} -> {o.dest} {dict(o.fields)} reads {sorted(o.reads)[:9]} writes {sorted(o.writes)[:9]} ins {[(v[0], v[1] if v[0] == 's' else v[1].id) for v, _ in o.ins]}"
def audit(prog, s, deep):
    memo = {}
    def of(o, v):
        if v[0] == 's': return intern(('old', v[1]) if v[1] in o.reads else ('free', v[1]))
        x = v[1]
        if x.id not in memo: memo[x.id] = intern(('flag', x.id)) if x.kind == 'byte' else table(x.tt, [of(x, y) for y, _ in x.ins])
        return memo[x.id]
    at = lambda v: v[1] if v[0] == 's' else s.loc[v[1].id] if v[1].id in s.loc else v[1].dest[1]
    now, last = {}, {}
    count['schedules deep' if deep else 'schedules old'] += 1
    for t, w in enumerate(s.words):
        new = {}
        for o in w.values():
            got = []
            for v in o.values():
                a = at(v)
                if v[0] == 's' and v[1] not in o.reads: got.append(intern(('free', a))); continue
                have, want = now.get(a, intern(('old', a))), of(o, v); got.append(have)
                if have != want:
                    count['WRONG'] += 1; kind = (o.kind, o.note, v[0], v[0] == 'o' and (v[1].note, v[1].dest[0]))
                    shown[kind] += 1
                    if shown[kind] <= 2:
                        print(f'BAD deep {deep} word {t}: {tell(o)}\n    reads place {a} for', v[0], v[1] if v[0] == 's' else tell(v[1]), '\n    last written by', last.get(a) and (last[a][0], tell(last[a][1])), 'again', sum(x.note == 'again' for z in s.words for x in z.values()), 'commit', s.commit)
                    return
            for a in o.reads:
                if o.kind == 'byte' and now.get(a, intern(('old', a))) != intern(('old', a)):
                    count['WRONG byte'] += 1; shown['byte'] += 1
                    if shown['byte'] <= 2: print(f'BAD BYTE deep {deep} word {t}: {tell(o)} needs the old bit {a}, last written by', last.get(a) and (last[a][0], tell(last[a][1])))
                    return
            if o.kind == 'lut': new[at(('o', o))] = table(o.tt, got[:len(o.ins)]); last[at(('o', o))] = t, o
            elif o.dest[0] == 'flag': new[at(('o', o))] = intern(('flag', o.id)); last[at(('o', o))] = t, o
            else:
                for a in o.writes: new[a] = intern(('byte', o.id, a)); last[a] = t, o
        now.update(new)
true = C.schedule
def schedule(prog, rng, commit, limit=250, noise=1.5, deep=False):
    s = true(prog, rng, commit, limit, noise, deep)
    if s: names.clear(); audit(prog, s, deep)
    return s
C.schedule = Sp.schedule = schedule
if __name__ == '__main__':
    c = B.cores()[sys.argv[1]]; top, files = B.sources(c); o = {x: y for x, y in B.options(c, {}).items() if x != 'virtual_clock_hz'}; two = sys.argv[2:] == ['2']
    for abc in (False, True):
        count.clear()
        try:
            p = Problem(Design(files, top, c['parameters']), None, **o); r = (compile_split if two else compile_design)(p, 1, 60, abc=abc)
            print('GOT', abc, r.n, flush=True); (Sp.check_split if two else C.check)(r); print('CHECKED')
        except Exception as e: print('NONE', type(e).__name__, str(e)[-200:])
        print('COUNT', abc, dict(count), dict(shown), flush=True)
