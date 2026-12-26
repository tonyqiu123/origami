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
                if v[0] == 's' and v[1] not in o.reads and o.note != 'early': got.append(intern(('free', a))); continue
                have, want = now.get(a, intern(('old', a))), intern(('old', a)) if v[0] == 's' else of(o, v); got.append(have)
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
def bad(r):
    """Runs the check, and if it fails shows how the wrong bit came about."""
    import random, re
    from origami import isa
    try: (Sp.check_split if two else C.check)(r); return True
    except AssertionError as e:
        print('REJECTED', e.args, flush=True)
        if two: return False
        kind, name, j = e.args[0]; p, prog, s = r.p, r.prog, r.s
        for q, a in r.L.addr.items():
            if p.d.name.get(q) == name:
                print('  bit', q, 'at', a, 'inv', r.L.inv[q], 'free', a in r.L.free, 'words', len(s.words), 'commit', s.commit)
                seen = set()
                def show(o, depth):
                    if o.id in seen or depth > 5: return
                    seen.add(o.id); t = [k for k, w in enumerate(s.words) for x in w.values() if x.id == o.id]
                    print('  ' * depth, 'word', t, 'tt', bin(o.tt), 'place', s.loc.get(o.id), tell(o)[:420])
                    for v in o.values():
                        if v[0] == 'o': show(v[1], depth + 1)
                for w in s.words:
                    for o in w.values():
                        if a in o.writes or o.dest == ('bit', a) or s.loc.get(o.id) == a: show(o, 1)
        names.clear(); audit(prog, s, None); print('  audit of it: ', dict(shown), 'again', sum(o.note == 'again' for w in s.words for o in w.values()), flush=True)
        try: values(r, j)
        except Exception:
            import traceback; traceback.print_exc()
        sys.stdout.flush()
        try:
            from origami.prove import prove
            x = prove(r, files, top, c['parameters']); print('PROOF', x['proved'], str(x)[:1500], flush=True)
        except Exception as e: print('PROOF fails', type(e).__name__, str(e)[-3000:], flush=True)
        return False
def values(r, j, n=200, seed=7):
    """What each operation computes for sample j, next to what the source wants."""
    import random
    from origami import isa
    p, prog, s, g = r.p, r.prog, r.s, r.p.g
    v = p.make_samples(random.Random(seed), n); one = lambda l: g.sim(v, [l], n)[0] >> j & 1
    print('  sets', {str(k): x for k, x in p.facts.sets.items()}, 'consts', len(p.facts.const))
    for a, l in ((a, l) for a, l in enumerate(p.assume)): print('  assumption', a, one(l))
    names_ = {}
    for q, a in r.L.addr.items(): names_[a] = p.d.name.get(q)
    try: qa = next(q for q, a in r.L.addr.items() if a == 99)
    except StopIteration: qa = None
    print('  homes now', {u.name: u.home for u in r.units}, 'by the layout', {u.name: sorted({r.L.addr[b] >> 3 for b in u.q if b in r.L.addr}) for u in r.units})
    print('  selected', [u.name for u in getattr(r, 'sel', [])], 'byte operations in the program', sorted({(o.note, o.dest[1]) for o in prog.ops if o.kind == 'byte' and o.dest[0] == 'byte'}))
    for u in r.units + list(getattr(r, 'sel', [])):
        if qa not in u.q: continue
        print('  unit', type(u).__name__, u.name, 'home', u.home, 'live', u.live, 'free', u.free, 'after', u.after, 'now', [one(x) for x in u.cur], 'next', [one(p.d_lit[b]) if b in p.d_lit else None for b in u.q])
        srcs = {**C.port_bytes(p), **{w.name: w.cur for w in r.units}}
        for k, (cond, op, par, patches) in enumerate(u.choices or ()): print('    choice', k, op, par, 'runs', one(cond), 'patches', [(i, one(l)) for i, l in patches], 'result', [one(x) for x in u.result(op, par, srcs)] if op not in ('chain', 'crc') else '')
    old = {r.L.addr[q]: (one(2 * p.q_pi[q]) ^ r.L.inv[q]) for q in r.L.addr}; old.update({a: one(2 * n) for n, a in p.addr_of_pi.items()})
    from origami.compile import unit_padding
    print('  padding', sorted(unit_padding(r)), 'fixed', dict(r.fixed), 'free', sorted(r.L.free)[:60], 'flags', r.L.flags, 'loose', p.loose)
    m = isa.Model()
    for b in range(32): m.m[b] = r.image[b]
    for a, x in old.items(): m.m[a >> 3] = m.m[a >> 3] & ~(1 << (a & 7)) | x << (a & 7)
    for t, w in enumerate(s.words):
        was = [m.m[12] >> i & 1 for i in range(8)]
        for o in w.values():
            if o.kind == 'byte' and o.dest == ('byte', 12):
                x = o.guard and o.guard[0]; a = None if not x else x[1] if x[0] == 's' else s.loc[x[1].id] if x[1].id in s.loc else x[1].dest[1]
                print('   word', t, o.fields, 'guard at', a, '=', m.bit(a) if a is not None else '', 'inverted', o.guard and o.guard[1], 'from word', [k for k, z in enumerate(s.words) for y in z.values() if x and x[0] == 'o' and y.id == x[1].id])
        m.step(r.words[t]); now = [m.m[12] >> i & 1 for i in range(8)]
        if now != was: print('   word', t, was, '->', now, [tell(o)[:200] for o in w.values()])
    for t, w in enumerate(s.words):
        for o in w.values():
            if o.note == 'again': print('   again in word', t, tell(o), 'for words', [k for k, z in enumerate(s.words) for y in z.values() if any(v[0] == 'o' and v[1].id == o.id for v in y.values())])
if __name__ == '__main__':
    c = B.cores()[sys.argv[1]]; top, files = B.sources(c); o = {x: y for x, y in B.options(c, {}).items() if x != 'virtual_clock_hz'}; two = sys.argv[2:] == ['2']
    for abc in (False,):
        count.clear()
        try:
            p = Problem(Design(files, top, c['parameters']), None, **o); r = (compile_split if two else compile_design)(p, int(os.environ.get('SEED', 1)), 60, abc=abc)
            print('GOT', abc, r.n, flush=True); print('CHECKED', bad(r))
        except Exception as e: print('NONE', type(e).__name__, str(e)[-200:])
        print('COUNT', abc, dict(count), dict(shown), flush=True)
