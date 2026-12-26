"""And-inverter graphs with structural hashing, LUT mapping through ABC, and SAT queries.

A literal is 2 * node + inverted. Literal 0 is false, 1 is true.
"""
import os
import subprocess
import tempfile

from pysat.solvers import Cadical153

ABC = os.environ.get('YOSYS_ABC', 'yosys-abc')
HOLD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'build', 'HOLD')


def tool(path):
    """The program to run. While the file build/HOLD exists no outside tool is started, whichever script asks."""
    if os.path.exists(HOLD): raise RuntimeError(f'{path} was not started: {HOLD} exists')
    return path
RESYN = 'balance; rewrite; refactor; balance; rewrite; rewrite -z; balance; refactor -z; rewrite -z; balance'


class Aig:
    def __init__(self):
        self.fan = [None]       # node -> (a, b), or None for constant and inputs
        self.hash = {}
        self.pis = []           # nodes
        self.pi_name = {}

    def pi(self, name):
        self.fan.append(None)
        n = len(self.fan) - 1
        self.pis.append(n); self.pi_name[n] = name
        return 2 * n

    def is_pi(self, lit):
        return (lit >> 1) in self.pi_name

    def and_(self, a, b):
        if a > b: a, b = b, a
        if a == 0 or a == b ^ 1: return 0
        if a == 1 or a == b: return b
        # one level of absorption
        for x, y in ((a, b), (b, a)):
            f = self.fan[y >> 1]
            if f:
                if not y & 1:
                    if x in f: return y
                    if x ^ 1 in f: return 0
                elif x ^ 1 in f: return x
                elif x == f[0]: return self.and_(x, f[1] ^ 1)
                elif x == f[1]: return self.and_(x, f[0] ^ 1)
        k = (a, b)
        if k not in self.hash:
            self.fan.append(k); self.hash[k] = 2 * (len(self.fan) - 1)
        return self.hash[k]

    def or_(self, a, b): return self.and_(a ^ 1, b ^ 1) ^ 1
    def xor(self, a, b):
        if a < 2: return b ^ a
        if b < 2: return a ^ b
        if a == b: return 0
        if a == b ^ 1: return 1
        s = (a ^ b) & 1
        a, b = a & ~1, b & ~1
        if a > b: a, b = b, a
        return self.or_(self.and_(a, b ^ 1), self.and_(a ^ 1, b)) ^ s

    def mux(self, s, a, b):
        """a if s is false, b if s is true"""
        if s == 0 or a == b: return a
        if s == 1: return b
        if a == b ^ 1: return self.xor(s, a)
        return self.or_(self.and_(s ^ 1, a), self.and_(s, b))

    def all_(self, xs):
        xs = sorted(set(xs) - {1}); r = 1
        while len(xs) > 1: xs = [self.and_(*xs[i:i + 2]) if len(xs[i:i + 2]) == 2 else xs[i] for i in range(0, len(xs), 2)]
        return xs[0] if xs else r

    def any_(self, xs): return self.all_([x ^ 1 for x in xs]) ^ 1
    def every(self, xs):
        """all_, byte by byte, so that a wide test contains the tests of its bytes."""
        xs = list(xs); return self.all_([self.all_(xs[i:i + 8]) for i in range(0, len(xs), 8)])

    def eq(self, A, B):
        same = [self.xor(a, b) ^ 1 for a, b in zip(A, B)]
        while same and same[0] == 1: same.pop(0)            # a shifted register against a constant
        return self.every(same)

    def add(self, A, B, c=0):
        out = []
        for a, b in zip(A, B):
            x = self.xor(a, b)
            out.append(self.xor(x, c))
            c = self.or_(self.and_(a, b), self.and_(x, c))
        return out, c

    def ult(self, A, B):
        """A < B, byte by byte: a wide comparison contains those of its bytes with a constant, always as `byte < number`."""
        A, B, num = list(A), list(B), lambda X: sum(x << i for i, x in enumerate(X))
        if any(all(x < 2 for x in X) for X in (A, B)):
            while len(A) > 1 and A[0] < 2 and B[0] < 2:     # a shifted register against a constant: leave out the lowest bit
                turn = (A[0], B[0]) == (0, 1)
                A, B = A[1:], B[1:]; full = 1 << len(A)
                if turn and all(x < 2 for x in B):          # A <= B
                    n = num(B) + 1
                    if n == full: return 1
                    B = [n >> i & 1 for i in range(len(B))]
                elif turn:
                    n = num(A) - 1
                    if n < 0: return 1
                    A = [n >> i & 1 for i in range(len(A))]
        lt = 0
        for i in range(0, len(A), 8):
            a, b, new, turned = A[i:i + 8], B[i:i + 8], 0, 0
            if all(x < 2 for x in a):                   # number < byte is not (byte < number + 1)
                n = sum(x << k for k, x in enumerate(a)) + 1
                a, b, turned = b, [n >> k & 1 for k in range(len(a))], 1
                if n >> len(a): a, b = [0] * len(a), [1] + [0] * len(a)
            for x, y in zip(a, b): new = self.mux(self.xor(x, y), new, y)
            lt = self.or_(new ^ turned, self.and_(lt, self.all_([self.xor(x, y) ^ 1 for x, y in zip(A[i:i + 8], B[i:i + 8])])))
        return lt

    # ---- cones
    def cone(self, lits, stop=()):
        """Nodes under lits in topological order."""
        seen, out, stack = set(stop), [], [(l >> 1, 0) for l in lits]
        while stack:
            n, done = stack.pop()
            if done: out.append(n); continue
            if n in seen: continue
            seen.add(n); stack.append((n, 1))
            if self.fan[n]: stack += [(self.fan[n][0] >> 1, 0), (self.fan[n][1] >> 1, 0)]
        return out

    def support(self, lits):
        return {n for n in self.cone(lits) if n in self.pi_name}

    def sim(self, values, lits, width):
        """Bit-parallel simulation. values: node -> int of `width` bits."""
        ones = (1 << width) - 1; v = {0: 0}
        for n in self.cone(lits):
            f = self.fan[n]
            if f: v[n] = (v[f[0] >> 1] ^ (ones if f[0] & 1 else 0)) & (v[f[1] >> 1] ^ (ones if f[1] & 1 else 0))
            elif n: v[n] = values[n]
        return [v[l >> 1] ^ (ones if l & 1 else 0) for l in lits]

    def subst(self, lits, repl):
        """Rebuild lits with some nodes replaced: node -> literal."""
        new = {0: 0}
        for n in self.cone(lits):
            f = self.fan[n]
            if n in repl: new[n] = repl[n]
            elif f: new[n] = self.and_(new[f[0] >> 1] ^ (f[0] & 1), new[f[1] >> 1] ^ (f[1] & 1))
            elif n: new[n] = 2 * n
        return [new[l >> 1] ^ (l & 1) for l in lits]

    # ---- SAT
    def solver(self):
        return Sat(self)

    # ---- LUT mapping
    def _map_py(self, lits, k):
        order, cut = _cut_map(self, lits, k)
        ident, luts = {}, []
        for n in order:
            ins = sorted(cut[n])
            pat = {x: sum(1 << j for j in range(1 << len(ins)) if j >> i & 1) for i, x in enumerate(ins)}
            full = (1 << (1 << len(ins))) - 1
            v = {0: 0, **pat}
            for m in self.cone([2 * n], stop=set(ins) | {0}):
                a, b = self.fan[m]
                v[m] = (v[a >> 1] ^ (full if a & 1 else 0)) & (v[b >> 1] ^ (full if b & 1 else 0))
            ident[n] = len(luts)
            luts.append((len(luts), [('lut', ident[x]) if x in ident else ('pi', x) for x in ins], v[n]))
        return luts, [('const', l) if l < 2 else ('lut', ident[l >> 1], l & 1) if self.fan[l >> 1] else ('pi', l >> 1, l & 1) for l in lits]

    def map_luts(self, lits, k=3, effort=1):
        """Cover the logic with k-input LUTs.

        Returns (luts, outs). luts: list of (id, inputs, truth table) in topological order, where an input
        is ('pi', node) or ('lut', id). outs: for each literal, ('const', 0 or 1), or (kind, ref, inverted).
        """
        if effort < 0: return self._map_py(lits, k)
        want, order = {}, []
        for l in lits:
            if l > 1 and not self.is_pi(l) and l not in want and l ^ 1 not in want:
                want[l] = len(order); order.append(l)
        luts, named = [], {}
        if order:
            nodes = self.cone(order)
            pis = [n for n in nodes if n in self.pi_name]
            ands = [n for n in nodes if self.fan[n]]
            num = {0: 0}
            for i, n in enumerate(pis + ands): num[n] = i + 1
            enc = lambda l: 2 * num[l >> 1] | l & 1
            t = [f'aag {len(pis) + len(ands)} {len(pis)} 0 {len(order)} {len(ands)}']
            t += [str(2 * num[n]) for n in pis] + [str(enc(l)) for l in order]
            t += [f'{2 * num[n]} {enc(self.fan[n][0])} {enc(self.fan[n][1])}' for n in ands]
            with tempfile.TemporaryDirectory() as d:
                _aag_to_aig(t, d + '/a.aig')
                opt = {0: 'strash; if -K %d -a' % k,
                       1: 'strash; dc2; dch -f; if -K %d -a; mfs2 -a -e; strash; dch -f; if -K %d -a; mfs2 -a -e' % (k, k),
                       2: f'strash; ifraig; dc2; dc2; {RESYN}; dch -f; if -K {k} -a; mfs2 -a -e; strash; {RESYN}; dc2; dch -f; if -K {k} -a; mfs2 -a -e; '
                          f'strash; {RESYN}; {RESYN}; dch -f; if -K {k} -a; mfs2 -a -e'}[effort]
                r = subprocess.run([tool(ABC), '-q', f'read_aiger {d}/a.aig; {opt}; write_blif {d}/o.blif'], capture_output=True, text=True)
                if not os.path.exists(d + '/o.blif'): raise RuntimeError('abc: ' + r.stdout[-500:] + r.stderr[-500:])
                blif = open(d + '/o.blif').read().replace('\\\n', ' ')
            ins, outs, tabs = [], [], []
            for line in blif.split('\n'):
                w = line.split()
                if not w or w[0].startswith('#'): continue
                if w[0] == '.inputs': ins = w[1:]
                elif w[0] == '.outputs': outs = w[1:]
                elif w[0] == '.names': tabs.append((w[1:], []))
                elif w[0][0] != '.': tabs[-1][1].append(w)
            ref = {n: ('pi', p) for n, p in zip(ins, pis)}
            pend = tabs
            while pend:
                rest = []
                for sig, rows in pend:
                    src, dst = sig[:-1], sig[-1]
                    if not all(s in ref for s in src): rest.append((sig, rows)); continue
                    tt = 0
                    val = int(rows[0][-1]) if rows else 1
                    for i in range(1 << len(src)):
                        hit = any(all(c == '-' or int(c) == (i >> j & 1) for j, c in enumerate(r[0] if src else '')) for r in rows)
                        if hit == bool(val): tt |= 1 << i
                    luts.append((len(luts), [ref[s] for s in src], tt))
                    ref[dst] = ('lut', len(luts) - 1)
                assert len(rest) < len(pend)
                pend = rest
            for l, o in zip(order, outs): named[l] = ref[o]
        res = []
        for l in lits:
            if l < 2: res.append(('const', l))
            elif self.is_pi(l): res.append(('pi', l >> 1, l & 1))
            elif l in named: res.append((*named[l], 0))
            else: res.append((*named[l ^ 1], 1))
        return luts, res


def _cut_map(g, lits, k, keep=8):
    """A small mapper in Python: cheapest cuts by area flow. Used when ABC is not at hand."""
    roots = [l >> 1 for l in lits if l > 1]
    nodes = g.cone([2 * n for n in roots])
    refs = {n: 0 for n in nodes}
    for n in nodes:
        if g.fan[n]:
            for f in g.fan[n]: refs[f >> 1] += 1
    cuts, flow = {}, {}
    for n in nodes:
        f = g.fan[n]
        if not f: cuts[n] = [frozenset([n])]; flow[n] = 0; continue
        c = {}
        for a in cuts[f[0] >> 1]:
            for b in cuts[f[1] >> 1]:
                u = a | b
                if len(u) <= k: c[u] = 1 + sum(flow[x] for x in u)
        best = sorted(c, key=lambda u: (c[u], len(u)))[:keep]
        flow[n] = c[best[0]] / max(1, refs[n])
        cuts[n] = best + [frozenset([n])]
    need, chosen, stack = set(), {}, [n for n in roots if g.fan[n]]
    while stack:
        n = stack.pop()
        if n in chosen: continue
        chosen[n] = cuts[n][0]
        stack += [x for x in chosen[n] if g.fan[x]]
    return [n for n in nodes if n in chosen], chosen


def _aag_to_aig(t, path):
    m, i, _, o, a = map(int, t[0].split()[1:])
    with open(path, 'wb') as f:
        f.write(f'aig {m} {i} 0 {o} {a}\n'.encode())
        for l in t[1 + i:1 + i + o]: f.write((l + '\n').encode())
        for l in t[1 + i + o:]:
            g, x, y = map(int, l.split())
            if x < y: x, y = y, x
            for d in (g - x, x - y):
                while d > 127: f.write(bytes([d & 127 | 128])); d >>= 7
                f.write(bytes([d]))


class Sat:
    def __init__(self, g):
        self.g, self.s, self.done = g, Cadical153(), {0}
        self.s.add_clause([-1])     # variable of node n is n + 1

    def v(self, l):
        n = l >> 1
        if n not in self.done:
            for m in self.g.cone([l], stop=self.done):
                self.done.add(m)
                f = self.g.fan[m]
                if f:
                    a, b = [(x >> 1) + 1 if not x & 1 else -(x >> 1) - 1 for x in f]
                    self.s.add_clause([-m - 1, a]); self.s.add_clause([-m - 1, b]); self.s.add_clause([m + 1, -a, -b])
        return -n - 1 if l & 1 else n + 1

    def sat(self, lits):
        """Can all literals be true at once?"""
        if 0 in lits: return False
        return self.s.solve(assumptions=[self.v(l) for l in lits])

    def values(self, lits):
        """The literals in the example that the last call of sat found, worked out from its inputs: a node that was in no question yet has no value in there."""
        m = self.s.get_model()
        return self.g.sim({n: int(n < len(m) and m[n] > 0) for n in self.g.pis}, lits, 1)

    def add(self, lits):
        self.s.add_clause([self.v(l) for l in lits])
