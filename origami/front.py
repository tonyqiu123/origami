"""Read Verilog through Yosys and keep both views of it: the word-level cells and a bit-level logic graph."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile

from types import SimpleNamespace

from . import clocks, pads
from .aig import Aig, tool

YOSYS = os.environ.get('YOSYS', 'yosys')
CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'build', 'yosys')

# The proof (prove.py) starts from exactly this script too, so both see the same circuit.
# A module that asks to be kept apart (keep_hierarchy) is flattened like the others: that wish is about a layout, not about what it does.
# Where the source leaves a value undefined it is 0: constants, wires without a driver and words of a table that nobody wrote (setundef), and an
# index past the end of a vector ($shiftx, which would give x).
PREP = ('read_verilog -sv {files}; {params} hierarchy -check -top {top}; setattr -mod -unset keep_hierarchy; setattr -unset keep_hierarchy; proc; flatten; '
        'chformal -remove; delete t:$print t:$check t:$scopeinfo; memory_map; async2sync; dffunmap; '
        'chtype -map $shiftx $shift; setundef -undriven -zero; '
        'opt_expr; opt_clean')

# For a design with more clocks than clk, or on the falling edge: the flip-flops of the others become flip-flops of the virtual clock.
EDGES = ('opt_clean; dffunmap; select -set mine w:clk %co1:+[CLK] r:CLK_POLARITY=1\'1 %i; '
         'select -set others t:$dff t:$adff t:$aldff %u %u @mine %d; techmap -map {map} @others; opt_expr; opt_merge -share_all; opt_clean; ')
# A division becomes a chain of subtractions, only in designs that have one. By zero it gives what this chain gives, in Verilog that is unknown.
DIVIDE = ('$div', '$mod', '$divfloor', '$modfloor')
DIVIDE_MAP = '; techmap ' + ' '.join(f't:{t}' for t in DIVIDE) + '; opt_expr; opt_clean'
MEMORY = 4096                                   # bits of memory that are looked at more closely, not all of them may be needed
EDGE_MAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'edges.v')


class SourceError(Exception):
    pass


def includes(files):
    """(folders, files) for what the sources take in with `include. Yosys looks next to the source by itself. What is not there is looked for in the
    whole repository, that is below the nearest folder above with a .git, and else in the folder above and the ones next to it."""
    def around(here):
        top = here
        while not os.path.exists(os.path.join(top, '.git')) and top != os.path.dirname(top): top = os.path.dirname(top)
        if top != os.path.dirname(top): return [d for d, _, _ in sorted(os.walk(top)) if '.git' not in d.split(os.sep)]
        return [os.path.dirname(here), *sorted(d.path for d in os.scandir(os.path.dirname(here)) if d.is_dir())]
    folders, found, todo = [], [], [os.path.abspath(f) for f in files]
    for f in todo:
        with open(f, errors='replace') as s: names = re.findall(r'^\s*`include\s+"([^"\n]+)"', s.read(), re.M)
        here = os.path.dirname(f)
        for n in names:
            there = lambda places: next((d for d in places if os.path.isfile(os.path.join(d, n))), None)
            at = there([here, *folders]) or there(around(here))
            if at is None: continue                 # Yosys says so
            path = os.path.abspath(os.path.join(at, n))
            if at not in (here, *folders): folders.append(at)
            if path not in found: found.append(path); todo.append(path)
    return folders, found


def plain(path):
    """The path itself, or if a script of Yosys cannot have it, with a space for example, one through a link that has none."""
    safe = lambda p: re.fullmatch(r'[\w./+@%=,-]+', p)
    if safe(path): return path
    folder, name = (path, '') if os.path.isdir(path) else os.path.split(path)
    link = os.path.join(CACHE, 'links', hashlib.sha256(folder.encode()).hexdigest()[:16])
    if not os.path.isdir(link):                 # a folder of links and not one link: a file can have such a name too
        os.makedirs(os.path.dirname(link), exist_ok=True)
        new = tempfile.mkdtemp(dir=os.path.dirname(link))
        for x in os.scandir(folder):
            for n in {x.name, re.sub(r'[^\w.+-]', '_', x.name)}:
                if not os.path.lexists(os.path.join(new, n)): os.symlink(x.path, os.path.join(new, n))
        try: os.rename(new, link)               # complete at once: other processes may want the same folder at this moment
        except OSError: shutil.rmtree(new)      # and one of them was faster
    return os.path.join(link, re.sub(r'[^\w.+-]', '_', name)) if name else link


def prep_script(files, top, params=None, edges=False, clock_pin=False):
    """edges: False for a design with nothing but clk, True for the treatment by edges.v, 'settle' for the one by clocks.py, which takes more designs.
    clock_pin: the port clk is a pin like any other and not the virtual clock. It is renamed to clk_pin."""
    ps = ''.join(f'chparam -set {k} {v} {top}; ' for k, v in (params or {}).items())
    s = PREP.format(files=' '.join([*(f'-I{plain(d)}' for d in includes(files)[0]), *map(plain, files)]), params=ps, top=top)
    if pads.needed(files):
        before, after = s.split('async2sync; ')
        s = f'read_json {split_pads(before, files, top)}; async2sync; {after}'
    if not edges: return s
    rename = f'cd {top}; rename clk clk_pin; cd ..; ' if clock_pin else ''
    before, after = s.split('async2sync; ')
    if edges == 'settle':
        if clock_pin: before = f'read_json {pin_links(before, files, top)}; '
        before += 'opt_clean; dffunmap'; j = json.loads(yosys_json(before, files))
        if any(c['type'] in DIVIDE for c in j['modules'][top]['cells'].values()): j = json.loads(yosys_json(before + DIVIDE_MAP, files))
        try: return f'read_json {changed(named(clocks.settle(j, top, equal, clock_pin), top))}; ' + after
        except clocks.ClockError as e: raise SourceError(str(e)) from None
    before = f'read_json {(pin_links if clock_pin else own_clocks)(before, files, top)}; '
    return before + rename + EDGES.format(map=EDGE_MAP) + 'async2sync; ' + after


def split_pads(script, files, top):
    """Run `script` on a design with inout pins, take these apart (pads.py), and return the name of the new netlist file."""
    before, after = script.split('proc; ', 1); find = f'hierarchy -check -top {top}; '
    if find in after: before += find; after = after.replace(find, '')       # it would ask what an arrow is
    try:
        text = keep(pads.arrows(yosys_json(before, files, 'rtlil')), 'arrows_', '.il')
        return changed(named(pads.open_pads(yosys_json(f'read_rtlil {text}; proc; {after}', files), top), top))
    except pads.PadError as e: raise SourceError(str(e)) from None


def own_clocks(script, files, top):
    """Run `script`, treat clocks that the design makes with a register of its own, and return the name of the new netlist file.

    edges.v looks at a clock once in every virtual clock and acts when it has just changed. For a clock pin that is all one can do. A clock
    that comes out of a register on clk is different: in Verilog, the flip-flops behind it act in the same tick in which that register
    changes. So they are connected to the register's next value here, and edges.v then acts in the right tick. That is exact only if they read
    nothing that changes with clk in this tick, so everything else is refused."""
    text = yosys_json(script + 'opt_clean; dffunmap', files)
    j = json.loads(text); mod = j['modules'][top]; cells = mod['cells']
    clk = mod['ports']['clk']['bits'][0]
    ff = {b: n for n, c in cells.items() if 'CLK' in c['connections'] for b in c['connections']['Q']}
    drv = {b: n for n, c in cells.items() for p, v in c['connections'].items() if c['port_directions'][p] == 'output' for b in v}

    def registers(bits):
        seen, todo, found = set(), [b for b in bits if isinstance(b, int)], set()
        while todo:
            b = todo.pop()
            if b in seen: continue
            seen.add(b)
            if b in ff: found.add(b)
            elif b in drv: todo += [x for p, v in cells[drv[b]]['connections'].items() if cells[drv[b]]['port_directions'][p] == 'input' for x in v if isinstance(x, int)]
        return found

    change = {}
    for c in cells.values():                        # EDGES looks for one bit
        if 'CLK_POLARITY' in c['parameters']: c['parameters']['CLK_POLARITY'] = c['parameters']['CLK_POLARITY'][-1]
    for n, c in cells.items():
        con = c['connections']
        if 'CLK' not in con or con['CLK'][0] == clk or not registers(con['CLK']): continue
        own = con['CLK'][0]; maker = cells[ff[own]] if own in ff else None
        if not maker or maker['type'] != '$dff' or maker['connections']['CLK'][0] != clk or int(maker['parameters']['CLK_POLARITY'], 2) != 1:
            raise SourceError(f'a clock made by the design must come straight out of a register on clk without an asynchronous reset ({n})')
        read = registers([b for p, v in con.items() if p not in ('CLK', 'Q') for b in v])
        if any(cells[ff[b]]['connections']['CLK'][0] != own for b in read):
            raise SourceError(f'a register on a clock made by the design may read only inputs and registers on that same clock ({n})')
        change[n] = maker['connections']['D'][maker['connections']['Q'].index(own)]
    for n, b in change.items(): cells[n]['connections']['CLK'] = [b]
    return changed(j)


def pin_links(script, files, top):
    """Run `script` on a design whose clk is a pin, let its links act only when that pin rises, and return the name of the new netlist file.

    In Verilog a byte moves at a rising edge of clk if valid and ready are 1. The chip looks at them once in every virtual clock, and there are several
    of these in one period of the pin. So out_valid and in_ready count only in the virtual clock that sees the edge."""
    j = json.loads(yosys_json(script + 'opt_clean; dffunmap', files)); mod = j['modules'][top]
    clk = mod['ports']['clk']['bits']
    top_bit = max([b for x in (*mod['cells'].values(),) for v in x['connections'].values() for b in v if isinstance(b, int)] +
                  [b for x in (*mod['ports'].values(), *mod['netnames'].values()) for b in x['bits'] if isinstance(b, int)])
    one = f'{1:032b}'

    def cell(kind, y, **con):
        nonlocal top_bit
        top_bit += 1; width = {'WIDTH': one} if kind == '$ff' else {'A_SIGNED': '0' * 32, **{f'{k}_WIDTH': one for k in [*con, y]}, **({'B_SIGNED': '0' * 32} if 'B' in con else {})}
        mod['cells'][f'$link${top_bit}'] = {'hide_name': 1, 'type': kind, 'parameters': width, 'attributes': {}, 'port_directions': {**{k: 'input' for k in con}, y: 'output'},
                                            'connections': {**con, y: [top_bit]}}
        return [top_bit]
    was = cell('$ff', 'Q', D=clk)
    mod['netnames']['$link.was'] = {'hide_name': 1, 'bits': was, 'attributes': {}}
    rise = cell('$and', 'Y', A=clk, B=cell('$not', 'Y', A=was))
    for n in ('in_ready', 'out_valid'):
        if n in mod['ports']: mod['ports'][n]['bits'] = mod['netnames'][n]['bits'] = cell('$and', 'Y', A=mod['ports'][n]['bits'], B=rise)
    return changed(j)


def logic(cells):
    """What Design.blast needs, for the cells that hold nothing."""
    mod = {'cells': {n: c for n, c in cells.items() if c['type'] not in clocks.STATE}}; lower_pmux(mod)
    return SimpleNamespace(cells=mod['cells'], drv={b: (n, i) for n, c in mod['cells'].items() for i, b in enumerate(c['connections'].get('Y', []))})


def short_reset(cells, clk):
    """The first asynchronous reset that can be on after the registers have changed, and off again when the pins have changed too, or None. An example is a
    register AND a pin. async2sync looks at a reset once in every clock, and would miss that."""
    d = logic(cells); clock = {b: c['connections'].get('CLK', [None])[0] for c in cells.values() if c['type'] in clocks.STATE for b in c['connections']['Q']}
    leaves = {b for c in cells.values() for v in c['connections'].values() for b in v if isinstance(b, int)} - set(d.drv)
    step = {b: 3 if b not in clock else 1 if clock[b] == clk else 2 for b in leaves}         # when each of them changes: registers on clk, those behind them, pins
    for b, high in sorted({(c['connections']['ARST'][0], c['parameters']['ARST_POLARITY'][-1]) for c in cells.values() if c['type'] == '$adff'}, key=str):
        g = Aig(); old, new = ({x: g.pi((x, k)) for x in sorted(leaves)} for k in (0, 1))
        on = [Design.blast(d, g, {x: (new if step[x] <= k else old)[x] for x in leaves})([b])[0] ^ (high == '0') for k in range(4)]
        if g.solver().sat([on[0] ^ 1, g.or_(on[1], on[2]), on[3] ^ 1]): return f'a reset that a pin can end (net {b})'


def equal(cells, pairs):
    """Are the two bits of each pair the same for every value of the registers and the inputs?"""
    d = logic(cells); g = Aig()
    f = Design.blast(d, g, {b: g.pi(b) for b in sorted({b for c in cells.values() for v in c['connections'].values() for b in v if isinstance(b, int)} | {b for p in pairs for b in p if isinstance(b, int)}) if b not in d.drv})
    return not g.solver().sat([g.any_([g.xor(*f(list(p))) for p in pairs])])


def signal(mod, clk):
    """Does anything but a register's clock input read clk?"""
    return any(clk in v for c in mod['cells'].values() for p, v in c['connections'].items() if p not in ('CLK', 'C')) or any(clk in p['bits'] for p in mod['ports'].values() if p['direction'] == 'output')


def named(j, top):
    """Give every net without a name one. Yosys would do that when it reads the file, and could take a name that the netlist has from the last time."""
    mod = j['modules'][top]; names = mod['netnames']; has = {b for v in names.values() for b in v['bits']}
    for c in mod['cells'].values():
        for v in c['connections'].values():
            for b in v:
                if isinstance(b, int) and b not in has:
                    has.add(b); n = f'$net${b}'
                    while n in names: n += '_'
                    names[n] = {'hide_name': 1, 'bits': [b], 'attributes': {}}
    return j


def changed(j):
    """Keep a changed netlist under a hash of its content."""
    return keep(json.dumps(j, sort_keys=True), 'clocks_', '.json')


def part(out):
    """The name of a file that is not complete yet. Another process may write the same one at this moment."""
    return f'{out}.{os.getpid()}'


def keep(text, name, kind):
    out = os.path.join(CACHE, name + hashlib.sha256(text.encode()).hexdigest()[:24] + kind)
    if not os.path.exists(out):
        with open(part(out), 'w') as f: f.write(text)
        os.replace(part(out), out)
    return out


def loops(mod):
    """Is there a loop of logic without a register?"""
    into, left = {}, {}
    out = lambda c: [b for b in c['connections'].get('Y', []) if isinstance(b, int)]
    drv = {b: n for n, c in mod['cells'].items() for b in out(c)}
    for n, c in mod['cells'].items():
        if 'Y' not in c['connections']: continue
        makers = {drv[b] for p, v in c['connections'].items() if p != 'Y' for b in v if b in drv}; left[n] = len(makers)
        for m in makers: into.setdefault(m, []).append(n)
    ready = [n for n, k in left.items() if not k]
    while ready:
        for m in into.get(ready.pop(), []):
            left[m] -= 1
            if not left[m]: ready.append(m)
    return any(left.values())


def lower_pmux(mod):
    """Turn every many-way choice into a chain of two-way choices. A higher select wins, as in Yosys."""
    top = max([b for c in mod['cells'].values() for v in c['connections'].values() for b in v if isinstance(b, int)] + [0]) + 1
    for n, c in list(mod['cells'].items()):
        if c['type'] != '$pmux': continue
        con = c['connections']; w = len(con['Y']); cur = con['A']; del mod['cells'][n]
        for k, sel in enumerate(con['S']):
            last = k == len(con['S']) - 1
            y = con['Y'] if last else list(range(top, top + w)); top += w
            mod['cells'][f'{n}.{k}'] = {'type': '$mux', 'parameters': {}, 'connections': {'A': cur, 'B': con['B'][k * w:(k + 1) * w], 'S': [sel], 'Y': y}}
            cur = y


def tables(files):
    """The files that the sources load with $readmemh or $readmemb, and the folder from which their names are right. That can be the top folder
    of a repository, so it is looked for from the folder of each source upwards. Without such a file: [], None."""
    for f in files:
        with open(f, errors='replace') as s: names = sorted(set(re.findall(r'"([^"\n]+\.(?:hex|mem|bin|dat|txt|rom|init))"', s.read())))
        folder = os.path.dirname(os.path.abspath(f))
        while names and folder != os.path.dirname(folder):
            found = [p for p in (os.path.join(folder, n) for n in names) if os.path.isfile(p)]
            if found: return found, folder
            folder = os.path.dirname(folder)
    return [], None


def misread(files):
    """Refuse what Yosys reads without a word and takes for something else: the strength of a driver, as in `assign (strong0, highz1) scl = x;`, which says when
    a wire is let go, the gate notif0, which it makes a notif1 (0.72), and tran, which it makes an assignment in one direction."""
    for f in files:
        with open(f, errors='replace') as s: text = re.sub(r'/\*.*?\*/|//[^\n]*|"(?:[^"\\\n]|\\.)*"', ' ', s.read(), flags=re.S)
        found = re.search(r'\(\s*((?:supply|strong|pull|weak|highz)[01])\s*(,\s*(?:supply|strong|pull|weak|highz)[01]\s*)?\)', text)
        if found and os.path.abspath(f) != pads.PAD: raise SourceError(f'{os.path.basename(f)} gives a driver a strength, {found[1]}. That is not supported: write the case in which the wire is let go as z')
        if gate := re.search(r'(?:^|;)\s*(notif0|tran)\b(?=[^;]*\()', text, re.M): raise SourceError(f'{os.path.basename(f)} has the gate {gate[1]}, which is not supported')


def memories(files, top, params):
    """Refuse a memory that is far too large before Yosys makes registers of it: 8192 bytes of them take it many minutes and all the memory of a small computer."""
    script = PREP.format(files=' '.join([*(f'-I{plain(d)}' for d in includes(files)[0]), *map(plain, files)]), params=''.join(f'chparam -set {k} {v} {top}; ' for k, v in (params or {}).items()), top=top)
    script = script.split('chformal')[0].replace('read_verilog', 'read_verilog -nomem2reg', 1)      # or Yosys makes registers already while it reads, if there is an asynchronous reset
    try: mod = json.loads(yosys_json(script + 'opt_clean', files))['modules'][top]
    except SourceError: return                  # the full script says what is wrong
    used = [{c['parameters']['MEMID'].lstrip('\\') for c in mod['cells'].values() if c['type'].startswith(kind)} for kind in ('$memwr', '$memrd')]
    size = {n: m['width'] * m['size'] for n, m in mod.get('memories', {}).items() if all(n.lstrip('\\') in u for u in used)}
    if sum(size.values()) > MEMORY: raise SourceError(f'the memory {max(size, key=size.get)} has {max(size.values())} bits, and two sheets have room for 366 bits of state')


def silent(script, files):
    """The same script on copies of the sources without their messages ($display and the like). Yosys stops at a format that it does not know, such
    as %.1f, although messages are no hardware. Only the calls are blanked, all else stays in its place, and test/compiler/reader.py compares the
    result with what another reader makes of the originals."""
    call = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:[^"\\\n]|\\.)*"|\$(?:display|write|strobe|monitor|info|warning|error)[bho]?\s*(?=[(;])', re.S)
    for f in files:
        text = open(f, errors='replace').read(); out = []; at = 0
        while m := call.search(text, at):
            out.append(text[at:m.end()]); at = m.end()
            if m[0][0] != '$': continue
            out[-1] = out[-1][:-len(m[0])]; depth = 0; end = at
            while depth or text[end] == '(':        # up to the closing bracket, past strings and comments
                skip = call.match(text, end)
                if skip: end = skip.end(); continue
                depth += {'(': 1, ')': -1}.get(text[end], 0); end += 1
            out.append(re.sub(r'[^\n]', ' ', text[m.start():end])); at = end
        folder = os.path.join(CACHE, 'silent', hashlib.sha256((f + text).encode()).hexdigest()[:16]); os.makedirs(folder, exist_ok=True)
        copy = os.path.join(folder, os.path.basename(plain(f)))
        with open(part(copy), 'w') as g: g.write(''.join(out) + text[at:])
        os.replace(part(copy), copy)
        script = script.replace(plain(f), copy).replace('read_verilog -sv ', f'read_verilog -sv -I{os.path.dirname(plain(f))} ')
    return script


def yosys_json(script, files, form='json'):
    """Run Yosys and return its JSON, or its own text format. Kept in build/yosys under a hash of the script, the sources and the tables that they load."""
    h = hashlib.sha256(script.encode())
    loaded, folder = tables(files)
    for f in [*files, *includes(files)[1], *loaded]: h.update(open(f, 'rb').read())
    os.makedirs(CACHE, exist_ok=True)
    out = os.path.join(CACHE, h.hexdigest()[:24] + '.' + form)
    if not os.path.exists(out):
        run = lambda s: subprocess.run([tool(YOSYS), '-q', '-p', f'{s}; write_{form} {part(out)}'], cwd=folder, capture_output=True, text=True)
        r = run(script)
        if r.returncode and 'ERROR: System task' in r.stdout + r.stderr: r = run(silent(script, files))
        if r.returncode: raise SourceError((r.stdout + r.stderr)[-1500:])
        lost = re.search(r'Replacing floating point parameter (\S+) = (\S+) with string', r.stdout + r.stderr)
        if lost: raise SourceError(f'the parameter {lost[1]} is given as a real number, and Yosys keeps only six decimals of it: {lost[2]}. Give an integer parameter instead')
        os.replace(part(out), out)
    return open(out).read()


class Design:
    """One module: inputs, outputs and flip-flops, with the next state as word cells. settle: True or False if it is known that clocks.settle has to
    treat it or not. Only test/compiler/reader.py says so."""

    def __init__(self, files, top, params=None, clock_pin=False, settle=None):
        # The proof cuts the same netlist, so the compiler and the proof start from one circuit.
        files = [os.path.abspath(f) for f in pads.with_pad(files)]     # Yosys may run in another folder, see tables()
        misread(files); memories(files, top, params)
        self.settled = False
        self.script = self.first = prep_script(files, top, params)
        mod = json.loads(yosys_json(self.script, files))['modules'][top]
        empty = next((c['type'] for c in mod['cells'].values() if c['type'][0] != '$'), None)
        if empty: raise SourceError(f'the module {empty} has no content')
        clk = (mod['ports'].get('clk') or {'bits': [None]})['bits'][0]
        ways = [(c['connections']['CLK'][0], int(c['parameters']['CLK_POLARITY'], 2)) for c in mod['cells'].values() if 'CLK' in c['connections']]
        # async2sync lets a latch keep what it showed before the clock, although it still follows what the clock changes. And it cannot do a register that resets itself
        early = json.loads(yosys_json(self.first.split('async2sync; ')[0] + 'opt_clean; dffunmap', files))['modules'][top]['cells']
        early = next((c['type'] for c in early.values() if c['type'] in ('$dlatch', '$adlatch', '$dlatchsr', '$sr', '$dffsr', '$aldff')), None) or short_reset(early, clk)
        if settle is not None: early = settle and 'the other circuit'
        if early or clock_pin or set(ways) - {(clk, 1)} or loops(mod):
            try:
                if early: raise SourceError(f'{early} needs more')
                self.script = prep_script(files, top, params, True, clock_pin)
                mod = json.loads(yosys_json(self.script, files))['modules'][top]
                left = next((c['type'] for c in mod['cells'].values() if re.search('ff|latch|sr$', c['type']) and c['type'] not in ('$ff', '$dff')), None)
                if left or loops(mod) or clk is not None and not clock_pin and signal(mod, clk): raise SourceError(f'{left or "clk as a signal, or a loop,"} needs more')
            except SourceError:
                self.settled = True
                self.script = prep_script(files, top, params, 'settle', clock_pin)
                mod = json.loads(yosys_json(self.script, files))['modules'][top]
        if any(c['type'] in DIVIDE for c in mod['cells'].values()):
            self.script += DIVIDE_MAP
            mod = json.loads(yosys_json(self.script, files))['modules'][top]
        lower_pmux(mod)
        driven = {b: n for n, p in mod['ports'].items() if p['direction'] == 'input' for b in p['bits']}
        for n, c in mod['cells'].items():
            for b in c['connections'].get('Y', c['connections'].get('Q', [])):
                if b in driven:         # Yosys takes it without a word, and two readers of Verilog make two different circuits of it
                    name = next((f'{m}[{v["bits"].index(b)}]' for m, v in mod['netnames'].items() if b in v['bits'] and not v.get('hide_name')), b)
                    raise SourceError(f'{name} has two drivers, {driven[b]} and {n}')
                driven[b] = n
        self.top = top
        self.ports = {n: (p['direction'], p['bits']) for n, p in mod['ports'].items()}
        self.cells = mod['cells']
        self.drv = {}
        self.ffs = []                       # (q bit, d bit)
        self.clocks = set()
        for n, c in self.cells.items():
            con = c['connections']
            if c['type'] == '$ff': self.ffs += list(zip(con['Q'], con['D']))
            elif c['type'] in ('$dff', '$_DFF_P_', '$_DFF_N_'):
                pol = c['type'] == '$_DFF_P_' or (c['type'] == '$dff' and int(c['parameters']['CLK_POLARITY'], 2) == 1)
                clk = con['CLK' if c['type'] == '$dff' else 'C'][0]
                self.clocks.add((clk, pol))
                self.ffs += list(zip(con['Q'], con['D']))
            elif c['type'] in ('$dlatch', '$_DLATCH_P_', '$_DLATCH_N_', '$sr', '$dffsr', '$aldff', '$tribuf', '$_TBUF_') or 'mem' in c['type']:
                raise SourceError(f'{c["type"]} is not supported ({n})')
            else:
                for i, b in enumerate(con.get('Y', [])): self.drv[b] = (n, i)
        clk = self.ports.get('clk', (0, [None]))[1][0]
        if self.clocks - {(clk, True)}:
            raise SourceError(f'one clock named clk is supported, this has {len(self.clocks)}')
        if clk is not None and signal(mod, clk): raise SourceError(f'clk is the virtual clock, so it cannot be used as a signal. {clocks.TWICE}')
        self.q = [q for q, _ in self.ffs]
        self.qset = set(self.q)
        # names and grouping: the shortest net name that holds a flip-flop bit names it
        self.init = {}
        best = {}
        for name, n in mod['netnames'].items():
            iv = n['attributes'].get('init')
            for i, b in enumerate(n['bits']):
                if b in self.qset:
                    if iv and i < len(iv) and iv[-1 - i] in '01': self.init[b] = int(iv[-1 - i])
                    key = (n.get('hide_name', 0), name.count('.'), len(name), name)
                    if b not in best or key < best[b][0]: best[b] = (key, name, i)
        self.name = {b: (v[1], v[2]) for b, v in best.items()}
        self.regs = {}                      # name -> bits, low first
        for b in self.q:
            nm, i = self.name.get(b, (f'n{b}', 0))
            self.regs.setdefault(nm, []).append((i, b))
        self.regs = {n: [b for _, b in sorted(v)] for n, v in self.regs.items()}
        # an asynchronous reset hides the register's own name behind a multiplexer: use that name for people
        self.pretty = dict(self.name)
        pub = {b: (nm, i) for nm, n in mod['netnames'].items() if not n.get('hide_name') for i, b in enumerate(n['bits'])}
        behind = {}; self.after = {}        # after: net bit -> register, for each multiplexer between a register and a constant
        for c in self.cells.values():
            if c['type'] in ('$mux', '$_MUX_'):
                con = c['connections']
                for a, b, y in zip(con['A'], con['B'], con['Y']):
                    for q, k in ((a, b), (b, a)):
                        if q in self.qset and k in ('0', '1'): self.after.setdefault(y, q)
                        if q in self.qset and k in ('0', '1') and self.pretty.get(q, ('$',))[0].startswith('$') and y in pub: self.pretty[q] = pub[y]; behind[q] = y
        # and in the program file, if one name holds the whole register. The best one is as wide as the register
        at = {}
        for nm, v in mod['netnames'].items():
            if not v.get('hide_name'):
                for i, b in enumerate(v['bits']): at.setdefault(b, {})[nm] = i
        named = {}
        for n, bits in self.regs.items():
            places = [at[behind[b]] for b in bits if b in behind] if n.startswith('$') else []
            good = [m for m in (set.intersection(*map(set, places)) if places else ()) if all(a[m] < b[m] for a, b in zip(places, places[1:])) and m not in self.regs and m not in named]
            named[min(good, key=lambda m: (len(mod['netnames'][m]['bits']) != len(bits), m.count('.'), len(m), m)) if good else n] = bits
        self.regs = named
        # the registers of one bit that are a clock for others. Each of their two values can be a page: most of the design rests in one of them
        self.ticks = []
        if self.settled:
            old = json.loads(yosys_json(self.first.split('async2sync; ')[0] + 'opt_clean; dffunmap', files))['modules'][top]
            made = {c['connections']['CLK'][0] for c in old['cells'].values() if 'CLK' in c['connections']}
            self.ticks = [n for n, b in self.regs.items() if len(b) == 1 and n in old['netnames'] and old['netnames'][n]['bits'][0] in made]

    def d_of(self):
        return dict(self.ffs)

    # ---- bit-level logic
    def blast(self, g, src):
        """Returns f(bits) -> literals. src maps a net bit (flip-flop output or module input) to a literal."""
        memo = {'0': 0, '1': 1, 'x': 0, 'z': 0}
        memo.update(src)
        cells, drv = self.cells, self.drv

        def cell(n):
            c = cells[n]; t = c['type']; con = c['connections']; p = c['parameters']
            val = lambda k: [memo[b] for b in con[k]]

            def ext(k, w):
                v = val(k); s = int(p.get(k + '_SIGNED', '0'), 2) and v
                return (v + [v[-1] if s else 0] * w)[:w]
            w = len(con['Y'])
            some = lambda a: g.every([x ^ 1 for x in a]) ^ 1
            red = {'$reduce_and': g.every, '$reduce_or': some, '$reduce_bool': some}
            if t in ('$_AND_', '$_OR_', '$_XOR_', '$_XNOR_', '$_NAND_', '$_NOR_', '$_ANDNOT_', '$_ORNOT_'):
                a, b = val('A')[0], val('B')[0]
                y = [{'$_AND_': lambda: g.and_(a, b), '$_OR_': lambda: g.or_(a, b), '$_XOR_': lambda: g.xor(a, b),
                      '$_XNOR_': lambda: g.xor(a, b) ^ 1, '$_NAND_': lambda: g.and_(a, b) ^ 1, '$_NOR_': lambda: g.or_(a, b) ^ 1,
                      '$_ANDNOT_': lambda: g.and_(a, b ^ 1), '$_ORNOT_': lambda: g.or_(a, b ^ 1)}[t]()]
            elif t == '$_NOT_': y = [val('A')[0] ^ 1]
            elif t in ('$_MUX_', '$_NMUX_'):
                y = [g.mux(val('S')[0], val('A')[0], val('B')[0]) ^ (t == '$_NMUX_')]
            elif t in ('$not', '$pos', '$neg'):
                a = ext('A', w)
                y = [x ^ 1 for x in a] if t == '$not' else a if t == '$pos' else g.add([x ^ 1 for x in a], [0] * w, 1)[0]
            elif t in ('$and', '$or', '$xor', '$xnor'):
                f = {'$and': g.and_, '$or': g.or_, '$xor': g.xor, '$xnor': lambda a, b: g.xor(a, b) ^ 1}[t]
                y = [f(a, b) for a, b in zip(ext('A', w), ext('B', w))]
            elif t in red: y = [red[t](val('A'))]
            elif t in ('$reduce_xor', '$reduce_xnor'):
                x = 0
                for a in val('A'): x = g.xor(x, a)
                y = [x ^ (t == '$reduce_xnor')]
            elif t == '$logic_not': y = [some(val('A')) ^ 1]
            elif t == '$logic_and': y = [g.and_(some(val('A')), some(val('B')))]
            elif t == '$logic_or': y = [g.or_(some(val('A')), some(val('B')))]
            elif t in ('$add', '$sub'):
                a, b = ext('A', w), ext('B', w)
                y = g.add(a, [x ^ (t == '$sub') for x in b], int(t == '$sub'))[0]
            elif t in ('$eq', '$ne', '$eqx', '$nex', '$lt', '$le', '$gt', '$ge'):
                m = max(len(con['A']), len(con['B'])) + 1
                sg = int(p['A_SIGNED'], 2) and int(p['B_SIGNED'], 2)
                if sg: a, b = ext('A', m), ext('B', m); a[-1] ^= 1; b[-1] ^= 1
                else: a, b = (val('A') + [0] * m)[:m], (val('B') + [0] * m)[:m]
                y = [{'$eq': lambda: g.eq(a, b), '$eqx': lambda: g.eq(a, b), '$ne': lambda: g.eq(a, b) ^ 1, '$nex': lambda: g.eq(a, b) ^ 1,
                      '$lt': lambda: g.ult(a, b), '$ge': lambda: g.ult(a, b) ^ 1, '$gt': lambda: g.ult(b, a), '$le': lambda: g.ult(b, a) ^ 1}[t]()]
            elif t == '$mux':
                s = val('S')[0]; y = [g.mux(s, a, b) for a, b in zip(val('A'), val('B'))]
            elif t in ('$shl', '$sshl', '$shr', '$sshr', '$shift', '$shiftx'):
                sg = int(p['A_SIGNED'], 2)
                m = max(w, len(con['A']))
                a, b = ext('A', m), val('B')
                right = lambda v, amt, f: _shift(g, v, amt, f, 1)
                left = lambda v, amt: _shift(g, v, amt, 0, -1)
                if t in ('$shl', '$sshl'): y = left(a, b)
                elif t in ('$shr', '$sshr'): y = right(a, b, a[-1] if t == '$sshr' and sg else 0)
                elif int(p['B_SIGNED'], 2):
                    neg = g.add([x ^ 1 for x in b], [0] * len(b), 1)[0]
                    y = [g.mux(b[-1], x, z) for x, z in zip(right(a, b, 0), left(a, neg))]
                else: y = right(a, b, 0)
            elif t == '$mul':
                a, b = ext('A', w), ext('B', w)
                y = [0] * w
                for i in range(w): y = g.add(y, [0] * i + [g.and_(b[i], x) for x in a[:w - i]])[0]
            else: raise SourceError(f'cell {t} is not supported')
            y = (y + [0] * w)[:w]
            for b, l in zip(con['Y'], y): memo.setdefault(b, l)

        def need(bits):
            stack = [b for b in bits if b not in memo]
            path = set()
            while stack:
                b = stack[-1]
                if b in memo: stack.pop(); continue
                if b not in drv: raise SourceError(f'net {b} has no driver')
                n = drv[b][0]
                deps = [x for k, v in cells[n]['connections'].items() if k != 'Y' for x in v if x not in memo]
                if deps:
                    if n in path: raise SourceError(f'combinational loop through {n}')
                    path.add(n); stack += deps
                else:
                    cell(n); path.discard(n); stack.pop()
            return [memo[b] for b in bits]
        need.memo = memo
        return need

    # ---- reset
    def reset_state(self):
        """The state after reset, by three-valued simulation. Bits that reset does not set use the Verilog
        initial value, or 0. Returns {bit: value} and the set of bits that reset leaves alone.
        Two clocks of reset, from any state at all. A register on a clock that the design makes may not have seen an edge of it by then. So for a
        design that clocks.py has taken care of, reset starts from the initial values and goes on for up to 64 clocks, and a register that has
        settled by the middle of that time counts as set. self.reset_clocks says how many clocks that takes."""
        g = Aig()
        lit = {q: g.pi(('q', q)) for q in self.q}
        for n, (dr, bits) in self.ports.items():
            if dr == 'input':
                for b in bits: lit[b] = g.pi(('i', n, b)) if n != 'rst' else 1
        f = self.blast(g, lit)
        nxt = f([d for _, d in self.ffs])

        def clock(val):
            v = {0: (0, 1)}                 # node -> (can be 1, can be 0)
            for n in g.cone(nxt):
                fa = g.fan[n]
                if fa:
                    a, b = [v[x >> 1] if not x & 1 else v[x >> 1][::-1] for x in fa]
                    v[n] = (a[0] & b[0], a[1] | b[1])
                elif n:
                    nm = g.pi_name[n]
                    k = val.get(nm[1]) if nm[0] == 'q' else None
                    v[n] = (1, 1) if k is None else (k, 1 - k)
            new = {}
            for (q, _), l in zip(self.ffs, nxt):
                one, zero = v[l >> 1] if not l & 1 else v[l >> 1][::-1]
                if one + zero == 1: new[q] = one
            return new
        val = clock(clock({})); self.reset_clocks = 2       # the same as in the proof. A longer reset could set more bits
        if self.settled:
            seen = [{q: self.init.get(q, 0) for q in self.q}]
            for _ in range(64): seen.append(clock(seen[-1]))
            for q in self.q:
                late = {s.get(q) for s in seen[32:]}
                if q in val or len(late) > 1 or None in late: continue
                val[q], = late; self.reset_clocks = max(self.reset_clocks, 1 + max((k for k, s in enumerate(seen) if s.get(q) != val[q]), default=0))
        free = {q for q in self.q if q not in val}
        return {q: val.get(q, self.init.get(q, 0)) for q in self.q}, free


def _shift(g, v, amount, fill, d):
    for k, s in enumerate(amount):
        n = 1 << k
        v = [g.mux(s, v[i], v[i + d * n] if 0 <= i + d * n < len(v) else fill) for i in range(len(v))]
    return v
