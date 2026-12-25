"""Runs compiled programs of the core pool on the chip's RTL, with the benches of cores/bench, which were written for the shells
and know nothing about the chip: python test/pool/run.py [NAME ...]

Build the programs first: python programs/build.py
PROGRAMS=<folder> takes them from another folder.

A core that fails its bench in an ordinary simulator too has the reason in the field `fails` of its entry. On the chip it must fail with the same reason.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'cores'), os.path.join(ROOT, 'programs')]
from build import cores
from origami.wrap import shell_wrapper

CLOCK_HZ = 60_000_000
PROGRAMS = os.environ.get('PROGRAMS', os.path.join(ROOT, 'programs', 'build'))
CHIP = [os.path.join(ROOT, 'src', f) for f in ('slot.v', 'sheet.v', 'exec.v', 'link.v', 'mem.v')] + \
       [os.path.join(ROOT, 'test', 'sram_model', f) for f in ('RM_IHPSG13_1P_256x64_c2_bm_bist.v', 'RM_IHPSG13_1P_core_behavioral_bm_bist.v')]


class TooSlow(Exception): pass


def run(program, core, extra):
    from cocotb_tools.runner import get_runner
    name = core['name']
    j = json.load(open(os.path.join(PROGRAMS, program + '.json')))
    if j['most_hz'] < core['virtual_clock_hz']:
        raise TooSlow(f"{j['longest_pass']} words a pass allow {j['most_hz']} Hz, the core needs {core['virtual_clock_hz']} Hz")
    build = os.path.join(HERE, 'build', program); os.makedirs(build, exist_ok=True)
    w = os.path.join(build, name + '_on_chip.v')
    with open(w, 'w') as f: f.write(shell_wrapper(j, CLOCK_HZ, core['virtual_clock_hz']))
    r = get_runner('icarus')
    r.build(sources=[w] + CHIP, hdl_toplevel=name, build_dir=build, build_args=['-g2012'], defines={'SIM': 1, 'FUNCTIONAL': 1}, timescale=('1ps', '1ps'), always=True,
            log_file=build + '/build.log')
    bench = os.path.join(ROOT, 'cores', 'bench')
    res = r.test(hdl_toplevel=name, test_module='shell_sim', test_dir=bench, build_dir=build, log_file=build + '/test.log', results_xml=build + '/results.xml',
                 extra_env={'CORE': name, 'PYTHONPATH': bench, 'LINK': '16', **extra})    # a link of the chip takes 16 bytes ahead
    return open(res).read(), open(build + '/test.log').read(), j


def main():
    pool = cores()
    names = sys.argv[1:] or [n for n in json.load(open(os.path.join(ROOT, 'programs', 'settings.json')))]
    bad = 0
    for n in names:
        for extra in ([{'READ': '0'}, {'READ': '1'}] if 'read' in pool[n]['pins'] else [{'VARIANT': str(pool[n]['variant'])}] if 'variants' in pool[n] else [{}]):
            try: xml, log, j = run(n, pool[n], extra)
            except (Exception, SystemExit) as e: print(f'FAIL {n}: {type(e).__name__} {e}'); bad += 1; continue
            notes = ' '.join(re.findall(r'((?:measured|SCL runs).*)', log))
            wrong, same = '<failure' in xml or '<error' in xml or 'still running at a tick' in log, pool[n].get('fails')
            why = (re.findall(r'(?:AssertionError|still running)[^\n]*', log) or ['see the log'])[-1]
            if wrong and same and 'still running' not in log and re.search(same, log[log.find('AssertionError'):]): print(f'same {n} {extra or ""} on the chip as its source, {j["longest_pass"]} words a pass. It fails with {why}')
            elif wrong or same: bad += 1; print(f'FAIL {n} {extra or ""}: {why if wrong else "passes, and its source does not"}')
            else: print(f'ok   {n} {extra or ""} on the chip, {j["longest_pass"]} words a pass, clock {pool[n]["virtual_clock_hz"]} Hz. {notes}')
    sys.exit(bool(bad))


if __name__ == '__main__':
    os.environ.setdefault('COCOTB_ANSI_OUTPUT', '0')
    main()
