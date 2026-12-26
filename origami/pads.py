"""Cores with inout ports. The chip has a value, an enable and a level for each pin, and a core with an inout port has one wire for all three.

The shell joins that wire to an `origami_pad` (pad.v). Here the wire is taken apart, in the netlist that Yosys makes of the source:
  - what drives it becomes a value and an enable. An enable is found by walking back from the wire through multiplexers and registers to the places
    where the source says z. A register that can hold z gets a second one next to it, for the enable. If two places drive the wire, the enables are
    joined, and 0 wins over 1 as on an open-drain bus. In Verilog that case would be unknown.
  - what reads the wire reads the pin, also while the core itself drives it.
A value is 0 while the enable is 0.

That takes two steps. In a netlist `assign sda = sda_reg` makes both names one net, and then nobody can tell who reads the register and who reads
the pin. So the first step runs before that can happen, on the text of Yosys' own format, and puts an arrow cell in the place of each
assignment and at each output of a module. The second one takes the pads apart, and then the arrows out again.

This step is part of what the compiler and the proof start from, so a mistake here would be proved right. test/compiler/pads.py and
source.py compare the result with the source in a simulator, where pad.v finds the enable in another way.
"""
import json
import os
import re

PAD = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pad.v')
ARROW = 'origami_arrow'


class PadError(Exception):
    pass


def needed(files):
    """Does a source use an origami_pad?"""
    def text(f):
        with open(f, errors='replace') as s: return re.sub(r'/\*.*?\*/|//[^\n]*', ' ', s.read(), flags=re.S)
    return any(re.search(r'\borigami_pad\b', text(f)) for f in files if os.path.basename(f) != 'pad.v')


def with_pad(files):
    """The sources, and pad.v with them if one of them needs it."""
    return [*files, PAD] if needed(files) and not any(os.path.basename(f) == 'pad.v' for f in files) else list(files)


def split_signals(text):
    """The two signals of a line `connect LEFT RIGHT` in Yosys' text format."""
    depth = 0; at = 0
    for m in re.finditer(r'\{|\}|\[[^\]\s]*\](?=\s|$)|[^\s{}]+', text):
        if depth == 0 and at and not m[0].startswith('['): return text[:m.start()].strip(), text[m.start():].strip()
        depth += {'{': 1, '}': -1}.get(m[0], 0); at = m.end()
    raise PadError(f'cannot read the connection {text}')


def arrows(rtlil):
    """An arrow cell for each assignment of a module and for each output port of a module inside it. The text is that of a design whose always
    blocks are still blocks: when Yosys turns them into cells (proc), it already takes names that are joined by an assignment for one."""
    lines = rtlil.splitlines(); ports, wires, module = {}, {}, None
    bare = lambda l: re.sub(r'\s+# .*$', '', l)      # some versions write numbers for the names, and the names behind them as a comment
    for l in lines:
        if l.startswith('module '): module = bare(l).split()[1]; ports[module] = {}
        elif l.startswith('  wire '):
            words = bare(l).split()[1:]
            if 'output' in words[:-1]: ports[module][words[-1]] = int(words[words.index('width') + 1]) if 'width' in words[:-1] else 1
    pad = {bare(l).split()[1] for l in lines if re.match(r'module .*\\origami_pad$', l)}
    out, count, kind, late = [], 0, None, []            # wires: {number of the line with the module: new wires}
    arrow = lambda k, a, y: [f'  cell \\{ARROW} $arrow${k}', f'    connect \\A {a}', f'    connect \\Y {y}', '  end']
    for l in lines:
        if l.startswith('module '): module = len(out)
        elif l.startswith('  cell '): kind = bare(l).split()[1]
        elif l == '  end':
            out.append(l); kind = None
            for x in late: out += x
            late = []; continue
        elif kind is None and l.startswith('  connect '):
            y, a = split_signals(bare(l)[len('  connect '):]); count += 1
            out += arrow(count, a, y); continue
        elif kind in ports and kind not in pad and l.startswith('    connect '):
            _, port, to = bare(l).split(None, 2)
            if port in ports[kind] and to != '{ }':
                count += 1; wire = f'$from${count}'
                wires.setdefault(module, []).append(f'  wire width {ports[kind][port]} {wire}'); late.append(arrow(count, wire, to))
                l = f'    connect {port} {wire}'
        out.append(l)
    return '\n'.join(x for k, l in enumerate(out) for x in (l, *wires.get(k, []))) + '\n'


OUT = {'Y', 'Q', 'RD_DATA', 'DATA_OUT', 'OUT'}


def outputs(c):
    """The ports of a cell that drive something."""
    if c['type'] == ARROW: return ['Y']
    way = c.get('port_directions') or {}
    return [p for p in c['connections'] if (way[p] == 'output' if p in way else p in OUT)]


def open_pads(netlist, top):
    """Takes the pads and the arrows out of a flat netlist, given as Yosys' JSON. Returns the changed netlist."""
    j = json.loads(netlist); mod = j['modules'][top]; cells, names = mod['cells'], mod['netnames']
    top_bit = max([b for x in (*cells.values(),) for v in x['connections'].values() for b in v if isinstance(b, int)] +
                  [b for x in (*mod['ports'].values(), *names.values()) for b in x['bits'] if isinstance(b, int)])
    called = {b: n for n, v in names.items() if not v.get('hide_name') for b in v['bits']}
    drivers = {}
    for n, c in cells.items():
        if c['type'] == 'origami_pad': continue
        for p in outputs(c):
            for i, b in enumerate(c['connections'][p]): drivers.setdefault(b, []).append((n, p, i))
    pads = {c['connections']['pad'][0]: n for n, c in cells.items() if c['type'] == 'origami_pad'}
    if len(pads) != sum(c['type'] == 'origami_pad' for c in cells.values()): raise PadError('two pads are on one wire')
    if any(not isinstance(b, int) for b in pads): raise PadError('a pad needs a wire, and not a constant')

    def fresh():
        nonlocal top_bit
        top_bit += 1; return top_bit

    def cell(kind, **con):
        """A new cell with one output bit."""
        y = 'Q' if kind in ('$dff', '$adff') else 'Y'; b = fresh(); one = f'{1:032b}'
        width = {'WIDTH': one} if kind in ('$mux', '$pmux', '$dff', '$adff') else {'A_SIGNED': '0' * 32, **{f'{k}_WIDTH': one for k in [*con, y]}, **({'B_SIGNED': '0' * 32} if 'B' in con else {})}
        if kind == '$pmux': width['S_WIDTH'] = f'{len(con["S"]):032b}'
        cells[f'$pad${b}'] = {'hide_name': 1, 'type': kind, 'parameters': width, 'attributes': {}, 'port_directions': {**{k: 'input' for k in con}, y: 'output'}, 'connections': {**con, y: [b]}}
        return b
    source = lambda b: next(iter(drivers.get(b, [])), None) if b not in pads else None

    def ways(b):
        """The bits from which a bit gets its value unchanged, or None if a cell computes it."""
        at = source(b)
        if at is None: return None
        n, p, i = at; c = cells[n]; con = c['connections']
        if c['type'] == ARROW: return [con['A'][i]]
        if c['type'] == '$mux': return [con['A'][i], con['B'][i]]
        if c['type'] == '$pmux': return [con['A'][i], *con['B'][i::len(con['Y'])]]
        if c['type'] == '$tribuf': return ['z', con['A'][i]]
        if c['type'] in ('$dff', '$adff'): return [con['D'][i], *(['z'] if c['type'] == '$adff' and c['parameters']['ARST_VALUE'][-1 - i] == 'z' else [])]
        return None

    def can_be_z(b):
        todo, seen = [b], set()
        while todo:
            b = todo.pop()
            if b == 'z': return True
            if b in seen or not isinstance(b, int): continue
            seen.add(b); todo += ways(b) or []
        return False
    known = {}

    def enable(b):
        """A bit that is 1 while b is not z."""
        if b == 'z': return '0'
        if not isinstance(b, int) or not can_be_z(b): return '1'
        if b in known: return known[b]
        n, p, i = source(b); c = cells[n]; con = c['connections']; w = len(con[p])
        if c['type'] == ARROW: e = enable(con['A'][i])
        elif c['type'] == '$mux': e = cell('$mux', A=[enable(con['A'][i])], B=[enable(con['B'][i])], S=con['S'])
        elif c['type'] == '$pmux': e = cell('$pmux', A=[enable(con['A'][i])], B=[enable(x) for x in con['B'][i::w]], S=con['S'])
        elif c['type'] == '$tribuf': e = cell('$mux', A=['0'], B=[enable(con['A'][i])], S=con['EN'])
        else:                               # a register that can hold z. It can also hold what it has, so its enable is known before that of D
            more = {'ARST': con['ARST']} if c['type'] == '$adff' else {}
            e = known[b] = cell(c['type'], CLK=con['CLK'], D=['0'], **more); new = cells[f'$pad${e}']
            new['parameters']['CLK_POLARITY'] = c['parameters']['CLK_POLARITY']
            if more: new['parameters'] |= {'ARST_POLARITY': c['parameters']['ARST_POLARITY'], 'ARST_VALUE': '0' if c['parameters']['ARST_VALUE'][-1 - i] == 'z' else '1'}
            first = [v['attributes']['init'][-1 - v['bits'].index(b)] for v in names.values() if b in v['bits'] and 'init' in v['attributes'] and v['bits'].index(b) < len(v['attributes']['init'])]
            names[f'{called[b]}.driven${names[called[b]]["bits"].index(b)}' if b in called else f'$pad.driven${e}'] = {'hide_name': 0 if b in called else 1, 'bits': [e], 'attributes': {'init': '1'} if any(x in '01' for x in first) else {}}
            new['connections']['D'] = [enable(con['D'][i])]
        known[b] = e
        return e
    for n, c in cells.items():
        if c['type'] not in ('$mux', '$pmux', '$dff', '$adff', '$tribuf', ARROW, 'origami_pad') and any('z' in v for v in c['connections'].values()):
            raise PadError(f'the source calculates with z in a way that is not supported ({c["type"]} {n})')
    same = {}                               # bit -> the bit that takes its place
    for wire, n in pads.items():
        pad = cells[n]['connections']; parts = []
        for m, p, i in drivers.get(wire, []):
            c = cells[m]
            if c['type'] == ARROW: b = c['connections']['A'][i]
            else: b = c['connections'][p][i] = fresh(); drivers[b] = [(m, p, i)]
            parts.append((b, enable(b)))
        parts = [('0' if b == 'z' else b, e) for b, e in parts if e != '0']
        if not parts: value, on = '0', '0'
        elif len(parts) == 1: value, on = parts[0]
        else:
            on, low = '0', '0'
            for b, e in parts:
                on = cell('$or', A=[on], B=[e]); low = cell('$or', A=[low], B=[cell('$and', A=[e], B=[cell('$not', A=[b])])])
            value = cell('$and', A=[on], B=[cell('$not', A=[low])])
        for port, b in (('out', value), ('oe', on)):
            for x in pad.get(port, []):
                if isinstance(x, int): same[x] = b
        same[wire] = pad['in'][0]
    for c in cells.values():                # the $tribuf of another reader, and those of wires that are no pad
        if c['type'] == '$tribuf': c.update(type='$mux', parameters={'WIDTH': c['parameters']['WIDTH']}, connections={'A': ['0'] * len(c['connections']['A']), 'B': c['connections']['A'], 'S': c['connections']['EN'], 'Y': c['connections']['Y']},
                                            port_directions={'A': 'input', 'B': 'input', 'S': 'input', 'Y': 'output'})
    for n, c in list(cells.items()):
        if c['type'] == 'origami_pad': del cells[n]
        if c['type'] != ARROW: continue
        for a, y in zip(c['connections']['A'], c['connections']['Y']):
            if y in pads: continue
            if len(drivers[y]) > 1: raise PadError(f'{called.get(y, y)} has two drivers and is no pin')
            same[y] = a
        del cells[n]

    def end(b):
        seen = set()
        while b in same:
            if b in seen: raise PadError(f'{called.get(b, b)} drives itself')
            seen.add(b); b = same[b]
        return b
    for c in cells.values():
        for p, v in c['connections'].items():
            made = p in outputs(c)
            c['connections'][p] = v if made else ['0' if (e := end(b)) == 'z' else e for b in v]
    for x in (*mod['ports'].values(), *names.values()): x['bits'] = ['0' if (e := end(b)) == 'z' else e for b in x['bits']]
    for v in names.values():
        if 'init' in v['attributes']: v['attributes']['init'] = v['attributes']['init'].replace('z', 'x')
    for c in cells.values():
        if c['type'] == '$adff': c['parameters']['ARST_VALUE'] = c['parameters']['ARST_VALUE'].replace('z', '0')
    j['modules'] = {top: mod}
    return j
