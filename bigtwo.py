import sys, json, time, builtins, functools
sys.path[:0] = ['.', 'programs']
print = functools.partial(builtins.print, flush=True)
import build as B
from origami.compile import Problem, CompileError
from origami.front import Design
from origami.split import compile_split
import origami.compile as C, origami.split as X
T0 = time.time()
C.print = X.print = lambda *a, **k: print(f'{time.time() - T0:6.0f}', *a)
name, k = sys.argv[1:]; k = json.loads(k)
c = B.cores()[name]; top, files = B.sources(c); o = {x: y for x, y in B.options(c, {}).items() if x != 'virtual_clock_hz'}
print(o)
d = Design(files, top, c['parameters'], False)
p = Problem(d, None, **{x: y for x, y in o.items() if x in ('after', 'level')})
print('design', len(p.live), 'flip-flops', time.time() - T0)
try: r = compile_split(p, k.get('seed', 1), 60, verbose=True, abc=k['abc'], page=k.get('page')); print('OK', r.n, r.counts)
except CompileError as e: print('EXC', e)
print('seconds', time.time() - T0)
