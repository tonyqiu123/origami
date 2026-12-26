"""Is the circuit that the compiler and the proof start from really the one in the Verilog source?

Both start from the netlist that Yosys makes with the script in origami/front.py, so a mistake in that step would be proved right. This
check does not use the compiler. It simulates the source and that netlist side by side in Icarus Verilog, with the same random inputs, and
compares every output just before each rising edge of clk: python test/compiler/source.py [NAME ...] [--clocks N]
With --planted the exact treatment of a design's own clocks (own_clocks in origami/front.py) is switched off, as it was until 2026-12-25.
The check must then reject i2s_top_rx_matejgomboc, and the script fails if it does not.

A register without a starting value is unknown in a simulator until something sets it, and 0 on the chip. An unknown output bit is not compared. But an `if`
on an unknown value goes one way in Verilog, and then the outputs can differ although no one is wrong. So if the two differ, they run once more with every
unknown register bit of the source set to its starting value, or to 0, at the start and when reset ends (SPEC.md section 5). Then every always @(*) has run once too. A register for an inout pin that
can hold z is set to z. The line then says so.

A core with a clock pin is skipped, and said so: the pin is looked at once in every virtual clock, so the two differ by design
(SPEC.md section 6).
"""
import json
import os
import random
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'programs')]
from build import cores, sources                                                      # noqa: E402  programs/build.py
from origami import pads                                                              # noqa: E402
from origami.aig import tool                                                          # noqa: E402
from origami.front import YOSYS, Design, SourceError, includes, tables, yosys_json                 # noqa: E402

BUILD = os.path.join(ROOT, 'build', 'source')
LONGEST = 900                                   # seconds for one simulation. One that never ends is a fault to look at, and no reason to lose the results of a whole run
INPUTS = {'uio_in': 8, 'ui_in': 5, 'in_data': 8, 'in_valid': 1, 'out_ready': 1}
OUTPUTS = {'uio_out': 8, 'uio_oe': 8, 'uo_out': 6, 'in_ready': 1, 'out_data': 8, 'out_valid': 1}


def netlist(d, files, top, folder):
    """The netlist as Verilog, with the module name gate. Its flip-flops on the virtual clock get clk.
    Yosys writes a register under one of its names, so its starting value is put on all of them. With -noattr it would be missing.
    A register without a starting value starts at 0, as on the chip."""
    j = json.loads(yosys_json(d.script, files))
    mod = j['modules'][top]
    for c in mod['cells'].values():
        if c['type'] != '$ff': continue
        c['type'] = '$dff'
        c['parameters']['CLK_POLARITY'] = 1
        c['connections']['CLK'] = mod['ports']['clk']['bits']
        c['port_directions']['CLK'] = 'input'
    init = {b: '0' for c in mod['cells'].values() if c['type'] == '$dff' for b in c['connections']['Q']}
    init |= {b: v for n in mod['netnames'].values() if 'init' in n['attributes'] for b, v in zip(n['bits'], reversed(n['attributes']['init'])) if v in '01'}
    for n in mod['netnames'].values():
        if any(b in init for b in n['bits']): n['attributes']['init'] = ''.join(init.get(b, 'x') for b in reversed(n['bits']))
    j['modules'] = {'gate': mod}
    with open(f'{folder}/gate.json', 'w') as f: json.dump(j, f)
    subprocess.run([tool(YOSYS), '-q', '-p', f'read_json {folder}/gate.json; write_verilog {folder}/gate.v'], check=True)


def pin_clock(d):
    """Is one of the clocks a pin? It is looked at once in every virtual clock, so what it sets off comes up to one virtual clock later than in the source (SPEC.md section 5)."""
    clock = {b for p, (way, bits) in d.ports.items() if way == 'input' and p not in ('clk', 'rst') for b in bits}; next_ = dict(d.ffs)
    return any(next_[q] in clock for n, bits in d.regs.items() if n.endswith('.was') for q in bits)


INTEGERS = set()                                # names of variables declared as integer. Icarus does not let $deposit set those, nor a word of an array


def deposit(n, value): return f'a.{n} = {value};' if n.split('.')[-1] in INTEGERS or n.endswith(']') else f'$deposit(a.{n}, {value});'


def registers(d, files):
    """[(name in the source, width, starting value, which bits can hold z)] of the registers. One that has more names gets the innermost, that is where it was declared."""
    before = d.first.split('async2sync; ')[0] + 'opt_clean; dffunmap'
    INTEGERS.clear()
    for f in files:
        with open(f, errors='replace') as s: INTEGERS.update(n for names in re.findall(r'\binteger\b([^;()]*);', s.read()) for n in re.findall(r'(?:^|,)\s*(\w+)', names))
    mod = json.loads(yosys_json(before, files))['modules'][d.top]
    q = {b for c in mod['cells'].values() if 'Q' in c['connections'] for b in c['connections']['Q']}
    start = {b: v for n in mod['netnames'].values() if 'init' in n['attributes'] for b, v in zip(n['bits'], reversed(n['attributes']['init'])) if v in '01'}
    best = {}; can = set()
    for n, v in mod['netnames'].items():        # pads.py has one more register for each that can hold z. It starts at 0, so the pin is let go, if the source gives no value
        if (m := re.fullmatch(r'(.*)\.driven\$(\d+)', n)) and m[1] in mod['netnames']:
            can.add(b := mod['netnames'][m[1]]['bits'][int(m[2])])
            if v['attributes'].get('init') != '1': start[b] = 'z'
    for n, v in mod['netnames'].items():
        if v.get('hide_name') or '.driven$' in n or not re.fullmatch(r'[\w$.\[\]]+', n) or not set(v['bits']) <= q: continue
        for b in v['bits']:
            if b not in best or (n.count('.'), len(v['bits'])) > (best[b].count('.'), len(mod['netnames'][best[b]]['bits'])): best[b] = n
    return [(n, len(b := mod['netnames'][n]['bits']), ''.join(start.get(x, '0') for x in reversed(b)), ''.join('01'[x in can] for x in reversed(b))) for n in sorted(set(best.values()))]


def bench(top, params, clocks, seed, wired=False, reset=4, known=()):
    """wired: a pin that the design drives has that level, as on the chip. A core with an inout port reads it there. reset: so many clocks of it.
    known: the registers whose unknown bits get their starting value"""
    r = random.Random(seed)
    hold = {n: r.choice((3, 20, 100)) for n in INPUTS}
    ins = '\n'.join(f'    reg [{w - 1}:0] {n} = 0;' for n, w in INPUTS.items())
    wires = '\n'.join(f'    wire [{w - 1}:0] a_{n}, b_{n};' for n, w in OUTPUTS.items())
    ports = lambda x: ', '.join(['.clk(clk)', '.rst(rst)'] + [f'.{n}({"level" if wired and n == "uio_in" else n})' for n in INPUTS] + [f'.{n}({x}_{n})' for n in OUTPUTS])
    par = f' #({", ".join(f".{k}({v})" for k, v in params.items())})' if params else ''
    # a bit changes about once in `hold` clocks, away from the clock edge
    drive = '\n'.join(f'            for (i = 0; i < {w}; i = i + 1) if ($urandom(seed) % {hold[n]} == 0) {n}[i] = ~{n}[i];' for n, w in INPUTS.items())
    # an always @(*) runs only when something that it reads changes, so without this it would leave its output unknown until then
    wake = ' '.join(f'{n} = ~{n};' for n in INPUTS)
    # an unknown bit of the source says nothing, so it is counted and not compared
    look = '\n'.join(f"""            for (i = 0; i < {w}; i = i + 1) if (a_{n}[i] === 1'bx || a_{n}[i] === 1'bz) unknown = unknown + 1; else begin
                compared = compared + 1;
                if (a_{n}[i] !== b_{n}[i]) begin bad = bad + 1; if (bad < 4) $display("clock %0d {n}[%0d]: source %b, netlist %b", k, i, a_{n}[i], b_{n}[i]); end
            end""" for n, w in OUTPUTS.items())
    begin = '\n'.join(f"        now = a.{n}; first = {w}'b{v}; z = {w}'b{z}; for (i = 0; i < {w}; i = i + 1) if (now[i] === 1'bx || now[i] === 1'bz && !z[i]) now[i] = first[i]; if (a.{n} !== now[{w - 1}:0]) " +
                      (f"a.{n} = now[{w - 1}:0];" if '1' in z else deposit(n, f'now[{w - 1}:0]'))       # Icarus deposits a z as 0
                      for n, w, v, z in known)
    # an always @(*) in the source that reads only registers has not run either, so each register goes to another value and back. More than once, for a register that is the clock of another one
    away, back = (' '.join(deposit(n, f"{t}{w}'b{v}") for n, w, v, z in known if '1' not in z) for t in ('~', ''))
    return f"""`timescale 1ns/1ps
module bench;
    reg [{max([w for _, w, _, _ in known], default=1) - 1}:0] now, first, z;
    task begin_known; begin
{begin}
    end endtask
    reg clk = 0, rst = 0;         // it rises at the start of the first clock, a reset that waits for its edge needs that
{ins}
{wires}
    integer i, k, seed = {seed}, bad = 0, compared = 0, unknown = 0;
    wire [7:0] level; genvar w;
    generate for (w = 0; w < 8; w = w + 1) begin : pin assign level[w] = a_uio_oe[w] === 1'b1 ? a_uio_out[w] : uio_in[w]; end endgenerate
    {top}{par} a ({ports('a')});
    gate b ({ports('b')});
    initial begin
        #1 {wake} #1 {wake}
        {f'{away} repeat (3) begin #1 {back} end' if away else ''}
        begin_known;
        for (k = 0; k < {clocks}; k = k + 1) begin
            #1 rst = k < {reset};
            if (k == {reset}) begin #1 begin_known; end
{drive}
            #4;
            if (k > {reset + 1}) begin
{look}
            end
            clk = 1; #5 clk = 0;
        end
        $display("result bad %0d compared %0d unknown %0d", bad, compared, unknown);
        $finish;
    end
endmodule
"""


def simulate(out, bench_file, folder, files):
    """What the bench prints. Icarus 13 refuses a few old sources that version 12 takes, so the system's own is asked if the first one in PATH says no."""
    dirs = sorted({*map(os.path.dirname, files), *includes(files)[0]})
    for where in ('', '/usr/bin/'):
        r = subprocess.run([where + 'iverilog', '-g2012', '-DPAD_STEP=1', '-o', out, '-s', 'bench', *[f'-I{x}' for x in dirs], bench_file, f'{folder}/gate.v', *files], capture_output=True, text=True)
        if not r.returncode: return subprocess.run([where + 'vvp', '-n', out], cwd=tables(files)[1], check=True, capture_output=True, text=True, timeout=LONGEST).stdout
        if not os.path.exists('/usr/bin/iverilog'): break
    raise subprocess.CalledProcessError(r.returncode, 'iverilog', r.stdout, r.stderr)


def check(name, core, clocks):
    """(right, one line about it)"""
    top, files = sources(core)
    if 'clock_pin' in core: return None, 'skipped, its clock is a pin'
    try: return same(name, top, files, core['parameters'], clocks)
    except subprocess.TimeoutExpired:           # a division by a constant is a large netlist
        ok, text = same(name, top, files, core['parameters'], clocks // 50); return ok, f'{text}, in {clocks // 50} clocks and not {clocks}, because it is slow'


def same(name, top, files, params, clocks):
    d = Design(files, top, params)
    folder = os.path.join(BUILD, name); os.makedirs(folder, exist_ok=True)
    d.reset_state()
    if pin_clock(d): return None, 'skipped, one of its clocks is a pin'
    netlist(d, files, top, folder)

    def runs(known):
        total = [0, 0, 0]; first = ''
        for seed in (1, 2, 3):
            tb = f'{folder}/bench{seed}.v'
            with open(tb, 'w') as f: f.write(bench(top, params, clocks, seed, pads.needed(files), max(4, d.reset_clocks), known))
            out = simulate(f'{folder}/sim', tb, folder, files)
            m = re.search(r'result bad (\d+) compared (\d+) unknown (\d+)', out)
            total = [a + int(b) for a, b in zip(total, m.groups())]
            if int(m[1]) and not first: first = '; ' + '; '.join(re.findall(r'^clock .*', out, re.M))
        return total, f'{total[1]} output bits compared, {total[2]} unknown in the source, {total[0]} different{first}'
    total, text = runs(())
    if total[0]:
        try: again, more = runs(registers(d, files))
        except subprocess.CalledProcessError as e: again, more = total, f'the second run is not possible, {(e.stderr or "")[:200]}'
        if again[0]: return False, f'{text}. With all registers known at the start: {more}'
        return True, f'{more}, with all registers known at the start. With unknown ones {total[0]} different'
    return True, text


def planted():
    from origami import front

    def untouched(script, files, top):
        out = os.path.join(BUILD, top + '_untouched.json'); os.makedirs(BUILD, exist_ok=True)
        with open(out, 'w') as f: f.write(yosys_json(script + 'opt_clean; dffunmap', files))
        return out
    front.own_clocks = untouched
    n = 'i2s_top_rx_matejgomboc'
    ok, text = check(n, cores()[n], 20000)
    print(f'{"ok   " if ok is False else "WRONG"} {n} with its own clock looked at one virtual clock late: {"rejected" if ok is False else "accepted"}, {text}')
    sys.exit(ok is not False)


def main():
    args = sys.argv[1:]; clocks = 20000
    if '--planted' in args: planted()
    if '--clocks' in args: i = args.index('--clocks'); clocks = int(args[i + 1]); del args[i:i + 2]
    pool = cores(); wrong = 0
    for n in args or json.load(open(os.path.join(ROOT, 'programs', 'settings.json'))):
        try: ok, text = check(n, pool[n], clocks)
        except subprocess.CalledProcessError as e: ok, text = False, (e.stderr or str(e))[:300]
        except subprocess.TimeoutExpired: ok, text = False, f'no result, the simulation did not end in {LONGEST} seconds'
        except SourceError as e: ok, text = None, f'the compiler refuses it: {str(e)[-300:]}'
        wrong += ok is False
        print(f'{"WRONG" if ok is False else "ok   " if ok else "-    "} {n}: {text}', flush=True)
    sys.exit(bool(wrong))


if __name__ == '__main__':
    main()
