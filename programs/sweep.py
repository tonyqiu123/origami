"""How short can a program get, and how much luck is in it? Compiles one core of the pool many times and proves the best result.

  python programs/sweep.py NAME [--seeds 1-8] [--minutes 30] [--sheets 2]

Each seed is compiled with both table mappers. If no program is fast enough, the core is also split into pages by each register of 2 to 5 bits.
Writes programs/build/sweep_NAME.json and prints one table row. It ends with an error only if the tool itself breaks: a core that does not fit is a result.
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
from build import CLOCK_HZ, sources                                             # noqa: E402
from origami.__main__ import build, total                                              # noqa: E402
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
    core = next(c for c in json.load(open(os.path.join(ROOT, 'cores', 'pool.json')))['cores'] if c['name'] == name)
    known = json.load(open(os.path.join(HERE, 'settings.json'))).get(name, {})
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
    try: regs = Design(files, top, None, bool(known.get('clock_pin'))).regs
    except Exception as e: regs, out['why'] = None, f'{type(e).__name__}: {str(e).strip()[-300:]}'
    if regs is not None:
        run([{**known, 'seed': s, 'abc': a} for s in range(lo, hi + 1) for a in (False, True)])
        if not fits() and 'page' not in known and known.get('sheets', 1) == 1 and time.time() < end:
            run([{**known, 'page': n, 'seed': 1, 'abc': False} for n, b in regs.items() if 2 <= len(b) <= 5])
        if good():
            config, n, words, _ = best()
            out['best'] = {'config': config, 'words_a_pass': n, 'words': words, 'fits': fits()}
            try:
                r, _, proof = build(files, top, do_prove=True, log=lambda *_: None, **config)
                out['proved'] = bool(proof) and r.n == n
            except Exception as e: out['why'] = f'proof: {type(e).__name__}: {str(e).strip()[-200:]}'
        elif not out['why']: out['why'] = collections.Counter(t[3] for t in out['tries']).most_common(1)[0][0]
    flat = sorted(t[1] for t in good() if 'page' not in t[0] or t[0]['page'] == known.get('page'))
    b = out['best']
    row = f"| {name} | {core['protocol']} | {core['role']} | {b['words_a_pass'] if b else ''} | {allowed or ''} | {b['words'] if b else ''} | {(b['config'].get('page') or '') if b else ''} | " \
          f"{'yes' if b and b['fits'] else 'no'} | {'yes' if out['proved'] else 'no'} | {dict(sorted(collections.Counter(flat).items()))} | {out['why'].splitlines()[-1][:160] if out['why'] else ''} |"
    head = '| Core | Protocol | Role | Words a pass | Allowed | Words in all | Page register | Fast enough | Proved | Words a pass: programs | Remark |\n' + '|---' * 11 + '|'
    print(head + '\n' + row)
    if os.environ.get('GITHUB_STEP_SUMMARY'): open(os.environ['GITHUB_STEP_SUMMARY'], 'a').write(head + '\n' + row + '\n')
    os.makedirs(os.path.join(HERE, 'build'), exist_ok=True)
    json.dump(out, open(os.path.join(HERE, 'build', f"sweep_{name}_{lo}.json"), 'w'), indent=1)


if __name__ == '__main__': main()
