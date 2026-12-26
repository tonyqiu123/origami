"""Which dead end does the scheduler run into, and what waits for what there? python dbg.py NAME"""
import collections, os, sys
ROOT = os.getcwd(); sys.path[:0] = [ROOT, ROOT + '/programs']
f = ROOT + '/origami/compile.py'; s = open(f).read()
def put(old, new):
    global s
    assert s.count(old) == 1, (s.count(old), old); s = s.replace(old, new)
put("                        if not c: return None\n", "                        if not c: STUCK('ring', prog, t, todo, wait, soon, blocked, over, readers, pools, loc, left_users, by_id, late, commit, w); return None\n")
put("            elif idle > 8 and not (commit is not None and t <= commit): return None\n", "            elif idle > 8 and not (commit is not None and t <= commit): STUCK('idle', prog, t, todo, wait, soon, blocked, over, readers, pools, loc, left_users, by_id, late, commit, w); return None\n")
put("        if t > limit: return None\n", "        if t > limit: STUCK('long', prog, t, todo, wait, soon, blocked, over, readers, pools, loc, left_users, by_id, late, commit, None); return None\n")
put("time[o.id] > (commit if commit is not None else 999) for o in w.values()): return None\n", "time[o.id] > (commit if commit is not None else 999) for o in w.values()): STUCK('port', prog, t, todo, wait, soon, blocked, over, readers, pools, loc, left_users, by_id, late, commit, w); return None\n")
s += '''
import collections as _c
WHY, SHOWN = _c.Counter(), _c.Counter()
def tell(o):
    f = ' '.join(f'{k}={v}' for k, v in (o.fields or {}).items()) if getattr(o, 'fields', None) else ''
    return f"#{o.id} s{o.sheet} {o.kind} {o.note or ''} -> {o.dest} {f}"[:150]
def STUCK(why, prog, t, todo, wait, soon, blocked, over, readers, pools, loc, left_users, by_id, late, commit, w):
    WHY[why] += 1
    if SHOWN[why] >= 2: return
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
import build as B
import origami.compile as C
from origami.compile import Problem, compile_design
from origami.front import Design
c = B.cores()[sys.argv[1]]; top, files = B.sources(c); o = {x: y for x, y in B.options(c, {}).items() if x != 'virtual_clock_hz'}
for abc in (False, True):
    C.WHY.clear()
    p = Problem(Design(files, top, c['parameters']), None, **o)
    print('ABC', abc, 'state', len(p.live), 'after', p.after)
    C.LAST = ''
    try: r = compile_design(p, 1, 60, verbose=True, abc=abc); C.check(r); print('GOT', r.n, 'computed again', sum(o.note == 'again' for w in r.s.words for o in w.values()) if hasattr(r, 's') else '')
    except KeyError as e: import traceback; C.LAST = traceback.format_exc()[-900:]; print('CRASH')
    except Exception as e: print('NONE', type(e).__name__, str(e)[-200:])
    if sys.exc_info()[0] or C.LAST: print('TRACE', C.LAST); C.LAST = ''
    print('WHY', dict(C.WHY))
