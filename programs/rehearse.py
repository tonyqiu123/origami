"""How does the compiler do on cores that nobody chose? A rehearsal for the hold-out test, with protocols that we know.

  GITHUB_TOKEN=... python programs/rehearse.py draw [SEED]        needs Icarus Verilog and Yosys

The cores in cores/pool.json were picked by hand, and the compiler was improved on them. This draws others of the same protocols by lot, with the rules
and the code of cores/draw.py, and only the words below in place of its protocols. Then each one gets a shell from this script, by the same rules for all:
its clock and its reset by their names, single inputs and outputs on pins, buses on the last bytes from the host, an inout port on an origami_pad. The reset is
turned round if more registers move then in a simulation with random inputs (test/compiler/alive.py). A core that uses both edges of its clock, or the clock as a signal, gets one at half the rate from a register in the shell. No
parameter is changed. So these are no useful devices, and no bench runs. The question is only if the compiler can read the core, how short its program gets, if
it is proved, and if it does what the source does. A virtual clock of 1 MHz is asked for, 60 words.

A repository that names a protocol of the hold-out test, or a module that does, is left out here, so that those stay unopened.

Writes cores/holdout.json and cores/shells/, for the other tools on the same machine. They are not kept.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, os.path.join(ROOT, 'cores'), os.path.join(ROOT, 'test', 'compiler')]
import alive                                                                                          # noqa: E402
import draw                                                                                           # noqa: E402
import fetch                                                                                          # noqa: E402
from origami.aig import tool                                                                          # noqa: E402
from origami.clocks import TWICE                                                                      # noqa: E402
from origami.front import YOSYS, Design, SourceError, includes, plain                                 # noqa: E402
from origami.pads import with_pad                                                                     # noqa: E402

#          words that are searched, marks of a module name, how many cores
KNOWN = {'UART': (['uart'], ['uart', 'rs232'], 6), 'SPI': (['spi'], ['spi'], 6), 'I2C': (['i2c'], ['i2c', 'iic'], 6), 'I2S': (['i2s'], ['i2s'], 2),
         'PS/2': (['ps2', 'ps/2'], ['ps2'], 2), '1-Wire': (['1-wire', 'onewire', 'ds18b20'], ['onewire', 'one_wire', '1wire', 'ds18b20'], 2),
         'WS2812': (['ws2812', 'neopixel'], ['ws2812', 'ws2812b', 'neopixel'], 2), 'JTAG': (['jtag'], ['jtag', 'tap'], 1),
         'quadrature': (['quadrature', 'rotary encoder'], ['quadrature', 'quad', 'rotary'], 2), 'servo PWM': (['servo'], ['servo'], 1),
         'MDIO': (['mdio'], ['mdio', 'smi'], 1), 'CAN': (['can bus', 'can controller'], ['can'], 1)}
HOLDOUT = {name: dict(rule) for name, rule in draw.PROTOCOLS.items()}


def unopened(item):
    """Does a repository have to do with a protocol of the hold-out test?"""
    text = f"{item['name']} {item.get('description') or ''}".lower()
    return any(w.lower() in text for rule in HOLDOUT.values() for w in rule['words']) or any(draw.fits(item['name'], rule['marks']) for rule in HOLDOUT.values())


def ports(core):
    """{port: (direction, width)} of the core with its own parameters."""
    root = fetch.repo_dir(core); files = [str(root / f) for f in core['sources']]
    dirs = ' '.join(f'-I{plain(d)}' for d in includes(files)[0]); files = [plain(f) for f in files]
    r = subprocess.run([tool(YOSYS), '-q', '-p', f"read_verilog -sv {dirs} {' '.join(files)}; hierarchy -check -top {core['top']}; proc; write_json ports.json"], capture_output=True, text=True, cwd=root, timeout=300)
    if r.returncode: raise ValueError((r.stdout + r.stderr).strip()[-300:])
    with open(root / 'ports.json') as f: mod = json.load(f)['modules'][core['top']]
    return {n: (p['direction'], len(p['bits'])) for n, p in mod['ports'].items()}


def shell(name, core, found, half=False, low=None):
    """The shell, by rules that are the same for every core. half: the clock of the core is a register at half the rate.
    low: the reset is active when low, or None to go by its name"""
    single = [n for n, (way, w) in found.items() if way == 'input' and w == 1]
    clocks = [n for n in single if re.search('clk|clock', n, re.I)]
    clock = next((n for n in clocks if re.fullmatch(r'(i_|in_)?(sys_?)?(clk|clock)(_i|_in|in)?', n, re.I)), (clocks or [None])[0])
    reset = next((n for n in single if re.search('(?<!bu)rst|reset', n, re.I)), None)          # not in burst
    if low is None: low = bool(reset and re.search(r'(rst|reset)_?(n|ni|b|l)(_i|_in)?$|^(i_|in_)?n_?(rst|reset)', reset, re.I))
    pins = [f'ui_in[{i}]' for i in range(5)] + [f'uio_in[{i}]' for i in range(8)] + ['in_valid', 'out_ready']
    outs = [f'uo_out[{i}]' for i in range(6)] + [f'uio_out[{i}]' for i in range(8)] + ['out_valid', 'in_ready']
    text, con, rest, used = ['    reg half = 0; always @(posedge clk) half <= ~half;'] * half, [], [], set()
    pads = [f'{n}[{i}]' if w > 1 else n for n, (way, w) in found.items() if way == 'inout' for i in range(w)]
    if len(pads) > 8: raise ValueError(f'{len(pads)} inout wires')
    for n, (way, w) in found.items():
        if way == 'inout': text.append(f'    wire [{w - 1}:0] {n};' if w > 1 else f'    wire {n};'); con.append(f'.{n}({n})')
    for i, p in enumerate(pads):
        text.append(f'    origami_pad pad{i} (.clk(clk), .pad({p}), .in(uio_in[{i}]), .out(uio_out[{i}]), .oe(uio_oe[{i}]));')
        pins.remove(f'uio_in[{i}]'); outs.remove(f'uio_out[{i}]')
    wide = [n for n, (way, w) in found.items() if way == 'input' and w > 1]
    # every bit of a bus has its own bit of the last bytes. One byte for all of them would tie the address of a register to its data, and the core would lose what it does
    top = 8 * -(-sum(found[n][1] for n in wide) // 8); at = 0
    if wide: text.append(f"    reg [{top - 1}:0] held = 0; always @(posedge clk) if (in_valid) held <= {f'{{held[{top - 9}:0], in_data}}' if top > 8 else 'in_data'};")
    for n in wide: con.append(f'.{n}(held[{at + found[n][1] - 1}:{at}])'); at += found[n][1]
    k = 0
    for n in single:
        if n == clock: con.append(f'.{n}({"half" if half else "clk"})')
        elif n == reset: con.append(f'.{n}({"~" * low}rst)')
        else: con.append(f'.{n}({pins[k % len(pins)]})'); k += 1
    free = list(outs)
    for n, (way, w) in found.items():
        if way != 'output': continue
        if w == 1 and len(free) > 1: o = free.pop(0); used.add(o); con.append(f'.{n}({o})')
        else: text.append(f'    wire [{w - 1}:0] o_{n};'); con.append(f'.{n}(o_{n})'); rest.append((n, w))
    byte = [f"o_{n}[{min(i + 7, w - 1)}:{i}]" for n, w in rest for i in range(0, w, 8)]
    text.append(f"    assign out_data = {' ^ '.join(byte) if byte else chr(56) + chr(39) + 'd0'};")
    text += [f"    assign {o} = 1'b{int(o in ('out_valid', 'in_ready'))};" for o in outs if o not in used]
    text += [f"    assign uio_oe[{i}] = 1'b{int(f'uio_out[{i}]' in used)};" for i in range(len(pads), 8)]
    nl = '\n'
    return f"""// Made by programs/rehearse.py for {core['repository']}, commit {core['commit'][:12]}, {core['licence']}. Not a useful device.
`default_nettype none
module {name} (
    input wire clk, input wire rst, input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire [4:0] ui_in,
    output wire [5:0] uo_out, input wire [7:0] in_data, input wire in_valid, output wire in_ready,
    output wire [7:0] out_data, output wire out_valid, input wire out_ready
);
{nl.join(text)}
    {core['top']} core ({', '.join(con)});
endmodule
`default_nettype wire
"""


def turn(path, core, name):
    """Do more registers of the core move with the reset the other way round? A core that is held in reset fits every time, and does nothing."""
    files = [path, *(str(fetch.repo_dir(core) / f) for f in core['sources'])]
    try: now, other = alive.both(os.path.join(ROOT, 'build', 'alive', name), name, with_pad(files), {}, 20000)
    except Exception as e: print(f'  {name}: the reset is taken by its name: {type(e).__name__} {str(e).strip()[-150:]}'); return False
    return other is not None and other[0] > now[0]


def main():
    if len(sys.argv) < 2 or sys.argv[1] != 'draw': sys.exit(__doc__)
    seed = sys.argv[2] if len(sys.argv) > 2 else draw.seed_of(draw.round_after(time.time()) - 2)
    print('seed', seed)
    by_hand = {'/'.join(c['repository'].rstrip('/').split('/')[-2:]).lower() for c in fetch.load_pool()}
    draw.PROTOCOLS = {n: {'words': words, 'marks': marks, 'speed': None, 'like': None} for n, (words, marks, _) in KNOWN.items()}
    cores, out, taken = [], [], set()
    for protocol, (words, _, count) in KNOWN.items():
        items = {i['id']: i for w in words for i in draw.search(w)}
        good = [i for i in items.values() if not draw.repository_reason(i, by_hand) and not unopened(i)]
        print(f'{protocol}: {len(items)} repositories, {len(good)} may be drawn', flush=True)
        n = 0
        for i in draw.order(seed, good, lambda i: i['id']):
            if n == count: break
            if i['html_url'] in taken: continue
            entry = {'id': i['id'], 'repository': i['html_url'], 'licence': i['license']['spdx_id']}
            log = lambda why: out.append({'protocol': protocol, 'repository': i['html_url'], 'reason': why})
            try: core = draw.draw_from(seed, protocol, entry, log)
            except (fetch.FetchError, urllib.error.HTTPError, OSError) as e: core = log(f'could not be read: {type(e).__name__} {e}'[:200])
            if not core or any(draw.fits(core['top'], rule['marks']) for rule in HOLDOUT.values()): continue
            n += 1; taken.add(i['html_url']); name = f're{len(cores):02}_' + re.sub(r'\W', '_', core['name'])[:40]
            core |= {'name': name, 'role': '', 'virtual_clock_hz': 1_000_000, 'clocks': 1, 'shell': f'shells/{name}.v'}; core.pop('include_dirs')
            path = os.path.join(ROOT, 'cores', core['shell'])
            try:
                found = ports(core)
                with open(path, 'w') as f: f.write(shell(name, core, found))
                try: Design([path, *(str(fetch.repo_dir(core) / f) for f in core['sources'])], name)
                except SourceError as e:
                    if TWICE in str(e):
                        core['half'] = True
                        with open(path, 'w') as f: f.write(shell(name, core, found, True))
                if turn(path, core, name):              # the name of a reset does not say reliably when it is active
                    core['reset_turned'] = True; low = '~rst' not in open(path).read()
                    with open(path, 'w') as f: f.write(shell(name, core, found, core.get('half', False), low))
            except (ValueError, KeyError, subprocess.TimeoutExpired) as e:
                core['no_shell'] = str(e)[-300:]
                with open(path, 'w') as f: f.write(f'module {name} (); endmodule\n')
            cores.append(core); print(f"  {name}: {core['repository']} {core['top']}{' NO SHELL ' + core['no_shell'] if 'no_shell' in core else ''}", flush=True)
    with open(os.path.join(ROOT, 'cores', 'holdout.json'), 'w') as f: json.dump({'about': 'A rehearsal, made by programs/rehearse.py', 'seed': seed, 'cores': cores, 'rejected': out}, f, indent=1)
    reasons = [re.sub(r'module \S+: ', '', x['reason'])[:60] for x in out]
    for r in sorted(set(reasons), key=lambda r: -reasons.count(r))[:25]: print(f'{reasons.count(r):4} {r}')


if __name__ == '__main__': main()
