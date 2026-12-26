"""The Origami compiler: one clock of a synchronous Verilog design becomes one pass of a program.

  1. front.py reads the design. invariant.py finds flip-flops that never change and small registers' ranges.
  2. Registers become bytes updated by guarded byte operations where that is cheaper, else single bits
     updated by three-input lookup tables.
  3. ABC maps all remaining logic to three-input tables.
  4. A scheduler packs one table and one byte operation into each word, so that nothing is overwritten
     before its last use.
Nothing here has to be trusted: prove.py checks the result against the chip's Verilog and the source.
"""
import bisect
import collections
import copy
import random

from . import isa
from .aig import Aig
from .front import Design, SourceError
from .invariant import find
from .isa import OP, Word
from .resub import shrink

IN_PORTS = {'uio_in': 8 * isa.PIN_UIO, 'ui_in': 8 * isa.PIN_UI, 'in_valid': isa.IN_VALID, 'out_ready': isa.OUT_READY,
            'in_data': 8 * isa.IN_DATA}
OUT_PORTS = {'uio_out': 8 * isa.OUT, 'uio_oe': 8 * isa.OE, 'uo_out': 8 * isa.UO, 'in_ready': isa.POP,
             'out_valid': isa.PUSH, 'out_data': 8 * isa.OUT_DATA}
STATE_BYTES = range(2, 24)
COMMITS = [*range(1, 14), *range(16, 80, 4), *range(80, 250, 10)]      # words in which the pins may be copied. Early is better, late only if nothing else works
WIDTH = 256                     # random vectors used to guess, SAT decides


class CompileError(Exception):
    pass


# Addresses while the compiler works. One sheet uses the chip's own numbers. For a design that is spread over two sheets, registers first get
# places on a sheet of unlimited size (state bytes from 32, flags from bit 2048), and split.py then turns them into 256 * sheet + chip address.
FAR_BYTES, FAR_FLAGS = range(32, 224), range(2048, 2062)
def is_flag(a): return a < 8 or a >= FAR_FLAGS[0]
def can_index(byte): return 2 <= byte <= 9 or byte >= FAR_BYTES[0]


# ---------------------------------------------------------------- operations

class Op:
    """One slot. dest is ('bit', address), ('temp',), ('flag',) or, for a byte operation, ('byte', Y)."""
    n = 0

    def __init__(self, kind, dest, **k):
        Op.n += 1
        self.id = Op.n
        self.kind, self.dest = kind, dest
        self.ins = []           # table inputs: ('s', bit address) or ('o', Op), each with an inversion
        self.tt = 0
        self.neg = 0            # the stored value is the complement of the logic value
        self.guard = None       # (value, inversion)
        self.data = None        # the same, for the bit that bput writes
        self.fields = {}
        self.deps = []          # (Op, least distance in words)
        self.reads = set()      # bit addresses whose old content is needed
        self.writes = set()
        self.tied = None        # a patch that must share this byte operation's word
        self.then = None        # the operation on the next byte of the same register, which takes this one's carry
        self.first = False      # the first operation of such a chain
        self.onto = None        # a comparison that goes on with the flag of this one, for the next byte of the same register
        self.note = ''
        self.sheet = 0
        self.export = False     # a temporary that the neighbour sheet reads
        self.__dict__.update(k)

    def values(self):
        return [v for v, _ in self.ins] + [x[0] for x in (self.guard, self.data) if x] + ([('o', self.onto)] if self.onto else [])


CARRY = {'addi', 'adci', 'sh', 'crc'}         # byte operations that change the carry
def is_pin(a): return 224 <= a < 246          # an output that a commit shows


# ---------------------------------------------------------------- the design as logic

class Problem:
    def __init__(self, design, fixed=None, keep_rst=False, outputs=None, inputs=None, whole=None, page=None, after=False, level=False):
        """fixed: {input port: constant}. inputs and outputs rename ports of designs that do not use the shell.
        whole, page: a view of the Problem `whole` in which the register page[0] has the value page[1].
        after: a pass shows the pins as they are after its clock edge, as soon as they are ready. Otherwise as they are before it.
        level: with `after`, every page shows them in the same word, so that the time from the clock to the pins doesn't depend on the state."""
        self.d = design
        self.fixed = dict(fixed or {})
        if not keep_rst: self.fixed.setdefault('rst', 0)
        self.inputs = inputs or {p: [a + i for i in range(8)] for p, a in IN_PORTS.items()}
        self.outputs = outputs or {p: [a + i for i in range(8)] for p, a in OUT_PORTS.items()}
        self.whole, self.page = whole, page
        self.args, self.after = dict(fixed=fixed, keep_rst=keep_rst, outputs=outputs, inputs=inputs, after=after, level=level), after
        self.level = level
        self.facts, self.init, self.unset = (whole.facts, whole.init, whole.unset) if whole else find(design, self.fix)
        held = {b: page[1] >> i & 1 for i, b in enumerate(design.regs[page[0]])} if page else {}
        g = self.g = Aig()
        self.src = {}
        self.q_pi = {}                          # q bit -> node
        self.addr_of_pi = {}                    # node -> static bit address, for inputs now, for state later
        for q in design.q:
            if q in self.facts.const: self.src[q] = self.facts.const[q]
            elif q in held: self.src[q] = held[q]
            else:
                l = g.pi(('q', q)); self.src[q] = l; self.q_pi[q] = l >> 1
        at_pin = {}                             # the clock of a design can be a pin that it also reads. That is one input
        for n, (dr, bits) in design.ports.items():
            if dr != 'input' or n == 'clk': continue
            for i, b in enumerate(bits):
                v = self.fix(n, i)
                if v is not None: self.src[b] = v; continue
                if n not in self.inputs: raise CompileError(f'input {n} is not a port of the shell')
                a = self.inputs[n][i]
                if a in at_pin: self.src[b] = at_pin[a]; continue
                l = at_pin[a] = g.pi(('i', n, i)); self.src[b] = l; self.addr_of_pi[l >> 1] = a
        self.lit = design.blast(g, self.src)
        # what is visible, and what that depends on
        self.out = {}                           # static bit address -> literal
        for n, (dr, bits) in design.ports.items():
            if dr != 'output': continue
            if n not in self.outputs: raise CompileError(f'output {n} is not a port of the shell')
            for i, l in enumerate(self.lit(bits)): self.out[self.outputs[n][i]] = l
        d_of = design.d_of()
        self.show = dict(self.out)              # what each output must be when the pass shows it
        if after:
            later = design.blast(g, {**self.src, **{q: self.facts.const[q] if q in self.facts.const else self.lit([d_of[q]])[0] for q in design.q}})
            for n, (dr, bits) in design.ports.items():
                if dr == 'output': self.show.update({a: l for a, l in zip(self.outputs[n], later(bits)) if is_pin(a)})
        live, todo = set(), g.support(self.out.values())
        node_q = {n: q for q, n in self.q_pi.items()}
        while todo:
            n = todo.pop()
            if n in node_q and n not in live:
                live.add(n); todo |= g.support(self.lit([d_of[node_q[n]]])) - live
        self.least = None                       # the fewest operations of a pass, (tables, byte operations), for the message if there is no program
        self.live = [q for q in design.q if q in self.q_pi and self.q_pi[q] in live] if not whole else [q for q in whole.live if q not in held]
        self.dbits = d_of
        self.d_lit = {q: self.lit([d_of[q]])[0] for q in self.live}
        self.regs = {n: bits for n, bits in design.regs.items() if any(q in self.d_lit for q in bits)}
        # assumptions for SAT and samples
        self.sat = g.solver()
        self.assume = []
        for n, vals in self.facts.sets.items():
            bits = design.regs[n]
            self.assume.append(g.any_([self.value_is(bits, v) for v in vals]))
        for a in self.assume: self.sat.add([a])
        self.samples = self.make_samples(random.Random(1))
        self.loose = self.loose_bits()
        self.tests = {}                         # literal of a comparison -> the input that stands for it, see map_tests

    def loose_bits(self):
        """Addresses of the bits of link in that can change something while in_valid is 0. Many designs load a byte all the time and use it only if it was one."""
        g, a_of = self.g, {a: n for n, a in self.addr_of_pi.items()}
        if isa.IN_VALID not in a_of: return []
        out, all_ = [], [*self.d_lit.values(), *(l for a, l in self.show.items() if a < 248), *(g.and_(self.show.get(isa.PUSH, 0), l) for a, l in self.show.items() if a >= 248)]
        for a in range(8 * isa.IN_DATA, 8 * isa.IN_DATA + 8):
            if a not in a_of: continue
            hit = [l for l in all_ if a_of[a] in g.support([l])]
            diff = g.any_([g.xor(x, y) for x, y in zip(*(g.subst(hit, {a_of[a]: v}) for v in (0, 1)))])
            if hit and self.sat.sat([diff, 2 * a_of[isa.IN_VALID] ^ 1]): out.append(a)
        return out

    def successors(self):
        """[(value, literal that is true when it comes next)] for the register this page is about."""
        name, now = self.page
        bits = self.d.regs[name]
        nxt = self.lit([self.dbits[b] for b in bits])
        out = []
        for v in self.facts.sets.get(name) or range(1 << len(bits)):
            l = self.g.all_([x ^ (v >> i & 1) ^ 1 for i, x in enumerate(nxt)])
            if v != now and self.sat.sat([l]): out.append((v, l))
        return out

    def fix(self, n, i):
        return self.fixed[n] >> i & 1 if n in self.fixed else None

    def value_is(self, bits, v):
        return self.g.all_([self.src[b] ^ (v >> i & 1) ^ 1 for i, b in enumerate(bits)])

    def make_samples(self, rng, width=WIDTH):
        v = {n: rng.getrandbits(width) for n in self.g.pis}
        for name, vals in self.facts.sets.items():
            pick = [rng.choice(vals) for _ in range(width)]
            for i, b in enumerate(self.d.regs[name]):
                if b in self.q_pi: v[self.q_pi[b]] = sum((p >> i & 1) << j for j, p in enumerate(pick))
        return v

    def true(self, lits, given=()):
        """Do all literals hold whenever `given` holds, in every reachable state?"""
        return all(l == 1 or not self.sat.sat(list(given) + [l ^ 1]) for l in lits)

    # ---- choices of a register's next value
    def leaves(self, dbits, limit=24):
        """Split a chunk of next-state bits into [(condition, bits)] along its two-way choices."""
        g, drv, cells = self.g, self.d.drv, self.d.cells
        out = []

        def mux(b):
            if b in drv:
                c = cells[drv[b][0]]
                if c['type'] in ('$mux', '$_MUX_'): return c['connections'], drv[b][1]

        def go(bits, cond, known):
            if len(out) > limit: return
            for b in bits:
                m = mux(b)
                if m: s = m[0]['S'][0]; break
            else:
                out.append((cond, bits)); return
            sl = self.lit([s])[0]
            for v in (0, 1):
                val = known.get(sl, sl if sl < 2 else None)
                if val is not None and val != v: continue
                c = g.and_(cond, sl ^ v ^ 1)
                if c == 0: continue
                nb = []
                for b in bits:
                    m = mux(b)
                    nb.append(m[0]['B' if v else 'A'][m[1]] if m and self.lit([m[0]['S'][0]])[0] == sl else b)
                go(nb, c, {**known, sl: v, sl ^ 1: 1 - v})
        go(list(dbits), 1, {})
        return out if len(out) <= limit else None


# ---------------------------------------------------------------- byte registers

class Unit:
    """Up to eight neighbouring bits of a register, kept in one byte. low: the bits of the bytes below it, for a register with more than one."""

    def __init__(self, p, name, bits, part, low=()):
        self.p, self.name, self.part, self.low = p, name, part, low
        self.q, self.wide = bits, False         # wide: the register has more bytes
        self.cur = [p.src[b] for b in bits] + [0] * (8 - len(bits))
        self.live = [i for i, b in enumerate(bits) if b in p.d_lit]
        self.free = [i for i, b in enumerate(bits) if b not in p.d_lit and p.src[b] > 1]    # nobody looks at these, so they may get any value
        self.home = None
        self.choices, self.after = None, {}     # after: {number of a choice: the choices whose operations must be done before its own}

    @property
    def patchy(self):
        """An operation needs tables for most of its bits. The byte is then not better than single bits at first sight, but the search may find it is."""
        return any(len(pt) > min(4, max(1, len(self.live) // 2)) for _, _, _, pt in self.choices)

    def analyse(self, bytes_, assume=1):
        """Find guarded byte operations for every choice. bytes_: {name: 8 literals} that can be copied from.
        Returns [(guard, op, params, patches)] or None."""
        p, g = self.p, self.p.g
        dbits = [p.dbits[b] for b in self.q]
        lv = p.leaves(dbits)
        if lv is None: return None
        merged = {}
        for cond, bits in lv:
            cond = g.and_(cond, assume)
            if not p.sat.sat([cond]): continue
            v = tuple(p.lit(bits) + [0] * (8 - len(bits)))
            merged[v] = g.or_(merged.get(v, 0), cond)
        res = {}
        for v, cond in merged.items():
            same = [i for i in self.live if v[i] != self.cur[i]]
            if not same: continue               # keeps its value
            ways = self.ways(v, cond, bytes_)
            if ways is None: return None
            for k, c in ways: res[k] = g.or_(res.get(k, 0), c)
        full = [p.d_lit.get(b, None) for b in self.q]
        conds, self.after = settle(p, [(c, {0: self.right(self.result(op, par, bytes_), patches, full)}, self.covers(op, par, patches)) for (op, par, patches), c in res.items()])
        return [(c, op, par, list(patches)) for (op, par, patches), c in zip(res, conds)]

    def covers(self, op, par, patches):
        """Does this operation write the whole byte, whatever is in it? Then it can come after another one and undo it. A copy of the byte onto itself, with a new bit, does not."""
        g = self.p.g
        return (op == 'ldi' or op == 'mov' and par != self.name) and not g.support([l for _, l in patches if l > 1]) & {l >> 1 for l in self.cur if l > 1}

    def right(self, res, patches, full):
        """Is this result, with the patches, what the byte becomes?"""
        g = self.p.g
        want = [f if f is not None else None if i in self.free else self.cur[i] for i, f in enumerate(full)] + [0] * (8 - len(full))
        res = list(res)
        for i, l in patches: res[i] = l
        return g.all_([g.xor(r, w) ^ 1 for r, w in zip(res, want) if w is not None])

    def ways(self, v, cond, bytes_):
        """[((operation, parameters, patches), condition)] that make v, or None."""
        m = self.match(list(v), cond, bytes_)
        res = [(m, cond)]
        if m is None or m[2]:                   # an upper byte of a counter moves only if there is a carry
            split = [(self.match(w, c, bytes_), c) for c, w in self.steps(v, cond) if any(w[i] != self.cur[i] for i in self.live)]
            if split and all(x and len(x[2]) <= (len(m[2]) if m else 8) for x, _ in split): res = split
            elif m is None: return None
        return [((op, par, tuple(patches)), c) for (op, par, patches), c in res]

    def steps(self, v, cond):
        """v as the present value plus one of two neighbouring numbers: [(condition, 8 literals)], or nothing. Which one it is depends on the carry
        out of the lower bytes, and most often that is just: all lower bits are 1, or all are 0."""
        p, g, cur, live = self.p, self.p.g, self.cur, self.live
        n = max(live) + 1
        if not self.low or live != list(range(n)): return []
        sig = g.sim(p.samples, [v[i] for i in live] + cur[:n], WIDTH)
        num = lambda S, j: sum((x >> j & 1) << i for i, x in enumerate(S))
        seen = collections.Counter((num(sig[:n], j) - num(sig[n:], j)) % (1 << n) for j in range(WIDTH))
        few = [d for d, _ in seen.most_common(2)]
        plus = lambda d: g.add(cur[:n], [d >> i & 1 for i in range(n)])[0]
        for a in dict.fromkeys([0, (1 << n) - 1, *few, *((d - 1) % (1 << n) for d in few)]):
            more = g.xor(g.xor(v[0], cur[0]), a & 1)            # 1: a + 1 is added, 0: a
            lo, hi = plus(a), plus((a + 1) % (1 << n))
            if not p.true([g.xor(v[i], g.mux(more, lo[i], hi[i])) ^ 1 for i in live], [cond]): continue
            ones, zeros = (g.all_([g.all_([p.src[b] ^ x for b in part]) for part in self.low]) for x in (0, 1))
            more = next((k for k in (ones, ones ^ 1, zeros, zeros ^ 1) if p.true([g.xor(more, k) ^ 1], [cond])), more)
            both = [(g.and_(cond, more), hi), (g.and_(cond, more ^ 1), lo)]
            return [(c, w + cur[n:]) for c, w in both if p.sat.sat([c])]
        return []

    def result(self, op, par, bytes_):
        g, c = self.p.g, self.cur
        if op == 'ldi': return [par >> i & 1 for i in range(8)]
        if op == 'addi': return g.add(c, [(par & 255) >> i & 1 for i in range(8)])[0]
        if op == 'mov': return list(bytes_[par])
        if op == 'bput':
            ix, inv, data = self.p.index[par[0]], par[1], par[2]
            return [g.mux(g.all_([x ^ ((i ^ inv) >> b & 1) ^ 1 for b, x in enumerate(ix)]), c[i], data) for i in range(8)]
        if op == 'shr': return c[1:] + [{0: 0, 1: 1, 3: c[0]}[par]]
        if op == 'shl': return [{0: 0, 1: 1, 3: c[7]}[par]] + c[:7]

    def match(self, v, cond, bytes_):
        p, g = self.p, self.p.g
        if all(l < 2 for l in v): return 'ldi', sum(l << i for i, l in enumerate(v)), []
        names = list(bytes_)
        sig = g.sim(p.samples, v + self.cur + [b for n in names for b in bytes_[n]], WIDTH)
        V, C, rest = sig[:8], sig[8:16], sig[16:]
        live = self.live
        cand = []
        num = lambda S, j: sum((S[i] >> j & 1) << i for i in live)
        mask = sum(1 << i for i in live)
        diffs = {(num(V, j) - num(C, j)) & mask for j in range(64)}
        top = max(live) + 1
        if len(diffs) <= 2 and live == list(range(top)):
            for d in diffs:
                for c in (d, d - (1 << top)):
                    if -16 <= c <= 15 and c: cand.append(('addi', c))
        for f in (0, 1, 3): cand += [('shr', f), ('shl', f)]
        cand.append(('ldi', sum((v[i] == 1) << i for i in live)))       # a constant, and patches for the rest
        for k, n in enumerate(names):
            if sum(V[i] == rest[8 * k + i] for i in live) >= len(live) - 2: cand.append(('mov', n))
        sup = g.support(v)
        for n, ix in p.index.items():
            if n == self.name or not all(l < 2 or l >> 1 in sup for l in ix) or all(l < 2 for l in ix): continue
            for inv in (0, 7):                  # the bit that would land in bit 0 is the data
                data = g.subst([v[0]], {l >> 1: inv >> b & 1 for b, l in enumerate(ix) if l > 1})[0]
                cand.insert(0, ('bput', (n, inv, data)))
        best = None
        for op, par in cand:
            r = self.result(op, par, bytes_)
            bad = [i for i in range(8) if i in live and v[i] != r[i] and not p.true([g.xor(v[i], r[i]) ^ 1], [cond])]
            # bits that hold no state must stay as they are. If a short counter runs over, the bit above it is put right
            spilt = [i for i in range(8) if i not in live and i not in self.free and r[i] != self.cur[i] and not p.true([g.xor(r[i], self.cur[i]) ^ 1], [cond])]
            if spilt and (op != 'addi' or len(spilt) > 1): continue
            if op in ('addi', 'bput') and bad: continue
            if best is None or len(bad) + len(spilt) < len(best[2]): best = (op, par, [(i, v[i]) for i in bad] + [(i, self.cur[i]) for i in spilt])
            if not bad and not spilt: break
        return best


def relax(p, cond, ok, others):
    """Drop parts of a guard that do not matter. ok: the operation would do the right thing. others: another operation runs."""
    g = p.g

    def fine(c): return not p.sat.sat([c, ok ^ 1]) and not p.sat.sat([c, others])
    terms, stack = [], [cond]
    while stack:
        l = stack.pop()
        f = g.fan[l >> 1]
        if f and not l & 1: stack += list(f)
        else: terms.append(l)
    if len(terms) > 40: return cond
    for t in sorted(terms, key=lambda l: -len(g.cone([l]))):
        rest = [x for x in terms if x != t]
        if len(rest) < len(terms) and fine(g.all_(rest)): terms = rest
    return g.all_(terms)


def settle(p, ops):
    """The guards of the operations on a byte, or on the bytes of one register, as simple as they can be. ops: [(condition, {byte: the literal that says if the
    operation does the right thing for it}, does it write the whole byte whatever is there)]. Returns (guards, {number: numbers that must come before it}).

    One way is that only one operation runs. The other way uses that a load undoes what was there: `if (a) x <= 0; else x <= x + 1` can add every time, and then
    load the 0 if a is 1. The first operation then needs no guard, or a simpler one."""
    g, n = p.g, range(len(ops))
    alone = [c for c, _, _ in ops]
    meet = lambda i, j: i != j and bool(ops[i][1].keys() & ops[j][1].keys())
    for j in n: alone[j] = relax(p, alone[j], g.all_(ops[j][1].values()), g.any_([alone[i] for i in n if meet(i, j)]))
    order = [j for j in n if not ops[j][2]] + sorted((j for j in n if ops[j][2]), key=lambda j: -len(g.cone([ops[j][0]])))
    late = [c for c, _, _ in ops]
    for at in reversed(n):
        j = order[at]
        hidden = {k: g.any_([late[i] for i in order[at + 1:] if ops[i][2] and k in ops[i][1]]) for k in ops[j][1]}
        others = g.any_([late[i] for i in n if meet(i, j) and not ops[i][2]]) if not ops[j][2] else 0
        late[j] = relax(p, late[j], g.all_([g.or_(ok, hidden[k]) for k, ok in ops[j][1].items()]), others)
    cost = lambda cs: (len(g.cone([c for c in cs if c > 1])), -cs.count(1))         # an operation without a guard can stand in any word
    if cost(late) >= cost(alone): return alone, {}
    after = {order[b]: [order[a] for a in range(b) if meet(order[a], order[b]) and p.sat.sat([late[order[a]], late[order[b]]])] for b in n if ops[order[b]][2]}
    return late, {j: x for j, x in after.items() if x}


class Linked(Unit):
    """A byte of a register with several, where some operations run through all of them and hand the carry on."""

    def __init__(self, base, choices, after):
        self.__dict__.update({k: v for k, v in base.__dict__.items() if k != 'home'})
        self.base, self.choices, self.after = base, choices, after

    @property
    def home(self): return self.base.home


def link(p, parts, bytes_):
    """The bytes of one register as Linked units, or None if no operation runs through all of them. A counter then needs one guard and no test for a carry,
    and a shift needs no table to bring a bit from one byte to the next. The choice of such an operation is (guard, 'chain', (operation, B, number, place in the chain), patches)."""
    g, m = p.g, len(parts)
    lv = p.leaves([p.dbits[b] for u in parts for b in u.q])
    if m < 2 or lv is None or any(len(u.q) != 8 for u in parts[:-1]) or parts[0].low: return None
    pad = 8 * m - sum(len(u.q) for u in parts)
    cur = [x for u in parts for x in u.cur]
    live = [8 * k + i for k, u in enumerate(parts) for i in u.live]
    free = {8 * k + i for k, u in enumerate(parts) for i in u.free}
    merged = {}
    for cond, bits in lv:
        if not p.sat.sat([cond]): continue
        v = tuple(p.lit(bits) + [0] * pad)
        merged[v] = g.or_(merged.get(v, 0), cond)
    n, chains, single = max(live) + 1, {}, [{} for _ in parts]

    def through(v, cond):
        """(operation, number, patches, result without them) that makes v out of cur in one go."""
        ways = [('shl', 0), ('shr', 0), ('shl', 1), ('shr', 1)]
        if live == list(range(n)):
            sig = g.sim(p.samples, [v[i] for i in live] + cur[:n], WIDTH)
            num = lambda S, j: sum((x >> j & 1) << i for i, x in enumerate(S))
            seen = collections.Counter((num(sig[:n], j) - num(sig[n:], j)) % (1 << n) for j in range(WIDTH))
            for d in dict.fromkeys([1, (1 << n) - 1, *(d for d, _ in seen.most_common(2))]):
                for c in (d, d - (1 << n)):
                    if -16 <= c <= 15 and c: ways.insert(0, ('add', c))
        best = None
        for op, x in ways:
            r = g.add(cur, [x >> i & 1 for i in range(8 * m)])[0] if op == 'add' else [x] + cur[:-1] if op == 'shl' else cur[1:] + [x]
            want = [v[i] if i in live else r[i] if i in free else cur[i] for i in range(8 * m)]
            bad = []
            for i in range(8 * m):
                if r[i] != want[i] and not p.true([g.xor(r[i], want[i]) ^ 1], [cond]): bad.append((i, want[i]))
                if len(bad) > (1 if op == 'add' else 2): break
            else:
                if best is None or len(bad) < len(best[2]): best = op, x, tuple(bad), r
                if not bad: break
        return best

    for v, cond in merged.items():
        if all(v[i] == cur[i] for i in live): continue
        t = None if all(v[i] < 2 for i in live) else through(v, cond)
        if t:
            k = t[:3]
            chains[k] = g.or_(chains.get(k, (0, 0))[0], cond), t[3]
            continue
        for u, res, k in zip(parts, single, range(m)):
            w = list(v[8 * k:8 * k + 8])
            for key, c in (u.ways(w, cond, bytes_) or ((None, 0),)) if any(w[i] != u.cur[i] for i in u.live) else ():
                if key is None: return None
                res[key] = g.or_(res.get(key, 0), c)
    if not chains: return None
    full = [[p.d_lit.get(b) for b in u.q] for u in parts]
    own = [[[(i - 8 * k, l) for i, l in patches if i >> 3 == k] for k in range(m)] for _, _, patches in chains]
    ops = [(cond, {k: u.right(r[8 * k:8 * k + 8], mine[k], full[k]) for k, u in enumerate(parts)}, False) for (cond, r), mine in zip(chains.values(), own)]
    alone = [(k, *key) for k, res in enumerate(single) for key in res]
    ops += [(single[k][op, par, patches], {k: parts[k].right(parts[k].result(op, par, bytes_), patches, full[k])}, parts[k].covers(op, par, patches)) for k, op, par, patches in alone]
    conds, before = settle(p, ops)
    out, here = [[] for _ in parts], [[] for _ in parts]        # here: the numbers in ops of the choices of each byte
    for c, ((op, x, patches), mine) in enumerate(zip(chains, own)):
        for k in range(m):
            place = m - 1 - k if op == 'shr' else k
            if op == 'add': f = ('adci' if place else 'addi', (-1 if x < 0 else 0) if place else x)
            else: f = (op, 2 if place else x)       # 2: the carry comes in
            out[k].append((conds[c], 'chain', (*f, (parts[0].name, c), place), mine[k])); here[k].append(c)
    for c, (k, op, par, patches) in enumerate(alone, len(chains)): out[k].append((conds[c], op, par, list(patches))); here[k].append(c)
    return [Linked(u, ch, {i: [ns.index(x) for x in before[c]] for i, c in enumerate(ns) if c in before}) for u, ch, ns in zip(parts, out, here)]


def links(p, units, bytes_):
    """[(bytes of a register, the same bytes as Linked units)]"""
    regs = {}
    for u in units:
        if not isinstance(u, Crc) and u.wide: regs.setdefault(u.name.rsplit('[', 1)[0], []).append(u)
    out = []
    for us in regs.values():
        us.sort(key=lambda u: u.part)
        if [u.part for u in us] == list(range(len(us))):
            l = link(p, us, bytes_)
            if l: out.append((us, l))
    return out


def first(ok, groups):
    """The units to begin the search with."""
    return [u for u in ok if not u.patchy and not any(u in us for us, _ in groups)] + [u for _, linked in groups for u in linked]


def moves(sel, ok, groups):
    """Every choice of units that differs from sel in one register: bits, bytes, or linked bytes."""
    names = {u.name for u in sel if isinstance(u, Linked)}
    for u in ok:
        if u in sel:
            if u.choices: yield 'bits ' + u.name, [x for x in sel if x is not u]
        elif u.name not in names: yield 'byte ' + u.name, sel + [u]
    for us, linked in groups:
        if linked[0] in sel: yield 'not linked ' + us[0].name, [x for x in sel if x not in linked] + [u for u in us if u in ok]
        else: yield 'linked ' + us[0].name, [x for x in sel if x not in us] + linked


class Crc(Unit):
    """A whole register that is updated by the CRC operation. It fills bytes 4 to 7 from the top, and its polynomial is a constant in bytes 8 to 11.
    A register that shifts right is stored back to front."""
    HOME, POLY = 4, 8

    def __init__(self, p, name, bits, back, poly):
        row = bits[::-1] if back else list(bits)
        self.p, self.name, self.part, self.back, self.poly = p, name, None, back, poly
        self.pad = 32 - len(row)
        self.q = [None] * self.pad + row
        self.cur = [0] * self.pad + [p.src[b] for b in row]
        self.live, self.free = list(range(self.pad, 32)), []
        self.home, self.choices, self.after = Crc.HOME, None, {}

    def analyse(self, bytes_, assume=1):
        """[(guard, 'crc', (polynomial, data), patches) or (guard, 'ldi', constant, [])], or None."""
        p, g = self.p, self.p.g
        lv = p.leaves([p.dbits[b] for b in self.q[self.pad:]])
        if lv is None: return None
        res = {}
        for cond, bits in lv:
            cond = g.and_(cond, assume)
            if not p.sat.sat([cond]): continue
            v = [0] * self.pad + p.lit(bits)
            if v == self.cur: continue
            if all(l < 2 for l in v): k = 'ldi', sum(l << i for i, l in enumerate(v)), ()
            else:
                m = self.step(v, cond)
                if m is None or self.poly not in (None, m[0]): return None
                self.poly = m[0]; k = 'crc', m[:2], m[2]
            res[k] = g.or_(res.get(k, 0), cond)
        full, out = [p.d_lit.get(b) for b in self.q], []
        for k, cond in res.items():
            others = g.any_([c for x, c in res.items() if x is not k])
            out.append((relax(self.p, cond, self.right(self.result(*k[:2], bytes_), k[2], full), others), *k[:2], list(k[2])))
        return out

    def step(self, v, cond):
        """(polynomial, data, patches) if v is one step of a shift register with feedback."""
        p, g, c = self.p, self.p.g, self.cur
        x = {i: g.xor(v[i], c[i - 1] if i > self.pad else 0) for i in self.live}
        sig = dict(zip(x, g.sim(p.samples, [x[i] for i in x] + [cond], WIDTH)))
        on = g.sim(p.samples, [cond], WIDTH)[0]
        seen = [sig[i] & on for i in self.live if sig[i] & on]
        if not seen: return None
        fb = x[max(self.live, key=lambda i: seen.count(sig[i] & on) if sig[i] & on else 0)]
        poly, bad = 0, []
        for i in self.live:
            if p.true([x[i] ^ 1], [cond]): continue
            if p.true([g.xor(x[i], fb) ^ 1], [cond]): poly |= 1 << i
            else: bad.append((i, v[i]))
        if len(bad) > 3 or poly.bit_count() < 2: return None
        data = g.xor(fb, c[31])
        for n in sorted(g.support([data])):         # most often it is just one input or flip-flop
            for l in (2 * n, 2 * n + 1):
                a, b = g.sim(p.samples, [l, data], WIDTH)
                if (a ^ b) & on == 0 and p.true([g.xor(l, data) ^ 1], [cond]): return poly, l, tuple(bad)
        return poly, data, tuple(bad)

    def result(self, op, par, bytes_):
        g, c = self.p.g, self.cur
        if op == 'ldi': return [par >> i & 1 for i in range(32)]
        fb = g.xor(c[31], par[1])
        return [g.xor(c[i - 1] if i else 0, fb if par[0] >> i & 1 else 0) for i in range(32)]


def find_crc(views, name):
    """The register `name` as a Crc unit, if one page or more can update it with the CRC operation. views: the logic of each page."""
    bits = views[0].regs.get(name, [])
    if not 5 <= len(bits) <= 32 or any(b not in views[0].d_lit for b in bits): return None
    for back in (False, True):
        for q in views:
            u = Crc(q, name, bits, back, None)
            if any(op == 'crc' for _, op, _, _ in u.analyse({}) or ()): return u


def crc_registers(p, page=None):
    """Names of the registers that the CRC operation can update."""
    skip = set(p.d.regs[page]) if page else set()
    views = [p] if not page else [Problem(p.d, whole=p, page=(page, v), **p.args) for v in p.facts.sets.get(page) or range(1 << len(skip))]
    return [n for n, bits in p.regs.items() if not set(bits) & skip and find_crc(views, n)]


class PageUnit:
    """The next page, as if it were a register whose values are addresses."""

    def __init__(self, p):
        self.p, self.name, self.q, self.home = p, 'page', [], isa.PAGE
        next_ = p.successors()
        conds, self.after = settle(p, [(l, {0: l}, True) for _, l in next_])
        self.choices = [(c, 'ldi', ('page', v), []) for c, (v, _) in zip(conds, next_)]


# ---------------------------------------------------------------- choosing homes and building operations

class Layout:
    """Where every flip-flop lives. The same for every page of a program."""

    def __init__(self):
        self.addr = {}          # q bit -> bit address
        self.inv = {}           # q bit -> 1 if stored inverted
        self.free = []          # bit addresses for temporaries
        self.flags = []         # flag bits for temporaries
        self.far = False        # for two sheets


def room_for(p, skip, sheets):
    """Stops at once if the state is too much for the best packing: a sheet has bytes 2 to 23 and seven flags for it, and a register that drives a pin lives there."""
    shown = {l >> 1 for a, l in p.out.items() if l > 1 and p.g.is_pi(l) and a not in (isa.POP, isa.PUSH)}
    n, room = sum(p.q_pi[q] not in shown for q in p.live if q not in skip), sheets * (8 * len(STATE_BYTES) + 7)
    if n > room: raise CompileError(f'{n} bits of state that drive no pin, {"two sheets have" if sheets == 2 else "one sheet has"} room for {room}')


def layout(p, units, in_flags, skip=(), far=False):
    """Give every live flip-flop a place. Flip-flops that drive a port directly live in the port's register."""
    L = Layout(); L.far = far
    where = {}
    for a, l in p.out.items():
        if l > 1 and p.g.is_pi(l) and a not in (isa.POP, isa.PUSH): where.setdefault(l >> 1, []).append((a, l & 1))
    used = set(p.out)
    bytes_ = list(FAR_BYTES if far else STATE_BYTES)
    unit_bits = set()
    wide = [u for u in units if isinstance(u, Crc)]
    for u in wide:
        bytes_ = [b for b in bytes_ if not Crc.HOME <= b < Crc.POLY + 4]
        for i in u.live: L.addr[u.q[i]] = 8 * u.home + i; L.inv[u.q[i]] = 0
        unit_bits |= set(u.q)
    units = [u for u in units if not isinstance(u, Crc)]
    needed = indexers(p, units) | {par[0] for u in units for _, op, par, _ in u.choices or () if op == 'bput'}
    for u in sorted(units, key=lambda u: (u.name not in needed, len(u.live) > 5)):
        # a whole byte that is a port
        spots = [set((a >> 3) for a, inv in where.get(l >> 1, []) if not inv and a & 7 == i) for i, l in enumerate(u.cur) if l > 1]
        both = set.intersection(*spots) if spots else set()
        port_only = [b for b in both if all((8 * b + i) in p.out for i in range(8))]
        if not (port_only and len(u.live) == 8) and not bytes_: raise CompileError('more registers than one sheet has bytes')
        u.home = port_only[0] if port_only and len(u.live) == 8 else bytes_.pop(0)
        for i in u.live: L.addr[u.q[i]] = 8 * u.home + i; L.inv[u.q[i]] = 0
        unit_bits |= set(u.q)
    singles = [q for q in p.live if q not in unit_bits and q not in skip]
    flags = list(FAR_FLAGS if far else range(1, 8))
    gen = [8 * b + i for b in bytes_ for i in range(8)]
    for q in singles:
        w = [x for x in where.get(p.q_pi[q], []) if x[0] in p.out]
        if w: L.addr[q], L.inv[q] = w[0]
        elif q in in_flags and flags: L.addr[q], L.inv[q] = flags.pop(0), 0
        else:
            if not gen: raise CompileError('more state than one sheet holds')
            L.addr[q], L.inv[q] = gen.pop(0), 0
    L.flags, L.free = flags, gen
    return L


class Program:
    """The operations of one pass, before scheduling."""

    def __init__(self, p, L, units, effort=1, homes_of=None, small=None, tests=False, first=False):
        """tests: comparisons of bytes with constants are byte operations from the start, and not only where resub.py finds a use for one.
        first: the logic of the pins gets as few tables as it can, and the rest may only use them. Shared logic is shorter as a whole, but the pins wait longer for it."""
        g = p.g
        self.p, self.L, self.ops = p, L, []
        node_addr = dict(p.addr_of_pi)
        node_inv = {}
        for q, a in L.addr.items(): node_addr[p.q_pi[q]] = a; node_inv[p.q_pi[q]] = L.inv[q]
        # A register without any effect has no place. With the page register held, the logic can still name it, because it is not simplified in the same way. Any value will do then
        for q in p.q_pi.keys() - set(p.live) - L.addr.keys(): node_addr[p.q_pi[q]] = isa.ONE; node_inv[p.q_pi[q]] = p.init[q] ^ 1
        unit_bits = {b for u in units for b in u.q}
        byte_home = {u.name: u.home for u in (homes_of or units)}
        units = list(units)
        if p.page:
            t = PageUnit(p); units.append(t)
        # ---- targets for the table mapper
        want = []                               # (literal, what)
        for q in p.live:
            if q not in unit_bits and p.d_lit[q] != p.src[q]: want.append((p.d_lit[q], ('q', q)))
        for u in units:
            for k, (cond, op, par, patches) in enumerate(u.choices):
                if cond > 1: want.append((cond, ('guard', u, k)))
                for i, l in patches:
                    if l > 1: want.append((l, ('patch', u, k, i)))
                if op in ('bput', 'crc') and par[-1] > 1: want.append((par[-1], ('data', u, k)))
        homes = {a: q for q, a in L.addr.items()}
        self.image = {}
        self.port_ops = []
        for a, l in p.out.items():
            if a in homes: continue
            l = p.show[a]
            always = l < 2 and (not p.whole or p.whole.show[a] == l)
            if always and a not in (isa.POP, isa.PUSH): self.image[a] = l     # the strobes clear themselves in every word
            if not always or a in (isa.POP, isa.PUSH): want.append((l, ('port', a)))
        for u in homes_of or units:
            if isinstance(u, Crc): self.image.update({8 * Crc.POLY + i: u.poly >> i & 1 for i in range(32)} | {8 * u.home + i: 0 for i in range(u.pad)})
            else: self.image.update({8 * u.home + i: 1 for i, b in enumerate(u.q) if i not in u.live and i not in u.free and (p.whole or p).src[b] == 1})     # a bit that is always 1
        self.targets = [l for l, _ in want]
        nbytes = sum(len(u.choices) for u in units)
        extras = compares(p, homes_of or units) + bit_reads(p, homes_of or units) if tests or small is not None else []
        size = [len(f) for _, f in extras]

        def tables(which, nbytes, luts=(), outs=(), frozen=()):
            """Tables for some of the targets, next to those that are there already."""
            lits = [self.targets[k] for k in which]
            new, ends = map_tests(p, lits, effort, [l for l, _ in extras], size, nbytes) if tests else g.map_luts(lits, 3, effort)
            base = 1 + max((i for i, _, _ in luts), default=-1)
            ref = lambda r: ('lut', r[1] + base, *r[2:]) if r[0] == 'lut' else r
            luts, outs = [*luts, *((i + base, [ref(x) for x in ins], tt) for i, ins, tt in new)], {**dict(outs), **{k: ref(o) for k, o in zip(which, ends)}}
            if small is not None:
                ks = sorted(outs)
                luts, ends = shrink(p, [self.targets[k] for k in ks], luts, [outs[k] for k in ks], small, extras=[l for l, _ in extras], sizes=size, nbytes=nbytes, frozen=frozen)
                outs = dict(zip(ks, ends))
            return luts, outs
        shown = lambda w: is_pin(w[1]) if w[0] == 'port' else w[0] == 'q' and L.addr[w[1]] in p.out and is_pin(L.addr[w[1]])     # a register can live in the pin's own bit
        pins = [k for k, (_, w) in enumerate(want) if shown(w)] if first else []
        luts, outs = tables(pins, 0) if pins else ([], {})
        luts, outs = tables([k for k in range(len(want)) if k not in pins], nbytes, luts, outs, [i for i, _, _ in luts])
        outs = [outs[k] for k in range(len(want))]
        self.nlut_logic = len(luts)
        self.npins = len(pins)
        # ---- tables
        vals = {}
        by_id = {}

        made = {}

        def value(ref):                         # -> (value, inversion)
            if ref[0] == 'x':
                if ref not in made:
                    o = None
                    for f in extras[ref[1]][1]:             # a wide test takes one operation for each byte, all on the same flag
                        o = Op('byte', ('flag',), note='compare', fields=f, onto=o)
                        o.reads |= {8 * f['A'] + i for i in range(8)} | ({8 * f['index'] + i for i in range(3)} if 'index' in f else set())
                        self.ops.append(o)
                    made[ref] = o
                return ('o', made[ref]), 0
            if ref[0] == 'pi': return ('s', node_addr[ref[1]]), node_inv.get(ref[1], 0)
            o = by_id[ref[1]]
            return ('o', o), 0
        for i, ins, tt in luts:
            o = Op('lut', ('temp',), tt=tt)
            o.ins = [value(x) for x in ins]
            by_id[i] = o; self.ops.append(o)
        taken = set()
        users = {}
        for ref in [x for _, ins, _ in luts for x in ins] + [x[:2] for x in outs]: users[ref] = users.get(ref, 0) + 1

        def table_to(ref, inv, dest):
            """An operation that leaves the literal in dest. Reuses the table that makes it when that is free."""
            # a strobe reads as 0 afterwards, so its table cannot serve anything else
            strobe = dest[0] == 'bit' and dest[1] in (isa.POP, isa.PUSH)
            if ref[0] == 'lut' and ref[1] not in taken and not (strobe and users[ref] > 1):
                o = by_id[ref[1]]; taken.add(ref[1]); o.dest = dest; o.neg = inv
                return o
            o = Op('lut', dest)
            if ref[0] == 'const': o.tt = 0b1 * (ref[1] ^ inv); o.ins = []
            else: o.ins = [value(ref)]; o.tt = 0b01 if inv else 0b10
            self.ops.append(o)
            return o
        lit_ref = {}
        for (l, what), r in zip(want, outs): lit_ref[what] = (r if r[0] == 'const' else r[:2], 0 if r[0] == 'const' else r[2])
        order = sorted(lit_ref, key=lambda w: {'q': 0, 'port': 1, 'guard': 2, 'patch': 3, 'data': 4}[w[0]])
        push = pop = None
        own = {}
        for w in order:
            ref, inv = lit_ref[w]
            if w[0] == 'q':
                q = w[1]; a = L.addr[q]
                o = table_to(ref, inv ^ L.inv[q], ('bit', a)); o.writes = {a}; o.note = 'q'
            elif w[0] == 'port':
                a = w[1]
                if a in (isa.POP, isa.PUSH) and ref == ('const', 0): continue
                o = table_to(ref, inv, ('bit', a)); o.writes = {a}; o.note = 'port'
                if a == isa.POP: pop = o
                elif a == isa.PUSH: push = o
                elif is_pin(a): self.port_ops.append(o)      # a byte for the link does not wait for the commit
        guards = {}                             # literal -> (value, inversion)

        def guard_value(u, k, what='guard'):
            cond = u.choices[k][0] if what == 'guard' else u.choices[k][2][-1]
            if cond < 2: return None if what == 'guard' else (('s', isa.ONE), cond ^ 1)
            if cond in guards: return guards[cond]
            if cond ^ 1 in guards: v, i = guards[cond ^ 1]; return v, i ^ 1
            ref, inv = lit_ref[(what, u, k)]
            if ref[0] == 'x': r = (value(ref)[0], inv)
            elif ref[0] == 'pi':
                a = node_addr[ref[1]]
                if is_flag(a): r = (('s', a), inv ^ node_inv.get(ref[1], 0))
                else:
                    o = table_to(ref, node_inv.get(ref[1], 0), ('flag',)); r = (('o', o), inv)
            else:
                o = by_id[ref[1]]
                if ref[1] in taken:
                    if o.dest[0] == 'bit' and is_flag(o.dest[1]): r = (('o', o), inv ^ o.neg)
                    elif o.dest[0] == 'flag': r = (('o', o), inv)
                    else: o2 = table_to(ref, 0, ('flag',)); r = (('o', o2), inv)
                else: taken.add(ref[1]); o.dest = ('flag',); r = (('o', o), inv)
            guards[cond] = r
            return r

        def data_flag(u, k):
            v, inv = guard_value(u, k, 'data')
            if not inv: return v, 0
            o = Op('lut', ('flag',), tt=0b01, ins=[(v, 0)]); self.ops.append(o)
            return ('o', o), 0
        chains = {}
        for u in units:
            mine, done = [], {}                 # done: the operations of each choice, with its patches
            for k, (cond, op, par, patches) in enumerate(u.choices):
                gv, here = guard_value(u, k), len(self.ops)
                if isinstance(u, Crc) and op == 'ldi':              # one operation for each byte
                    for b in range(u.pad >> 3, 4):
                        o = Op('byte', ('byte', u.home + b), guard=gv, note=u.name, writes={8 * (u.home + b) + i for i in range(8)})
                        o.fields.update(op='ldi', const=par >> 8 * b & 255); self.ops.append(o); mine.append(o)
                    continue
                o = Op('byte', ('byte', u.home), guard=gv, note=u.name)
                f = o.fields
                if op == 'chain':
                    f.update(op='sh', A=u.home, B=(par[0] == 'shl') | par[1] << 1) if par[0][:2] == 'sh' else f.update(op=par[0], A=u.home, B=par[1] & 31)
                    chains.setdefault(par[2], {})[par[3]] = o
                elif op == 'ldi': f.update(op='ldi', const=par)
                elif op == 'addi': f.update(op='addi', A=u.home, B=par & 31)
                elif op == 'mov':
                    src = byte_home.get(par, None)
                    if src is None: src = {'uio_in': isa.PIN_UIO, 'in_data': isa.IN_DATA}[par]
                    f.update(op='mov', B=src)
                    if src != u.home: o.reads |= {8 * src + i for i in range(8)}      # its own byte is still the old one if this is the operation that fires
                elif op == 'bput':
                    if not can_index(byte_home[par[0]]): raise CompileError(f'index register {par[0]} is outside bytes 2 to 9')
                    f.update(op='bput', index=byte_home[par[0]], inv=par[1] & 1)
                    o.data = guard_value(u, k, 'data')
                    o.reads |= {8 * f['index'] + i for i in range(3)}
                elif op == 'crc':                                   # the operation takes the data from a flag as it is
                    f.update(op='crc'); o.data = data_flag(u, k)
                else: f.update(op='sh', A=u.home, B=(op == 'shl') | par << 1)
                o.writes = {8 * u.home + i for i in range(32 if op == 'crc' else 8)}
                self.ops.append(o); mine.append(o)
                for i, l in patches:
                    a = 8 * u.home + i
                    t = Op('lut', ('bit', a), note='patch', writes={a}, own=o)
                    gi = [(gv[0], gv[1])] if gv else []
                    if l < 2: ins, fn = [], lambda x: l
                    else:
                        ref, inv = lit_ref[('patch', u, k, i)]
                        v, vi = value(ref)
                        if v[0] == 'o' and ref[0] == 'lut' and ref[1] in taken: pass
                        ins, fn = [(v, vi ^ inv)], None
                    t.ins = gi + ins + [(('s', a), 0)]
                    n = len(t.ins)
                    for j in range(1 << n):
                        b = [j >> x & 1 for x in range(n)]
                        go = b[0] if gv else 1
                        new = l if l < 2 else b[1 if gv else 0]
                        t.tt |= (new if go else b[-1]) << j
                    t.deps.append((o, 0)); t.cur = a
                    self.ops.append(t)
                done[k] = self.ops[here:]
            for k, before in u.after.items():
                for o in done[k]: o.deps += [(x, 1) for b in before for x in done[b]]
        for c in chains.values():
            c[0].first = True
            for k in range(1, len(c)): c[k - 1].then = c[k]; c[k].deps.append((c[k - 1], 1))
        # ---- inversions: a table that stores the complement changes how its readers see it
        for o in self.ops:
            o.ins = [(v, i ^ (v[1].neg if v[0] == 'o' else 0)) for v, i in o.ins]
            if o.kind == 'lut':
                n = len(o.ins); tt = 0
                for j in range(1 << n):
                    k = sum(((j >> x & 1) ^ o.ins[x][1]) << x for x in range(n))
                    tt |= (o.tt >> k & 1) << j
                o.tt = tt ^ ((1 << (1 << n)) - 1 if o.neg else 0)
                o.ins = [(v, 0) for v, _ in o.ins]
                for v, _ in o.ins:
                    if v[0] == 's' and v[1] != getattr(o, 'cur', None): o.reads.add(v[1])
            for x in (o.guard, o.data):
                if x and x[0][0] == 's' and x[0][1]: o.reads.add(x[0][1])
        # A bit of link in that matters without a byte there may be read only once: it can be another one in every word. If a byte operation is among
        # its readers, the whole byte is copied to a free one, if there is one. Two sheets have none to spare that both could see.
        loads, spare = [o for o in self.ops if o.kind == 'byte' and 8 * isa.IN_DATA in o.reads], None
        if p.loose and not L.far and loads and (len(loads) > 1 or any(v[0] == 's' and v[1] in p.loose for o in self.ops for v, _ in o.ins)):
            spare = next((b for b in STATE_BYTES if all(8 * b + i in L.free for i in range(8))), None)
        if spare is not None:
            link = {8 * isa.IN_DATA + i: 8 * spare + i for i in range(8)}
            c = Op('byte', ('byte', spare), note='link in', reads=set(link), writes=set(link.values()))
            c.fields.update(op='mov', B=isa.IN_DATA)
            for o in self.ops:
                if not link.keys() & o.reads: continue
                o.reads -= link.keys(); o.deps.append((c, 1))
                o.ins = [(('s', link[v[1]]), i) if v[0] == 's' and v[1] in link else (v, i) for v, i in o.ins]
                if o.kind == 'byte': o.fields['B' if o.fields['op'] == 'mov' else 'A'] = spare
            self.ops.append(c)
        for a in p.loose:
            who = [o for o in self.ops if any(v == ('s', a) for v, _ in o.ins)]
            if len(who) < 2: continue
            c = Op('lut', ('temp',), tt=0b10, ins=[(('s', a), 0)], reads={a}, note='link in')
            for o in who: o.ins = [(('o', c), i) if v == ('s', a) else (v, i) for v, i in o.ins]; o.reads.discard(a)
            self.ops.append(c)
        # A patch that takes its new value from the byte that the operation changes. Only in the same word do both see the old byte.
        # There is one table in a word, so a second such patch gets its value through a temporary.
        chain_of = {o.id: list(c.values()) for c in chains.values() for o in c.values()}
        for o in [x for x in self.ops if x.note == 'patch']:
            for k, (v, _) in enumerate(o.ins[:-1]):                 # nor may it wait for a byte that the same chain changes
                if v[0] == 's' and any(v[1] in x.writes for x in chain_of.get(o.own.id, ()) if x is not o.own):
                    c = Op('lut', ('temp',), tt=0b10, ins=[(('s', v[1]), 0)], reads={v[1]}, note='old bit')
                    self.ops.append(c); o.ins[k] = (('o', c), 0); o.reads.discard(v[1])
            inside = [k for k, (v, _) in enumerate(o.ins[:-1]) if v[0] == 's' and v[1] in o.own.writes]
            if not inside: continue
            if o.own.tied is None: o.own.tied = o; continue
            for k in inside:
                a = o.ins[k][0][1]
                c = Op('lut', ('temp',), tt=0b10, ins=[(('s', a), 0)], reads={a}, note='old bit')
                self.ops.append(c); o.ins[k] = (('o', c), 0); o.reads.discard(a)
        for o in self.ops:
            for v in o.values():
                if v[0] == 'o': o.deps.append((v[1], 1))
        for o in self.ops:
            if o.tied: o.deps += [d for d in o.tied.deps if d[0] is not o]
        # ---- links: the byte must be in place when the strobe is written, and must still be there
        self.push, self.pop = push, pop
        if push:
            for o in self.ops:
                if o is not push and any(248 <= a < 256 for a in o.writes):
                    if all(a in homes for a in o.writes if a in p.out): o.deps.append((push, 1))
                    else: push.deps.append((o, 0))
        if pop: pop.writes |= {8 * isa.IN_DATA + i for i in range(8)}
        # pins held in flip-flops must be shown before they change
        self.after_commit = [] if p.after else [o for o in self.ops if any(is_pin(a) and a in homes and a in p.out for a in o.writes)]
        self.commit_needed = any(map(is_pin, p.out))
        self.pools = [(L.flags, [a for a in L.free if spare is None or a >> 3 != spare], [])]    # for each sheet: flags, temporaries, bits that the neighbour can see

    def counts(self):
        return sum(o.kind == 'lut' for o in self.ops), sum(o.kind == 'byte' for o in self.ops)


# ---------------------------------------------------------------- scheduling

class Schedule:
    pass


def prepare(prog):
    """What schedule() needs to know about the operations, the same for every attempt."""
    s, ops = Schedule(), prog.ops
    s.ops = ops
    s.by_id = {o.id: o for o in ops}
    s.rank = {o.id: k for k, o in enumerate(ops)}
    s.deps = {o.id: {} for o in ops}            # id -> {what has to be done before: least distance}
    for o in ops:
        for d, w in o.deps: s.deps[o.id][d.id] = max(w, s.deps[o.id].get(d.id, 0))
    s.succ = {o.id: [] for o in ops}
    for i, ds in s.deps.items():
        for d, w in ds.items(): s.succ[d].append((i, w))
    s.readers = {}                              # bit address -> operations that need the old content
    for o in ops:
        for a in o.reads: s.readers.setdefault(a, set()).add(o.id)
    writers = {}
    for o in ops:
        for a in o.writes: writers.setdefault(a, []).append(o)
    s.over = {o.id: [a for a in o.writes if s.readers.get(a, set()) - {o.id, o.tied.id if o.tied else 0}] for o in ops}     # the bits it changes that others read
    s.height = height = {o.id: 0 for o in ops}
    for _ in range(12):
        ch = False
        for o in ops:
            h = max([height[i] + w for i, w in s.succ[o.id]] + [height[x.id] for a in o.reads for x in writers.get(a, []) if x is not o] + [0])
            if h > height[o.id] and h < 60: height[o.id] = h; ch = True
        if not ch: break
    s.depth = {}                                # the longest way down to an operation that needs no other
    for o in ops: s.depth[o.id] = 0
    for _ in range(60):
        ch = False
        for i, ds in s.deps.items():
            h = max([s.depth[d] + 1 for d in ds] + [0])
            if h > s.depth[i]: s.depth[i] = h; ch = True
        if not ch: break
    s.users = {}                                # temp -> operations that read it
    for o in ops:
        for v in o.values():
            if v[0] == 'o': s.users.setdefault(v[1].id, set()).add(o.id)
    return s


def cones(plan):
    """[(a result, the operations that it needs, the results that change a bit whose old content it reads)]. A result is an operation whose value no other one reads."""
    patches, out, writers = {o.tied.id for o in plan.ops if o.tied}, [], {}
    for o in plan.ops:
        if o.id in plan.users or o.id in patches: continue
        need, st = {o.id}, [o.id] + ([o.tied.id] if o.tied else [])
        while st:
            for d in plan.deps[st.pop()]:
                if d not in need: need.add(d); st.append(d)
        out.append((o.id, need, set().union(*(plan.by_id[i].reads for i in need), o.tied.reads if o.tied else ())))
        for a in o.writes | (o.tied.writes if o.tied else set()): writers.setdefault(a, set()).add(o.id)
    return [(i, need, set().union(*(writers.get(a, ()) for a in reads)) - {i}) for i, need, reads in out]


def one_by_one(plan, rng):
    """{operation: priority} so that one result is finished before the next is begun. Few values wait at any time, and a large design needs this: a sheet has few places for them.
    The results that change bits which many others still have to read come late."""
    if not hasattr(plan, 'cones'): plan.cones = cones(plan)
    need, stops, inside, new, readers = {}, {}, {}, {}, {}
    for i, ops, others in plan.cones:
        need[i], stops[i], new[i] = ops, others, len(ops); readers.setdefault(i, 0)
        for x in ops: inside.setdefault(x, []).append(i)
        for k in others: readers[k] = readers.get(k, 0) + 1
    hold, size, luck = rng.choice((1, 3, 10)), rng.choice((0.3, 1, 3)), rng.choice((0.5, 2, 6))
    done, place = set(), {}
    while need:
        i = min(need, key=lambda i: hold * readers[i] + size * new[i] + luck * rng.random())
        del need[i]
        for k in stops[i]: readers[k] -= 1
        st = [(i, False)]
        while st:                               # what an operation needs, the longest way first, and then the operation
            x, last = st.pop()
            if last: place[x] = len(place); continue
            if x in done: continue
            done.add(x); st.append((x, True))
            for k in inside[x]: new[k] -= 1
            st += [(d, False) for d in sorted((d for d in plan.deps[x] if d not in done), key=lambda d: (plan.depth[d], rng.random()))]
    return {o.id: float(len(plan.ops) - place.get(o.id, len(plan.ops))) for o in plan.ops}


def schedule(prog, rng, commit, limit=250, noise=1.5, deep=False):
    """Greedy list scheduling. Returns a Schedule, or None if this attempt got stuck. deep: one result after the other, see one_by_one."""
    if getattr(prog, 'plan', None) is None or prog.plan.ops is not prog.ops: prog.plan = prepare(prog)      # split.py makes copies of a program with other operations
    plan, ops = prog.plan, prog.ops
    extra = {}
    height, deps, succ, by_id = plan.height, plan.deps, plan.succ, plan.by_id
    readers = {a: set(x) for a, x in plan.readers.items()}      # bit address -> operations that still need the old content
    left_users = {i: set(x) for i, x in plan.users.items()}     # temp -> set of ids still to read it
    prio = one_by_one(plan, rng) if deep else {o.id: height[o.id] + noise * rng.random() + (0.6 if o.kind == 'lut' and o.dest[0] == 'temp' else 0) for o in ops}
    first_of_all = 2 * len(ops) if deep else 100
    pins = {256 * getattr(prog, 'owner', {}).get(a, 0) + a for a in prog.p.out if is_pin(a)} if prog.p.after else set()
    if commit is not None or pins:
        # everything that a pin output needs goes first
        st = [o for o in ops if pins & o.writes] or list(prog.port_ops)
        seen = set()
        while st:
            o = st.pop()
            if o.id in seen: continue
            seen.add(o.id); prio[o.id] += first_of_all
            st += [d for d, _ in o.deps]
    for o in ops:                               # once a chain has begun, nothing else may touch the carry, so it goes on as soon as it can
        if o.then: prio[o.then.id] += 2 * first_of_all if deep else 50
    waits = {}                                  # sheet -> the operation that the carry waits for
    late = {o.id for o in prog.after_commit}
    follower = {o.tied.id for o in ops if o.tied}
    in_flag = {v[1].id for o in ops for v in [x[0] for x in (o.guard, o.data) if x] if v[0] == 'o'}     # read by a byte operation: only flags will do
    ports = {o.id for o in prog.port_ops}
    time, loc = {}, {}
    pools = [tuple(map(list, x)) for x in prog.pools]
    for flags, _, _ in pools: rng.shuffle(flags)
    order = [[(s, k) for k in ks for s in range(len(pools))] for ks in (('byte', 'lut'), ('lut', 'byte'))]
    pool_of = {}                                # id -> the list that its place came from
    todo = {o.id: o for o in ops}
    wait = {i: len(x) for i, x in deps.items()}     # id -> how many it still waits for
    soon = dict.fromkeys(deps, 0)               # id -> the first word that is late enough after those that it waited for
    over = dict(plan.over)
    after = {}                                  # id -> copies that wait for it
    early = set()                               # those that are in an ordinary bit and wait for their copy
    free_now = {x: [] for x in order[0]}        # those that wait for nothing, by priority
    words = []
    careful = True                              # keep the last free places for values that are wanted soon, unless nothing else can go on
    copies = {}                                 # id -> home address for tables split by a cycle
    t = 0
    idle = 0

    gone = {}
    written = set()                             # the bits that have their new content
    again = {}                                  # id -> operation, for values that are computed a second time
    loose = {a & 255 for a in prog.p.loose}     # bits of the link that may be read only once
    news = True                                 # a temporary may have lost its last reader

    def enter(o, rank): bisect.insort(free_now[o.sheet, o.kind], (-prio[o.id], rank, o))

    def leave(i):
        """i is in word t."""
        nonlocal news
        time[i] = t; written.update(todo.pop(i).writes); news = True
        for j, w in succ.get(i, []) + after.get(i, []) if i in after else succ.get(i, ()):
            wait[j] -= 1
            if t + w > soon[j]: soon[j] = t + w
            if not wait[j] and j not in follower: enter(todo[j], plan.rank.get(j, j))

    for o in ops:
        if not wait[o.id] and o.id not in follower: enter(o, plan.rank.get(o.id, o.id))

    def blocked(o):
        """Someone else still needs the old content of a bit that this operation changes."""
        mine = (o.id, o.tied.id if o.tied else 0)
        return any(x not in mine for a in over[o.id] for x in readers[a])

    def ready(o):
        """For those in free_now. A tied patch is not among them, it is placed together with its byte operation."""
        if soon[o.id] > t: return False
        if o.id in late and commit is not None and t <= commit: return False
        if o.kind == 'byte' and o.fields['op'] in CARRY and waits.get(o.sheet) not in (None, o): return False
        x = o.then if o.first else None
        while x:                                # a chain begins when all of it could run
            if x.id in late and commit is not None and t <= commit or blocked(x) or any(d in todo and by_id[d].then is not x for d in deps[x.id]): return False
            x = x.then
        return not blocked(o)

    def clash(o, w):
        """Both halves of a word would write the same bit. The table half wins, and a patch that does not fire writes the old bit back,
        so it may share a word only with the update that it belongs to."""
        if o.tied and (o.sheet, 'lut') in w: return True
        return any(o.writes & x.writes and getattr(o, 'own', None) is not x and getattr(x, 'own', None) is not o for x in w.values())

    def put(o, w):
        leave(o.id)
        for a in o.reads: readers[a].discard(o.id)
        for v in o.values():
            if v[0] == 'o': left_users[v[1].id].discard(o.id)
        w[o.sheet, o.kind] = o
        if o.then: waits[o.sheet] = o.then
        elif waits.get(o.sheet) is o: waits[o.sheet] = None
        if o.tied: put(o.tied, w)

    def cost(i, depth=0):
        """How many tables it takes to compute the value of i a second time, or None if that is not possible any more."""
        o = again.get(i) or by_id.get(i)
        if not o or o.kind != 'lut' or o.dest[0] not in ('temp', 'flag') or o.onto or o.export or o.tied or o.reads & written or depth > 3: return None
        if any(v[0] == 's' and v[1] & 255 in loose for v in o.values()): return None        # another byte may be there by now
        n = 1
        for v in o.values():
            if v[0] == 's' or v[1].id in loc or v[1].dest[0] == 'bit' and v[1].id not in todo and v[1].id not in extra: continue
            k = cost(v[1].id, depth + 1)
            if k is None: return None
            n += k
        return n

    def repeat(i, users):
        """Computes the value of i a second time, for `users`. What it needs and is not there any more is computed again too."""
        o = again.get(i) or by_id[i]; n = copy.copy(o); Op.n += 1; n.id = Op.n; n.deps = []; n.note = 'again'
        again[n.id] = todo[n.id] = n; over[n.id] = []; soon[n.id] = t; wait[n.id] = 1; after[n.id] = [(u, 1) for u in users]; left_users[n.id] = set(users); prio[n.id] = max(prio[u] for u in users) + 0.5
        for a in n.reads: readers.setdefault(a, set()).add(n.id)
        for u in users:
            old = todo[u]; new = todo[u] = copy.copy(old); swap = lambda x: x and (('o', n), x[1]) if x and x[0][0] == 'o' and x[0][1].id == i else x
            if not wait[u]: free_now[old.sheet, old.kind].remove((-prio[u], plan.rank.get(u, u), old))
            new.ins, new.guard, new.data = [swap(x) for x in old.ins], swap(old.guard), swap(old.data); wait[u] += 1
            if u in again: again[u] = new
        for v in {v[1].id: v for v in n.values() if v[0] == 'o'}.values():
            if v[1].id in loc: left_users[v[1].id].add(n.id)
            elif v[1].dest[0] != 'bit': repeat(v[1].id, [n.id])
        wait[n.id] -= 1                         # the 1 from above kept it out of free_now until all that it needs is known
        if not wait[n.id]: enter(todo[n.id], n.id)

    def give_up():
        """All places are taken. Frees the one whose value is wanted last among those that can be computed again. Is there one?"""
        nonlocal news
        first = min((x for k, q in free_now.items() for x in q if x[2].kind == 'lut' and x[2].dest[0] in ('temp', 'flag') and not x[2].onto and ready(x[2])), default=None)
        if not first or len(again) > len(ops): return False
        o = first[2]; flags, free, shown = pools[o.sheet]; fit = [flags] if o.dest[0] == 'flag' else [shown] if o.export else [free, flags]; best = None
        for i in loc:
            us = left_users.get(i)
            if not us or time[i] >= t or not any(pool_of[i] is p for p in fit) or o.id in us or any(u not in todo or u in follower or todo[u].tied or todo[u].then or todo[u].first or todo[u].onto or todo[u].kind == 'byte' and todo[u].fields['op'] in CARRY for u in us): continue
            if max(prio[u] for u in us) >= prio[o.id]: continue
            k = cost(i)
            if k and (best is None or (max(prio[u] for u in us) + k * len(ops) / 20) < best[0]): best = max(prio[u] for u in us) + k * len(ops) / 20, i
        if not best: return False
        i = best[1]; us = sorted(left_users[i]); left_users[i] = set()
        a = loc.pop(i); gone[i] = a; pool_of[i].append(a); repeat(i, us); news = True
        return True

    def reclaim():
        nonlocal news
        if not news: return
        news = False
        for i in list(loc):
            if not left_users.get(i) and time[i] < t:
                a = loc.pop(i); gone[i] = a
                pool_of[i].append(a)
    while todo:
        if t > limit: return None
        w, news = {}, True
        for _ in range(3):
            did = False
            for sheet, kind in order[0 if rng.random() < 0.5 else 1]:
                if (sheet, kind) in w: continue
                flags, free, shown = pools[sheet]
                reclaim()
                for x in free_now[sheet, kind]:
                    o = x[2]
                    if not ready(o) or clash(o, w): continue
                    if o.onto:                  # the flag of the test that it goes on with
                        i = o.onto.id; a = gone[i] = loc.pop(i); loc[o.id] = a; pool_of[o.id] = pool_of[i]
                    elif o.dest[0] in ('temp', 'flag'):
                        pool = flags if o.dest[0] == 'flag' else shown if o.export else free if free else flags
                        if o.dest[0] == 'flag':
                            # do not take a flag long before it can be used
                            if not pool: continue
                            us = [todo[i] for i in left_users.get(o.id, ()) if i in todo and todo[i].kind == 'byte'] if careful and len(pool) <= 2 else ()
                            if us and not any(wait[u.id] == (o.id in deps[u.id] or o.id in again) and not blocked(u) for u in us): continue
                        # nor one of the last bits that the neighbour sees
                        if careful and o.export and len(shown) <= 2 and not any(wait[i] == (o.id in deps.get(i, ())) for i in left_users.get(o.id, ()) if i in todo): continue
                        if not pool: continue
                        # nor one of the last ordinary bits, unless it gives one back
                        if deep and careful and pool is free and len(free) <= 3 and not any(v[0] == 'o' and left_users.get(v[1].id) == {o.id} for v in o.values()): continue
                        loc[o.id] = pool.pop(0); pool_of[o.id] = pool
                    free_now[sheet, kind].remove(x); put(o, w); did = True
                    break
            if not did: break
        if not w and careful: careful = False; continue
        careful = True
        if not w:
            idle += 1
            if idle >= 1 and not (commit is not None and t <= commit and late & set(todo)):
                # A ring of values that wait for each other. Compute one early, into a temporary.
                c = [o for o in todo.values() if o.kind == 'lut' and o.dest[0] == 'bit' and o.note == 'q' and o.id not in copies and
                     not wait[o.id] and soon[o.id] <= t and pools[o.sheet][0 if o.id in in_flag else 1]]
                # prefer the one whose inputs block most others
                best = lambda o: -sum(len(readers.get(a, ())) == 1 for a in o.reads) + rng.random()
                if not c:
                    # Or all flags are taken, or all bits that the neighbour sees, by values that wait for one that finds no place there. That one goes to an ordinary bit, and is copied later.
                    c = [o for o in todo.values() if o.kind == 'lut' and (o.dest[0] == 'flag' or o.export) and o.id not in early and not wait[o.id] and soon[o.id] <= t and pools[o.sheet][1]]
                    if not c:
                        # Or all these places are taken by values whose readers wait for more of them. A value that only tables of one sheet still read can go to an ordinary bit there.
                        c = []
                        for i in loc:
                            if i not in by_id or time[i] >= t or not left_users.get(i): continue
                            us, (fl, _, sh) = [todo[u] for u in left_users[i]], pools[by_id[i].sheet]
                            if (pool_of[i] is sh or pool_of[i] is fl) and all(u.kind == 'lut' and u.sheet == us[0].sheet for u in us) and pools[us[0].sheet][1] and (pool_of[i] is fl or us[0].sheet != by_id[i].sheet): c.append((i, us[0].sheet))
                        if not c and deep and give_up(): idle = 0; continue
                        if not c: return None
                        i, there = min(c, key=lambda x: (len(left_users[x[0]]), rng.random())); o = by_id[i]
                        n = Op('lut', ('temp',), ins=[(('o', o), 0)], tt=0b10, note='take', sheet=there)
                        loc[n.id] = pools[n.sheet][1].pop(0); pool_of[n.id] = pools[n.sheet][1]; time[n.id] = t; left_users[n.id] = left_users[i]; left_users[i] = set(); news = True
                        for u in left_users[n.id]:
                            old = todo[u]; new = todo[u] = copy.copy(old); new.ins = [(('o', n), x) if v[0] == 'o' and v[1].id == i else (v, x) for v, x in old.ins]
                            soon[u] = max(soon[u], t + 1)
                            if not wait[u] and u not in follower: e = -prio[u], plan.rank.get(u, u); free_now[old.sheet, 'lut'].remove((*e, old)); enter(new, e[1])
                        w[n.sheet, 'lut'] = n; words.append(w); t += 1
                        continue
                    o = min(c, key=best); early.add(o.id)
                    n = Op('lut', ('temp',), ins=o.ins, tt=o.tt, note='early', sheet=o.sheet)
                    loc[n.id] = pools[o.sheet][1].pop(0); pool_of[n.id] = pools[o.sheet][1]; time[n.id] = t; left_users[n.id] = {o.id}
                    for a in o.reads: readers[a].discard(o.id)
                    for v in o.values():
                        if v[0] == 'o': left_users[v[1].id].discard(o.id)
                    free_now[o.sheet, 'lut'].remove((-prio[o.id], plan.rank.get(o.id, o.id), o))
                    later = todo[o.id] = copy.copy(o); later.ins, later.tt, later.reads = [(('o', n), 0)], 0b10, set()
                    soon[o.id] = t + 1; enter(later, plan.rank.get(o.id, o.id)); news = True
                    w[o.sheet, 'lut'] = n; words.append(w); t += 1
                    continue
                c.sort(key=best)
                o = c[0]
                n = Op('lut', o.dest, ins=[(('o', o), 0)], tt=0b10, note='copy', writes=set(o.writes), sheet=o.sheet)
                n.deps = [(o, 1)] + [d for d in o.deps if d[0] is prog.push]
                copies[n.id] = o; extra[o.id] = n
                pool_of[o.id] = pools[o.sheet][0 if o.id in in_flag else 1]; loc[o.id] = pool_of[o.id].pop(0)
                free_now[o.sheet, 'lut'].remove((-prio[o.id], plan.rank.get(o.id, o.id), o)); leave(o.id)
                for a in o.reads: readers[a].discard(o.id)
                for v in o.values():
                    if v[0] == 'o': left_users[v[1].id].discard(o.id)
                left_users.setdefault(o.id, set()).add(n.id)
                todo[n.id] = n; prio[n.id] = prio[o.id]; over[n.id] = over[o.id]
                wait[n.id] = sum(d.id in todo for d, _ in n.deps); soon[n.id] = max(time[d.id] + dw for d, dw in n.deps if d.id not in todo)
                for d, dw in n.deps:
                    if d.id in todo: after.setdefault(d.id, []).append((n.id, dw))
                if not wait[n.id]: enter(n, n.id)
                if o.id in late: late = late | {n.id}
                w[o.sheet, 'lut'] = o
            elif idle > 8 and not (commit is not None and t <= commit): return None
        else: idle = 0
        if any(o.id in ports and time[o.id] > (commit if commit is not None else 999) for o in w.values()): return None
        words.append(w); t += 1
    n = len(words)
    if any(k == 'byte' for _, k in words[-1]): words.append({}); n += 1
    while (commit is not None and commit >= len(words)) or any(time[o.id] > len(words) - 2 for o in ops if o.note == 'page'): words.append({})
    s = Schedule()
    if prog.p.after: commit = max([t for t, w in enumerate(words) if any(pins & o.writes for o in w.values())], default=0)
    s.words, s.loc, s.commit = words, {**gone, **loc}, commit
    s.split = set(extra)
    return s


def emit(prog, s, where=None, sheet=0):
    """Turn a schedule into program words. where: {state value: address of its page}."""
    def place(o): return s.loc[o.id] if o.id in s.loc else o.dest[1]

    def addr(v):
        a = v[1] if v[0] == 's' else place(v[1])
        if a >> 8 == sheet: return a & 255
        assert a & 255 >> 3 << 3 == 8 * isa.SHARE, a        # the only byte of the neighbour that a sheet can read
        return 8 * isa.PEER + (a & 7)
    out = []
    for t, w in enumerate(s.words):
        x = Word()
        if t == s.commit: x.commit = 1
        if (sheet, 'lut') in w:
            o = w[sheet, 'lut']
            src = [addr(v) for v, _ in o.ins] + [0] * (3 - len(o.ins))
            n = len(o.ins)
            x.a, x.b, x.c = src
            x.tt = sum((o.tt >> (j & ((1 << n) - 1)) & 1) << j for j in range(8))
            x.d = place(o) & 255
            x.note = o.note
        if (sheet, 'byte') in w:
            o = w[sheet, 'byte']; f = o.fields
            x.op, x.Y = OP.get(f['op'], OP['sh']), place(o) & 255
            x.A, x.B = f.get('A', 0), f.get('B', 0)
            if 'const' in f:
                c = where[f['const'][1]] if isinstance(f['const'], tuple) else f['const']
                x.A, x.B = c >> 5, c & 31
            x.fl = isa.ALWAYS if o.guard is None else addr(o.guard[0]) | o.guard[1] << 3
            if f['op'] == 'bget': x.Y, x.B = x.Y | f['inv'] << 3, 8 | f['index'] - 2
            if f['op'] == 'bput': x.A, x.B = addr(o.data[0]) | f['inv'] << 3 | o.data[1] << 4, 16 | f['index'] - 2
            if f['op'] == 'crc': x.Y, x.B = 0, addr(o.data[0])
            if 'against' in f: x.fl, x.B = f['against'] >> 5, f['against'] & 31
            if o.onto: x.Y |= 8
            x.note += ' ' + o.note
        elif t == len(s.words) - 1: x.op, x.fl = OP['crc'], isa.NEVER
        out.append(x)
    return out


# ---------------------------------------------------------------- the whole thing

def chunks(p):
    """Registers that could be bytes."""
    out = []
    for n, bits in p.regs.items():
        unseen = next(i for i, b in enumerate(bits) if b in p.d_lit or p.src[b] < 2)       # bits at the low end that nobody looks at
        first = unseen if (len(bits) - unseen + 7) // 8 < (len(bits) + 7) // 8 else 0       # without them it fits into fewer bytes
        parts = [bits[i:i + 8] for i in range(first, len(bits), 8)]
        for k, b in enumerate(parts):
            if sum(x in p.d_lit for x in b) >= (2 if len(parts) == 1 else 1): out.append(Unit(p, f'{n}[{first + 8 * k}]' if len(bits) > 8 else n, b, k, parts[:k])); out[-1].wide = len(parts) > 1
    return out


def indexers(p, units):
    """Names of the registers that the source uses as an index."""
    sup = set()
    for c in p.d.cells.values():
        if c['type'] in ('$shiftx', '$shift', '$shr'): sup |= p.g.support(p.lit([b for b in c['connections']['B'] if b not in ('0', '1', 'x')]))
    return {n for n, ix in index_units(p, units).items() if any(l > 1 for l in ix) and all(l < 2 or l >> 1 in sup for l in ix)}


def index_units(p, units):
    """{name: three literals} of registers whose low bits could select a bit of a byte."""
    return {u.name: (u.cur + [0, 0, 0])[:3] for u in units if u.part == 0 and 2 <= len(u.live) and u.live[0] == 0 and not {1, 2} & set(u.free)}


def bit_reads(p, units):
    """One bit of a byte, selected by a register: [(literal, [fields])]."""
    g = p.g
    units = [u for u in units if not isinstance(u, Crc)]
    homes = {u.name: u.home for u in units}
    src = [(u.home, u.cur) for u in units if len(u.live) >= 4 and not u.free] + [({'uio_in': isa.PIN_UIO, 'in_data': isa.IN_DATA}[n], b) for n, b in port_bytes(p).items()]
    out = []
    names = indexers(p, units)
    for n, ix in index_units(p, units).items():
        if not can_index(homes[n]) or n not in names: continue
        for home, b in src:
            if home == homes[n]: continue
            for inv in (0, 7):
                v = [b[i ^ inv] for i in range(8)]
                for x in ix: v = [g.mux(x, v[i], v[i + 1]) for i in range(0, len(v), 2)]
                out.append((v[0], [dict(op='bget', A=home, index=homes[n], inv=inv & 1)]))
    return out


def compares(p, units):
    """Comparisons of byte registers with the constants that the source mentions: [(literal, [fields of each operation])]."""
    consts, about = {0}, []                 # about: (number, the flip-flops that the source compares with it)
    for c in p.d.cells.values():
        if c['type'] in ('$eq', '$ne', '$lt', '$le', '$gt', '$ge', '$eqx', '$nex'):
            try: a, b = (p.lit(c['connections'][k]) for k in 'AB')
            except SourceError: continue        # not a part that the program needs
            for x, y in ((a, b), (b, a)):
                if x and all(l < 2 for l in x):
                    low = next((i for i, l in enumerate(y) if l > 1), 0)        # a shifted register
                    n = sum(l << i for i, l in enumerate(x)) >> low
                    consts.add(n); about.append((n, p.g.support(y)))
    out, seen = [], set()
    for u in units:
        if len(u.live) < 2 or u.free or isinstance(u, Crc): continue
        top = 1 << (max(u.live) + 1)
        cur = [p.src[b] for b in u.q] + [0] * (8 - len(u.q))
        # a register with more than one byte is compared byte by byte, and a full lower byte is what carries into the next one
        mine = {c >> 8 * u.part & 255 for c in consts} | {255} if u.wide else consts
        for c in sorted(mine):
            if c < top: cand = [('ceqi', c, p.g.all_([x ^ (c >> i & 1) ^ 1 for i, x in enumerate(cur)]))]
            else: cand = []
            for lim in (c, c + 1):
                if 1 < lim < top: cand.append(('clti', lim, p.g.ult(cur, [lim >> i & 1 for i in range(8)])))
            for op, k, l in cand:
                if l > 1 and l not in seen and l ^ 1 not in seen:
                    seen.add(l); out.append((l, [dict(op=op, A=u.home, against=k)]))
    # tests of a whole register, or of its lower bytes: one after the other on the same flag, from the lowest byte up
    regs = {}
    for u in units:
        if not isinstance(u, Crc) and u.wide and not u.free: regs.setdefault(u.name.rsplit('[', 1)[0], []).append(u)
    for us in regs.values():
        us.sort(key=lambda u: u.part)
        if [u.part for u in us] != list(range(len(us))): continue
        for m in range(2, len(us) + 1):
            cur, top = [x for u in us[:m] for x in u.cur], 1 << (8 * (m - 1) + max(us[m - 1].live) + 1)
            bits = lambda c: [c >> i & 1 for i in range(8 * m)]
            here = {l >> 1 for l in cur}
            for c in sorted({0, top - 1} | ({n for n, x in about if x & here} if m == len(us) else set())):
                cand = [('ceqi', c, p.g.eq(cur, bits(c)))] if c < top else []
                if m == len(us): cand += [('clti', lim, p.g.ult(cur, bits(lim))) for lim in (c, c + 1) if 1 < lim < top]
                for op, k, l in cand:
                    if l > 1 and l not in seen and l ^ 1 not in seen:
                        seen.add(l); out.append((l, [dict(op=op, A=u.home, against=k >> 8 * i & 255) for i, u in enumerate(us[:m])]))
    return out


def map_tests(p, lits, effort, extras, size, nbytes):
    """Tables for lits, where the literals of `extras` can be inputs. Each of these costs `size` byte operations, so there are not more operations of that kind
    than tables. The small ones, that a table or two could do as well, go first."""
    g = p.g
    here = set(g.cone(lits))
    use = [k for k, l in enumerate(extras) if l >> 1 in here and not g.is_pi(l)]
    use.sort(key=lambda k: (-len(g.support([extras[k]])), k))
    done = False
    while True:
        for k in use:
            if extras[k] not in p.tests: p.tests[extras[k]] = g.pi(('test', extras[k]))
        pi = {k: p.tests[extras[k]] for k in use}
        luts, outs = g.map_luts(g.subst(lits, {extras[k] >> 1: x ^ (extras[k] & 1) for k, x in pi.items()}), 3, effort if done else min(effort, 0))
        back = {x >> 1: k for k, x in pi.items()}
        ref = lambda r: ('x', back[r[1]], *r[2:]) if r[0] == 'pi' and r[1] in back else r
        luts, outs = [(i, [ref(x) for x in ins], tt) for i, ins, tt in luts], [ref(o) for o in outs]
        used = {r[1] for r in [x for _, ins, _ in luts for x in ins] + outs if r[0] == 'x'}
        over = nbytes + sum(size[k] for k in used) - max(len(luts), nbytes)
        if done: return luts, outs
        done = over <= 0                        # a quick mapper finds out which ones to use
        use = [k for k in use if k in used]
        while over > 0 and use: over -= 2 * size[use.pop()]


def port_bytes(p):
    b = {}
    for n in ('uio_in', 'in_data'):
        l = [2 * k for k, nm in p.g.pi_name.items() if nm[0] == 'i' and nm[1] == n]
        if len(l) == 8: b[n] = l
    return b


class Result:
    pass


def spread(commits, tries, seen):
    """[(commit word, number of tries)]: all tries if there is one word to choose. Else a few for each, and most of them for the two that were best.
    seen: {commit word: the best cost so far}, which the caller fills in."""
    few = tries if len(commits) == 1 else max(2, tries // 8)
    for c in commits:
        if c and c >= 14 and seen: break
        yield c, few
    if len(commits) > 1:
        for c in sorted(seen, key=seen.get)[:2]: yield c, tries - few


START = 500                     # the most words that the first program may have, twice as many for two sheets. The search makes it shorter from there, mostly by a lot


def deep(j, r): return j % 2 == 1        # both orders of schedule() in turn: neither is better for all designs


def solve(p, L, units, rng, tries=60, effort=1, commits=None, homes_of=None, small=None, tests=False, first=False):
    """small: a seed for resub.shrink, or None to use the mapper's tables as they are. tests, first: see Program."""
    prog = Program(p, L, units, effort, homes_of, small, tests, first)
    r = None
    if commits is None: commits = [None] if not prog.commit_needed or p.after else [0] if not prog.port_ops else COMMITS
    # with `level`, every page has to be as long as the word in which the slowest one shows its pins, so an early commit saves words in all of them
    cost = lambda s: (len(s.words) + 2 * s.commit, s.commit) if p.level else (len(s.words), s.commit) if p.after else (len(s.words),)
    for c, k in spread(commits, tries, seen := {}):
        for j in range(k):
            s = schedule(prog, rng, c, deep=deep(j, r), limit=(r.n + 3 * (len(commits) > 1) + 6 * p.level if r else START * (1 + L.far)), noise=rng.choice((0.5, 1.5, 4)))
            if s: seen[c] = min(seen.get(c, cost(s)), cost(s))
            if s and (r is None or cost(s) < cost(r.s)):
                r = Result(); r.n, r.s, r.prog, r.L, r.units = len(s.words), s, prog, L, homes_of or units; r.homes = [(u, u.home) for u in r.units]     # the next layout moves the units
        if r and len(commits) > 1 and r.n <= max(prog.counts()) + 1: break
    n = prog.counts()
    if p.least is None or max(n) < max(p.least): p.least = n
    if r: r.counts = n; r.size = (cost(r.s)[0], sum(n))
    return r


def no_schedule(p): return 'no schedule found' + (f', a pass has {p.least[0]} table and {p.least[1]} byte operations' if p.least else '')


def byte_choices(p, cand, say):
    """The registers that can be updated by byte operations. Any of them can be copied from or used as an index."""
    p.index = index_units(p, cand)
    srcs = {**port_bytes(p), **{u.name: u.cur for u in cand if not isinstance(u, Crc)}}
    for u in cand: u.choices = u.analyse(srcs)
    for u in cand: say('  bits' if u.choices is None else '  byte', u.name, [(op, par, len(pt)) for _, op, par, pt in u.choices or ()])
    return [u for u in cand if u.choices is not None]


def compile_flat(p, seed=1, tries=60, verbose=False, abc=True, skip=(), shrinks=2, far=False, crc=None):
    """far: on a sheet of unlimited size, for split.py."""
    room_for(p, skip, 1 + far)
    rng = random.Random(seed)
    say = print if verbose else (lambda *a: None)
    cand = [u for u in chunks(p) if not set(u.q) & set(skip)]
    if crc: cand = with_crc(cand, [p], crc)
    ok = byte_choices(p, cand, say)
    groups = links(p, cand, {**port_bytes(p), **{u.name: u.cur for u in cand if not isinstance(u, Crc)}})
    for _, linked in groups: say('  linked', [(u.name, [(op, par, len(pt)) for _, op, par, pt in u.choices]) for u in linked])

    def homes(sel, all_=True):
        """Every register gets a byte of its own if there is room, else only those that must have one."""
        if all_: return cand
        need = {u.name for u in sel} | {par if op == 'mov' else par[0] for u in sel for _, op, par, _ in u.choices if op in ('mov', 'bput')}
        return [u for u in cand if u.name in need]

    def attempt(sel, fl, tries, effort=1, small=None, tests=False):
        for all_ in (True, False):
            h = homes(sel, all_)
            try: r = solve(p, layout(p, h, fl, skip, far), sel, rng, tries, effort if abc else -1, homes_of=h, small=small, tests=tests)
            except CompileError: continue
            if r or far: return r               # if there is none, a closer packing leaves more places for values on the way

    def climb(tests):
        """The registers that are better off as bytes, and the flip-flops that are better off among the flags because they act as guards."""
        sel, fl = first(ok, groups), set()
        best = attempt(sel, fl, tries, tests=tests)
        if best: say('  all bytes', best.n, best.counts, 'with tests' * tests)
        improved = True
        while improved:
            improved = False
            for k in range(len(ok) + len(groups)):
                todo = list(moves(sel, ok, groups))
                if k >= len(todo): break
                what, s2 = todo[k]
                r = attempt(s2, fl, tries // 2, tests=tests)
                if r and (best is None or r.size < best.size):
                    best, sel, improved = r, s2, True
                    say(' ', what, r.n, r.counts)
        if best is None: return None, sel, fl
        for q in [q for q in p.live if q not in {b for u in sel for b in u.q}]:
            r = attempt(sel, fl | {q}, tries // 2, tests=tests)
            if r and r.size < best.size: best = r; fl |= {q}; say('  flag', p.d.name.get(q), r.n, r.counts)
        return best, sel, fl

    def polish(tests):
        """climb, and then the better mappers with that choice of registers."""
        best, sel, fl = climb(tests)
        if best is None: return None
        for e in (2, 1) if abc else ():
            r = attempt(sel, fl, tries * 4, e, tests=tests)
            if r and r.size < best.size: best = r; say('  effort', e, r.n, r.counts)
        for k in range(shrinks):
            r = attempt(sel, fl, tries * 4, 1 + k % 2, seed + k, tests)
            if r: say('  shrink', k, r.n, r.counts)
            if r and r.size < best.size: best = r
        best.p, best.sel, best.in_flags, best.moves = p, sel, fl, lambda sel: moves(sel, ok, groups)
        return best
    ways = [r for r in (polish(False), polish(True)) if r]      # what looks better at the start is often not better in the end
    if not ways: raise CompileError(no_schedule(p))
    return min(ways, key=lambda r: r.size)


def with_crc(units, views, name):
    """The units, with the register `name` as one that the CRC operation updates."""
    w = find_crc(views, name)
    if w is None: raise CompileError(f'the CRC operation cannot update {name}')
    return [w] + [u for u in units if not set(u.q) & set(w.q)]


def compile_paged(p, reg, seed=1, tries=60, verbose=False, abc=True, shrinks=2, far=False, crc=None):
    """One page of program for every value of the register `reg`. Its value is then the page's address."""
    say = print if verbose else (lambda *a: None)
    rng = random.Random(seed)
    skip = set(p.d.regs[reg]); room_for(p, skip, 1 + far)
    held = [(i, p.facts.const[b]) for i, b in enumerate(p.d.regs[reg]) if b in p.facts.const]
    vals = p.facts.sets.get(reg) or [v for v in range(1 << len(skip)) if all(v >> i & 1 == x for i, x in held)]
    if any(p.g.support([l]) & {p.q_pi[q] for q in skip if q in p.q_pi} and p.g.is_pi(l) for l in p.out.values()):
        raise CompileError(f'{reg} is visible on a pin, it cannot be the page')
    units = [u for u in chunks(p) if not set(u.q) & skip]
    views = {v: Problem(p.d, whole=p, page=(reg, v), **p.args) for v in vals}
    if crc: units = with_crc(units, list(views.values()), crc)
    byte_choices(p, units, lambda *a: None)

    def pages(L, tries, commit, effort, only=None, again=0):
        out = {}
        for v, q in views.items():
            if only is not None and v not in only: continue
            mine = []
            for u in units:                     # the same homes, but operations found for this page alone
                if isinstance(u, Crc): mine.append(Crc(q, u.name, p.d.regs[u.name], u.back, u.poly)); continue
                w = Unit(q, u.name, u.q, u.part, u.low); w.wide = u.wide; w.home = u.home; mine.append(w)
            srcs = {**port_bytes(q), **{w.name: w.cur for w in mine if not isinstance(w, Crc)}}
            q.index = {n: ix for n, ix in index_units(q, mine).items() if can_index(next(w.home for w in mine if w.name == n))}
            for w in mine: w.choices = w.analyse(srcs)
            ok = [w for w in mine if w.choices is not None]
            groups = links(q, mine, srcs)
            all_ = first(ok, groups)
            best = None
            for tests, early in [(t, e) for e in (False, True)[:1 + p.level] for t in (False, True)]:    # start from scratch in each way, a good beginning can lead to a bad end
                mine_, now = list(all_), solve(q, L, all_, rng, tries, effort, [commit], mine, tests=tests, first=early)
                k = 0
                while True:
                    todo = [s for _, s in moves(mine_, ok, groups)][k:]
                    if not todo: break
                    r = solve(q, L, todo[0], rng, tries // 2, effort, [commit], mine, tests=tests, first=early)
                    if r and (now is None or r.size < now.size): now, mine_ = r, todo[0]
                    else: k += 1
                if now and (best is None or now.size < best.size): best, sel, ahead = now, mine_, early
            if best is None: p.least = q.least; return None
            before = best.counts
            for k in range(shrinks if commit == last_commit else 0):
                for t in (False, True):
                    r = solve(q, L, sel, rng, tries * 2, 1 + k % 2 if abc else -1, [commit], mine, seed + k + shrinks * again, t, ahead)
                    if r and r.size < best.size: best = r
            best.p = q; out[v] = best
            say('  page', v, best.n, best.counts, 'operations before', before, 'pins in word', best.s.commit, f'pins first: {best.prog.npins}' * ahead)
        return out
    L = layout(p, units, set(), skip, far)
    need = any(map(is_pin, p.out)) and not p.after
    ported = any(is_pin(a) and a not in L.addr.values() and l > 1 for a, l in p.out.items())
    res, last_commit = None, -1
    for c in ([None] if not need else [0] if not ported else COMMITS):
        if pages(L, max(4, tries // 4), c, 1 if abc else -1): last_commit = c; break
    else: raise CompileError(no_schedule(p))
    res = pages(L, tries, c, 1 if abc else -1)
    if not res: raise CompileError(no_schedule(p))
    if p.level:                                 # every page shows its pins as late as the slowest one, so that one is worth more tries
        for k in range(1, 9):
            v = max(res, key=lambda v: (res[v].s.commit, res[v].n))
            r = pages(L, tries, c, 1 if abc else -1, {v}, k)
            if r and r[v].size < res[v].size: res[v] = r[v]
            say('  again', k, 'page', v, 'pins in word', res[v].s.commit, 'length', res[v].n)
    best = Result()
    best.p, best.L, best.pages, best.reg, best.s = p, L, res, reg, next(iter(res.values())).s
    best.units, best.homes = units, [(u, u.home) for u in units]
    best.n = max(r.n for r in res.values())
    best.counts = tuple(max(r.counts[i] for r in res.values()) for i in (0, 1))
    say('  pages', {v: (r.n, r.counts) for v, r in res.items()})
    return best


def level(p, schedules):
    """All pages of a program show the pins in the same word, the one of the page that needs the longest."""
    if not p.level: return
    k = max(s.commit for s in schedules)
    for s in schedules:
        while len(s.words) < k + 1: s.words.append({})
        s.commit = k


def finish(r):
    """Addresses, program words and the starting image. r.parts: {state value or None: (address, words, page result)}."""
    p = r.p
    m = [0] * 256
    if hasattr(r, 'pages'):
        level(p, [q.s for q in r.pages.values()])
        at, where = 0, {}
        for v, q in r.pages.items(): q.n = len(q.s.words); where[v] = at; at += q.n
        r.n = max(q.n for q in r.pages.values())
        if at > 256: raise CompileError(f'{at} words do not fit the program memory')
        r.parts = {v: (where[v], emit(q.prog, q.s, where), q) for v, q in r.pages.items()}
        fixed = [set(q.prog.image.items()) for q in r.pages.values()]
        r.fixed = dict(set.intersection(*fixed))
        first = sum(p.init[b] << i for i, b in enumerate(p.d.regs[r.reg]))
        page = where[first]
    else:
        if r.n > 256: raise CompileError(f'the shortest program has {r.n} words, and a sheet holds 256')
        r.parts = {None: (0, emit(r.prog, r.s), r)}
        r.fixed, page = dict(r.prog.image), 0
    r.words = [w for _, ws, _ in r.parts.values() for w in ws]
    for a, v in r.fixed.items(): m[a] = v
    for q, a in r.L.addr.items(): m[a] = p.init[q] ^ r.L.inv[q]
    m[0] = 1
    r.image = [sum(m[8 * b + i] << i for i in range(8)) for b in range(32)]
    r.image[isa.PAGE] = page
    return r


def compile_design(p, seed=1, tries=60, verbose=False, abc=True, page=None, shrinks=2, crc=None):
    """page: None for one page, or the name of the register to split the program by. crc: the register that the CRC operation updates."""
    if page: return finish(compile_paged(p, page, seed, tries, verbose, abc, shrinks, crc=crc))
    return finish(compile_flat(p, seed, tries, verbose, abc, (), shrinks, crc=crc))


def unit_padding(r):
    """Bits of a register's byte that hold no state. They keep the value from the image."""
    used = set(r.L.addr.values()) | set(r.p.out) | {8 * h + i for u, h in r.homes for i in u.free}
    return [8 * h + i for u, h in r.homes for i in range(32 if isinstance(u, Crc) else 8) if 8 * h + i not in used]


def check(r, n=200, seed=7):
    """Quick random comparison of the program with the logic it came from. prove.py is the real check."""
    assert all(r.L.addr[u.q[i]] == 8 * h + i for u, h in r.homes for i in u.live), 'the bytes of the registers are those of another layout'
    for v, (at, words, q) in r.parts.items(): check_part(r, v, at, words, q.p, n, seed)
    return True


def check_part(r, value, at, words, p, n, seed):
    g = p.g
    rng = random.Random(seed)
    v = p.make_samples(rng, n)
    outs = list(p.out)
    qs = list(r.L.addr)
    res = g.sim(v, [p.d_lit[q] for q in qs] + [p.show[a] for a in outs], n)
    img = r.image
    pads = unit_padding(r)
    if value is not None:
        where = {v: a for v, (a, _, _) in r.parts.items()}
        nxt = g.sim(v, p.lit([p.dbits[b] for b in p.d.regs[r.reg]]), n)
    for j in range(n):
        m = isa.Model()
        for b in range(32): m.m[b] = img[b]
        def setb(a, x): m.m[a >> 3] = m.m[a >> 3] & ~(1 << (a & 7)) | x << (a & 7)
        # everything a program must not rely on. The strobes always start at 0
        junk = {a for a in range(1, 246) if not 8 <= a < 16 and not 192 <= a < 224} | {isa.CARRY}
        for a in junk - set(r.fixed) - set(pads): setb(a, rng.getrandbits(1))
        m.m[isa.PAGE] = at
        for q, a in r.L.addr.items(): setb(a, (v[p.q_pi[q]] >> j & 1) ^ r.L.inv[q])
        for nd, a in p.addr_of_pi.items(): setb(a, v[nd] >> j & 1)
        got = {isa.POP: 0, isa.PUSH: 0}
        for k, w in enumerate(words):
            end = m.step(w)
            if w.commit:
                for a in outs:
                    if 224 <= a < 246: got[a] = m.pins >> (a - 224) & 1
            if m.popped: got[isa.POP] = 1
            if m.pushed is not None:
                got[isa.PUSH] = 1
                for i in range(8): got[248 + i] = m.pushed >> i & 1
            assert end == (k == len(words) - 1)
            if k == len(words) - 2: page = m.m[isa.PAGE]
        assert page == m.m[isa.PAGE] == (at if value is None else where[sum((x >> j & 1) << i for i, x in enumerate(nxt))]), ('page', j)
        for a in list(r.fixed) + pads: assert m.bit(a) == img[a >> 3] >> (a & 7) & 1, ('fixed bit', a, j)
        for x, q in zip(res, qs):
            assert m.bit(r.L.addr[q]) ^ r.L.inv[q] == x >> j & 1, ('state', p.d.name.get(q), j)
        for x, a in zip(res[len(qs):], outs):
            if a >= 248 and not got[isa.PUSH]: continue
            assert got[a] == x >> j & 1, ('port', a, j)
    return True
