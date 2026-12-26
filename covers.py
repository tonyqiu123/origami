"""spireg_opensatellite and shift_or_sample with the compiler of cea8ded and with the one here."""
import subprocess, sys
code = """
import sys; sys.path[:0] = ['.', 'programs']
import build as B, origami.compile as C
from origami.front import Design
from origami.build import build
for abc in (False, True):
    try: r, _, p = build(['test/compiler/clocks.v'], 'shift_or_sample', shrinks=0, tries=10, abc=abc, log=lambda *_: None); print('shift_or_sample', abc, r.n, p['proved'])
    except Exception as e: print('shift_or_sample', abc, type(e).__name__, str(e)[-150:])
c = B.cores()['spireg_opensatellite']; top, files = B.sources(c); o = {x: y for x, y in B.options(c, {}).items() if x != 'virtual_clock_hz'}
for abc in (False, True):
    try: r = C.compile_design(C.Problem(Design(files, top, c['parameters']), None, **o), 1, 60, abc=abc); C.check(r); print('spireg', abc, r.n, 'ok')
    except Exception as e: print('spireg', abc, type(e).__name__, str(e)[-150:])
"""
def go(what):
    p = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True); print('##', what, '\n' + p.stdout, p.stderr[-300:], flush=True)
go('now')
new = open('origami/compile.py').read(); a = "(op == 'ldi' or op == 'mov' and par != self.name)"; assert new.count(a) == 1
open('origami/compile.py', 'w').write(new.replace(a, "op in ('ldi', 'mov')")); go('before')
