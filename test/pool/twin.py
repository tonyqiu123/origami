"""Runs a compiled program on the chip's RTL, next to its own Verilog source: python test/pool/twin.py [NAME ...] [--clocks N] [--planted N] [--kept K/N]

Build the programs first: python programs/build.py. PROGRAMS=<folder> takes them from another folder.

The benches of run.py know a protocol, so there has to be one for each core. This one knows none and works for every program. The pins change at random, and
a host sends and takes bytes at random times. At the start of each pass the source gets what the sheet has sampled, and one clock. The pins that the
pass sets, the byte that it takes and the byte that it sends must be those of the source. Nothing of the compiler is used for that but the
starting state. So this looks at all steps from the Verilog to the RTL at once, but only at the states that random inputs reach.

The virtual clock is as fast as the program allows, so the passes follow each other without a gap. A core with `same_pass` shows its pins as they are after the
clock edge, so there they are read after it. Not compared: a core with a clock that is a pin. A core with an inout port reads its own level in the source at once and on the chip one pass later (SPEC.md
section 5), so there the netlist stands for the source, and test/compiler/source.py compares the two.

--planted N flips one bit in N copies of each program. If the source and the chip then still agree, that bit made no difference that random inputs show. It fails if
no flipped bit at all is noticed.

The line says how many pins of the source changed. If none did and no byte was sent, the program runs once more for ten times as long, with one seed. If that is still so, the line says quiet: random inputs do not
reach what the core is for, and the comparison says little. An I2C target waits for its address, for example.
"""
import json
import os
import random
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'programs'), os.path.join(ROOT, 'test', 'compiler'), HERE]
import source                                                                         # noqa: E402  test/compiler/source.py
from build import cores, sources                                                      # noqa: E402
from origami import pads                                                              # noqa: E402
from origami.front import Design, includes, tables, yosys_json                        # noqa: E402
from origami.wrap import shell_wrapper                                                # noqa: E402
from run import CHIP, CLOCK_HZ, PROGRAMS                                              # noqa: E402

BUILD = os.path.join(HERE, 'build')
OUT = {'uio_out': 8, 'uio_oe': 8, 'uo_out': 6}


def start(d, files, gate):
    """[(register in the source, width, value after reset, which bits can hold z)]. The value is the one that the program starts with, as far as the netlist still has the bit."""
    value, _ = d.reset_state(); nets = json.loads(yosys_json(d.script, files))['modules'][d.top]['netnames']; at = {}
    for n, v in nets.items():
        for i, b in enumerate(v['bits']):
            q = b if b in d.qset else d.after.get(b)
            if q is not None and not v.get('hide_name'): at[n, i] = str(value[q])
    if gate: return []
    return [(n, w, ''.join(at.get((n, w - 1 - k), b) for k, b in enumerate(v)), z) for n, w, v, z in source.registers(d, files)]


def bench(top, params, j, regs, clocks, seed, reset, gate, late):
    pins = 'w_uio_out = a_uio_out; w_uio_oe = a_uio_oe; w_uo_out = a_uo_out;'
    r = random.Random(seed); link_in, link_out = j.get('links', [0, 0]); hold = [r.choice((3, 20, 100)) for _ in range(13)]
    par = f' #({", ".join(f".{k}({v})" for k, v in params.items())})' if params and not gate else ''
    put = '\n'.join(f"        now = a.{n}; first = {w}'b{v}; a_z = {w}'b{z}; if (now[{w - 1}:0] !== first[{w - 1}:0]) " +
                    (f"a.{n} = first[{w - 1}:0];" if '1' in z else source.deposit(n, f'first[{w - 1}:0]')) for n, w, v, z in regs)
    away = ' '.join(source.deposit(n, f"~{w}'b{v}") for n, w, v, z in regs if '1' not in z)        # so that every always @(*) that reads only registers runs once
    flip = '\n'.join(f"        if ($urandom(seed) % {h} == 0) level[{i}] = ~level[{i}];" for i, h in enumerate(hold))
    look = '\n'.join(f"""            for (i = 0; i < {w}; i = i + 1) if (w_{n}[i] === 1'bx || w_{n}[i] === 1'bz) unknown = unknown + 1; else begin compared = compared + 1;
                if (w_{n}[i] !== c_{n}[i]) begin bad = bad + 1; if (bad < 4) $display("clock %0d {n}[%0d]: source %b, chip %b", k, i, w_{n}[i], c_{n}[i]); end end""" for n, w in OUT.items())
    return f"""`timescale 1ps/1ps
module bench;
    reg [{max([w for _, w, _, _ in regs], default=1) - 1}:0] now, first, a_z;
    task begin_known; begin
{put}
    end endtask
    reg hclk = 0, sclk = 0, rst = 0, srst = 0, go = 0, in_valid = 0, out_ready = 0; reg [7:0] in_data = 0; reg [12:0] level = 0;
    integer seed = {seed}, i, k = 0, bad = 0, compared = 0, unknown = 0, took = 0, sent = 0;
    wire [7:0] c_uio_out, c_uio_oe, c_out_data, a_uio_out, a_uio_oe, a_out_data; wire [5:0] c_uo_out, a_uo_out; wire c_in_ready, c_out_valid, a_in_ready, a_out_valid;
    // ---- the chip, with a host. A pin that the chip drives has that level
    wire [7:0] uio; genvar g; generate for (g = 0; g < 8; g = g + 1) begin : pin assign uio[g] = c_uio_oe[g] ? c_uio_out[g] : level[g]; end endgenerate
    chip_{top} chip (.clk(hclk), .rst(rst), .uio_in(uio), .uio_out(c_uio_out), .uio_oe(c_uio_oe), .ui_in(level[12:8]), .uo_out(c_uo_out), .in_data(in_data), .in_valid(in_valid), .in_ready(c_in_ready),
        .out_data(c_out_data), .out_valid(c_out_valid), .out_ready(out_ready));
    always #{int(5e11 / j['most_hz'])} hclk = ~hclk;
    always @(negedge hclk) begin
{flip}
        if (!in_valid | c_in_ready) begin in_valid = $urandom(seed) % 8 == 0; in_data = $urandom(seed); end
        out_ready = $urandom(seed) % 4 == 0;
    end
    // ---- the source
    reg [12:0] s_pins = 0; reg s_valid = 0, s_ready = 0; reg [7:0] s_data = 0;
    {'gate' if gate else top}{par} a (.clk(sclk), .rst(srst), .uio_in(s_pins[7:0]), .ui_in(s_pins[12:8]), .in_data(s_data), .in_valid(s_valid), .out_ready(s_ready), .uio_out(a_uio_out), .uio_oe(a_uio_oe),
        .uo_out(a_uo_out), .in_ready(a_in_ready), .out_data(a_out_data), .out_valid(a_out_valid));
    // ---- one pass, one clock
    reg pop = 0, push = 0, w_pop, w_push; reg [7:0] pushed, w_data, w_uio_out, w_uio_oe; reg [5:0] w_uo_out; reg [21:0] was, all, moved = 0;
    always @(posedge chip.fclk) if (go) begin
        if (chip.slot{link_in}.sheet.pop) pop = 1;
        if (chip.slot{link_out}.sheet.push) begin push = 1; pushed = chip.slot{link_out}.sheet.out_data; end
        if (chip.slot0.sheet.first) begin
            #1;             // the last word of the pass before has done its work, and the sheet has sampled its inputs
            if (k > 0) begin
                all = {{w_uo_out, w_uio_oe, w_uio_out}};
                if (k > 1) for (i = 0; i < 22; i = i + 1) if ((was[i] ^ all[i]) === 1'b1) moved[i] = 1;
                was = all;
{look}
                if (w_pop === 1'bx || w_push === 1'bx) unknown = unknown + 1; else begin compared = compared + 2;
                if (w_pop !== pop) begin bad = bad + 1; if (bad < 4) $display("clock %0d takes a byte: source %b, chip %b", k, w_pop, pop); end
                if (w_push !== push || push && (^w_data !== 1'bx) && w_data !== pushed) begin bad = bad + 1; if (bad < 4) $display("clock %0d sends a byte: source %b %h, chip %b %h", k, w_push, w_data, push, pushed); end end
                took = took + pop; sent = sent + push;
            end
            pop = 0; push = 0; k = k + 1;
            if (k > {clocks}) begin $display("result bad %0d compared %0d unknown %0d took %0d sent %0d moved %b", bad, compared, unknown, took, sent, moved); $finish; end
            s_pins = chip.slot0.sheet.pin_s; s_valid = chip.slot{link_in}.sheet.inv_s; s_data = chip.slot{link_in}.sheet.in_data; s_ready = chip.slot{link_out}.sheet.outr_s;
            #10 {'' if late else pins} w_pop = a_in_ready & s_valid; w_push = a_out_valid & s_ready; w_data = a_out_data;
            #1 sclk = 1; #1000 {pins if late else ''} sclk = 0; #1000;
        end
    end
    initial begin
        #10 s_pins = ~s_pins; s_data = ~s_data; s_valid = 1; s_ready = 1; #10 s_pins = 0; s_data = 0; s_valid = 0; s_ready = 0;       // wakes every always @(*)
        #10 srst = 1; repeat ({reset}) begin #10000 sclk = 1; #10000 sclk = 0; end
        #10 srst = 0; {'#10 ' + away if away else ''} repeat (3) #10 begin_known;       // more than once, for a register that is the clock of another one
        rst = 1; #100000 rst = 0; go = 1;
        #{int(1e12 / j['most_hz']) * (clocks + 100)} $display("the chip has stopped after %0d passes", k); $finish;
    end
endmodule
"""


def twin(name, core, clocks, planted=0, seeds=(1, 2, 3)):
    """[(right, one line)], or a reason why this core is not compared."""
    if 'clock_pin' in core: return 'not compared, its clock is a pin'
    top, files = sources(core); j = json.load(open(os.path.join(PROGRAMS, name + '.json')))
    for k in ('ticks', 'tick_edges', 'lock_on'): j.pop(k, None)             # one clock is one pass, whatever starts it
    j['most_hz'] = min(j['most_hz'], CLOCK_HZ // 12)                        # a byte needs some chip clocks from the bench to the link, also if the program is shorter
    d = Design(files, top, core['parameters'])
    if source.pin_clock(d): return 'not compared, one of its clocks is a pin'
    gate = pads.needed(files); regs = start(d, files, gate)
    folder = os.path.join(BUILD, 'twin_' + name); os.makedirs(folder, exist_ok=True)
    if gate: source.netlist(d, files, top, folder)
    ref = [os.path.join(folder, 'gate.v')] if gate else files
    j['name'] = 'chip_' + top; out = []
    r = random.Random(name)
    for fault in range(planted + 1):
        bad = compared = unknown = took = sent = moved = 0; first = ''
        spoiled = json.loads(json.dumps(j)); what = ''
        if fault:
            words = [(x, i) for x in spoiled.get('sheets', [spoiled]) for i in range(len(x['words']))]; x, i = r.choice(words); bit = r.randrange(64)
            x['words'][i] = f"{int(x['words'][i], 16) ^ 1 << bit:016x}"; what = f'word {i} with bit {bit} flipped'
        for seed in seeds if not fault else (1,):
            with open(f'{folder}/chip.v', 'w') as f: f.write(shell_wrapper(spoiled, CLOCK_HZ, j['most_hz']))
            with open(f'{folder}/bench.v', 'w') as f: f.write(bench(top, core['parameters'], j, regs, clocks, seed, max(4, d.reset_clocks), gate, core.get('same_pass')))
            dirs = sorted({*map(os.path.dirname, files), *includes(files)[0]})
            subprocess.run(['iverilog', '-g2012', '-DSIM', '-DFUNCTIONAL', '-o', f'{folder}/sim', '-s', 'bench', *[f'-I{x}' for x in dirs], f'{folder}/bench.v', f'{folder}/chip.v', *CHIP, *ref], check=True, capture_output=True, text=True)
            log = subprocess.run(['vvp', '-n', f'{folder}/sim'], cwd=tables(files)[1], capture_output=True, text=True, timeout=1500).stdout
            m = re.search(r'result bad (\d+) compared (\d+) unknown (\d+) took (\d+) sent (\d+) moved ([01]+)', log)
            if not m and not (fault and ('the chip has stopped' in log or 'a pass was still running' in log)): raise RuntimeError('the simulation failed: ' + ' '.join(log.split())[-250:])      # so that it does not count as a planted fault that was noticed
            if not m: bad += 1; first = first or '; ' + ' '.join(log.split())[-200:]; continue
            a, b, c, e, f = map(int, m.groups()[:5]); moved |= int(m[6], 2); bad += a; compared += b; unknown += c; took += e; sent += f
            if a and not first: first = '; ' + '; '.join(re.findall(r'^clock .*', log, re.M))
            if fault and bad: break
        out.append((not bad, f'{compared} values compared, {unknown} unknown in the source, {bad} different, {took} bytes taken and {sent} sent, {bin(moved).count('1')} pins of the source change{first}', what, bool(moved or sent)))
    return out


def main():
    args = sys.argv[1:]; opt = {'--clocks': 5000, '--planted': 0}
    for o in opt:
        if o in args: i = args.index(o); opt[o] = int(args[i + 1]); del args[i:i + 2]
    pool = cores(); wrong = made = noticed = 0
    if '--kept' in args:                        # part K of N of the programs in the folder programs/
        i = args.index('--kept'); k, m = map(int, args[i + 1].split('/')); del args[i:i + 2]
        args += sorted(f[:-5] for f in os.listdir(os.path.join(ROOT, 'programs')) if f.endswith('.json') and f[:-5] in pool)[k::m]
    for n in args or json.load(open(os.path.join(ROOT, 'programs', 'settings.json'))):
        try:
            res = twin(n, pool[n], opt['--clocks'], opt['--planted'])
            if not isinstance(res, str) and res[0][0] and not res[0][3]: res[:1] = twin(n, pool[n], 10 * opt['--clocks'], seeds=(1,))
        except subprocess.CalledProcessError as e: res = [(False, (e.stderr or str(e))[-300:], '', True)]
        except subprocess.TimeoutExpired: res = [(False, 'the simulation did not end', '', True)]
        except RuntimeError as e: res = [(False, str(e), '', True)]
        if isinstance(res, str): print(f'-     {n}: {res}', flush=True); continue
        ok, text, _, live = res[0]; wrong += not ok
        print(f'{"WRONG" if not ok else "ok   " if live else "quiet"} {n}: {text}', flush=True)
        if len(res) > 1:
            seen = [w for good, _, w, _ in res[1:] if not good]; made += len(res) - 1; noticed += len(seen)
            print(f'      {n}: {len(seen)} of {len(res) - 1} programs with one flipped bit differ from the source. Not noticed: {", ".join(w for good, _, w, _ in res[1:] if good) or "none"}', flush=True)
    if made: print(f'{"ok   " if noticed else "WRONG"} {noticed} of {made} flipped bits noticed'); wrong += not noticed
    sys.exit(bool(wrong))


if __name__ == '__main__':
    main()
