import sys, traceback, json, os
sys.path[:0] = ['.', 'programs']
import build as B
from origami.build import build
name, *configs = sys.argv[1:]
c = B.cores()[name]; top, files = B.sources(c); o = {x: y for x, y in B.options(c, {}).items() if x != 'virtual_clock_hz'}
for k in configs:
    try: r = build(files, top, do_prove=False, log=lambda *_: None, params=c['parameters'], **{**o, **json.loads(k)})[0]; print('OK', k, r.n)
    except Exception as e: print('EXC', k, type(e).__name__, str(e)[-100:]); print(traceback.format_exc()[-2600:])
