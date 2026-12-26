"""Does the core do anything in its shell? python test/compiler/alive.py [NAME ...] [--clocks N]

All other checks compare a program with its source. If the shell holds the core in reset, both do nothing, and every check passes. That happened with a core
that programs/rehearse.py had drawn: its reset is called RESET and is active when low. So this simulates the source alone, with random inputs, and counts the bits
of its registers and outputs that change after the reset has ended. It does the same with the reset the other way round. If more registers move then, the
shell has the reset wrong. That, or no register that moves, is DEAD.

If registers move and no output does, the line says quiet. That is no fault by itself: random inputs never call an I2C target by its address, and a servo has one
pulse in 20,000 clocks, for example. Only a bench of the protocol can say more.
"""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from source import INPUTS, LONGEST, OUTPUTS, ROOT, registers                            # noqa: E402
from build import cores, sources                                                      # noqa: E402  programs/build.py
from origami.front import Design, includes, tables                                    # noqa: E402

BUILD = os.path.join(ROOT, 'build', 'alive')
RESET = re.compile(r'\.(\w+)\s*\(\s*([~!]?)\s*rst\s*\)')


def bench(top, params, clocks, regs, reset=4):
    """Counts the bits that go from a known value to the other one after the reset."""
    seen = [(f'a.{n}', w) for n, w, _, _ in regs] + [(f'a_{n}', w) for n, w in OUTPUTS.items()]
    keep = '\n'.join(f'    reg [{w - 1}:0] was{i}, moved{i} = 0;' for i, (_, w) in enumerate(seen))
    look = '\n'.join(f'                if ({n} !== was{i}) for (i = 0; i < {w}; i = i + 1) if (({n}[i] ^ was{i}[i]) === 1\'b1) moved{i}[i] = 1;' if w > 1 else
                     f"                if (({n} ^ was{i}) === 1'b1) moved{i} = 1;" for i, (n, w) in enumerate(seen))
    save = '\n'.join(f'            was{i} = {n};' for i, (n, _) in enumerate(seen))
    tell = '\n'.join(f'        $display("moved {n[2:]} {w} %0d", $countones(moved{i}));' for i, (n, w) in enumerate(seen))
    ins = '\n'.join(f'    reg [{w - 1}:0] {n} = 0;' for n, w in INPUTS.items())
    wires = '\n'.join(f'    wire [{w - 1}:0] a_{n};' for n, w in OUTPUTS.items())
    ports = ', '.join(['.clk(clk)', '.rst(rst)'] + [f'.{n}({n})' for n in INPUTS] + [f'.{n}(a_{n})' for n in OUTPUTS])
    par = f' #({", ".join(f".{k}({v})" for k, v in params.items())})' if params else ''
    # each input is quick for a while and then slow, so that short pulses and long levels both come
    drive = '\n'.join(f'            for (i = 0; i < {w}; i = i + 1) if ($urandom(seed) % (k / 512 % 3 == 0 ? 3 : k / 512 % 3 == 1 ? 20 : 100) == 0) {n}[i] = ~{n}[i];' for n, w in INPUTS.items())
    return f"""`timescale 1ns/1ps
module bench;
    reg clk = 0, rst = 0;
{ins}
{wires}
{keep}
    integer i, k, seed = 1;
    {top}{par} a ({ports});
    initial begin
        for (k = 0; k < {clocks}; k = k + 1) begin
            #1 rst = k < {reset};
{drive}
            #4;
            if (k > {reset + 1}) begin
{look}
            end
{save}
            clk = 1; #5 clk = 0;
        end
{tell}
        $finish;
    end
endmodule
"""


def moving(folder, top, files, params, clocks):
    """[(name, bits, bits that move)] of the registers, and of the outputs"""
    os.makedirs(folder, exist_ok=True)
    regs = registers(Design(files, top, params), files)
    with open(f'{folder}/bench.v', 'w') as f: f.write(bench(top, params, clocks, regs))
    dirs = sorted({*map(os.path.dirname, files), *includes(files)[0]})
    for where in ('', '/usr/bin/'):
        r = subprocess.run([where + 'iverilog', '-g2012', '-DPAD_STEP=1', '-o', f'{folder}/sim', '-s', 'bench', *[f'-I{x}' for x in dirs], f'{folder}/bench.v', *files], capture_output=True, text=True, errors='replace')
        if not r.returncode: break
        if not os.path.exists('/usr/bin/iverilog'): break
    if r.returncode: raise RuntimeError('iverilog: ' + r.stderr.strip()[-300:])
    out = subprocess.run([where + 'vvp', '-n', f'{folder}/sim'], cwd=tables(files)[1], check=True, capture_output=True, text=True, errors='replace', timeout=LONGEST).stdout
    res = [(n, int(w), int(m)) for n, w, m in re.findall(r'^moved (\S+) (\d+) (\d+)$', out, re.M)]
    regs, outs = res[:len(regs)], res[len(regs):]
    return [r for r in regs if '.' in r[0]] or regs, outs                              # the registers of the shell itself do not count


def both(folder, top, files, params, clocks):
    """(register bits that move, all, output bits that move) as the shell is, and the same with the reset the other way round, or None without a reset"""
    def count(folder, files): regs, outs = moving(folder, top, files, params, clocks); return sum(m for _, _, m in regs), sum(w for _, w, _ in regs), sum(m for _, _, m in outs)
    now = count(folder, files); shell = open(files[0], errors='replace').read()
    if not RESET.search(shell): return now, None
    turned = os.path.join(folder, 'turned.v')
    with open(turned, 'w') as f: f.write(RESET.sub(lambda m: f'.{m[1]}({"" if m[2] else "~"}rst)', shell))
    return now, count(os.path.join(folder, 'turned'), [turned, *files[1:]])


def check(name, core, clocks):
    """(DEAD, quiet, ok or -, one line)"""
    top, files = sources(core)
    if 'clock_pin' in core: return '-', 'skipped, its clock is a pin'
    now, other = both(os.path.join(BUILD, name), top, files, core['parameters'], clocks)
    text = f'{now[0]} of {now[1]} register bits and {now[2]} output bits move'
    return 'DEAD' if not now[0] or other and other[0] > now[0] else 'ok' if now[2] else 'quiet', text + (f', and {other[0]} and {other[2]} with the reset the other way round' if other else ', no reset')


def main():
    args = sys.argv[1:]; clocks = 50000; bad = 0
    if '--clocks' in args: i = args.index('--clocks'); clocks = int(args[i + 1]); del args[i:i + 2]
    pool = cores()
    for n in args or [n for n, c in pool.items() if 'shell' in c]:
        try: how, text = check(n, pool[n], clocks)
        except Exception as e: how, text = '-', f'{type(e).__name__}: {str(e).strip()[-250:]}'
        bad += how == 'DEAD'
        print(f'{how:5} {n}: {text}', flush=True)
    sys.exit(bool(bad))


if __name__ == '__main__':
    main()
