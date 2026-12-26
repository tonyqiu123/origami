"""Designs with clocks of their own: dividers, ripple counters, gated clocks, latches, and asynchronous resets that the design makes itself.

A pass of a program is one clock of `clk`. In Verilog more can happen in it: a register on clk changes, that is an edge for registers on a divided
clock, these change too, and that may reset others. A simulator works through this in rounds until nothing changes, in no time. Here the same
rounds are written out as logic, so that all of it is one next state:

  round 0    the registers on clk take their inputs as they were before the edge. So do those whose clock comes from a pin and has just changed.
  round n    a register whose clock changed in round n - 1, or whose asynchronous reset or load is on, reacts to what the design was after that round.
             All of them do so at once, as Verilog's non-blocking assignments do.
  always     logic, and a latch that is open, follow at once.

It ends when a round changes nothing, whatever the state and the inputs are. For a divider that is after round 1. If it does not end, the design is
refused. Between two clocks of clk the asynchronous resets and loads act on what the pins do, in the same way.

What this decides where Verilog leaves it open:
  - A clock made by logic from more than one register has no glitches: all registers of a round change together, and then the logic follows.
  - A register on a divided clock that reads a register on clk sees its new value. Simulators do that too if it is read directly. Real hardware with
    such a design depends on its delays.
A clock that comes from a pin, also through logic or through an asynchronous reset, is looked at once in every pass. An edge that rst makes on a divided
clock does not count, because rst only sets the starting state.

front.py calls this for designs with latches and the like, and for those that its two simpler ways refuse (edges.v, and own_clocks for a clock that comes
straight out of a register).
The result is what the compiler and the proof start from. test/compiler/clocks.py and source.py compare it with the source in a simulator.
"""
import sys

ROUNDS = 24
TWICE = 'Give the core a clock made by a register at twice the rate, see SPEC.md section 5'
STATE = {'$dff', '$adff', '$aldff', '$dffsr', '$dlatch', '$adlatch', '$ff'}
CONTROLS = ('ARST', 'ALOAD', 'EN', 'SET', 'CLR')


class ClockError(Exception):
    pass


def settle(j, top, equal, clock_pin=False):
    """j: a netlist as Yosys' JSON, with the registers as the source has them. equal(cells, pairs): are the two bits of each pair the same in every
    state and for every input? clock_pin: the port clk is a pin, and the virtual clock has no name.
    Returns the netlist with one clock and nothing asynchronous."""
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 100_000))
    mod = j['modules'][top]; cells, names = mod['cells'], mod['netnames']
    top_bit = max([b for c in cells.values() for v in c['connections'].values() for b in v if isinstance(b, int)] +
                  [b for x in (*mod['ports'].values(), *names.values()) for b in x['bits'] if isinstance(b, int)] + [1])
    clk = mod['ports']['clk']['bits'][0] if 'clk' in mod['ports'] and not clock_pin else None
    rst = set(mod['ports']['rst']['bits']) if 'rst' in mod['ports'] else set()
    called = {b: n for n, v in names.items() if not v.get('hide_name') for b in v['bits']}
    regs = {n: c for n, c in cells.items() if c['type'] in STATE}
    for n, c in cells.items():
        if n not in regs and ('ff' in c['type'].lower() or 'latch' in c['type'] or 'mem' in c['type'] or c['type'] == '$sr'):
            raise ClockError(f'{c["type"]} is not supported ({n})')
    drv = {b: (n, i) for n, c in cells.items() if n not in regs for p, v in c['connections'].items() if c['port_directions'][p] == 'output' for i, b in enumerate(v)}
    of = {b: n for n, c in regs.items() for b in c['connections']['Q']}
    given = lambda c: {p: v for p, v in c['connections'].items() if c['port_directions'][p] == 'input'}

    # ---- new logic
    made, muxes = {}, {}                        # what a new cell computes -> its outputs, so that the same logic is made once
    one = f'{1:032b}'; plain = {'A_SIGNED': '0' * 32, 'A_WIDTH': one, 'Y_WIDTH': one}

    def fresh(n=1):
        nonlocal top_bit
        top_bit += n; return list(range(top_bit - n + 1, top_bit + 1))

    def cell(kind, params, to, out, width):
        """The outputs of a cell, a new one or one that is there."""
        key = (kind, tuple(sorted(params.items())), tuple(sorted((p, tuple(v)) for p, v in to.items())))
        if key not in made:
            y = made[key] = fresh(width)
            cells[f'$clocks${y[0]}'] = {'hide_name': 1, 'type': kind, 'parameters': dict(params), 'attributes': {}, 'port_directions': {**{p: 'input' for p in to}, out: 'output'}, 'connections': {**to, out: y}}
        return made[key]

    def no(a): return {'0': '1', '1': '0'}[a] if a in ('0', '1') else cell('$not', plain, {'A': [a]}, 'Y', 1)[0]

    def both(a, b):
        if '0' in (a, b): return '0'
        if a == '1' or a == b: return b
        return a if b == '1' else cell('$and', {**plain, 'B_SIGNED': '0' * 32, 'B_WIDTH': one}, {'A': [a], 'B': [b]}, 'Y', 1)[0]

    def pick(s, a, b):
        """s ? b : a, for all bits of a register."""
        while (s, tuple(a)) in muxes: a = muxes[s, tuple(a)]        # it was chosen by the same condition already
        if s == '0' or a == b: return list(a)
        if s == '1': return list(b)
        y = cell('$mux', {'WIDTH': f'{len(a):032b}'}, {'A': list(a), 'B': list(b), 'S': [s]}, 'Y', len(a)); muxes[s, tuple(y)] = list(a)
        return list(y)

    class Now:
        """The design at one moment: the values of the registers, where they are no longer those before the clock, and the logic behind them."""

        def __init__(self, values): self.values, self.memo, self.busy = values, {}, set()

        def __getitem__(self, b):
            if not isinstance(b, int): return '0' if b in 'xz' else b
            if b in of: return self.values.get(b, b)
            if b not in drv: return b           # an input
            if b not in self.memo:
                n, _ = drv[b]; c = cells[n]
                if n in self.busy: raise ClockError(f'a loop of logic without a register, at {called.get(b, n)}')
                self.busy.add(n)
                to = {p: self.all(v) for p, v in given(c).items()}
                self.busy.discard(n)
                same = all(x == y or y in ('x', 'z') for p, v in to.items() for x, y in zip(v, c['connections'][p]))
                (out, y), = [(p, v) for p, v in c['connections'].items() if c['port_directions'][p] == 'output']
                self.memo.update(zip(y, y if same else cell(c['type'], c['parameters'], to, out, len(y))))
            return self.memo[b]

        def all(self, bits): return [self[b] for b in bits]

    # ---- from one moment to the next
    def level(c, name): return int(c['parameters'].get(name, '1')[-1], 2)
    def active(now, b, high): return now[b] if high else no(now[b])
    latches = [n for n, c in regs.items() if 'EN' in c['connections']]

    def forced(c, now, word):
        """What a register holds after its asynchronous inputs acted."""
        con, kind = c['connections'], c['type']
        if kind in ('$dlatch', '$adlatch'): word = pick(active(now, con['EN'][0], level(c, 'EN_POLARITY')), word, now.all(con['D']))
        if kind in ('$adff', '$adlatch'):
            value = [x if x in '01' else '0' for x in reversed(c['parameters']['ARST_VALUE'].rjust(len(word), '0'))][:len(word)]
            word = pick(active(now, con['ARST'][0], level(c, 'ARST_POLARITY')), word, value)
        if kind == '$aldff': word = pick(active(now, con['ALOAD'][0], level(c, 'ALOAD_POLARITY')), word, now.all(con['AD']))
        if kind == '$dffsr':
            word = [pick(active(now, s, level(c, 'SET_POLARITY')), [q], ['1'])[0] for s, q in zip(con['SET'], word)]
            word = [pick(active(now, r, level(c, 'CLR_POLARITY')), [q], ['0'])[0] for r, q in zip(con['CLR'], word)]
        return word

    def same(old, new):
        pairs = sorted({(a, b) for n in old for a, b in zip(old[n], new[n]) if a != b}, key=str)
        return not pairs or equal(cells, pairs)

    def moment(word):
        """The registers hold `word`, and what is open follows."""
        for _ in range(ROUNDS):
            now = Now({b: v for n, c in regs.items() for b, v in zip(c['connections']['Q'], word[n])})
            new = {n: forced(regs[n], now, word[n]) for n in latches}
            if same({n: word[n] for n in latches}, new): return now
            word = {**word, **new}
        raise ClockError('a latch that depends on itself')

    def react(now, fired):
        """What the registers hold in the next round. fired: register -> a bit that is 1 if its clock has just changed"""
        return {n: now.all(c['connections']['Q']) if n in latches else forced(c, now, pick(fired.get(n, '0'), now.all(c['connections']['Q']), now.all(c['connections']['D']))) for n, c in regs.items()}

    # ---- the clocks. A net that is clk or its inverse is the virtual clock, or its other edge
    def source(b):
        turned = 0
        while b in drv and cells[drv[b][0]]['type'] in ('$not', '$_NOT_', '$pos', '$buf', '$_BUF_'):
            n, i = drv[b]; turned ^= 'not' in cells[n]['type'].lower(); a = cells[n]['connections']['A']
            if i >= len(a): break
            b = a[i]
        return b, turned
    cones = {}

    def cone(b):
        """The registers and the inputs on which a net depends."""
        if b not in cones:
            seen, todo = set(), [b]
            while todo:
                x = todo.pop()
                if x in seen or not isinstance(x, int): continue
                seen.add(x)
                if x not in of and x in drv: todo += [y for v in given(cells[drv[x][0]]).values() for y in v]
            cones[b] = {of[x] for x in seen if x in of}, {x for x in seen if x not in of and x not in drv}
        return cones[b]
    base, clocks, edges = [], {}, set()
    for n, c in regs.items():
        if c['type'] == '$ff': base.append(n); continue
        if 'CLK' not in c['connections']: continue                  # a latch
        b, turned = source(c['connections']['CLK'][0]); up = level(c, 'CLK_POLARITY') ^ turned
        if b == clk and clk is not None: base.append(n); edges.add(up)
        elif isinstance(b, int): clocks.setdefault(b, []).append((n, up))
    if len(edges) > 1: raise ClockError(f'it uses both edges of clk. {TWICE}')
    if any(clk in cone(b)[1] for b in clocks): raise ClockError(f'it makes a clock out of clk with logic. {TWICE}')

    # ---- what can change between two clocks of clk, because of an input
    def controls(c): return {(b, level(c, f'{p}_POLARITY')) for p in CONTROLS if p in c['connections'] for b in c['connections'][p]}

    def restless(quiet):
        found = set()
        while True:
            more = {n for n, c in regs.items() if n not in found and controls(c) and
                    any(cone(b)[1] - quiet or cone(b)[0] & found for p, v in given(c).items() if p in CONTROLS or p == 'AD' or 'EN' in c['connections'] for b in v)}
            if not more: return found
            found |= more
    loose, stored = restless(rst), restless(set())

    def seen_late(b):
        """Does a pin change this clock, so that a register on it has to act? Not if the reset that changes it holds all of them."""
        makers = [regs[n] for n in cone(b)[0] & loose]
        return bool(cone(b)[1] - rst) or any(m['type'] != '$adff' or not all(controls(m) <= controls(regs[n]) for n, _ in clocks[b]) for m in makers)
    was = {b: fresh()[0] for b in sorted(clocks) if seen_late(b)}

    # ---- before the clock: what is stored, and then the inputs acted
    kept = {n: fresh(len(c['connections']['Q'])) if n in stored else c['connections']['Q'] for n, c in regs.items()}
    now = moment({n: list(w) for n, w in kept.items()})
    for _ in range(ROUNDS):
        new = react(now, {})
        if same({n: now.all(c['connections']['Q']) for n, c in regs.items()}, new): break
        now = moment(new)
    else: raise ClockError('an asynchronous reset that depends on itself')
    shown = {n: now.all(regs[n]['connections']['Q']) for n in stored}

    # ---- the rounds, from here on in terms of what the design shows
    edge = lambda old, new, up: both(new, no(old)) if up else both(no(new), old)
    now = Now({}); fired = {n: '1' for n in base}
    for b, members in clocks.items():
        if b in was: fired |= {n: edge(was[b], now[b], up) for n, up in members}
    for _ in range(ROUNDS):
        new = react(now, fired)
        if same({n: now.all(c['connections']['Q']) for n, c in regs.items()}, new): break
        nxt = moment(new)
        fired = {n: edge(now[b], nxt[b], up) for b, members in clocks.items() if now[b] != nxt[b] for n, up in members}
        never = {f for f in set(fired.values()) if f == '0' or equal(cells, [(f, '0')])}
        fired = {n: f for n, f in fired.items() if f not in never}
        now = nxt
    else: raise ClockError('its clocks or resets drive each other in a circle')

    # ---- the registers of the result
    kind, tick = ('$dff', {'CLK': [clk]}) if clk is not None else ('$ff', {})

    def register(name, q, d):
        cells[name] = {'hide_name': 1, 'type': kind, 'parameters': {'WIDTH': f'{len(q):032b}', **({'CLK_POLARITY': one} if tick else {})}, 'attributes': {},
                       'port_directions': {**{p: 'input' for p in (*tick, 'D')}, 'Q': 'output'}, 'connections': {**tick, 'D': list(d), 'Q': list(q)}}
    start = {b: v['attributes']['init'][-1 - i] for v in names.values() if 'init' in v['attributes'] for i, b in enumerate(v['bits']) if i < len(v['attributes']['init'])}
    ends = {n: now.all(c['connections']['Q']) for n, c in regs.items()}
    for n, c in regs.items():
        q = c['connections']['Q']; del cells[n]
        if n not in stored: register(n, q, ends[n]); continue
        register(f'{n}$kept', kept[n], ends[n])
        names[f'$kept${n}'] = {'hide_name': 1, 'bits': kept[n], 'attributes': {'init': ''.join(start.get(b, 'x') for b in reversed(q))} if any(start.get(b, 'x') in '01' for b in q) else {}}
        wide = f'{len(q):032b}'
        cells[f'{n}$shown'] = {'hide_name': 1, 'type': '$or', 'parameters': {'A_SIGNED': '0' * 32, 'B_SIGNED': '0' * 32, 'A_WIDTH': wide, 'B_WIDTH': one, 'Y_WIDTH': wide}, 'attributes': {},
                               'port_directions': {'A': 'input', 'B': 'input', 'Y': 'output'}, 'connections': {'A': shown[n], 'B': ['0'], 'Y': q}}
        for v in names.values():
            if 'init' in v['attributes'] and set(v['bits']) & set(q): v['attributes']['init'] = ''.join('x' if b in q else x for b, x in zip(reversed(v['bits']), v['attributes']['init'].rjust(len(v['bits']), 'x')))
    for b, w in was.items():
        names[f'$clock${b}.was'] = {'hide_name': 1, 'bits': [w], 'attributes': {}}
        register(f'$clock${b}$was', [w], [now[b]])
    if clock_pin:
        mod['ports']['clk_pin'] = mod['ports'].pop('clk')
        if 'clk' in names: names['clk_pin'] = names.pop('clk')
    j['modules'] = {top: mod}
    return j
