"""Facts that hold in every state the design can reach, found by induction and checked again by the proof.

Two kinds: a flip-flop that never leaves its reset value, and the set of values a small register can take.
Both are inductive: they hold after reset, and if all of them hold before a clock they all hold after it.
"""
from .aig import Aig


class Facts:
    def __init__(self):
        self.const = {}         # q bit -> value
        self.sets = {}          # register name -> sorted values (over all bits of the register)


def find(design, free_inputs, max_bits=5):
    """free_inputs: f(port, bit) -> None if the input is free, or its fixed value."""
    g = Aig()
    src = {q: g.pi(('q', q)) for q in design.q}
    for n, (dr, bits) in design.ports.items():
        if dr != 'input': continue
        for i, b in enumerate(bits):
            v = free_inputs(n, i)
            src[b] = g.pi(('i', n, i)) if v is None else v
    f = design.blast(g, src)
    nxt = dict(zip(design.q, f([d for _, d in design.ffs])))
    init, unset = design.reset_state()
    facts = Facts()
    # bits that reset does not touch may still be assumed 0 at the start: the program image sets them
    const = dict(init)
    small = {n: b for n, b in design.regs.items() if 2 <= len(b) <= max_bits}
    sets = {n: {tuple(init[b] for b in bits)} for n, bits in small.items()}
    s = g.solver()

    # A selector per fact, so facts can be withdrawn without a new solver.
    csel = {q: g.pi(('sel', q)) for q in const}
    for q, v in const.items(): s.add([csel[q] ^ 1, src[q] ^ (v ^ 1)])
    val_lit = {}
    member = {}

    def vlit(n, t, where):
        k = (n, t, where)
        if k not in val_lit:
            val_lit[k] = g.all_([(src[b] if where == 'q' else nxt[b]) ^ (x ^ 1) for b, x in zip(small[n], t)])
        return val_lit[k]
    while True:
        assume = [csel[q] for q in const]
        for n, vs in sets.items():
            k = (n, tuple(sorted(vs)))
            if k not in member: member[k] = g.any_([vlit(n, t, 'q') for t in vs])
            assume.append(member[k])
        changed = False
        # one query that looks for any broken constant, repeated until none is left
        while const:
            bad = g.any_([nxt[q] ^ v for q, v in const.items()])
            if not s.sat(assume + [bad]): break
            gone = [q for (q, v), x in zip(const.items(), s.values([nxt[q] for q in const])) if x != v]
            assert gone, 'the example of the solver breaks no constant'
            for q in gone: del const[q]
            assume = [csel[q] for q in const] + assume[len(assume) - len(sets):]
            changed = True
        for n in list(sets):
            while True:
                out = g.all_([vlit(n, t, 'd') ^ 1 for t in sets[n]])
                if not s.sat(assume + [out]): break
                t = tuple(s.values([nxt[b] for b in small[n]])); changed = True
                assert t not in sets[n], 'the example of the solver has no new value'
                sets[n].add(t)
                if len(sets[n]) == 1 << len(small[n]): break
        if not changed: break
    facts.const = const
    for n, vs in sets.items():
        if len(vs) < 1 << sum(b not in const for b in small[n]):
            facts.sets[n] = sorted(sum(x << i for i, x in enumerate(t)) for t in vs)
    return facts, init, unset
