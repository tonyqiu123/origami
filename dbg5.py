"""Which dead end does the scheduler run into, and what waits for what there? python dbg.py NAME"""
import collections, os, sys
ROOT = os.getcwd(); sys.path[:0] = [ROOT, ROOT + '/programs']
f = ROOT + '/origami/compile.py'; s = open(f).read()
def put(old, new):
    global s
    assert s.count(old) == 1, (s.count(old), old); s = s.replace(old, new)
put("                        if not c: return None\n", "                        if not c: STUCK('ring', prog, t, todo, wait, soon, blocked, over, readers, pools, loc, left_users, by_id, late, commit, deep); return None\n")
put("            elif idle > 8 and not (commit is not None and t <= commit): return None\n", "            elif idle > 8 and not (commit is not None and t <= commit): STUCK('idle', prog, t, todo, wait, soon, blocked, over, readers, pools, loc, left_users, by_id, late, commit, deep); return None\n")
put("        if t > limit: return None\n", "        if t > limit: STUCK('long', prog, t, todo, wait, soon, blocked, over, readers, pools, loc, left_users, by_id, late, commit, deep); return None\n")
put("time[o.id] > (commit if commit is not None else 999) for o in w.values()): return None\n", "time[o.id] > (commit if commit is not None else 999) for o in w.values()): STUCK('port', prog, t, todo, wait, soon, blocked, over, readers, pools, loc, left_users, by_id, late, commit, deep); return None\n")
s += '''
import collections as _c
WHY, SHOWN = _c.Counter(), _c.Counter()
def tell(o):
    f = ' '.join(f'{k}={v}' for k, v in (o.fields or {}).items()) if getattr(o, 'fields', None) else ''
    return f"#{o.id} s{o.sheet} {o.kind} {o.note or ''} -> {o.dest} {f}"[:150]
def STUCK(why, prog, t, todo, wait, soon, blocked, over, readers, pools, loc, left_users, by_id, late, commit, w):
    why = why + (' DEEP' if w else ' old'); WHY[why] += 1
    if not w: return
    if SHOWN[why] >= 3: return
    SHOWN[why] += 1
    print(f'STUCK {why} in word {t}, commit {commit}, {len(todo)} of {len(prog.ops)} left, places flags {[len(p[0]) for p in pools]} bits {[len(p[1]) for p in pools]} shown {[len(p[2]) for p in pools]}, live values {len(loc)}')
    for i, a in loc.items():
        us = [u for u in left_users.get(i, ())]
        if us: print('   holds', a, tell(by_id[i]) if i in by_id else i, 'for', [(u, 'waits for ' + str(wait[u]) if wait[u] else 'BLOCKED' if u in todo and blocked(todo[u]) else 'ready') for u in us][:6])
    for o in list(todo.values())[:45]:
        b = sorted({x for a in over[o.id] for x in readers[a]} - {o.id, o.tied.id if o.tied else 0})
        print('   todo', tell(o), 'waits', [d.id for d, _ in o.deps if d.id in todo][:8], 'old content read by', b[:8])
'''
open(f, 'w').write(s)
import time
import origami.compile as C
from origami.build import build
text = open('test/compiler/crowded.v').read()
def one(a):
    bits, n, terms, old = a; f = f'build/crowd_{bits}_{n}_{terms}.v'
    s = text.replace('reg [167:0] past', f'reg [{bits - 1}:0] past').replace('past[159:0]', f'past[{bits - 9}:0]').replace('% 168', f'% {bits}').replace('past[167:160]', f'past[{bits - 1}:{bits - 8}]')
    s = s.replace('reg [3:0] n', f'reg [{n - 1}:0] n').replace('% 4]', f'% {n}]').replace('[13:0] pick', f'[{terms - 1}:0] pick').replace('j < 14', f'j < {terms}')
    os.makedirs('build', exist_ok=True); open(f, 'w').write(s)
    if old: C.deep = lambda j, r: False
    t = time.time()
    try: r, _, p = build([f], 'crowded', do_prove=not old, shrinks=1, tries=20, log=lambda *_: None); x = f'{r.n} words'
    except Exception as e: x = f'{type(e).__name__} {str(e)[-110:]}'
    return a, x, round(time.time() - t)

for a in ((168, 8, 18, False), (176, 3, 12, False)):
    print('CASE', a, one(a)); print('WHY', dict(C.WHY)); C.WHY.clear(); C.SHOWN.clear()
