"""Do two independent readers of Verilog see the same circuit in every core?

    python test/compiler/reader.py [NAME ...] [--planted COUNT]          needs a Yosys with read_slang

The compiler and the proof start from what Yosys' own Verilog reader makes of the source. A mistake in that reader would be proved right. So here
each core is read a second time, by slang, a SystemVerilog front end by other people that shares no code with the first reader. Then we prove
that both circuits are the same: each register has the same starting value and the same next value, and each output is the same, for every state and
every input at once.

What comes after the reader is the same Yosys script on both sides (origami/front.py), so a mistake in there is not found here. test/compiler/source.py
looks at that part with a simulator.

An undefined value counts as 0 on both sides. But the readers may choose another value for the same thing, such as an array with 5 entries at index 6. So if
a value differs, the second circuit is read once more with every undefined value as 1. Where that changes the value, the source leaves it open, and only
there it may differ. The line says so. test/compiler/undefined.py tests this rule.

Registers are paired by name. Some have no name in the source, and arrays have another name for each reader. Those are paired if they get the same next
value from 4,096 random states. If that fits more than one, they also have to have the same value in 256 random runs of 200 clocks, and the first one is taken. That is only a
guess, and the proof shows if it is right. If there are still some left, their value is free, and the proof fails if anything depends
on them.

Slang does not take a non-blocking assignment in an initial block. Such a core is read without its initial blocks, and its starting values are not
compared. The line about it says so. A core that slang refuses for another reason is left out, and that is an error if we publish its program,
unless UNREADABLE names the core and the reason. For those only the simulation in source.py stands between the first reader and the source.

Slang writes x for a z that goes through a register or a case, and keeps it only in `enable ? value : 'z`. So for a core with an inout port a difference in
nothing but an enable of its pins is no fault here, and the line says it. Then only source.py has checked that enable.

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
from origami import front, pads                                                       # noqa: E402
from origami.aig import Aig                                                           # noqa: E402
from origami.front import Design, SourceError, yosys_json                             # noqa: E402

FIRST = 'read_verilog -sv {files}; {params} '
# Slang makes some cells that the first reader does not make. They become multiplexers here. A pin that is not driven counts as 0, like in front.py.
LOWER = 'proc; bmuxmap; demuxmap; bwmuxmap; techmap -map {} t:$tribuf; '
TRIBUF = """(* techmap_celltype = "$tribuf" *)
module _tribuf (A, EN, Y);
    parameter WIDTH = 1;
    input [WIDTH-1:0] A; input EN; output [WIDTH-1:0] Y;
    assign Y = EN ? A : {WIDTH{1'b0}};
endmodule
"""
# Every undefined value as 1, and not as 0 like in front.PREP. An index past the end of a vector gives 1 if the vector and the result are turned over
ZEROS = 'chtype -map $shiftx $shift; setundef -undriven -zero; '
ONES = 'techmap -map {} t:$shiftx; setundef -undriven -one; '
SHIFTX = """(* techmap_celltype = "$shiftx" *)
module _shiftx (A, B, Y);
    parameter A_SIGNED = 0, B_SIGNED = 0, A_WIDTH = 1, B_WIDTH = 1, Y_WIDTH = 1;
    input [A_WIDTH-1:0] A; input [B_WIDTH-1:0] B; output [Y_WIDTH-1:0] Y; wire [Y_WIDTH-1:0] turned;
    \\$shift #(.A_SIGNED(0), .B_SIGNED(B_SIGNED), .A_WIDTH(A_WIDTH), .B_WIDTH(B_WIDTH), .Y_WIDTH(Y_WIDTH)) s (.A(~A), .B(B), .Y(turned));
    assign Y = ~turned;
endmodule
"""
SWAP = {'$and': '$or', '$or': '$and', '$xor': '$xnor', '$add': '$sub', '$sub': '$add', '$eq': '$ne', '$ne': '$eq', '$lt': '$le', '$le': '$lt', '$ge': '$gt',
        '$gt': '$ge', '$logic_and': '$logic_or', '$logic_or': '$logic_and', '$reduce_and': '$reduce_or', '$reduce_or': '$reduce_and', '$reduce_bool': '$logic_not',
        '$logic_not': '$reduce_bool', '$not': '$pos', '$shl': '$shr', '$shr': '$shl'}


def read(files, top, params, clock_pin, slang, option='', ones=False, like=None):
    """The core as the compiler sees it. With slang only the reader is another one. ones: see ONES. like: the other circuit. Both have to go through
    clocks.py or none, because the two ways keep a register with an asynchronous reset in different forms, and slang makes loads out of some resets"""
    os.makedirs(front.CACHE, exist_ok=True); tribuf, shiftx = (os.path.join(front.CACHE, n) for n in ('tribuf.v', 'shiftx.v'))
    with open(tribuf, 'w') as f: f.write(TRIBUF)
    with open(shiftx, 'w') as f: f.write(SHIFTX)
    prep, script = front.PREP, front.prep_script
    assert prep.startswith(FIRST) and prep.count(ZEROS) == 1

    def other(files, top, params=None, edges=False, clock_pin=False):
        given = ''.join(f'-G {k}={v} ' for k, v in (params or {}).items())
        dirs = ''.join(f'-I {front.plain(d)} ' for d in sorted({*map(os.path.dirname, files), *front.includes(files)[0]}))
        lower = LOWER.format(tribuf)
        if pads.needed(files): given += '-D YOSYS '; lower = lower[:lower.index('techmap')]        # pads.py needs to see where the source says z
        front.PREP = f'read_slang --single-unit {option}{given}{dirs}--top {{top}} {" ".join(map(front.plain, files))}; ' + lower + (prep.replace(ZEROS, ONES.format(shiftx)) if ones else prep)[len(FIRST):]
        return script(files, top, None, edges, clock_pin)
    try:
        if slang: front.prep_script = other
        d = Design(files, top, params, clock_pin, like and like.settled)
    finally:
        front.PREP, front.prep_script = prep, script
    nets = json.loads(yosys_json(d.script, files))['modules'][top]['netnames']
    d.called = {}                       # (name, number of the bit) -> net bit, for the names that are in the source
    for n, v in nets.items():
        if not v.get('hide_name'): d.called.update({(n, i): b for i, b in enumerate(v['bits'])})
    d.behind = {(n, i): d.after[b] for n, v in nets.items() if not v.get('hide_name') for i, b in enumerate(v['bits']) if b in d.after}      # with an asynchronous reset
    return d


def runs(g, ins, state, init, after, clocks=200, width=256):
    """Each register's values in random runs, with rst on in the first two clocks. Both circuits get the same inputs."""
    r = random.Random(1); ones = (1 << width) - 1
    now = {q: ones * init.get(q, 0) for q in state}; seen = {q: [] for q in state}
    held = {k: 0 for k in ins}
    for t in range(clocks):
        for q in state: seen[q].append(now[q])
        for k in ins: held[k] = ones * (t < 2) if k[0] == 'rst' else held[k] ^ (r.getrandbits(width) & r.getrandbits(width) & r.getrandbits(width))
        out = g.sim({**{state[q] >> 1: v for q, v in now.items()}, **{ins[k] >> 1: v for k, v in held.items()}}, [after[q] for q in state], width)
        now = dict(zip(state, out))
    return {q: tuple(v) for q, v in seen.items()}


def arrays(a, b, kind_a, kind_b):
    """Pairs for the arrays. The first reader has a name for each word of an array, slang one long register for all of them, and the first word can be at either
    end of it. The order that fits better is taken. kind: something that has to be the same for both registers of a pair"""
    words, pairs = {}, {}
    for n, i in {**a.called, **a.behind}:
        q = a.called.get((n, i)); q = q if q in a.qset else a.behind.get((n, i))
        if n[-1] == ']' and q in kind_a: words.setdefault(n[:n.rindex('[')], {})[int(n[n.rindex('[') + 1:-1]), i] = q
    for n, at in words.items():
        long = {}
        while (n, len(long)) in b.called: long[len(long)] = b.called[n, len(long)] if b.called[n, len(long)] in b.qset else b.behind.get((n, len(long)))
        width, low = 1 + max(i for _, i in at), min(k for k, _ in at); depth = len(long) // width; ways = []
        for start in {0, low}:
            for place in (lambda k: k - start, lambda k: depth - 1 - k + start): ways.append({long.get(place(k) * width + i): p for (k, i), p in at.items()})
        pairs.update(max(({q: p for q, p in w.items() if q in kind_b} for w in ways), key=lambda w: sum(kind_a[p] == kind_b[q] for q, p in w.items())))
    return pairs


def compare(a, b, starts=True, on=None):
    """Pairs the registers and returns (graph, [(what, value in a, value in b)], registers of a and of b without a partner, faults, on). on: the graph, inputs
    and registers. Given to a second comparison of a, that one goes on with them"""
    g, faults = Aig(), []
    ins = {(n, i): None for n, (way, bits) in a.ports.items() if way == 'input' for i in range(len(bits))}
    ports = lambda d: sorted((n, way, len(bits)) for n, (way, bits) in d.ports.items())
    if ports(a) != ports(b): return None, [], set(), set(), [f'the ports differ: {ports(a)} and {ports(b)}'], None
    if on: g = on[0]
    for k in ins: ins[k] = on[1][k] if on else g.pi(k)
    given = lambda d: {d.ports[n][1][i]: l for (n, i), l in ins.items()}
    left = on[2] if on else {q: g.pi(('a', q)) for q in a.q}
    own = {q: g.pi(('b', q)) for q in b.q}
    partner = {}
    for name, q in b.called.items():
        p = a.called.get(name)
        if q in b.qset and p in a.qset:
            if partner.setdefault(q, p) != p: faults.append(f'{name[0]}[{name[1]}] is one register in the second circuit and more in the first')
    for name, q in {**b.called, **b.behind}.items():
        p = a.called.get(name); p = p if p in a.qset else a.behind.get(name)
        if q in b.qset and p in a.qset: partner.setdefault(q, p)
    da, db = a.d_of(), b.d_of()
    fa = a.blast(g, {**given(a), **left})
    next_a = dict(zip(a.q, fa([da[q] for q in a.q])))
    if set(partner) != b.qset:              # from random states in which the registers without a partner are 0
        r = random.Random(2); lone_a = [q for q in a.q if q not in partner.values()]; lone_b = [q for q in b.q if q not in partner]
        fb = b.blast(g, {**given(b), **{q: left[partner[q]] if q in partner else own[q] for q in b.q}}); after_b = fb([db[q] for q in lone_b])
        values = {n: r.getrandbits(4096) for n in g.pis} | {l >> 1: 0 for l in [left[q] for q in lone_a] + [own[q] for q in lone_b]}
        seen, kind = {}, ({}, {})
        for side, lone, after in ((0, lone_a, [next_a[q] for q in lone_a]), (1, lone_b, after_b)):
            for q, v in zip(lone, g.sim(values, after, 4096)): seen.setdefault(v, ([], []))[side].append(q); kind[side][q] = v
        partner.update({y[0]: x[0] for x, y in seen.values() if len(x) == len(y) == 1}); partner.update(arrays(a, b, *kind))
    if set(partner) != b.qset:
        fb = b.blast(g, {**given(b), **own}); free = {}
        seen_a = runs(g, ins, left, a.init, next_a); seen_b = runs(g, ins, own, b.init, dict(zip(b.q, fb([db[q] for q in b.q]))))
        for q in a.q:
            if q not in partner.values(): free.setdefault((seen_a[q], kind[0][q]), []).append(q)
        for q in b.q:           # one by one, and only the last one more than once: a circuit can have two registers that are always the same
            if q not in partner and (seen_b[q], kind[1][q]) in free: f = free[seen_b[q], kind[1][q]]; partner[q] = f.pop(0) if len(f) > 1 else f[0]
    fb = b.blast(g, {**given(b), **{q: left[partner[q]] if q in partner else own[q] for q in b.q}})
    next_b = dict(zip(b.q, fb([db[q] for q in b.q])))
    label = lambda q: '{}[{}]'.format(*a.pretty.get(q, (f'net{q}', 0)))
    faults += [f'{label(p)} starts at {a.init.get(p)} and {b.init.get(q)}' for q, p in partner.items() if starts and a.init.get(p) != b.init.get(q)]
    pairs = [(f'the next value of {label(p)}', next_a[p], next_b[q]) for q, p in partner.items()]
    for n, (way, bits) in a.ports.items():
        if way == 'output': pairs += [(f'{n}[{i}]', x, y) for i, (x, y) in enumerate(zip(fa(bits), fb(b.ports[n][1])))]
    return g, pairs, set(a.q) - set(partner.values()), set(b.q) - set(partner), faults, (g, ins, left)


def prove(a, b, starts=True, blind=False, ones=None):
    """(equal, one line about it, the graph and the values of the comparison). blind: the core has inout ports, see the top. ones: gives b with every
    undefined value as 1"""
    g, pairs, only_a, only_b, faults, on = compare(a, b, starts)
    if faults: return False, '; '.join(faults[:3]), None
    s = g.solver(); wrong = []; solved = 0
    for what, x, y in pairs:
        if x == y: continue
        solved += 1
        if s.sat([g.xor(x, y)]): wrong.append(what)
    text = f'{len(b.q) - len(only_b)} of {len(b.q)} registers paired with {len(a.q)}, {len(pairs)} values equal, {solved} of them by the solver' + ('' if starts else '. Starting values not compared')
    if wrong and blind and all(w.startswith('uio_oe[') for w in wrong): return True, f'{text}. Not compared: {", ".join(wrong)}, slang has no z there', None
    if wrong and ones:
        _, again, _, rest, faults, _ = compare(a, ones(), starts, on); s = g.solver(); other = {}
        for what, _, y in again: other.setdefault(what, []).append(y)
        if not faults and len(rest) == len(only_b) and sorted(w for w, _, _ in again) == sorted(w for w, _, _ in pairs):
            here = {w for w, x, y in pairs if w in wrong and s.sat([g.xor(x, y), *[g.xor(y, z) ^ 1 for z in other[w]]])}
            if not here: return True, f'{text}. Open in the source for some states: {", ".join(sorted(set(wrong))[:4])}' + ' and more' * (len(set(wrong)) > 4), None
            wrong = [w for w in wrong if w in here]
    if wrong: text = f'{len(wrong)} of {len(pairs)} values differ, such as {", ".join(wrong[:3])}'
    return not wrong, text, (g, pairs)


def differs(seen):
    """Do 4,096 random states and inputs show a difference?"""
    g, pairs = seen; r = random.Random(1); width = 4096
    values = {n: r.getrandbits(width) for n in g.pis}
    out = g.sim(values, [l for _, x, y in pairs for l in (x, y)], width)
    return any(x != y for x, y in zip(out[::2], out[1::2]))


def planted(name, a, b, count, starts=True):
    """Change one cell after the other. Returns the number of faults that the proof overlooked."""
    r = random.Random(name); rejected = harmless = wrong = 0
    cells = sorted(n for n, c in b.cells.items() if c['type'] in SWAP or c['type'] == '$mux')
    for n in r.sample(cells, min(count, len(cells))):
        c = b.cells[n]
        if c['type'] == '$mux':
            con = c['connections']; b.cells[n] = {**c, 'connections': {**con, 'A': con['B'], 'B': con['A']}}
        else: b.cells[n] = {**c, 'type': SWAP[c['type']]}
        ok, _, seen = prove(a, b, starts)
        if not ok: rejected += 1
        elif seen and differs(seen): wrong += 1; print(f'WRONG {name}: {c["type"]} {n} changed and accepted')
        else: harmless += 1
        b.cells[n] = c
    print(f'{"WRONG" if wrong or not rejected else "ok   "} {name}: {rejected} changed cells rejected, {harmless} accepted without a difference in 4,096 random states, {wrong} overlooked', flush=True)
    return wrong or not rejected


UNREADABLE = {'ws2812_sequence_splinedrive': "value of type 'real' is unsupported"}       # it works out its pulse times with real numbers


def main():
    args = sys.argv[1:]; count = 0
    if '--planted' in args: i = args.index('--planted'); count = int(args[i + 1]); del args[i:i + 2]
    settings = json.load(open(os.path.join(ROOT, 'programs', 'settings.json')))
    pool, wrong = cores(), 0
    for n in args or settings:
        top, files = sources(pool[n]); pin = 'clock_pin' in pool[n]
        starts = True
        try:
            a = read(files, top, pool[n]['parameters'], pin, False); option = ''
            try: b = read(files, top, pool[n]['parameters'], pin, True, like=a)
            except SourceError as e:
                starts = 'non-blocking assignments unsupported in design initialization' not in str(e)
                early = 'used before its declaration' in str(e)
                if starts and not early: raise
                option = '--ignore-initial ' * (not starts) + '--allow-use-before-declare ' * early
                b = read(files, top, pool[n]['parameters'], pin, True, option, like=a)
            ok, text, _ = prove(a, b, starts, pads.needed(files), lambda: read(files, top, pool[n]['parameters'], pin, True, option, True, a))
        except SourceError as e: ok, text = False if n in settings and UNREADABLE.get(n, 'no reason') not in str(e) else None, 'not compared. ' + re.sub(r'\s+', ' ', str(e))[-300:]
        print(f'{"ok   " if ok else "WRONG" if ok is False else "-    "} {n}: {text}', flush=True)
        wrong += ok is False
        if ok and count and 'Not compared' not in text and 'Open in' not in text: wrong += bool(planted(n, a, b, count, starts))      # else the unchanged circuit would be rejected too
    sys.exit(bool(wrong))


if __name__ == '__main__':
    main()
