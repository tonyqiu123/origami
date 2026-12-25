"""Do two independent readers of Verilog see the same circuit in every core?

    python test/compiler/reader.py [NAME ...] [--planted COUNT]          needs a Yosys with read_slang

The compiler and the proof start from what Yosys' own Verilog reader makes of the source. A mistake in that reader would be proved right. So here
each core is read a second time, by slang, a SystemVerilog front end by other people that shares no code with the first reader. Then we prove
that both circuits are the same: each register has the same starting value and the same next value, and each output is the same, for every state and
every input at once.

What comes after the reader is the same Yosys script on both sides (origami/front.py), so a mistake in there is not found here. test/compiler/source.py
looks at that part with a simulator. An undefined value counts as 0 on both sides.

Registers are paired by name. One without a partner is paired if its next value is the same function as that of one on the other side. If there
are still some left, their value is free, and the proof fails if anything depends on them.

--planted COUNT changes one cell of the second circuit at a time. The proof must reject it, or no difference may show up in 4,096 random states.
"""
import json
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'programs')]
from build import cores, sources                                                      # noqa: E402  programs/build.py
from origami import front                                                             # noqa: E402
from origami.aig import Aig                                                           # noqa: E402
from origami.front import Design, SourceError, yosys_json                             # noqa: E402

FIRST = 'read_verilog -sv -nodisplay {files}; {params} '
SWAP = {'$and': '$or', '$or': '$and', '$xor': '$xnor', '$add': '$sub', '$sub': '$add', '$eq': '$ne', '$ne': '$eq', '$lt': '$le', '$le': '$lt', '$ge': '$gt',
        '$gt': '$ge', '$logic_and': '$logic_or', '$logic_or': '$logic_and', '$reduce_and': '$reduce_or', '$reduce_or': '$reduce_and', '$reduce_bool': '$logic_not',
        '$logic_not': '$reduce_bool', '$not': '$pos', '$shl': '$shr', '$shr': '$shl'}


def read(files, top, params, clock_pin, slang):
    """The core as the compiler sees it. With slang only the reader is another one."""
    prep, script = front.PREP, front.prep_script
    assert prep.startswith(FIRST)

    def other(files, top, params=None, edges=False, clock_pin=False):
        given = ''.join(f'-G {k}={v} ' for k, v in (params or {}).items())
        dirs = ''.join(f'-I {d} ' for d in sorted({os.path.dirname(f) for f in files}))
        front.PREP = f'read_slang --single-unit {given}{dirs}--top {{top}} {{files}}; ' + prep[len(FIRST):]
        return script(files, top, None, edges, clock_pin)
    try:
        if slang: front.prep_script = other
        d = Design(files, top, params, clock_pin)
    finally:
        front.PREP, front.prep_script = prep, script
    nets = json.loads(yosys_json(d.script, files))['modules'][top]['netnames']
    d.called = {}                       # (name, number of the bit) -> net bit, for the names that are in the source
    for n, v in nets.items():
        if not v.get('hide_name'): d.called.update({(n, i): b for i, b in enumerate(v['bits'])})
    return d


def compare(a, b):
    """Pairs the registers and returns (graph, [(what, value in a, value in b)], registers of a and of b without a partner, faults)."""
    g, faults = Aig(), []
    ins = {(n, i): None for n, (way, bits) in a.ports.items() if way == 'input' for i in range(len(bits))}
    ports = lambda d: sorted((n, way, len(bits)) for n, (way, bits) in d.ports.items())
    if ports(a) != ports(b): return None, [], set(), set(), [f'the ports differ: {ports(a)} and {ports(b)}']
    for k in ins: ins[k] = g.pi(k)
    given = lambda d: {d.ports[n][1][i]: l for (n, i), l in ins.items()}
    left = {q: g.pi(('a', q)) for q in a.q}
    own = {q: g.pi(('b', q)) for q in b.q}
    partner = {}
    for name, q in b.called.items():
        p = a.called.get(name)
        if q in b.qset and p in a.qset:
            if partner.setdefault(q, p) != p: faults.append(f'{name[0]}[{name[1]}] is one register in the second circuit and more in the first')
    da, db = a.d_of(), b.d_of()
    fa = a.blast(g, {**given(a), **left})
    next_a = dict(zip(a.q, fa([da[q] for q in a.q])))
    while True:
        fb = b.blast(g, {**given(b), **{q: left[partner[q]] if q in partner else own[q] for q in b.q}})
        next_b = dict(zip(b.q, fb([db[q] for q in b.q])))
        free = {}
        for q in a.q:
            if q not in partner.values(): free.setdefault((next_a[q], a.init.get(q)), q)
        found = {q: free[next_b[q], b.init.get(q)] for q in b.q if q not in partner and (next_b[q], b.init.get(q)) in free}
        if not found: break
        partner.update(found)
    label = lambda q: '{}[{}]'.format(*a.pretty.get(q, (f'net{q}', 0)))
    faults += [f'{label(p)} starts at {a.init.get(p)} and {b.init.get(q)}' for q, p in partner.items() if a.init.get(p) != b.init.get(q)]
    pairs = [(f'the next value of {label(p)}', next_a[p], next_b[q]) for q, p in partner.items()]
    for n, (way, bits) in a.ports.items():
        if way == 'output': pairs += [(f'{n}[{i}]', x, y) for i, (x, y) in enumerate(zip(fa(bits), fb(b.ports[n][1])))]
    return g, pairs, set(a.q) - set(partner.values()), set(b.q) - set(partner), faults


def prove(a, b):
    """(equal, one line about it, the graph and the values of the comparison)"""
    g, pairs, only_a, only_b, faults = compare(a, b)
    if faults: return False, '; '.join(faults[:3]), None
    s = g.solver(); wrong = []; solved = 0
    for what, x, y in pairs:
        if x == y: continue
        solved += 1
        if s.sat([g.xor(x, y)]): wrong.append(what)
    text = f'{len(b.q) - len(only_b)} of {len(b.q)} registers paired with {len(a.q)}, {len(pairs)} values equal, {solved} of them by the solver'
    if wrong: text = f'{len(wrong)} of {len(pairs)} values differ, such as {", ".join(wrong[:3])}'
    return not wrong, text, (g, pairs)


def differs(seen):
    """Do 4,096 random states and inputs show a difference?"""
    g, pairs = seen; r = random.Random(1); width = 4096
    values = {n: r.getrandbits(width) for n in g.pis}
    out = g.sim(values, [l for _, x, y in pairs for l in (x, y)], width)
    return any(x != y for x, y in zip(out[::2], out[1::2]))


def planted(name, a, b, count):
    """Change one cell after the other. Returns the number of faults that the proof overlooked."""
    r = random.Random(name); rejected = harmless = wrong = 0
    cells = sorted(n for n, c in b.cells.items() if c['type'] in SWAP or c['type'] == '$mux')
    for n in r.sample(cells, min(count, len(cells))):
        c = b.cells[n]
        if c['type'] == '$mux':
            con = c['connections']; b.cells[n] = {**c, 'connections': {**con, 'A': con['B'], 'B': con['A']}}
        else: b.cells[n] = {**c, 'type': SWAP[c['type']]}
        ok, _, seen = prove(a, b)
        if not ok: rejected += 1
        elif seen and differs(seen): wrong += 1; print(f'WRONG {name}: {c["type"]} {n} changed and accepted')
        else: harmless += 1
        b.cells[n] = c
    print(f'{"WRONG" if wrong or not rejected else "ok   "} {name}: {rejected} changed cells rejected, {harmless} accepted without a difference in 4,096 random states, {wrong} overlooked', flush=True)
    return wrong or not rejected


def main():
    args = sys.argv[1:]; count = 0
    if '--planted' in args: i = args.index('--planted'); count = int(args[i + 1]); del args[i:i + 2]
    settings = json.load(open(os.path.join(ROOT, 'programs', 'settings.json')))
    pool, wrong = cores(), 0
    for n in args or settings:
        top, files = sources(pool[n]); pin = bool(settings.get(n, {}).get('clock_pin'))
        try:
            a, b = (read(files, top, pool[n]['parameters'], pin, slang) for slang in (False, True))
            ok, text, _ = prove(a, b)
        except SourceError as e: ok, text = False, re.sub(r'\s+', ' ', str(e))[-400:]
        print(f'{"ok   " if ok else "WRONG"} {n}: {text}', flush=True)
        wrong += not ok
        if ok and count: wrong += bool(planted(n, a, b, count))
    sys.exit(bool(wrong))


if __name__ == '__main__':
    main()
