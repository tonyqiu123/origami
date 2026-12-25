"""Moves the pins of a finished program, so that several programs fit on the chip's pins together. Nothing is compiled again.

A pin is a bit address in the program's words, so moving it is a change of numbers, as in a linker. The result is a new program: prove it
again with programs/build.py --published, which knows the moved pins.

Moves: {'uo_out[0]': 'uo_out[2]', ...}. A pin moves within its group, uio (in, out and enable together), ui_in or uo_out. The pin
whose place is taken goes to the free place. An input may also move from ui_in to a pin of uio that the program never drives:
{'ui_in[2]': 'uio[5]'}. The two input bits then change places.
"""
import copy
import re

from . import isa
from .isa import OPS, Word

WIDTH = {'uio': 8, 'ui_in': 5, 'uo_out': 6}
BYTES = {'uio': (isa.PIN_UIO, isa.OUT, isa.OE), 'ui_in': (isa.PIN_UI,), 'uo_out': (isa.UO,)}


class PlaceError(Exception): pass


def pairs(moves):
    """[((group, pin), (group, pin))]"""
    out = []
    for a, b in (moves or {}).items():
        (g, i), (h, k) = [(m[1], int(m[2])) for m in (re.fullmatch(r'(uio|ui_in|uo_out)\[(\d)\]', x) for x in (a, b))]
        if (g, h) not in ((g, g), ('ui_in', 'uio')) or i >= WIDTH[g] or k >= WIDTH[h]: raise PlaceError(f'{a} cannot go to {b}')
        out.append(((g, i), (h, k)))
    return out


def crossed(moves):
    """[(place among ui_in that becomes free, pin of uio)] for the inputs that leave ui_in."""
    o, out = orders(moves), [(i, k) for (g, i), (h, k) in pairs(moves) if g != h]
    taken = [k for (g, _), (h, k) in pairs(moves) if h == 'uio']
    if len(set(taken)) < len(taken): raise PlaceError('two pins go to the same place of uio')
    return [(o['ui_in'][i], k) for i, k in out]


def where(moves):
    """{'ui_in[0]': 'ui_in[3]', ...}: where every pin of the program is on the chip, counted from the first protocol pin of its group."""
    out = {f'{g}[{i}]': f'{g}[{k}]' for g, o in orders(moves).items() for i, k in enumerate(o)}
    over = {f'ui_in[{p}]': f'uio[{k}]' for p, k in crossed(moves)}
    return {a: over.get(b, b) for a, b in out.items()}


def orders(moves):
    """{group: [new place of pin 0, of pin 1, ...]}"""
    out = {g: list(range(w)) for g, w in WIDTH.items()}
    fixed = {}
    for (g, i), (h, k) in pairs(moves):
        if g == h: fixed.setdefault(g, {})[i] = k
    for g, m in fixed.items():
        if len(set(m.values())) < len(m): raise PlaceError(f'two pins of {g} go to the same place')
        rest = [k for k in range(WIDTH[g]) if k not in m.values()]
        stay = [k for k in rest if k not in m]
        away = [k for k in rest if k in m]
        out[g] = [m[i] if i in m else i if i in stay else away.pop(0) for i in range(WIDTH[g])]
    return out


def addresses(moves):
    """{old bit address: new one}, only for bits that move."""
    swap = {}
    for p, k in crossed(moves): a, b = 8 * isa.PIN_UI + p, 8 * isa.PIN_UIO + k; swap[a], swap[b] = b, a
    to = {8 * b + i: 8 * b + k for g, o in orders(moves).items() for b in BYTES[g] for i, k in enumerate(o)}
    return {a: swap.get(b, b) for a, b in to.items() if a != swap.get(b, b)}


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
    for _, k in crossed(moves):
        i = orders(moves)['uio'].index(k)
        if any(s['own']['uio'] >> i & 1 for s in j.get('sheets', [j])): raise PlaceError(f'the program drives uio[{i}], so no input can move to its place')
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
    to_pin = where(moves)
    if j.get('ticks'): j['ticks'] = [to_pin[p] for p in j['ticks']]
    if j.get('lock_on'): j['lock_on']['pin'] = to_pin[j['lock_on']['pin']]
    j['pins'], j['proof'] = dict(moves or {}), None
    return j
