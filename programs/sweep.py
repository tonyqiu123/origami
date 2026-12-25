"""How short can a program get, and how much luck is in it? Compiles one core of the pool many times and proves the best result.

  python programs/sweep.py NAME [--seeds 1-8] [--minutes 30] [--sheets 2]

Each seed is compiled with both table mappers. If no program is fast enough, the core is also split into pages by each register of 2 to 5 bits.
  python programs/sweep.py NAME --ladder [--minutes 40]

The same steps for every core, with nothing chosen for the core at hand. This is how the cores of the hold-out test are compiled (SPEC.md section 8):
  1. one sheet, 4 seeds, both table mappers
  2. one sheet, split into pages by each register of 2 to 5 bits
  3. the best page register of step 2, and the CRC operation for each register of 5 to 16 bits
  4. two sheets, 4 seeds, both table mappers
  5. two sheets, split into pages by each register of 2 to 5 bits
It stops at the first step with a program that is fast enough, and proves that one, or if that fails the next best, up to four. Each step has --minutes of time. settings.json is not read.

Writes programs/build/sweep_NAME.json and prints one table row. A program that is fast enough and proved goes to programs/build/NAME.json, so that
test/pool/run.py NAME can run it on the chip. It ends with an error only if the tool itself breaks: a core that does not fit is a result.
"""
import collections
import concurrent.futures as cf
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
from build import CLOCK_HZ, cores, options, save, sources                                             # noqa: E402
from origami.build import build, total                                              # noqa: E402
from origami.front import Design                                                # noqa: E402


def attempt(files, top, config):
    try: r = build(files, top, do_prove=False, log=lambda *_: None, **config)[0]
    except Exception as e: return config, None, None, f'{type(e).__name__}: {str(e).strip()[-160:]}'
    return config, r.n, total(r), ''


def option(name, default): return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    name = sys.argv[1]
    lo, hi = map(int, option('--seeds', '1-4').split('-'))
    end = time.time() + 60 * float(option('--minutes', '30'))
    core, ladder = cores()[name], '--ladder' in sys.argv
    known = {'params': core['parameters'], **options(core, {} if ladder else json.load(open(os.path.join(HERE, 'settings.json'))).get(name, {}))}
    need = known.pop('virtual_clock_hz', core.get('virtual_clock_hz'))
    if option('--sheets', ''): known['sheets'] = int(option('--sheets', ''))
    allowed = CLOCK_HZ // need if isinstance(need, int) else None
    top, files = sources(core)
    out = {'name': name, 'protocol': core['protocol'], 'role': core['role'], 'allowed': allowed, 'best': None, 'proved': False, 'why': '', 'tries': []}

    def run(configs):
        pool = cf.ProcessPoolExecutor()
        jobs = [pool.submit(attempt, files, top, c) for c in configs]
        try:
            for j in cf.as_completed(jobs, timeout=max(1, end - time.time())): out['tries'].append(j.result())
        except cf.TimeoutError: out['why'] = 'time ran out'
        for p in list(getattr(pool, '_processes', {}).values()): p.kill()
        pool.shutdown(wait=False, cancel_futures=True)

    good = lambda: [t for t in out['tries'] if t[1]]
    best = lambda: min(good(), key=lambda t: (t[1], t[2]))
    fits = lambda: bool(good()) and (allowed is None or best()[1] <= allowed)
    try: regs = Design(files, top, core['parameters'], bool(known.get('clock_pin'))).regs
    except Exception as e: regs, out['why'] = None, f'{type(e).__name__}: {str(e).strip()[-300:]}'
    if regs is not None and ladder:
        pages = [n for n, b in regs.items() if 2 <= len(b) <= 5]
        both = [{'seed': s, 'abc': a} for s in range(1, 5) for a in (False, True)]
        paged = lambda: next((t[0]['page'] for t in sorted(good(), key=lambda t: (t[1], t[2])) if 'page' in t[0]), None)
        steps = [lambda: both,
                 lambda: [{'page': n, 'seed': 1, 'abc': False} for n in pages],
                 lambda: [{**({'page': paged()} if paged() else {}), 'crc': n, 'seed': 1, 'abc': False} for n, b in regs.items() if 5 <= len(b) <= 16],
                 lambda: [{'sheets': 2, **c} for c in both],
                 lambda: [{'sheets': 2, 'page': n, 'seed': 1, 'abc': False} for n in pages]]
        for out['step'], step in enumerate(steps, 1):
            end = time.time() + 60 * float(option('--minutes', '40'))
            run([{**known, **c} for c in step()])
            if fits(): break
    elif regs is not None:
        run([{**known, 'seed': s, 'abc': a} for s in range(lo, hi + 1) for a in (False, True)])
        if not fits() and 'page' not in known and time.time() < end:
            run([{**known, 'page': n, 'seed': 1, 'abc': False} for n, b in regs.items() if 2 <= len(b) <= 5])
    if regs is not None:
        if good():
            quick = fits()
            for config, n, words, _ in sorted(good(), key=lambda t: (t[1], t[2]))[:4]:
                if out['best'] and quick and n > allowed: break
                out['best'] = {'config': config, 'words_a_pass': n, 'words': words, 'fits': quick}
                try:
                    r, d, proof = build(files, top, do_prove=True, log=lambda *_: None, **config)
                    out['proved'] = bool(proof) and r.n == n
                    if out['proved'] and quick: save(name, {**core, 'virtual_clock_hz': need}, r, d, files, config, proof)
                    if out['proved']: out['why'] = ''; break
                except Exception as e: out['why'] = f'proof: {type(e).__name__}: {str(e).strip()[-200:]}'; out.setdefault('not_proved', []).append([config, out['why']])
        elif not out['why']: out['why'] = collections.Counter(t[3] for t in out['tries']).most_common(1)[0][0]
    flat = sorted(t[1] for t in good() if 'page' not in t[0] or t[0]['page'] == known.get('page'))
    b = out['best']
    row = f"| {name} | {core['protocol']} | {core['role']} | {b['words_a_pass'] if b else ''} | {allowed or ''} | {b['words'] if b else ''} | {' '.join(f'{k}={v}' for k, v in b['config'].items() if k in ('page', 'crc', 'sheets') and v) if b else ''} | " \
          f"{'yes' if b and b['fits'] else 'no'} | {'yes' if out['proved'] else 'no'} | {dict(sorted(collections.Counter(flat).items()))} | {out['why'].splitlines()[-1][:160] if out['why'] else ''} |"
    head = '| Core | Protocol | Role | Words a pass | Allowed | Words in all | Options | Fast enough | Proved | Words a pass: programs | Remark |\n' + '|---' * 11 + '|'
    print(head + '\n' + row)
    if os.environ.get('GITHUB_STEP_SUMMARY'): open(os.environ['GITHUB_STEP_SUMMARY'], 'a').write(head + '\n' + row + '\n')
    os.makedirs(os.path.join(HERE, 'build'), exist_ok=True)
    json.dump(out, open(os.path.join(HERE, 'build', f"sweep_{name}_{lo}.json"), 'w'), indent=1)


if __name__ == '__main__': main()
