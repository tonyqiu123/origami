"""Makes a network of three-input tables smaller, using facts that a general mapper does not have.

ABC sees only the logic. Here two more freedoms count: states that can never happen (the facts of invariant.py), and
inputs of a table that never matter at any output. Candidates come from simulation, a SAT solver decides.

Flags made by byte operations (a register equals a constant, and so on) can serve as inputs too: `extras`. They cost a byte
operation each, so they are used only while the program has more tables than byte operations.

A network is what Aig.map_luts returns: luts [(id, inputs, truth table)] and outs [('const', v) or (kind, ref, inverted)].
"""
import random


def lut_sim(tt, xs, ones):
    if not xs: return ones if tt & 1 else 0
    h = 1 << (len(xs) - 1)
    lo, hi = tt & ((1 << h) - 1), tt >> h
    if lo == hi: return lut_sim(lo, xs[:-1], ones)
    x = xs[-1]
    return lut_sim(lo, xs[:-1], ones) & (x ^ ones) | lut_sim(hi, xs[:-1], ones) & x


class Net:
    def __init__(self, p, targets, luts, outs, seed=1, width=1024, extras=(), sizes=(), nbytes=0, frozen=()):
        self.p, self.g, self.targets, self.frozen = p, p.g, targets, set(frozen)
        self.node = {i: (tuple(ins), tt) for i, ins, tt in luts}
        self.outs = [o if o[0] == 'const' else (o[:2], o[2]) for o in outs]
        self.rng = random.Random(seed)
        self.width = width
        self.pi = dict(p.make_samples(self.rng, width))
        self.pis = [('pi', n) for n in p.addr_of_pi] + [('pi', p.q_pi[q]) for q in p.live]
        self.extra = {('x', k): l for k, l in enumerate(extras)}
        self.size = {('x', k): n for k, n in enumerate(sizes)}      # byte operations that each of them takes
        self.nbytes = nbytes                    # byte operations the program has anyway
        self.refresh()

    # ---- structure
    def refresh(self):
        """Topological order, users, and values of everything."""
        order, seen = [], set()

        def visit(i):
            if i in seen: return
            seen.add(i)
            for k, r in self.node[i][0]:
                if k == 'lut': visit(r)
            order.append(i)
        for o in self.outs:
            if o[0] != 'const' and o[0][0] == 'lut': visit(o[0][1])
        self.node = {i: self.node[i] for i in order}
        self.order = order
        self.users = {i: set() for i in order}
        self.outrefs = {}
        for i in order:
            for k, r in self.node[i][0]:
                if k == 'lut': self.users[r].add(i)
        for o in self.outs:
            if o[0] != 'const': self.outrefs[o[0]] = self.outrefs.get(o[0], 0) + 1
        self.simulate()

    def simulate(self):
        ones = self.ones = (1 << self.width) - 1
        self.val = {('pi', n): v for n, v in self.pi.items()}
        if self.extra: self.val.update(zip(self.extra, self.g.sim(self.pi, list(self.extra.values()), self.width)))
        for i in self.order:
            ins, tt = self.node[i]
            self.val[('lut', i)] = lut_sim(tt, [self.val[x] for x in ins], ones)

    def after(self, i):
        """Everything that depends on i, in order."""
        out = {i}
        for j in self.order:
            if j not in out and any(k == 'lut' and r in out for k, r in self.node[j][0]): out.add(j)
        return out

    def only_for(self, i, keep=()):
        """Tables that are needed only because of i (without i), if the inputs in `keep` stay in use."""
        gone = {i}
        stack = [r for k, r in self.node[i][0] if k == 'lut']
        while stack:
            r = stack.pop()
            if r in gone or ('lut', r) in keep or ('lut', r) in self.outrefs: continue
            if self.users[r] <= gone:
                gone.add(r); stack += [x for k, x in self.node[r][0] if k == 'lut']
        gone.discard(i)
        return gone

    def care(self, i, dep):
        """Patterns where the value of i matters at some output."""
        v = {('lut', i): self.val[('lut', i)] ^ self.ones}
        for j in self.order:
            if j in dep and j != i:
                ins, tt = self.node[j]
                n = lut_sim(tt, [v.get(x, self.val[x]) for x in ins], self.ones)
                if n != self.val[('lut', j)]: v[('lut', j)] = n
        c = 0
        for r in self.outrefs: c |= v.get(r, self.val[r]) ^ self.val[r]
        return c

    # ---- proof of a change
    def literals(self, node, outs):
        g, lit = self.g, {}
        def of(r): return 2 * r[1] if r[0] == 'pi' else self.extra[r] if r[0] == 'x' else build(r[1])

        def build(i):
            if i not in lit:
                ins, tt = node[i]
                xs = [of(r) for r in ins]

                def f(tt, xs):
                    if not xs: return tt & 1
                    h = 1 << (len(xs) - 1)
                    return g.mux(xs[-1], f(tt & ((1 << h) - 1), xs[:-1]), f(tt >> h, xs[:-1]))
                lit[i] = f(tt, xs)
            return lit[i]
        return [o[1] if o[0] == 'const' else of(o[0]) ^ o[1] for o in outs]

    def holds(self, node, outs):
        """Same outputs as the design in every reachable state? If not, learn from the counterexample."""
        g, s = self.g, self.p.sat
        diff = g.any_([g.xor(a, b) for a, b in zip(self.literals(node, outs), self.targets)])
        if not s.sat([diff]): return True
        for n, v in zip(self.pi, s.values([2 * n for n in self.pi])): self.pi[n] = self.pi[n] << 1 | v
        self.width += 1
        self.simulate()
        return False

    # ---- moves
    def fit(self, on, off, sigs):
        """Truth table over sigs that is 1 on `on` and 0 on `off`, or None."""
        tt = 0
        for k in range(1 << len(sigs)):
            m = self.ones
            for b, s in enumerate(sigs): m &= self.val[s] if k >> b & 1 else self.val[s] ^ self.ones
            a = m & on
            if a:
                if m & off: return None
                tt |= 1 << k
        return tt

    def pairs_search(self, on, off, sigs, found, limit=3000):
        """All sets of up to three signals that tell `on` from `off`. Each must split some pair that is not split yet."""
        vals, ones, columns, tries = [self.val[s] for s in sigs], self.ones, {}, 0

        def column(k):
            """The signals that are 1 in the pattern k, as the bits of a number."""
            if k not in columns: columns[k] = sum(1 << i for i, v in enumerate(vals) if v & k)
            return columns[k]

        def first(x): return column(x & -x)
        def last(x): return column(1 << x.bit_length() - 1)

        def go(chosen, groups):
            nonlocal tries
            tries += 1
            if tries > limit: return
            if not groups: found([sigs[i] for i in chosen]); return
            x, y = groups[0]; split = first(x) ^ first(y)
            if len(chosen) == 2:                # the third one has to split them all, so a few patterns of each rule out most signals
                for x, y in groups:
                    split &= (first(x) ^ first(y)) & (first(x) ^ last(y))
                    if not split: return
                    split &= last(x) ^ first(y)
                    if not split: return
            while split:
                i = (split & -split).bit_length() - 1; split &= split - 1
                v = vals[i]; w = v ^ ones
                if len(chosen) == 2:
                    if any(x & v and y & v or x & w and y & w for x, y in groups): continue
                    go(chosen + [i], [])
                else: go(chosen + [i], [(x & m, y & m) for x, y in groups for m in (v, w) if x & m and y & m])
                if tries > limit: return
        go([], [(on, off)] if on and off else [])

    def improve(self, i, deep=True):
        """One accepted change at table i that removes tables, or changes shape at equal size. Returns the gain or None."""
        dep = self.after(i)
        care = self.care(i, dep)
        v = self.val[('lut', i)]
        on, off = v & care, (v ^ self.ones) & care
        used = {r for j in self.order for r in self.node[j][0] if r[0] == 'x'} | {r for r in self.outrefs if r[0] == 'x'}
        room = len(self.node) - self.nbytes - sum(self.size[x] for x in used)
        new_x = {x for x in self.extra if x not in used and self.size[x] < room}
        sigs = self.pis + [('lut', j) for j in self.order if j not in dep] + sorted(used) + sorted(new_x)
        options = []                            # (gain, tie, inputs, table)
        ins = list(self.node[i][0])
        free = lambda new: len(self.only_for(i, new))
        if not on or not off: options.append((1 + free(()), 1, (), 1 if on else 0))
        for s in sigs:                          # another signal does the job
            x = self.val[s]
            if not (x & off) and not (on & ~x): options.append((1 + free((s,)), 1, (s,), 0b10))
            elif not (x & on) and not (off & ~x): options.append((1 + free((s,)), 1, (s,), 0b01))
        for k in range(len(ins)):               # drop or replace one input
            rest = ins[:k] + ins[k + 1:]
            t = self.fit(on, off, rest)
            if t is not None:
                options.append((free(rest), 0.5, tuple(rest), t)); continue
            base = free(rest)
            for s in sigs:
                if s in ins: continue
                if base - (s[0] == 'lut') < 0: continue
                t = self.fit(on, off, rest + [s])
                if t is not None: options.append((free(rest + [s]), self.rng.random() * .4, tuple(rest + [s]), t))
        if deep and free(()) >= 1:
            def found(ch):
                t = self.fit(on, off, ch)
                if t is not None: options.append((free(ch), self.rng.random() * .4, tuple(ch), t))
            pick = list(sigs); self.rng.shuffle(pick)
            self.pairs_search(on, off, pick, found)
        # a new byte operation must save at least one table
        options = [(g - .5 * len(new_x & set(n)), t, n, tt) for g, t, n, tt in options]
        options = [o for o in options if o[0] >= 0]
        options.sort(key=lambda o: (-o[0], -o[1]))
        for gain, _, new, tt in options[:12]:
            if len(new) <= 1:                   # the table itself goes away
                node = dict(self.node); outs = list(self.outs)
                if not new: ref, inv, const = None, 0, tt & 1
                else: ref, inv, const = new[0], int(tt == 0b01), None
                for j in self.users[i]:
                    a, t = node[j]
                    keep = [x for x in a if x != ('lut', i)]
                    xs = keep + ([ref] if ref and ref not in keep else [])
                    nt = 0
                    for m in range(1 << len(xs)):
                        at = {x: m >> b & 1 for b, x in enumerate(xs)}
                        at[('lut', i)] = const if ref is None else at[ref] ^ inv
                        nt |= (t >> sum(at[x] << b for b, x in enumerate(a)) & 1) << m
                    node[j] = (tuple(xs), nt)
                for k, o in enumerate(outs):
                    if o[0] == ('lut', i): outs[k] = ('const', const ^ o[1]) if ref is None else (ref, o[1] ^ inv)
            else:
                node = {**self.node, i: (new, tt)}; outs = self.outs
            if self.holds(node, outs):
                before = len(self.node)
                self.node, self.outs = node, outs
                self.refresh()
                return before - len(self.node)
        return None

    def run(self, rounds=6, idle=2):
        best = None
        quiet = 0
        for r in range(rounds):
            start = len(self.node)
            todo = list(self.order); self.rng.shuffle(todo)
            for i in todo:
                if i in self.node and i not in self.frozen: self.improve(i)
            if best is None or len(self.node) < best[0]: best = (len(self.node), dict(self.node), list(self.outs), list(self.order))
            quiet = quiet + 1 if len(self.node) >= start else 0
            if quiet >= idle: break
        n, node, outs, order = best
        new = {i: k for k, i in enumerate(order)}
        ref = lambda r: ('lut', new[r[1]]) if r[0] == 'lut' else r
        luts = [(new[i], [ref(x) for x in node[i][0]], node[i][1]) for i in order]
        return luts, [o if o[0] == 'const' else (*ref(o[0]), o[1]) for o in outs]


def shrink(p, targets, luts, outs, seed=1, rounds=6, extras=(), sizes=(), nbytes=0, frozen=()):
    """frozen: tables that stay as they are. Others may use them."""
    if not luts: return luts, outs
    return Net(p, targets, luts, outs, seed, extras=extras, sizes=sizes, nbytes=nbytes, frozen=frozen).run(rounds)
