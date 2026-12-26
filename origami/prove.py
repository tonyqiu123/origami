"""Proof that one pass of a program is one clock of the source design.

The left side is the source Verilog, read by Yosys with no other change than cutting its flip-flops.
The right side is the chip's own datapath, src/exec.v, once per program word, with the word as a constant.
For every reachable state, every input and every content of the unused bits, the two must agree on the next
state, the pins at the commit, and the bytes moved on the links. Every pass commits once, in the same word. Its number is in the program's file, or
the file says "after": then the pins must be those that the source has after this clock and not before it, and each page has its own word.
"Reachable" means the facts listed in the report, and those are proved here as well: they hold after reset, and one clock keeps them.

A link promises a byte only while in_valid is 1. While it is 0 the chip may see any byte, and another one in every word. Many designs load it all the same
and never use it. So the source gets such a byte too: each bit is the one that the program saw where it reads that bit for the first time. A program that reads
a bit twice and depends on both is not proved.

Yosys builds the miter and its SAT solver answers. None of the compiler's own logic code is used.
"""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time

from . import isa
from .aig import tool
from .front import YOSYS, tables, yosys_json
from .isa import AFTER

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src')


def cut_source(script, files, top, d):
    """The source with flip-flops turned into ports S (state) and D (next state). Returns {(name, i): index}."""
    j = json.loads(yosys_json(script, files))
    mod = j['modules'][top]
    q, dd = [], []
    for n, c in list(mod['cells'].items()):
        if c['type'] in ('$dff', '$ff'):
            q += c['connections']['Q']; dd += c['connections']['D']; del mod['cells'][n]
        elif 'dff' in c['type'] or 'latch' in c['type'] or 'mem' in c['type']: raise RuntimeError(f'unexpected {c["type"]}')
    if not q:                                   # a design without a register gets one bit of state that nobody reads, a port needs a width
        q = [1 + max(b for x in (*mod['ports'].values(), *mod['netnames'].values()) for b in (*x['bits'], 1) if isinstance(b, int))]; dd = ['0']
    mod['ports']['S__'] = {'direction': 'input', 'bits': q}
    mod['ports']['D__'] = {'direction': 'output', 'bits': dd}
    mod['attributes'] = {}
    for n in mod['netnames'].values(): n['attributes'].pop('init', None)
    pos = {b: i for i, b in enumerate(q)}
    where = {(nm, i): pos[b] for nm, n in mod['netnames'].items() for i, b in enumerate(n['bits']) if b in pos}
    ports = {n: (p['direction'], len(p['bits'])) for n, p in mod['ports'].items() if n not in ('S__', 'D__')}
    json.dump({'creator': 'origami', 'modules': {'source_cut': mod}}, open(d + '/cut.json', 'w'))
    return where, len(q), ports


def loaded_right(r):
    """What the host loads against what is proved: the words at each page's address, and the starting state. Returns a list of faults."""
    from .build import own_masks
    p, bad, top = r.p, [], 0
    for s, own in enumerate(getattr(r, 'own', ())):
        if own != own_masks(p, s, getattr(r, 'owner', None)): bad.append(f'sheet {s} owns the wrong pins')
    if hasattr(r, 'sheets'):                    # one design over two sheets
        for s, (words, image) in enumerate(zip(r.sheets, r.images)):
            at = 0
            for v, (a, ws, _) in r.parts.items():
                if a != at or [w.encode() for w in words[a:a + len(ws[s])]] != [w.encode() for w in ws[s]]: bad.append(f'page {v} of sheet {s} is not at {at}')
                at += len(ws[s])
            if len(words) != at or at > 256: bad.append(f'{len(words)} words in sheet {s}, {at} proved')
            start = r.parts[None if None in r.parts else sum(p.init[b] << i for i, b in enumerate(p.d.regs[r.reg]))][0]
            if image[isa.PAGE] != start or not image[0] & 1: bad.append(f'the first pass of sheet {s} starts at {image[isa.PAGE]}, not at {start}')
        for q, a in r.addr.items():
            if r.images[a >> 8][(a & 255) >> 3] >> (a & 7) & 1 != p.init[q] ^ r.inv[q]: bad.append(f'{p.d.name.get(q)} does not start in its reset state')
        return bad
    img_bit = lambda a: r.image[a >> 3] >> (a & 7) & 1
    for v, (at, words, _) in r.parts.items():
        if at != top: bad.append(f'page {v} starts at {at}, not at {top}')
        if [w.encode() for w in r.words[at:at + len(words)]] != [w.encode() for w in words]: bad.append(f'the words loaded at {at} are not those of page {v}')
        top = at + len(words)
    if len(r.words) != top or top > 256: bad.append(f'{len(r.words)} words loaded, {top} proved')
    for q, a in r.L.addr.items():
        if img_bit(a) != p.init[q] ^ r.L.inv[q]: bad.append(f'{p.d.name.get(q)} does not start in its reset state')
    if None in r.parts: start = r.parts[None][0]
    else: start = r.parts[sum(p.init[b] << i for i, b in enumerate(p.d.regs[r.reg]))][0]
    if r.image[isa.PAGE] != start: bad.append(f'the first pass starts at {r.image[isa.PAGE]}, not at {start}')
    return bad


def chain(sheets, d, commit):
    """The program as hardware: one copy of the chip's datapath per word. sheets: the words of one sheet, or of two that run in step.
    commit: the word that must copy the pins, and no other."""
    v, n, ns = [], len(sheets[0]), len(sheets)
    if commit == AFTER: commit = next((k for k, w in enumerate(sheets[0]) if w.commit), None)
    for s, words in enumerate(sheets):
        for k, w in enumerate(words):
            v.append(f"""module word_{s}_{k}(input [183:0] st, input [6:0] fl, input c, input [31:0] si, so,
  output [183:0] st_n, output [6:0] fl_n, output c_n, output [31:0] so_n, output commit, last);
  origami_exec x(.word(64'h{w.encode():016x}), .valid(1'b1), .st(st), .flags(fl), .carry(c), .specin(si), .specout(so),
    .st_n(st_n), .flags_n(fl_n), .carry_n(c_n), .specout_n(so_n), .commit(commit), .last(last), .a_byte());
endmodule""")
    v.append(f"""module program_chain(input [{256 * ns - 1}:0] m0, input [7:0] uio_in, input [4:0] ui_in, input [{ns - 1}:0] in_valid, out_ready, input [7:0] in_data,
  input [{16 * n * ns - 1}:0] junk, output [{256 * ns - 1}:0] m1, output [{22 * ns - 1}:0] pins, output [{ns - 1}:0] pop, push, output [{8 * ns - 1}:0] push_data,
  output [{ns - 1}:0] twice, shape_ok);""")
    for s, words in enumerate(sheets):
        if len(words) != n: raise RuntimeError(f'the sheets run {n} and {len(words)} words')
        i = lambda x: f'{256 * s + x}'
        v.append(f"""  wire [183:0] st{s} [0:{n}]; wire [6:0] fl{s} [0:{n}]; wire c{s} [0:{n}]; wire [31:0] so{s} [0:{n}]; wire [31:0] so_n{s} [0:{n - 1}];
  wire [21:0] pn{s} [0:{n}]; wire [{n - 1}:0] cm{s}, la{s}, po{s}, pu{s}; wire [7:0] pd{s} [0:{n}];
  wire [{n}:0] po_seen{s}, pu_seen{s}, dbl{s};
  assign st{s}[0] = m0[{i(191)}:{i(8)}], fl{s}[0] = m0[{i(7)}:{i(1)}], c{s}[0] = m0[{i(207)}], so{s}[0] = {{m0[{i(255)}:{i(248)}], 2'b00, m0[{i(245)}:{i(224)}]}};
  assign pn{s}[0] = 22'd0, pd{s}[0] = 8'd0, po_seen{s}[0] = 0, pu_seen{s}[0] = 0, dbl{s}[0] = 0;""")
        for k in range(n):
            # The link byte is only promised while in_valid is 1. Byte 27 is byte 23 of the neighbour as it is now, or not promised if the design has one sheet.
            j = 16 * (n * s + k)
            peer = f'st{1 - s}[{k}][183:176]' if ns > 1 else f'junk[{j} +: 8]'
            v.append(f"""  word_{s}_{k} w{s}_{k}(st{s}[{k}], fl{s}[{k}], c{s}[{k}], {{{peer}, in_valid[{s}] ? in_data : junk[{j + 8} +: 8], 1'b0, out_ready[{s}], in_valid[{s}], ui_in, uio_in}}, so{s}[{k}],
    st{s}[{k + 1}], fl{s}[{k + 1}], c{s}[{k + 1}], so_n{s}[{k}], cm{s}[{k}], la{s}[{k}]);
  assign so{s}[{k + 1}] = {{so_n{s}[{k}][31:24], 2'b00, so_n{s}[{k}][21:0]}}, pn{s}[{k + 1}] = cm{s}[{k}] ? so_n{s}[{k}][21:0] : pn{s}[{k}];
  assign po{s}[{k}] = so_n{s}[{k}][22] & in_valid[{s}], pu{s}[{k}] = so_n{s}[{k}][23] & out_ready[{s}];
  assign pd{s}[{k + 1}] = pu{s}[{k}] ? so_n{s}[{k}][31:24] : pd{s}[{k}];
  assign po_seen{s}[{k + 1}] = po_seen{s}[{k}] | po{s}[{k}], pu_seen{s}[{k + 1}] = pu_seen{s}[{k}] | pu{s}[{k}];
  assign dbl{s}[{k + 1}] = dbl{s}[{k}] | (po_seen{s}[{k}] & po{s}[{k}]) | (pu_seen{s}[{k}] & pu{s}[{k}]);""")
        # The next pass is fetched while the last word but one runs, so the page byte must not change in the last word.
        v.append(f"""  assign m1[{i(255)}:{i(0)}] = {{so{s}[{n}], 8'd0, 8'd0, c{s}[{n}], 7'd0, 8'd0, st{s}[{n}], fl{s}[{n}], 1'b1}};
  assign pins[{22 * s} +: 22] = pn{s}[{n}], pop[{s}] = po_seen{s}[{n}], push[{s}] = pu_seen{s}[{n}], push_data[{8 * s} +: 8] = pd{s}[{n}], twice[{s}] = dbl{s}[{n}];
  assign shape_ok[{s}] = (la{s} == {n}'d{1 << (n - 1)}) && (cm{s} == {n}'d{0 if commit is None else 1 << commit}) && (st{s}[{n - 1}][7:0] == st{s}[{n}][7:0]);""")
    v.append('endmodule')
    open(d + '/chain.v', 'w').write('\n'.join(v))


def run(script, d, name, count):
    open(f'{d}/{name}.ys', 'w').write(script)
    x = subprocess.run([tool(YOSYS), '-s', f'{d}/{name}.ys'], capture_output=True, text=True)
    open(f'{d}/{name}.log', 'w').write(x.stdout + x.stderr)
    return x.returncode == 0 and x.stdout.count('SAT proof finished - no model found: SUCCESS!') == count, x.stdout + x.stderr


def first_reads(words):
    """For each bit of link in: the number of the first word that reads it, or 0 if none does."""
    reads = lambda w, i: w.d and isa.IN_DATA * 8 + i in (w.a, w.b, w.c) or isa.IN_DATA in w.byte_reads()
    return [next((k for k, w in enumerate(words) if reads(w, i)), 0) for i in range(8)]


class Held:
    """A finished program from its file, in the shape that prove() reads. The compiler's search is not run."""

    def __init__(self, j, files):
        from .compile import Problem
        from .front import Design
        from .place import ports
        from types import SimpleNamespace as Space
        for f in [*files, *tables(files)[0]]:
            if hashlib.sha256(open(f, 'rb').read()).hexdigest() != j['source'].get(os.path.basename(f)): raise RuntimeError(f'{f} is not the source of this program')
        d = Design(files, j['name'], j['parameters'], bool(j.get('clock_pin')))
        self.p = Problem(d, j['fixed_inputs'], after=j['commit'] == AFTER, **ports(j.get('pins'), j.get('clock_pin')))
        if set(j['registers']) != set(d.regs): raise RuntimeError('the registers in the file are not those of the source')
        home = {b: a for n, bits in d.regs.items() for b, a in zip(bits, j['registers'][n], strict=True) if isinstance(a, list)}
        self.L = Space(addr={b: a[0] for b, a in home.items()}, inv={b: a[1] for b, a in home.items()})
        at = j.get('pages') and {int(v): a for v, a in j['pages']['address_of_value'].items()}
        paged = set(d.regs[j['pages']['register']]) if at else set()
        lost = [d.name[q] for q in d.q if q not in home and q not in paged and q not in self.p.facts.const and q in self.p.live]
        if lost: raise RuntimeError(f'the file has no place for {lost}')
        def words(x):
            ws = [isa.Word.decode(int(w, 16)) for w in x]
            if [f'{w.encode():016x}' for w in ws] != x: raise RuntimeError('a word has bits that no instruction uses')
            return ws
        self.n, self.held = j['longest_pass'], j['held']
        ends = lambda size: sorted(at.values())[1:] + [size] if at else [size]
        pages = lambda size: zip(sorted(at.items(), key=lambda x: x[1]) if at else [(None, 0)], ends(size))
        self.reg = at and j['pages']['register']
        if 'sheets' in j:                       # one design over two sheets
            self.sheets, self.images, self.own = [words(x['words']) for x in j['sheets']], [x['image'] for x in j['sheets']], [x['own'] for x in j['sheets']]
            self.addr, self.inv, self.owner, self.links, self.commit = self.L.addr, self.L.inv, {int(a): s for a, s in j['owner'].items()}, j['links'], j['commit']
            if len(self.sheets[0]) != len(self.sheets[1]): raise RuntimeError('the sheets do not have equally many words')
            self.parts = {v: (a, [ws[a:e] for ws in self.sheets], None) for (v, a), e in pages(len(self.sheets[0]))}
            self.longest(max(len(ws[0]) for _, ws, _ in self.parts.values()))
            return
        self.words, self.own = words(j['words']), [j['own']]
        self.image, self.s = j['image'], Space(commit=j['commit'])
        self.parts = {v: (a, self.words[a:e], None) for (v, a), e in pages(len(self.words))}
        self.longest(max(len(w) for _, w, _ in self.parts.values()))

    def longest(self, n):
        if n != self.n: raise RuntimeError(f'the longest pass is {n} words, the file says {self.n}')


def prove(r, files, top, params=None, keep=None):
    """r: result of compile_design. Raises if anything is not proved. Returns a report."""
    from .compile import unit_padding
    pair = hasattr(r, 'sheets')                 # addresses are then 256 * sheet + chip address
    held = r.held if pair or isinstance(r, Held) else list(r.fixed) + unit_padding(r)     # bits that must stay as in the image
    homes, inv, images = (r.addr, r.inv, r.images) if pair else (r.L.addr, r.L.inv, [r.image])
    owner = lambda a: r.owner[a] if pair else 0     # which sheet drives an output, or has the link
    t0 = time.time()
    p = r.p
    tmp = tempfile.TemporaryDirectory()
    d = keep or tmp.name
    os.makedirs(d, exist_ok=True)
    where, ns, ports = cut_source(p.d.script, files, top, d)
    idx = {q: where[p.d.name[q]] for q in p.d.q}
    # ---- ports of the source
    given, conn, con_rst, chip = [], [], [], {}     # chip: static address -> source of the signal
    for n, (dr, w) in ports.items():
        if dr == 'input' and n != 'clk':
            if n in p.fixed: conn.append(f'.{n}({w}\'d{p.fixed[n]})')
            else:
                given.append(f'input [{w - 1}:0] i_{n}')
                # two ports at one pin, the clock and an input, always have the same level
                see = [chip.setdefault(p.inputs[n][i], f'i_{n}[{i}]') for i in range(w)]
                conn.append(f'.{n}(i_{n})' if see == [f'i_{n}[{i}]' for i in range(w)] else f'.{n}({{{", ".join(reversed(see))}}})')
            if n == 'rst': con_rst.append(".rst(1'b1)")
            elif n in p.fixed: con_rst.append(f'.{n}({w}\'d{p.fixed[n]})')
            else: con_rst.append(conn[-1])
        elif dr == 'output': conn.append(f'.{n}(o_{n})')
    if 'clk' in ports: conn.append(".clk(1'b0)"); con_rst.append(".clk(1'b0)")
    outs = '\n'.join(f'  wire [{w - 1}:0] o_{n};' for n, (dr, w) in ports.items() if dr == 'output')
    source = f'source_cut source(.S__(S), .D__(D), {", ".join(conn)});'
    commit = r.commit if pair else r.s.commit if isinstance(r, Held) else AFTER if p.after else r.s.commit
    if (commit == AFTER) != p.after: raise RuntimeError('the file does not say when the pins are shown')
    nl = ',\n    '
    ports_in = {f'i_{n}' for n, (dr, _) in ports.items() if dr == 'input' and n not in p.fixed}

    # ---- facts: true after reset, and kept by every clock
    def value(sig, reg): return '{' + ', '.join(f'{sig}[{idx[b]}]' for b in reversed(p.d.regs[reg])) + '}'

    def fact(sig):
        f = [f"{sig}[{idx[q]}] == 1'b{v}" for q, v in p.facts.const.items()]
        for n, vals in p.facts.sets.items():
            f.append('(' + ' || '.join(f"{value(sig, n)} == {len(p.d.regs[n])}'d{x}" for x in vals) + ')')
        return ' && '.join(f) or "1'b1"
    known = [q for q in p.d.q if q not in p.unset]
    s0 = ["1'b0"] * ns
    for q in p.d.q: s0[idx[q]] = f"1'b{p.init[q]}"
    init = ' && '.join(f"D2[{idx[q]}] == 1'b{p.init[q]}" for q in known) if 'rst' in ports else ''
    head = nl.join([f'input [{ns - 1}:0] S'] + given)
    # Two clocks of reset, from any state at all. For a design with clocks of its own as many as it takes, from the initial values
    long = p.d.reset_clocks; r1 = ', '.join(con_rst); zero = ', '.join(f"1'b{p.d.init.get(q, 0)}" for q in sorted(p.d.q, key=lambda q: -idx[q]))
    begin = f'{{{zero}}}' if p.d.settled else 'S'
    more = ''.join(f'  wire [{ns - 1}:0] R{k}; source_cut r{k}(.S__({f"R{k - 1}" if k else begin}), .D__(R{k}), {r1});\n' for k in range(long - 2))
    open(d + '/facts.v', 'w').write(f"""module proof_facts({head}, output bad);
{outs}
  wire [{ns - 1}:0] D;
  {source}
  assign bad = ({fact('S')}) & !({fact('D')});
endmodule
module proof_start({head}, output bad);
  // {long} clocks of reset
{more}  wire [{ns - 1}:0] D1, D2;
  source_cut a(.S__({f'R{long - 3}' if more else begin}), .D__(D1), {r1});
  source_cut b(.S__(D1), .D__(D2), {r1});
  wire [{ns - 1}:0] S0 = {{{', '.join(reversed(s0))}}};
  assign bad = !({init or "1'b1"}) | !({fact('S0')});
endmodule""")
    ok, log = run(f"""read_json {d}/cut.json
read_verilog -sv {d}/facts.v
flatten proof_facts proof_start
opt -full
sat -verify -show S,bad -prove bad 0 -set-def-inputs proof_facts
sat -verify -show S,bad -prove bad 0 -set-def-inputs proof_start
""", d, 'facts', 2)
    if not ok: raise RuntimeError(f'the facts are not proved, see {d}/facts.log\n{log[-800:]}')

    wrong = loaded_right(r)
    if wrong: raise RuntimeError(f'the loaded program is not the proved one: {wrong}')

    # ---- every page
    img_bit = lambda a: images[a >> 8][(a & 255) >> 3] >> (a & 7) & 1
    passes = [(v, at, words if pair else [words]) for v, (at, words, _) in r.parts.items()]
    addr = {v: at for v, at, _ in passes}
    for v, at, sheets in passes:
        name = 'program' if v is None else f'page{v}'
        ns_, n = len(sheets), len(sheets[0])
        chain(sheets, d, commit)
        m0 = [f'free[{a}]' for a in range(256 * ns_)]
        for a in held: m0[a] = f"1'b{img_bit(a)}"
        for s in range(ns_):
            m0[256 * s] = "1'b1"
            for i in range(8): m0[256 * s + 8 + i] = f"1'b{at >> i & 1}"
        for b, a in homes.items(): m0[a] = f"S[{idx[b]}] ^ 1'b{inv[b]}"
        bad = [f"m1[{a}] != (D[{idx[b]}] ^ 1'b{inv[b]})" for b, a in homes.items()]
        bad += [f'm1[{a}] != m0[{a}]' for a in held]
        if v is None: bad += [f"m1[{256 * s + 15}:{256 * s + 8}] != 8'd{at}" for s in range(ns_)]; here = "1'b1"
        else:
            w = len(p.d.regs[r.reg]); nxt = value('D', r.reg)
            for s in range(ns_): bad.append('!(' + ' | '.join(f"({nxt} == {w}'d{t} & m1[{256 * s + 15}:{256 * s + 8}] == 8'd{a})" for t, a in addr.items()) + ')')
            here = f"{value('S', r.reg)} == {w}'d{v}"
        pop, push = ["1'b0"] * ns_, ["1'b0"] * ns_
        data, to = {}, 0
        for n_, (dr, w) in ports.items():
            if dr != 'output': continue
            for i in range(w):
                a = p.outputs[n_][i]; x = f'o_{n_}[{i}]'
                if a == isa.POP: pop[owner(a)] = x
                elif a == isa.PUSH: push[owner(a)] = x; to = owner(a)
                elif a >= 248: data[a - 248] = x
                else: bad.append(f'pins[{22 * owner(a) + a - 224}] != {"next_" * p.after}{x}')
        # a sheet without the design's link has a link too. Whatever it says must not matter
        valid = [f'other[{s}]' for s in range(ns_)]; ready = [f'other[{2 + s}]' for s in range(ns_)]
        valid[r.links[0] if pair else 0] = chip.get(isa.IN_VALID, "1'b0"); ready[r.links[1] if pair else 0] = chip.get(isa.OUT_READY, "1'b1")
        bad += [f'pop[{s}] != ({x} & in_valid[{s}])' for s, x in enumerate(pop)] + [f'push[{s}] != ({x} & out_ready[{s}])' for s, x in enumerate(push)]
        # what the source sees on link in: the byte, or without one what the program saw in the word that reads it
        seen, src = '', source
        if '.in_data(i_in_data)' in conn:
            at_ = 16 * n * (r.links[0] if pair else 0)
            bits = [f'junk[{at_ + 16 * k + 8 + i}]' for i, k in enumerate(first_reads(sheets[r.links[0] if pair else 0]))]
            seen = f"  wire [7:0] seen = {valid[r.links[0] if pair else 0]} ? i_in_data : {{{', '.join(reversed(bits))}}};"
            src = source.replace('.in_data(i_in_data)', '.in_data(seen)')
        bad += ['|twice', '!(&shape_ok)'] + [f'(push[{to}] & (push_data[{8 * to + i}] != {x}))' for i, x in data.items()]
        bus = lambda b, w: '{' + ', '.join(chip.get(b + i, f'other[{(b + i) & 31}]') for i in reversed(range(w))) + '}'
        # the source once more, in the state that this clock leads to, for pins that are shown after it
        again = '' if not p.after else outs.replace(' o_', ' next_o_') + '\n  source_cut later(.S__(D), .D__(), ' + ', '.join(c.replace('(o_', '(next_o_').replace('(i_in_data)', '(seen)') for c in conn) + ');'
        open(d + '/proof.v', 'w').write(f"""module proof({head},
    input [{256 * ns_ - 1}:0] free, input [31:0] other, input [{16 * n * ns_ - 1}:0] junk, output bad);
{outs}
  wire [{ns - 1}:0] D; wire [{256 * ns_ - 1}:0] m1; wire [{22 * ns_ - 1}:0] pins; wire [{ns_ - 1}:0] pop, push, twice, shape_ok; wire [{8 * ns_ - 1}:0] push_data;
  wire [{256 * ns_ - 1}:0] m0 = {{{', '.join(reversed(m0))}}};
  wire [{ns_ - 1}:0] in_valid = {{{', '.join(reversed(valid))}}}, out_ready = {{{', '.join(reversed(ready))}}};
{seen}
  {src}
{again}
  program_chain chip(.m0(m0), .uio_in({bus(192, 8)}), .ui_in({bus(200, 5)}), .in_valid(in_valid), .out_ready(out_ready),
    .in_data({bus(208, 8)}), .junk(junk), .m1(m1), .pins(pins), .pop(pop), .push(push), .push_data(push_data), .twice(twice), .shape_ok(shape_ok));
  wire [{len(bad) - 1}:0] why = {{{', '.join(f'({b})' for b in reversed(bad))}}};
  assign bad = ({fact('S')}) & ({here}) & (|why);
endmodule""")
        ok, log = run(f"""read_verilog {SRC}/exec.v
read_verilog {d}/chain.v
proc
flatten word_*
delete origami_exec
opt -full word_*
hierarchy -top program_chain
flatten
opt -full
design -stash chain
read_json {d}/cut.json
read_verilog -sv {d}/proof.v
design -import chain -as program_chain program_chain
hierarchy -check -top proof
flatten
opt -full
stat
sat -verify -show S,why -prove bad 0 -set-def-inputs proof
""", d, name, 1)
        if not ok:
            m = re.search(r'\\why\s+\S+\s+\S+\s+([01x]+)', log)
            which = [bad[i] for i, c in enumerate(m.group(1)[::-1]) if c == '1'] if m else log[-600:]
            if seen and 'i_in_valid' in ports_in:
                full = run(f"""read_verilog {SRC}/exec.v
read_verilog {d}/chain.v
proc
flatten word_*
delete origami_exec
hierarchy -top program_chain
flatten
opt -full
design -stash chain
read_json {d}/cut.json
read_verilog -sv {d}/proof.v
design -import chain -as program_chain program_chain
hierarchy -check -top proof
flatten
opt -full
sat -verify -set i_in_valid 1 -prove bad 0 -set-def-inputs proof
""", d, name + '_full_link', 1)[0]
                if full: which = f'only with an empty link, of which it reads a bit twice: {which}'
            raise RuntimeError(f'{name} is not proved, see {d}/{name}.log: {which}')
    return dict(proved=True, seconds=round(time.time() - t0, 1), pages=len(passes), state_bits=len(homes),
                constant_bits=len(p.facts.const), ranges=len(p.facts.sets))
