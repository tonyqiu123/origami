"""python -m origami build --top NAME file.v ... --clock HZ [--prove] [-o program.json]      Verilog into a program
python -m origami pack program.json[@pin=pin,...] ... -o set.ori                          programs into one file for a board
python -m origami list program.json                                                       print the words
"""
import argparse
import json
import sys

from . import isa

CHIP_HZ = 60e6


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
    if o.cmd == 'pack':
        from .pack import pack
        return pack(o.programs, o.out, o.chip_clock)
    if o.cmd == 'list':
        j = json.load(open(o.program))
        for s in j.get('sheets', [j]):
            for k, w in enumerate(s['words']): print(f'{k:3} {w}  {isa.Word.decode(int(w, 16)).text()}')
        return
    from .build import as_dict, build                       # these need the solver, the commands above do not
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
