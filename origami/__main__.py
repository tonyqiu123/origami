"""python -m origami build --top NAME file.v ... --clock HZ [--prove] [-o program.json]      Verilog into a program
python -m origami build --top NAME file.v ... --clock HZ --search [-o program.json]       the same, and it looks for the options by itself
python -m origami pack program.json[@pin=pin,clock=HZ] ... -o set.ori                      programs into one file for a board
python -m origami list program.json                                                       print the words, in the language of the assembler
python -m origami asm program.s -o program.json                                           a program written by hand, see origami/asm.py
"""
import argparse
import json
import os
import sys

from . import asm

CHIP_HZ = 60e6


def write(j, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w') as f: json.dump(j, f, indent=1)


def main():
    a = argparse.ArgumentParser(prog='origami', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = a.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('build', help='compile Verilog into a program')
    b.add_argument('files', nargs='+'); b.add_argument('--top', required=True); b.add_argument('-o', '--out')
    b.add_argument('-P', action='append', default=[], metavar='NAME=VALUE'); b.add_argument('--fix', action='append', default=[], metavar='PORT=VALUE')
    b.add_argument('--prove', action='store_true'); b.add_argument('--tries', type=int, default=60); b.add_argument('--seed', type=int, default=1)
    b.add_argument('--sheets', type=int, choices=(1, 2), default=1, help='2: spread the design over two sheets')
    b.add_argument('--page', metavar='REGISTER', help='split the program by the value of this register')
    b.add_argument('--search', action='store_true', help='try more seeds, pages and two sheets until the program is fast enough for --clock, and prove it. This can take hours')
    b.add_argument('--minutes', type=float, default=40, help='the most time for each of the five steps of --search')
    b.add_argument('--clock', type=float, metavar='HZ', help='the clock that the design needs. Without --ticks the chip makes it')
    b.add_argument('--ticks', metavar='PIN,PIN', help='run the design at every edge of these pins instead, for a target on a bus: ui_in[0],ui_in[1]')
    l = sub.add_parser('list', help='print a program'); l.add_argument('program')
    s = sub.add_parser('asm', help='assemble a program that is written word by word'); s.add_argument('source'); s.add_argument('-o', '--out', required=True)
    k = sub.add_parser('pack', help='put programs into one file of SPI transfers for tools/board/origami_board.py')
    k.add_argument('programs', nargs='+', metavar='PROGRAM[@PIN=PIN,clock=HZ]', help='a program file, where its pins move, and the clock of the design if it is not that of the file: uart.json@ui_in[0]=ui_in[1],clock=76800')
    k.add_argument('-o', '--out', required=True); k.add_argument('--chip-clock', type=float, default=60e6, metavar='HZ')
    o = a.parse_args()
    if o.cmd == 'pack':
        from .pack import pack
        return pack(o.programs, o.out, o.chip_clock)
    if o.cmd == 'list': return print(asm.listing(json.load(open(o.program))))
    if o.cmd == 'asm':
        try: j = asm.from_file(o.source)
        except asm.AsmError as e: print(f'{o.source}: {e}'); return 1
        print(f'{j["name"]}: {j["longest_pass"]} words a pass, {len(j["words"])} in all')
        return write(j, o.out)
    from .build import as_dict, build                       # these need the solver, the commands above do not
    kv = lambda xs: {k: int(v, 0) for k, v in (x.split('=') for x in xs)}
    if o.search:
        from .search import Search
        if not o.clock: a.error('--search needs --clock')
        s = Search(o.files, o.top, {'params': kv(o.P), 'fixed': kv(o.fix), **({'after': True} if o.ticks else {})}, int(CHIP_HZ // o.clock), log=print)
        if s.regs is not None: s.ladder(o.minutes); s.prove()
        if not s.made: print(f'{o.top}: no proved program. {s.why}'); return 1
        r, d, proof = s.made
        print(f'{o.top}: {r.n} words a pass, proved equal to its source, {proof["seconds"]:.0f} s. Options: ' + (', '.join(f'{k} {v}' for k, v in s.best['config'].items() if k in ('page', 'crc', 'sheets', 'seed', 'abc'))))
    else: r, d, proof = build(o.files, o.top, kv(o.P), kv(o.fix), o.prove, o.tries, o.seed, o.page, sheets=o.sheets, **({'after': True} if o.ticks else {}))
    j = as_dict(r, d, o.files, kv(o.P), kv(o.fix), proof)
    if o.ticks: j['ticks'] = o.ticks.split(',')
    if o.clock:
        j['virtual_clock_hz'] = o.clock
        print(f'{o.top}: {CHIP_HZ / r.n:,.0f} clocks a second are possible at {CHIP_HZ / 1e6:.0f} MHz, {o.clock:,.0f} are needed: {"fast enough" if r.n * o.clock <= CHIP_HZ else "TOO SLOW"}')
    if o.out: write(j, o.out)
    return int(bool(o.clock) and r.n * o.clock > CHIP_HZ)


if __name__ == '__main__': sys.exit(main())
