"""The order of the scheduler: old, new, or both in turn. python deep_run.py NAME SHEETS"""
import concurrent.futures as cf, os, sys, time
ROOT = os.getcwd(); sys.path[:0] = [ROOT, ROOT + '/programs']
import build as B
import origami.compile as C, origami.split as Sp
from origami.compile import Problem, compile_design
from origami.split import compile_split
from origami.front import Design
name, sheets = sys.argv[1], int(sys.argv[2])
c = B.cores()[name]; top, files = B.sources(c); o = {x: y for x, y in B.options(c, {}).items() if x != 'virtual_clock_hz'}
MODES = {'old': lambda j, r: False, 'new': lambda j, r: True, 'mix': lambda j, r: j % 2 == 1}
def one(way):
    mode, seed, abc = way; C.deep = MODES[mode]; t = time.time()
    try:
        p = Problem(Design(files, top, c['parameters']), None, **o)
        r = (compile_split if sheets == 2 else compile_design)(p, seed, 60, abc=abc); C.check(r) if sheets == 1 else Sp.check_split(r); n = f'{r.n} words {tuple(r.counts)}'
    except Exception as e: n = f'{type(e).__name__} ' + str(e)[-100:]
    return way, n, round(time.time() - t)
if __name__ == '__main__':
    ways = [(m, s, a) for s in (1, 2) for a in (False, True) for m in MODES]
    with cf.ProcessPoolExecutor() as pool:
        for f in cf.as_completed([pool.submit(one, w) for w in ways]):
            (m, s, a), n, t = f.result(); print(f'WAY {name} sheets {sheets} {m} seed {s} abc {a}: {n}, {t} s', flush=True)
