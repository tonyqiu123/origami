"""One design over two sheets.

Both sheets start every pass in the same clock (the follower takes its start from the leader), have passes of the same length and no
branches. So word k of one always runs in the same clock as word k of the other, and the pair is one machine with two table slots and two
byte slots in each clock. The only wires between them are eight each way: a sheet sees byte 23 of its neighbour as its own byte 27. What is
written there in word k can be read on both sides from word k + 1.

  1. compile.py finds the operations of one pass, for a sheet of unlimited size.
  2. Simulated annealing gives every register and every operation to a sheet, so that both have equally much to do and few values cross.
  3. A value that crosses is made in byte 23 if it is a temporary, or copied there, or lives there if it is a register.
  4. The scheduler of compile.py fills the words of both sheets together.
As for one sheet, nothing here has to be trusted: prove.py runs both word lists side by side and compares with the source.

Registers get the address 256 * sheet + chip address.
"""
import copy
import math
import random

from . import isa
from .compile import COMMITS, CompileError, Op, Program, Result, compile_flat, emit, layout, schedule

SHARE = 8 * isa.SHARE
IN, OUT = ('link in',), ('link out',)


def port_item(a):
    """Which thing a fixed chip address belongs to. One sheet owns the thing. None: every sheet has it."""
    if a == isa.ONE or 192 <= a < 205: return None
    if a in (isa.IN_VALID, isa.POP) or 208 <= a < 216: return IN
    if a in (isa.OUT_READY, isa.PUSH) or 248 <= a < 256: return OUT
    if 224 <= a < 240: return 'uio', a & 7
    if 240 <= a < 246: return 'uo', a & 7
    raise CompileError(f'address {a} has no owner')


class Split:
    """The operations of one pass, and who can go where."""

    def __init__(self, prog, units):
        self.prog, self.units = prog, units
        self.ops = prog.ops
        homes = {u.home for u in units}
        self.item = {}                          # address -> item

        def item(a):
            if a not in self.item:
                self.item[a] = ('byte', a >> 3) if 256 <= a < 2048 and a >> 3 in homes else ('bit', a) if a >= 256 else port_item(a)
            return self.item[a]
        up = {}

        def root(x):
            while up.setdefault(x, x) != x: x = up[x]
            return x

        def join(*xs):
            xs = [root(x) for x in xs if x is not None]
            for x in xs[1:]: up[root(x)] = root(xs[0])
        for u in units: join(*{item(8 * u.home + i) for i in range(8)} if u.home < 32 else [item(8 * u.home)])
        for a in [*prog.L.addr.values(), *prog.p.out, isa.ONE, *(a for o in self.ops for a in (*o.reads, *o.writes, *(v[1] for v in o.values() if v[0] == 's')))]: item(a)
        for i in self.item.values():
            if i: root(i)
        self.fixed_to = {}                      # op id -> an item whose sheet it must share
        for o in self.ops:
            its = {item(a) for a in o.writes}
            if o.kind == 'byte':
                f = o.fields
                # bput writes a byte that it does not list as read
                its |= {item(8 * f[k]) for k in ('A', 'index') if k in f} | ({item(8 * f['B'])} if f['op'] == 'mov' else set())
            its -= {None}
            if its: join(*its); self.fixed_to[o.id] = next(iter(its))
        # a table that makes a flag belongs to the byte operations that the flag guards
        self.users, self.guards = {}, {}        # value -> operations that read it as a table input, as a guard
        for o in self.ops:
            for v, _ in o.ins: self.users.setdefault(self.key(v), []).append(o)
            for x in (o.guard, o.data):
                if x and x[0] != ('s', isa.ONE): self.guards.setdefault(self.key(x[0]), []).append(o)
        self.of = {o.id: o for o in self.ops}
        for k, us in self.guards.items():
            o = self.of.get(k)
            if o and o.kind == 'lut' and o.dest[0] == 'flag' and len({root(self.fixed_to[u.id]) for u in us}) == 1: self.fixed_to[o.id] = self.fixed_to[us[0].id]
        self.root = root
        self.nodes = sorted({root(i) for i in up} | {o.id for o in self.ops if o.id not in self.fixed_to}, key=str)
        self.weigh()

    @staticmethod
    def key(v): return v if v[0] == 's' else v[1].id

    def weigh(self):
        """Tables for a fast cost function: every node by number."""
        num = {x: i for i, x in enumerate(self.nodes)}
        self.node_of_op = {o.id: num[self.root(self.fixed_to[o.id]) if o.id in self.fixed_to else o.id] for o in self.ops}
        self.node_of_item = {i: num[self.root(i)] for i in {x for x in self.item.values() if x}}
        n = len(self.nodes)
        self.lut, self.byt = [0] * n, [0] * n
        for o in self.ops:
            if o.kind == 'lut': self.lut[self.node_of_op[o.id]] += 1
            else: self.byt[self.node_of_op[o.id]] += 1
        # values: (node that makes it, 0 free to cross | 1 needs a copy | 2 can live in the shared byte, nodes of table readers, nodes of guard readers)
        self.values = []
        self.keys = []
        for k in sorted(set(self.users) | set(self.guards), key=str):
            if k in self.of:
                o = self.of[k]; me = self.node_of_op[k]
                kind = 0 if o.kind == 'lut' and o.dest[0] == 'temp' else 1
                clone = o.kind == 'lut' and o.dest[0] == 'flag'
            else:
                i = self.item[k[1]]
                if i is None: continue
                me, kind, clone = self.node_of_item[i], 2 if i[0] == 'bit' and k[1] < 2048 else 1, False
            r = sorted({self.node_of_op[u.id] for u in self.users.get(k, ())}); g = sorted({self.node_of_op[u.id] for u in self.guards.get(k, ())})
            if set(r) | set(g) - {me}: self.values.append((me, kind, r, g, clone)); self.keys.append(k)
        self.near = [[] for _ in range(n)]
        for i, (me, _, r, g, _) in enumerate(self.values):
            for x in {me, *r, *g}: self.near[x].append(i)

    def cost(self, s, live_in=3):
        """How many words this division needs at least, roughly. live_in: registers of each sheet that may live in its shared byte."""
        lut, byt, cross, can = [0, 0], [0, 0], [0, 0], [0, 0]
        for i, x in enumerate(s): lut[x] += self.lut[i]; byt[x] += self.byt[i]
        for me, kind, r, g, clone in self.values:
            a = s[me]; b = 1 - a
            reads = any(s[x] == b for x in r)
            if g and any(s[x] == b for x in g):
                lut[b] += 1                     # the flag is made again, or copied from the shared byte
                if not clone: reads = True
            if reads:
                cross[a] += 1
                if kind: lut[a] += 1
                if kind == 2: can[a] += 1
        for a in (0, 1): lut[a] -= min(live_in, can[a])
        return max(lut + byt) + 0.05 * sum(lut) + 0.03 * sum(cross)

    def anneal(self, rng, steps, live_in=3):
        n = len(self.nodes)
        s = [rng.randrange(2) for _ in range(n)]
        best = now = self.cost(s, live_in); keep = list(s)
        for k in range(steps):
            t = 4.0 * (0.02 ** (k / steps))
            i = rng.randrange(n); old = s[i]
            j = None
            s[i] ^= 1
            if rng.random() < 0.4:              # move a neighbour along
                e = self.near[i]
                if e:
                    v = self.values[rng.choice(e)]
                    j = rng.choice([v[0], *v[2], *v[3]])
                    if j == i or s[j] == s[i]: j = None
                    else: s[j] ^= 1
            c = self.cost(s, live_in)
            if c <= now or rng.random() < math.exp((now - c) / t):
                now = c
                if c < best: best, keep = c, list(s)
            else:
                s[i] = old
                if j is not None: s[j] ^= 1
        return keep, best

    # ---- from a division to operations with real addresses
    def place(self, s, rng, live_in, commit):
        """Returns a program for schedule(), or raises CompileError if something does not fit."""
        prog, L0 = self.prog, self.prog.L
        side_item = lambda a, me: me if self.item[a] is None else s[self.node_of_item[self.item[a]]]
        # ---- what crosses
        cross = {}                              # static address or op id -> True
        for (me, kind, r, g, clone), k in zip(self.values, self.keys):
            a = s[me]
            if any(s[x] != a for x in r): cross[k] = kind
        # ---- places
        new = {}                                # address of the unlimited sheet -> 256 * sheet + chip address
        shown = [[], []]
        for a in (0, 1):
            can = [k[1] for k, kind in cross.items() if kind == 2 and s[self.node_of_item[self.item[k[1]]]] == a]
            rng.shuffle(can)
            shown[a] = can[:live_in]
        pools = []
        index = {f['index'] for f in (o.fields for o in self.ops) if 'index' in f}
        for a in (0, 1):
            mine = [u for u in self.units if s[self.node_of_item[self.item[8 * u.home]]] == a and u.home >= 32]
            mine.sort(key=lambda u: u.home not in index)
            singles = sorted(x for x, i in self.item.items() if i and i[0] == 'bit' and s[self.node_of_item[i]] == a)
            flags, bits = [x for x in singles if x >= 2048], [x for x in singles if x < 2048 and x not in shown[a]]
            if len(flags) > 6: raise CompileError('too many flags in one sheet')
            if sum(u.home in index for u in mine) > 8: raise CompileError('too many index registers in one sheet')
            bytes_ = list(range(2, isa.SHARE))
            if len(mine) > len(bytes_): raise CompileError('more registers than one sheet has bytes')
            for u in mine:
                h = bytes_.pop(0)
                for i in range(8): new[8 * u.home + i] = 256 * a + 8 * h + i
            room = [256 * a + 8 * b + i for b in bytes_ for i in range(8)]
            if len(bits) > len(room): raise CompileError('more state than one sheet holds')
            for x in bits: new[x] = room.pop(0)
            top = [256 * a + SHARE + i for i in range(8)]
            for x in shown[a]: new[x] = top.pop(0)
            fl = [256 * a + i for i in range(1, 8)]
            for x in flags: new[x] = fl.pop(0)
            pools.append((fl, room, top))

        def at(a, me):
            """The place of a static address for an operation on sheet `me`."""
            if a >= 256: return new[a]
            return 256 * side_item(a, me) + a
        # ---- operations
        made, out = {}, []
        for o in self.ops:
            me = s[self.node_of_op[o.id]]
            n = made[o.id] = copy.copy(o); n.sheet = me; out.append(n)
        clones = {}

        def value(v, me):
            return ('s', at(v[1], me)) if v[0] == 's' else ('o', made[v[1].id])

        def fix(n, o, me):
            """Copies o's connections into n, which runs on sheet `me`."""
            n.ins = [(cross_value(v, me), i) for v, i in o.ins]
            n.guard, n.data = [x and (guard_value(x[0], me), x[1]) for x in (o.guard, o.data)]
            n.writes = {at(a, me) for a in o.writes}
            n.reads = set()
            if o.kind == 'byte': n.reads = {at(a, me) for a in o.reads}
            for v in n.values():
                if v[0] == 's' and v[1] & 255: n.reads.add(v[1])
            if o.dest[0] == 'bit': n.dest = ('bit', at(o.dest[1], me))
            if o.dest[0] == 'byte': n.dest = ('byte', at(8 * o.dest[1], me) >> 3 & 31)
            if hasattr(o, 'cur'): n.cur = at(o.cur, me); n.reads.discard(n.cur)
            f = n.fields = dict(o.fields)
            for k in ('A', 'index') + (('B',) if f.get('op') == 'mov' else ()):
                if k in f: f[k] = at(8 * f[k], me) >> 3 & 31
            n.deps = [(made[d.id], w) for d, w in o.deps if not any(v[0] == 'o' and v[1] is d for v in o.values())]
            n.deps += [(v[1], 1) for v in n.values() if v[0] == 'o']
            if o.tied is not None: n.tied = made[o.tied.id]
            if hasattr(o, 'own'): n.own = made[o.own.id]
        copies = {}

        def side(v): return v[1].sheet if v[0] == 'o' else v[1] >> 8

        def show(v):
            """The value v, readable from the other sheet."""
            if v[0] == 's' and v[1] & 248 == SHARE: return v
            if v[0] == 'o' and v[1].kind == 'lut' and v[1].dest[0] == 'temp': v[1].export = True; return v
            k = (v[0], v[1] if v[0] == 's' else v[1].id)
            if k not in copies:
                c = copies[k] = Op('lut', ('temp',), tt=0b10, ins=[(v, 0)], note='show', sheet=side(v), export=True)
                if v[0] == 's': c.reads = {v[1]}
                else: c.deps = [(v[1], 1)]
                out.append(c)
            return 'o', copies[k]

        def cross_value(v, me):
            r = value(v, me)
            return r if side(r) == me else show(r)

        def guard_value(v, me):
            r = value(v, me)
            if side(r) == me or v == ('s', isa.ONE): return r
            k = (v[1] if v[0] == 's' else v[1].id, me)
            if k not in clones:
                if v[0] == 'o' and v[1].kind == 'lut' and v[1].dest[0] == 'flag':       # make it here as well
                    n = clones[k] = copy.copy(v[1]); Op.n += 1; n.id = Op.n; n.sheet = me
                    fix(n, v[1], me)
                else:
                    x = show(r)
                    n = clones[k] = Op('lut', ('flag',), tt=0b10, ins=[(x, 0)], note='flag', sheet=me)
                    if x[0] == 's': n.reads = {x[1]}
                    else: n.deps = [(x[1], 1)]
                out.append(n)
            return 'o', clones[k]
        for o in self.ops: fix(made[o.id], o, made[o.id].sheet)
        for n in out:                           # as in compile.py: a tied patch goes with its byte operation
            if n.tied is not None: n.deps += [d for d in n.tied.deps if d[0] is not n]
        r = copy.copy(prog)
        r.ops, r.pools = out, pools
        m = lambda o: o and made[o.id]
        r.push, r.port_ops, r.after_commit = m(prog.push), [made[o.id] for o in prog.port_ops], [made[o.id] for o in prog.after_commit]
        r.addr = {q: at(a, None) for q, a in L0.addr.items()}
        r.owner = {a: side_item(a, None) for a in prog.p.out}
        r.image = {at(a, None): v for a, v in prog.image.items()}
        r.unit_bits = [at(8 * u.home + i, None) for u in self.units for i in range(8)]
        r.links = [side_item(isa.IN_VALID, 0) if isa.IN_VALID in self.item else None, side_item(isa.PUSH, 0) if isa.PUSH in self.item else None]
        return r


def variants(p, seed, tries, say, best, shrinks):
    """Several ways to express the pass as operations: the best registers-as-bytes choice, mapped to tables differently."""
    out = [best.prog]
    for k in range(shrinks):
        for e in (1, 2):
            try: out.append(Program(p, layout(p, best.units, best.in_flags, (), True), best.sel, e, best.units, seed + k))
            except CompileError: pass
    out.sort(key=lambda g: max(g.counts()))
    say('  operations of the variants', [g.counts() for g in out])
    return out


def compile_split(p, seed=1, tries=60, verbose=False, abc=True, shrinks=2, steps=6000, rounds=6):
    say = print if verbose else (lambda *a: None)
    flat = compile_flat(p, seed, tries, verbose, abc, (), shrinks, far=True)
    rng = random.Random(seed)
    best = None
    for g in variants(p, seed, tries, say, flat, shrinks)[:3]:
        sp = Split(g, flat.units)
        for _ in range(rounds):
            live_in = rng.choice((0, 2, 3, 4, 5))
            s, c = sp.anneal(rng, steps, live_in)
            if best and c >= best.n + 2: continue
            for c0 in ([None] if not g.commit_needed else [0] if not g.port_ops else COMMITS):
                if c0 and c0 >= 14 and best: break
                for _ in range(tries):
                    try: r = sp.place(s, rng, live_in, c0)
                    except CompileError as e: say('  ', e); break
                    t = schedule(r, rng, c0, limit=best.n if best else 250, noise=rng.choice((0.5, 1.5, 4)))
                    if t and (best is None or len(t.words) < best.n):
                        best = Result(); best.n, best.s, best.prog, best.split = len(t.words), t, r, sp
                        best.counts = tuple(sum(o.kind == k for o in r.ops) for k in ('lut', 'byte'))
                        say('  two sheets', best.n, 'words, estimate', round(c, 1), 'operations', best.counts, 'commit', c0)
    if best is None: raise CompileError('no schedule found for two sheets')
    best.p, best.units = p, flat.units
    return finish_split(best)


def finish_split(r):
    """The words of both sheets, and what each starts with."""
    m = [0] * 512
    for a, v in r.prog.image.items(): m[a] = v
    for q, a in r.prog.addr.items(): m[a] = r.p.init[q] ^ r.prog.L.inv[q]
    m[0] = m[256] = 1
    used = set(r.prog.addr.values()) | {256 * s + a for a, s in r.prog.owner.items()}
    r.held = sorted(set(r.prog.image) | {a for a in r.prog.unit_bits if a not in used})     # state bits that must keep their starting value
    r.sheets = [emit(r.prog, r.s, None, s) for s in (0, 1)]
    r.images = [[sum(m[256 * s + 8 * b + i] << i for i in range(8)) for b in range(32)] for s in (0, 1)]
    r.addr, r.inv, r.owner, r.commit, r.links = r.prog.addr, r.prog.L.inv, r.prog.owner, r.s.commit, [x or 0 for x in r.prog.links]
    return r


def check_split(r, n=200, seed=7):
    """Quick random comparison of the pair with the logic it came from. prove.py is the real check."""
    p, g, rng = r.p, r.p.g, random.Random(seed)
    v = p.make_samples(rng, n)
    outs, qs = list(p.out), list(r.addr)
    res = g.sim(v, [p.d_lit[q] for q in qs] + [p.out[a] for a in outs], n)
    known = set(r.held) | {0, 256}
    for j in range(n):
        m = [isa.Model(), isa.Model()]
        def setb(s, a, x): m[s].m[a >> 3] = m[s].m[a >> 3] & ~(1 << (a & 7)) | x << (a & 7)
        for s in (0, 1):
            for a in range(256):                # everything a program must not rely on is random. The strobes always start at 0
                x = r.images[s][a >> 3] >> (a & 7) & 1 if 256 * s + a in known or 8 <= a < 16 or a in (isa.POP, isa.PUSH) else rng.getrandbits(1)
                setb(s, a, x)
            for nd, a in p.addr_of_pi.items():
                if port_item(a) is None or r.owner.get(isa.POP if port_item(a) == IN else isa.PUSH, s) == s: setb(s, a, v[nd] >> j & 1)
        for q, a in r.addr.items(): setb(a >> 8, a & 255, (v[p.q_pi[q]] >> j & 1) ^ r.prog.L.inv[q])
        got = {isa.POP: 0, isa.PUSH: 0}
        for k in range(r.n):
            see = [m[1].m[isa.SHARE], m[0].m[isa.SHARE]]
            for s in (0, 1):
                m[s].m[isa.PEER] = see[s]
                w = r.sheets[s][k]
                end = m[s].step(w)
                assert end == (k == r.n - 1)
                if w.commit:
                    for a in outs:
                        if 224 <= a < 246 and r.owner[a] == s: got[a] = m[s].pins >> (a - 224) & 1
                if m[s].popped: assert r.owner[isa.POP] == s; got[isa.POP] = 1
                if m[s].pushed is not None:
                    assert r.owner[isa.PUSH] == s; got[isa.PUSH] = 1
                    for i in range(8): got[248 + i] = m[s].pushed >> i & 1
        for a in r.held: assert m[a >> 8].bit(a & 255) == r.images[a >> 8][(a & 255) >> 3] >> (a & 7) & 1, ('fixed bit', a, j)
        for x, q in zip(res, qs): assert m[r.addr[q] >> 8].bit(r.addr[q] & 255) ^ r.prog.L.inv[q] == x >> j & 1, ('state', p.d.name.get(q), j)
        for x, a in zip(res[len(qs):], outs):
            if a >= 248 and not got[isa.PUSH]: continue
            assert got[a] == x >> j & 1, ('port', a, j)
    return True
