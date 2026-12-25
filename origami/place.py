"""Moves the pins of a finished program, so that several programs fit on the chip's pins together. Nothing is compiled again.

A pin is a bit address in the program's words, so moving it is a change of numbers, as in a linker. The result is a new program: prove it
again with programs/build.py --published, which knows the moved pins.

Moves: {'uo_out[0]': 'uo_out[2]', ...}. A pin moves only within its group, uio (in, out and enable together), ui_in or uo_out. The pin
whose place is taken goes to the free place.
"""
import copy
import re

from . import isa
from .isa import OPS, Word

WIDTH = {'uio': 8, 'ui_in': 5, 'uo_out': 6}
BYTES = {'uio': (isa.PIN_UIO, isa.OUT, isa.OE), 'ui_in': (isa.PIN_UI,), 'uo_out': (isa.UO,)}


class PlaceError(Exception): pass


def orders(moves):
    """{group: [new place of pin 0, of pin 1, ...]}"""
    out = {g: list(range(w)) for g, w in WIDTH.items()}
    fixed = {}
    for a, b in (moves or {}).items():
        (g, i), (h, k) = [re.fullmatch(r'(uio|ui_in|uo_out)\[(\d)\]', x).groups() for x in (a, b)]
        if g != h or int(i) >= WIDTH[g] or int(k) >= WIDTH[g]: raise PlaceError(f'{a} cannot go to {b}')
        fixed.setdefault(g, {})[int(i)] = int(k)
    for g, m in fixed.items():
        if len(set(m.values())) < len(m): raise PlaceError(f'two pins of {g} go to the same place')
        rest = [k for k in range(WIDTH[g]) if k not in m.values()]
        stay = [k for k in rest if k not in m]
        away = [k for k in rest if k in m]
        out[g] = [m[i] if i in m else i if i in stay else away.pop(0) for i in range(WIDTH[g])]
    return out


def addresses(moves):
    """{old bit address: new one}, only for bits that move."""
    return {8 * b + i: 8 * b + k for g, o in orders(moves).items() for b in BYTES[g] for i, k in enumerate(o) if i != k}


def ports(moves, clock_pin=None):
    """The address of every port bit, for compile.Problem. clock_pin: 'ui_in[k]' for a design whose clk is a pin."""
    from .compile import IN_PORTS, OUT_PORTS
    to = addresses(moves)
    ins, outs = [{p: [to.get(a + i, a + i) for i in range(8)] for p, a in t.items()} for t in (IN_PORTS, OUT_PORTS)]
    if clock_pin: ins['clk_pin'] = [ins['ui_in'][int(re.fullmatch(r'ui_in\[([0-4])\]', clock_pin)[1])]]
    return dict(inputs=ins, outputs=outs)


def operands(w):
    """The bytes that the byte half of a word reads or writes."""
    n = OPS[w.op]
    if n == 'crc' or w.fl == isa.NEVER and n not in ('ceqi', 'clti'): return set()
    if n == 'sh' and w.B >> 3: return {1: {w.A}, 2: {w.Y}}.get(w.B >> 3, set())
    return {'mov': {w.Y, w.B}, 'ldi': {w.Y}, 'addi': {w.Y, w.A}, 'adci': {w.Y, w.A}, 'sh': {w.Y, w.A}, 'ceq': {w.A, w.B},
            'ceqi': {w.A}, 'clti': {w.A}}.get(n, {w.Y, w.A, w.B})


def place(j, moves):
    """A copy of the program j (a dict from its file) with the pins moved."""
    if j.get('pins'): raise PlaceError('the pins of this program have moved already')
    j, to = copy.deepcopy(j), addresses(moves)
    moved = {a >> 3 for a in to}
    at = lambda a: a & ~255 | to.get(a & 255, a & 255)      # above 255: the second sheet of a design
    o = orders(moves)
    for sheet in j.get('sheets', [j]):          # a design over two sheets has two word lists
        words = []
        for x in sheet['words']:
            w = Word.decode(int(x, 16))
            if operands(w) & moved: raise PlaceError(f'"{w.text()}" uses a whole byte of pins, so its pins cannot move')
            w.a, w.b, w.c, w.d = map(at, (w.a, w.b, w.c, w.d))
            words.append(f'{w.encode():016x}')
        new = {at(8 * b + i): v >> i & 1 for b, v in enumerate(sheet['image']) for i in range(8)}
        sheet['image'], sheet['words'] = [sum(new[8 * b + i] << i for i in range(8)) for b in range(32)], words
        sheet['own'] = {k: sum((sheet['own'][k] >> i & 1) << o[g][i] for i in range(WIDTH[g])) for k, g in (('uio', 'uio'), ('uo', 'uo_out'))}
    if 'owner' in j: j['owner'] = {str(at(int(a))): s for a, s in j['owner'].items()}
    j['held'] = sorted(map(at, j['held']))
    j['registers'] = {n: [[at(v[0]), v[1]] if isinstance(v, list) else v for v in r] for n, r in j['registers'].items()}
    j['pins'], j['proof'] = dict(moves or {}), None
    return j
