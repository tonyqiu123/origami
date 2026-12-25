"""python -m origami build --top NAME file.v ... --clock HZ [--prove] [-o program.json]      Verilog into a program
python -m origami pack program.json[@pin=pin,...] ... -o set.ori                          programs into one file for a board
python -m origami list program.json                                                       print the words
"""
import argparse
import hashlib
import json
import os
import sys
import time

from . import isa
from .compile import CompileError, Problem, check, compile_design, unit_padding
from .front import Design
from .place import ports
from .split import check_split, compile_split

CHIP_HZ = 60e6


def own_masks(p, sheet=0, owner=None):
    """The pins that a sheet must own: those that its design ever drives. owner: {output address: sheet} for a design over two sheets."""
    mine = [a for a, l in p.out.items() if l != 0 and (owner is None or owner[a] == sheet)]
    return {'uio': sum(1 << a - 232 for a in mine if 232 <= a < 240), 'uo': sum(1 << a - 240 for a in mine if 240 <= a < 246)}


def as_dict(r, d, files, params, fixed, proof, clock_pin=None):
    hexed = lambda ws: [f'{w.encode():016x}' for w in ws]
    if hasattr(r, 'sheets'):                    # addresses are 256 * sheet + chip address. The second sheet follows the first
        homes, inv, held = r.addr, r.inv, r.held
        program = {'pages': None if len(r.parts) == 1 else {'register': r.reg, 'address_of_value': {v: at for v, (at, _, _) in r.parts.items()}},
                   'sheets': [{'words': hexed(ws), 'image': im, 'own': own_masks(r.p, s, r.owner)} for s, (ws, im) in enumerate(zip(r.sheets, r.images))],
                   'owner': {str(a): s for a, s in sorted(r.owner.items())}, 'links': r.links, 'commit': r.commit, 'longest_pass': r.n}
    else:
        homes, inv, held = r.L.addr, r.L.inv, sorted(set(r.fixed) | set(unit_padding(r)))
        program = {'words': hexed(r.words), 'image': r.image, 'commit': isa.AFTER if r.p.after else r.s.commit, 'longest_pass': r.n,
                   'pages': None if len(r.parts) == 1 else {'register': r.reg, 'address_of_value': {v: at for v, (at, _, _) in r.parts.items()}},
                   'own': own_masks(r.p)}
    return {
        'name': d.top, **program, 'slots': {'table': r.counts[0], 'byte': r.counts[1]},
        'held': held,                           # state bits that must keep their starting value
        'registers': {n: [[homes[b], inv[b]] if b in homes else r.p.facts.const.get(b) for b in bits] for n, bits in d.regs.items()},
        'source': {os.path.basename(f): hashlib.sha256(open(f, 'rb').read()).hexdigest() for f in files},
        'parameters': params, 'fixed_inputs': fixed, **({'clock_pin': clock_pin} if clock_pin else {}), 'proof': proof}


def total(r): return sum(map(len, r.sheets)) if hasattr(r, 'sheets') else len(r.words)


def build(files, top, params=None, fixed=None, do_prove=True, tries=60, seed=1, page=None, abc=None, shrinks=2, log=print, clock_pin=None, sheets=1, crc=None, **kw):
    """abc: map tables with ABC (True) or with aig.py alone (False). None tries both and keeps the shorter program: neither is always better.
    after=True: a pass ends with the pins as they are after its clock edge (compile.Problem). For a design whose virtual clock ticks on bus edges.
    crc: the name of a register that the CRC operation may update, on one sheet only.
    sheets: 2 spreads the design over two sheets that run in step. clock_pin: 'ui_in[k]' if the port clk of the design is a pin, for example TCK. The virtual clock then only looks at it."""
    t = time.time()
    best = failed = None
    if clock_pin: kw = {**ports(None, clock_pin), **kw}
    for a in ((False, True) if abc is None else (abc,)):
        d = Design(files, top, params, bool(clock_pin))
        p = Problem(d, fixed, **kw)
        try: r = compile_split(p, seed, tries, abc=a, shrinks=shrinks, page=page) if sheets == 2 else compile_design(p, seed=seed, tries=tries, page=page, abc=a, shrinks=shrinks, crc=crc)
        except CompileError as e: failed = e; log(f'{top}: {e} {"with" if a else "without"} ABC'); continue       # the other way may still fit
        if abc is None: log(f'{top}: {r.n} words a pass {"with" if a else "without"} ABC')
        if best is None or (r.n, total(r)) < (best[0].n, total(best[0])): best = r, d, p
    if best is None: raise failed
    r, d, p = best
    (check_split if sheets == 2 else check)(r)
    log(f'{top}: {r.n} words a pass, {total(r)} in all, {r.counts[0]} table and {r.counts[1]} byte operations, {len(p.live)} flip-flops, {time.time() - t:.0f} s')
    proof = None
    if do_prove:
        from .prove import prove
        proof = prove(r, files, top, params, keep=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'build', 'proof', top))
        log(f'{top}: proved equal to its source, {proof["seconds"]:.0f} s')
    return r, d, proof


def pack(programs, out, chip_hz):
    """Writes a file of SPI transfers: b'ORI1', then for each one its length in two bytes and its bytes. Prints which chip pin each program pin is on."""
    from . import host
    from .place import place, where
    first, free, all_words, jobs, taken = {'ui_in': ('ui', 3), 'uo_out': ('uo', 2), 'uio': ('uio', 0)}, 0, [], [], {}
    for text in programs:
        name, _, pins = text.partition('@')
        moves = dict(x.split('=') for x in pins.split(',')) if pins else {}
        with open(name) as f: j = place(json.load(f), moves)
        if not j.get('virtual_clock_hz') and not j.get('ticks'): sys.exit(f'{name} does not say which clock it needs. Build it with --clock HZ')
        if j.get('virtual_clock_hz', 0) * j['longest_pass'] > chip_hz: sys.exit(f'{name} needs {j["longest_pass"]} words for each clock, too many at {chip_hz / 1e6:.0f} MHz')
        n = len(j.get('sheets', [0])); sheets = list(range(free, free + n)); free += n
        jobs.append((j, sheets))
        for s, x in zip(sheets, j.get('sheets', [j])):
            for group, bits in (('uio', x['own']['uio']), ('uo_out', x['own']['uo'])):
                for i in range(8):
                    if bits >> i & 1:
                        pin = f'{first[group][0]}[{first[group][1] + i}]'
                        if pin in taken: sys.exit(f'{name} and {taken[pin]} both drive {pin}. Move one of them, for example {name}@{group}[{i}]={group}[{i + 1}]')
                        taken[pin] = name
        shown = [f'{a} is {first[g][0]}[{first[g][1] + int(i)}]' for a, b in where(moves).items() for g, i in [b.rstrip(']').split('[')] if a != b]
        print(f'{name}: sheet {" and ".join(map(str, sheets))}, drives {", ".join(p for p, x in taken.items() if x == name) or "no pin"}{"; moved: " if shown else ""}{", ".join(shown)}')
    transfers = [t for j, s in jobs for t in host.load_program(j, s)] + [t for j, s in jobs for t in host.start(j, s[0], chip_hz)]
    with open(out, 'wb') as f:
        f.write(b'ORI1')
        for t in transfers: f.write(len(t).to_bytes(2, 'big') + t)
    print(f'{out}: {len(transfers)} transfers, {sum(map(len, transfers))} bytes, needs a chip with {free} {"sheet" if free == 1 else "sheets"}')


def main():
    a = argparse.ArgumentParser(prog='origami', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = a.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('build', help='compile Verilog into a program')
    b.add_argument('files', nargs='+'); b.add_argument('--top', required=True); b.add_argument('-o', '--out')
    b.add_argument('-P', action='append', default=[], metavar='NAME=VALUE'); b.add_argument('--fix', action='append', default=[], metavar='PORT=VALUE')
    b.add_argument('--prove', action='store_true'); b.add_argument('--tries', type=int, default=60); b.add_argument('--seed', type=int, default=1)
    b.add_argument('--sheets', type=int, choices=(1, 2), default=1, help='2: spread the design over two sheets')
    b.add_argument('--page', metavar='REGISTER', help='split the program by the value of this register')
    b.add_argument('--clock', type=float, metavar='HZ', help='the clock that the design needs. Without --ticks the chip makes it')
    b.add_argument('--ticks', metavar='PIN,PIN', help='run the design at every edge of these pins instead, for a target on a bus: ui_in[0],ui_in[1]')
    l = sub.add_parser('list', help='print a program'); l.add_argument('program')
    k = sub.add_parser('pack', help='put programs into one file of SPI transfers for tools/board/origami_board.py')
    k.add_argument('programs', nargs='+', metavar='PROGRAM[@PIN=PIN,...]', help='a program file, and where its pins move: can.json@ui_in[0]=ui_in[1]')
    k.add_argument('-o', '--out', required=True); k.add_argument('--chip-clock', type=float, default=60e6, metavar='HZ')
    o = a.parse_args()
    if o.cmd == 'pack': return pack(o.programs, o.out, o.chip_clock)
    if o.cmd == 'list':
        j = json.load(open(o.program))
        for s in j.get('sheets', [j]):
            for k, w in enumerate(s['words']): print(f'{k:3} {w}  {isa.Word.decode(int(w, 16)).text()}')
        return
    kv = lambda xs: {k: int(v, 0) for k, v in (x.split('=') for x in xs)}
    r, d, proof = build(o.files, o.top, kv(o.P), kv(o.fix), o.prove, o.tries, o.seed, o.page, sheets=o.sheets, **({'after': True} if o.ticks else {}))
    j = as_dict(r, d, o.files, kv(o.P), kv(o.fix), proof)
    if o.ticks: j['ticks'] = o.ticks.split(',')
    if o.clock:
        j['virtual_clock_hz'] = o.clock
        print(f'{o.top}: {CHIP_HZ / r.n:,.0f} clocks a second are possible at {CHIP_HZ / 1e6:.0f} MHz, {o.clock:,.0f} are needed: {"fast enough" if r.n * o.clock <= CHIP_HZ else "TOO SLOW"}')
    if o.out: json.dump(j, open(o.out, 'w'), indent=1)
    return int(bool(o.clock) and r.n * o.clock > CHIP_HZ)


if __name__ == '__main__': sys.exit(main())
