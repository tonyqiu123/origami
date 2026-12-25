"""Proof that one pass of a program is one clock of the source design.

The left side is the source Verilog, read by Yosys with no other change than cutting its flip-flops.
The right side is the chip's own datapath, src/exec.v, once per program word, with the word as a constant.
For every reachable state, every input and every content of the unused bits, the two must agree on the next
state, the pins at the commit, and the bytes moved on the links. Every pass commits once, in the same word. "Reachable" means the facts listed in the
report, and those are proved here as well: they hold after reset, and one clock keeps them.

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
from .front import YOSYS, yosys_json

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
    p, bad, top = r.p, [], 0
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


def chain(words, d, commit):
    """The program as hardware: one copy of the chip's datapath per word. commit: the word that must copy the pins, and no other."""
    v = []
    for k, w in enumerate(words):
        v.append(f"""module word_{k}(input [183:0] st, input [6:0] fl, input c, input [31:0] si, so,
  output [183:0] st_n, output [6:0] fl_n, output c_n, output [31:0] so_n, output commit, last);
  origami_exec x(.word(64'h{w.encode():016x}), .valid(1'b1), .st(st), .flags(fl), .carry(c), .specin(si), .specout(so),
    .st_n(st_n), .flags_n(fl_n), .carry_n(c_n), .specout_n(so_n), .commit(commit), .last(last), .a_byte());
endmodule""")
    n = len(words)
    v.append(f"""module program_chain(input [255:0] m0, input [7:0] uio_in, input [4:0] ui_in, input in_valid, out_ready, input [7:0] in_data,
  input [{16 * n - 1}:0] junk, output [255:0] m1, output [21:0] pins, output pop, push, output [7:0] push_data, output twice, shape_ok);
  wire [183:0] st [0:{n}]; wire [6:0] fl [0:{n}]; wire c [0:{n}]; wire [31:0] so [0:{n}]; wire [31:0] so_n [0:{n - 1}];
  wire [21:0] pn [0:{n}]; wire [{n - 1}:0] cm, la, po, pu; wire [7:0] pd [0:{n}];
  wire [{n}:0] po_seen, pu_seen, dbl;
  assign st[0] = m0[191:8], fl[0] = m0[7:1], c[0] = m0[207], so[0] = {{m0[255:248], 2'b00, m0[245:224]}};
  assign pn[0] = 22'd0, pd[0] = 8'd0, po_seen[0] = 0, pu_seen[0] = 0, dbl[0] = 0;""")
    for k in range(n):
        # The link byte is only promised while in_valid is 1. The live pins (byte 27) are never promised.
        v.append(f"""  word_{k} w{k}(st[{k}], fl[{k}], c[{k}], {{junk[{16 * k} +: 8], in_valid ? in_data : junk[{16 * k + 8} +: 8], 1'b0, out_ready, in_valid, ui_in, uio_in}}, so[{k}],
    st[{k + 1}], fl[{k + 1}], c[{k + 1}], so_n[{k}], cm[{k}], la[{k}]);
  assign so[{k + 1}] = {{so_n[{k}][31:24], 2'b00, so_n[{k}][21:0]}}, pn[{k + 1}] = cm[{k}] ? so_n[{k}][21:0] : pn[{k}];
  assign po[{k}] = so_n[{k}][22] & in_valid, pu[{k}] = so_n[{k}][23] & out_ready;
  assign pd[{k + 1}] = pu[{k}] ? so_n[{k}][31:24] : pd[{k}];
  assign po_seen[{k + 1}] = po_seen[{k}] | po[{k}], pu_seen[{k + 1}] = pu_seen[{k}] | pu[{k}];
  assign dbl[{k + 1}] = dbl[{k}] | (po_seen[{k}] & po[{k}]) | (pu_seen[{k}] & pu[{k}]);""")
    # The next pass is fetched while the last word but one runs, so the page byte must not change in the last word.
    v.append(f"""  assign m1 = {{so[{n}], 8'd0, 8'd0, c[{n}], 7'd0, 8'd0, st[{n}], fl[{n}], 1'b1}};
  assign pins = pn[{n}], pop = po_seen[{n}], push = pu_seen[{n}], push_data = pd[{n}], twice = dbl[{n}];
  assign shape_ok = (la == {n}'d{1 << (n - 1)}) && (cm == {n}'d{1 << commit}) && (st[{n - 1}][7:0] == st[{n}][7:0]);
endmodule""")
    open(d + '/chain.v', 'w').write('\n'.join(v))


def run(script, d, name, count):
    open(f'{d}/{name}.ys', 'w').write(script)
    x = subprocess.run([tool(YOSYS), '-s', f'{d}/{name}.ys'], capture_output=True, text=True)
    open(f'{d}/{name}.log', 'w').write(x.stdout + x.stderr)
    return x.returncode == 0 and x.stdout.count('SAT proof finished - no model found: SUCCESS!') == count, x.stdout + x.stderr


class Held:
    """A finished program from its file, in the shape that prove() reads. The compiler's search is not run."""

    def __init__(self, j, files):
        from .compile import Problem
        from .front import Design
        from .place import ports
        from types import SimpleNamespace as Space
        for f in files:
            if hashlib.sha256(open(f, 'rb').read()).hexdigest() != j['source'].get(os.path.basename(f)): raise RuntimeError(f'{f} is not the source of this program')
        d = Design(files, j['name'], j['parameters'], bool(j.get('clock_pin')))
        self.p = Problem(d, j['fixed_inputs'], **ports(j.get('pins'), j.get('clock_pin')))
        if set(j['registers']) != set(d.regs): raise RuntimeError('the registers in the file are not those of the source')
        home = {b: a for n, bits in d.regs.items() for b, a in zip(bits, j['registers'][n], strict=True) if isinstance(a, list)}
        self.L = Space(addr={b: a[0] for b, a in home.items()}, inv={b: a[1] for b, a in home.items()})
        at = j['pages'] and {int(v): a for v, a in j['pages']['address_of_value'].items()}
        paged = set(d.regs[j['pages']['register']]) if at else set()
        lost = [d.name[q] for q in d.q if q not in home and q not in paged and q not in self.p.facts.const and q in self.p.live]
        if lost: raise RuntimeError(f'the file has no place for {lost}')
        self.words = [isa.Word.decode(int(w, 16)) for w in j['words']]
        if [f'{w.encode():016x}' for w in self.words] != j['words']: raise RuntimeError('a word has bits that no instruction uses')
        self.reg, self.image, self.held, self.s = at and j['pages']['register'], j['image'], j['held'], Space(commit=j['commit'])
        ends = sorted(at.values())[1:] + [len(self.words)] if at else [len(self.words)]
        self.parts = {v: (a, self.words[a:e], None) for (v, a), e in zip(sorted(at.items(), key=lambda x: x[1]), ends)} if at else {None: (0, self.words, None)}
        self.n = max(len(w) for _, w, _ in self.parts.values())
        if self.n != j['longest_pass']: raise RuntimeError(f"the longest pass is {self.n} words, the file says {j['longest_pass']}")


def prove(r, files, top, params=None, keep=None):
    """r: result of compile_design. Raises if anything is not proved. Returns a report."""
    from .compile import unit_padding
    held = r.held if isinstance(r, Held) else list(r.fixed) + unit_padding(r)     # bits that must stay as in the image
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
                given.append(f'input [{w - 1}:0] i_{n}'); conn.append(f'.{n}(i_{n})')
                for i in range(w): chip[p.inputs[n][i]] = f'i_{n}[{i}]'
            if n == 'rst': con_rst.append(".rst(1'b1)")
            elif n in p.fixed: con_rst.append(f'.{n}({w}\'d{p.fixed[n]})')
            else: con_rst.append(f'.{n}(i_{n})')
        elif dr == 'output': conn.append(f'.{n}(o_{n})')
    if 'clk' in ports: conn.append(".clk(1'b0)"); con_rst.append(".clk(1'b0)")
    outs = '\n'.join(f'  wire [{w - 1}:0] o_{n};' for n, (dr, w) in ports.items() if dr == 'output')
    source = f'source_cut source(.S__(S), .D__(D), {", ".join(conn)});'
    nl = ',\n    '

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
    open(d + '/facts.v', 'w').write(f"""module proof_facts({head}, output bad);
{outs}
  wire [{ns - 1}:0] D;
  {source}
  assign bad = ({fact('S')}) & !({fact('D')});
endmodule
module proof_start({head}, output bad);
  // two clocks of reset from any state at all
  wire [{ns - 1}:0] D1, D2;
  source_cut a(.S__(S), .D__(D1), {', '.join(con_rst)});
  source_cut b(.S__(D1), .D__(D2), {', '.join(con_rst)});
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
    img_bit = lambda a: r.image[a >> 3] >> (a & 7) & 1
    addr = {v: at for v, (at, _, _) in r.parts.items()}
    cells = 0
    for v, (at, words, q) in r.parts.items():
        name = 'program' if v is None else f'page{v}'
        chain(words, d, r.s.commit)
        m0 = [f'free[{a}]' for a in range(256)]
        m0[0] = "1'b1"
        for a in held: m0[a] = f"1'b{img_bit(a)}"
        for i in range(8): m0[8 + i] = f"1'b{at >> i & 1}"
        for b, a in r.L.addr.items(): m0[a] = f"S[{idx[b]}] ^ 1'b{r.L.inv[b]}"
        bad = [f"m1[{a}] != (D[{idx[b]}] ^ 1'b{r.L.inv[b]})" for b, a in r.L.addr.items()]
        bad += [f'm1[{a}] != m0[{a}]' for a in held]
        if v is None: bad.append(f"m1[15:8] != 8'd{at}"); here = "1'b1"
        else:
            w = len(p.d.regs[r.reg]); nxt = value('D', r.reg)
            bad.append('!(' + ' | '.join(f"({nxt} == {w}'d{t} & m1[15:8] == 8'd{a})" for t, a in addr.items()) + ')')
            here = f"{value('S', r.reg)} == {w}'d{v}"
        pop = push = "1'b0"
        data = {}
        for n, (dr, w) in ports.items():
            if dr != 'output': continue
            for i in range(w):
                a = p.outputs[n][i]; s = f'o_{n}[{i}]'
                if a == isa.POP: pop = s
                elif a == isa.PUSH: push = s
                elif a >= 248: data[a - 248] = s
                else: bad.append(f'pins[{a - 224}] != {s}')
        bad += [f'pop != ({pop} & in_valid)', f'push != ({push} & out_ready)', 'twice', '!shape_ok']
        bad += [f'(push & (push_data[{i}] != {s}))' for i, s in data.items()]
        n = len(words)
        bus = lambda b, w: '{' + ', '.join(chip.get(b + i, f'other[{(b + i) & 31}]') for i in reversed(range(w))) + '}'
        open(d + '/proof.v', 'w').write(f"""module proof({head},
    input [255:0] free, input [31:0] other, input [{16 * n - 1}:0] junk, output bad);
{outs}
  wire [{ns - 1}:0] D; wire [255:0] m1; wire [21:0] pins; wire pop, push, twice, shape_ok; wire [7:0] push_data;
  wire [255:0] m0 = {{{', '.join(reversed(m0))}}};
  wire in_valid = {chip.get(isa.IN_VALID, "1'b0")}, out_ready = {chip.get(isa.OUT_READY, "1'b1")};
  {source}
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
            raise RuntimeError(f'{name} is not proved, see {d}/{name}.log: {which}')
    return dict(proved=True, seconds=round(time.time() - t0, 1), pages=len(r.parts), state_bits=len(r.L.addr),
                constant_bits=len(p.facts.const), ranges=len(p.facts.sets))
