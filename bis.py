"""Which commit broke spireg_opensatellite? One sheet, seed 1, for each version of origami/."""
import os, subprocess, sys
for sha in sys.argv[1:]:
    subprocess.run(['git', 'checkout', '-q', sha, '--', 'origami'], check=True)
    code = """
import sys; sys.path[:0] = ['.', 'programs']
import build as B, origami.compile as C
from origami.front import Design
c = B.cores()['spireg_opensatellite']; top, files = B.sources(c); o = {x: y for x, y in B.options(c, {}).items() if x != 'virtual_clock_hz'}
for abc in (False, True):
    try:
        r = C.compile_design(C.Problem(Design(files, top, c['parameters']), None, **o), 1, 60, abc=abc); C.check(r); print(abc, r.n, 'ok')
    except Exception as e: print(abc, type(e).__name__, str(e)[-150:])
"""
    p = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True); print(sha, p.stdout.strip().replace(chr(10), ' | '), p.stderr[-300:], flush=True)
