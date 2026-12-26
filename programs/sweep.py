"""How short can a program get, and how much luck is in it? Compiles one core of the pool many times and proves the best result.

  python programs/sweep.py NAME [--seeds 1-8] [--minutes 30] [--sheets 2]

Each seed is compiled with both table mappers. If no program is fast enough, the core is also split into pages by each register of 2 to 5 bits.
  python programs/sweep.py NAME --ladder [--minutes 40]

The same steps for every core, with nothing chosen for the core at hand: the ladder of origami/search.py. This is how the cores of the hold-out test are
compiled (SPEC.md section 8). Each step has --minutes of time. settings.json is not read.

Writes programs/build/sweep_NAME.json and prints one table row. A program that is fast enough and proved goes to programs/build/NAME.json, so that
test/pool/run.py NAME can run it on the chip. It ends with an error only if the tool itself breaks: a core that does not fit is a result.
"""
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
from build import CLOCK_HZ, cores, options, save, sources                                             # noqa: E402
from origami.search import Search                                                                     # noqa: E402


def option(name, default): return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    name = sys.argv[1]
    lo, hi = map(int, option('--seeds', '1-4').split('-'))
    core, ladder = cores()[name], '--ladder' in sys.argv
    minutes = float(option('--minutes', '40' if ladder else '30'))
    known = {'params': core['parameters'], **options(core, {} if ladder else json.load(open(os.path.join(HERE, 'settings.json'))).get(name, {}))}
    need = known.pop('virtual_clock_hz', core.get('virtual_clock_hz'))
    if option('--sheets', ''): known['sheets'] = int(option('--sheets', ''))
    allowed = CLOCK_HZ // need if isinstance(need, int) else None
    top, files = sources(core)
    s = Search(files, top, known, allowed, log=print)
    if s.regs is not None:
        if ladder: s.ladder(minutes)
        else:
            s.run([{'seed': n, 'abc': a} for n in range(lo, hi + 1) for a in (False, True)], minutes)
            if not s.fits() and 'page' not in known: s.run([{'page': n, 'seed': 1, 'abc': False} for n in s.pages()], minutes)
        s.prove()
    if s.made and s.best['fits']: save(name, {**core, 'virtual_clock_hz': need}, *s.made[:2], files, s.best['config'], s.made[2])
    flat = sorted(t[1] for t in s.good() if 'page' not in t[0] or t[0]['page'] == known.get('page'))
    b, proved = s.best, bool(s.made)
    row = f"| {name} | {core['protocol']} | {core['role']} | {b['words_a_pass'] if b else ''} | {allowed or ''} | {b['words'] if b else ''} | {' '.join(f'{k}={v}' for k, v in b['config'].items() if k in ('page', 'crc', 'sheets') and v) if b else ''} | " \
          f"{'yes' if b and b['fits'] else 'no'} | {'yes' if proved else 'no'} | {dict(sorted(collections.Counter(flat).items()))} | {s.why.splitlines()[-1][:160] if s.why else ''} |"
    head = '| Core | Protocol | Role | Words a pass | Allowed | Words in all | Options | Fast enough | Proved | Words a pass: programs | Remark |\n' + '|---' * 11 + '|'
    print(head + '\n' + row)
    if os.environ.get('GITHUB_STEP_SUMMARY'): open(os.environ['GITHUB_STEP_SUMMARY'], 'a').write(head + '\n' + row + '\n')
    os.makedirs(os.path.join(HERE, 'build'), exist_ok=True)
    out = {'name': name, 'protocol': core['protocol'], 'role': core['role'], 'allowed': allowed, 'step': s.step, 'best': b, 'proved': proved, 'why': s.why, 'not_proved': s.not_proved, 'faults': s.faults(), 'tries': s.tries}
    json.dump(out, open(os.path.join(HERE, 'build', f"sweep_{name}_{lo}.json"), 'w'), indent=1)


if __name__ == '__main__': main()
