"""python -m origami build --top NAME file.v ... [-P NAME=VALUE] [--fix PORT=VALUE] [--prove] [-o program.json]"""
import argparse
import hashlib
import json
import os
import sys
import time

from . import isa
from .compile import Problem, check, compile_design, unit_padding
from .front import Design
from .place import ports


def as_dict(r, d, files, params, fixed, proof, clock_pin=None):
    own = [0, 0]
    for a, l in r.p.out.items():
        if 232 <= a < 240 and l != 0: own[0] |= 1 << (a - 232)
        if 240 <= a < 246 and l != 0: own[1] |= 1 << (a - 240)
    return {
        'name': d.top, 'words': [f'{w.encode():016x}' for w in r.words], 'image': r.image, 'commit': r.s.commit, 'longest_pass': r.n,
        'pages': None if len(r.parts) == 1 else {'register': r.reg, 'address_of_value': {v: at for v, (at, _, _) in r.parts.items()}},
        'own': {'uio': own[0], 'uo': own[1]}, 'slots': {'table': r.counts[0], 'byte': r.counts[1]},
        'held': sorted(set(r.fixed) | set(unit_padding(r))),      # state bits that must keep their starting value
        'registers': {n: [[r.L.addr[b], r.L.inv[b]] if b in r.L.addr else r.p.facts.const.get(b) for b in bits] for n, bits in d.regs.items()},
        'source': {os.path.basename(f): hashlib.sha256(open(f, 'rb').read()).hexdigest() for f in files},
        'parameters': params, 'fixed_inputs': fixed, **({'clock_pin': clock_pin} if clock_pin else {}), 'proof': proof}


def build(files, top, params=None, fixed=None, do_prove=True, tries=60, seed=1, page=None, abc=None, shrinks=2, log=print, clock_pin=None, **kw):
    """abc: map tables with ABC (True) or with aig.py alone (False). None tries both and keeps the shorter program: neither is always better.
    clock_pin: 'ui_in[k]' if the port clk of the design is a pin, for example TCK. The virtual clock then only looks at it."""
    t = time.time()
    best = None
    if clock_pin: kw = {**ports(None, clock_pin), **kw}
    for a in ((False, True) if abc is None else (abc,)):
        d = Design(files, top, params, bool(clock_pin))
        p = Problem(d, fixed, **kw)
        r = compile_design(p, seed=seed, tries=tries, page=page, abc=a, shrinks=shrinks)
        if abc is None: log(f'{top}: {r.n} words a pass {"with" if a else "without"} ABC')
        if best is None or (r.n, len(r.words)) < (best[0].n, len(best[0].words)): best = r, d, p
    r, d, p = best
    check(r)
    log(f'{top}: {r.n} words a pass, {len(r.words)} in all, {r.counts[0]} table and {r.counts[1]} byte operations, {len(p.live)} flip-flops, {time.time() - t:.0f} s')
    proof = None
    if do_prove:
        from .prove import prove
        proof = prove(r, files, top, params, keep=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'build', 'proof', top))
        log(f'{top}: proved equal to its source, {proof["seconds"]:.0f} s')
    return r, d, proof


def main():
    a = argparse.ArgumentParser(prog='origami')
    sub = a.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('build', help='compile Verilog into a program')
    b.add_argument('files', nargs='+'); b.add_argument('--top', required=True); b.add_argument('-o', '--out')
    b.add_argument('-P', action='append', default=[], metavar='NAME=VALUE'); b.add_argument('--fix', action='append', default=[], metavar='PORT=VALUE')
    b.add_argument('--prove', action='store_true'); b.add_argument('--tries', type=int, default=60); b.add_argument('--seed', type=int, default=1)
    b.add_argument('--page', metavar='REGISTER', help='split the program by the value of this register')
    l = sub.add_parser('list', help='print a program'); l.add_argument('program')
    o = a.parse_args()
    if o.cmd == 'list':
        j = json.load(open(o.program))
        for k, w in enumerate(j['words']): print(f'{k:3} {w}  {isa.Word.decode(int(w, 16)).text()}')
        return
    kv = lambda xs: {k: int(v, 0) for k, v in (x.split('=') for x in xs)}
    r, d, proof = build(o.files, o.top, kv(o.P), kv(o.fix), o.prove, o.tries, o.seed, o.page)
    if o.out: json.dump(as_dict(r, d, o.files, kv(o.P), kv(o.fix), proof), open(o.out, 'w'), indent=1)


if __name__ == '__main__': sys.exit(main())
