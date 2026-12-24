"""Compile and prove programs from the core pool: python programs/build.py [NAME ...] [--no-prove] [--no-abc]

Reads cores/pool.json for the sources (get them first with cores/fetch.py) and settings.json for compiler options.
Writes programs/build/NAME.json: the program, its starting state, the address of every register, and the proof report.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from origami.__main__ import as_dict, build

CLOCK_HZ = 60_000_000


def sources(core):
    """The shell first, then the core's own files."""
    out = subprocess.run([sys.executable, os.path.join(ROOT, 'cores', 'fetch.py'), '--files', core['name']], capture_output=True, text=True, check=True).stdout
    return os.path.basename(core['shell'])[:-2], [f for f in out.split() if f.endswith(('.v', '.sv'))]


def main():
    settings = json.load(open(os.path.join(HERE, 'settings.json')))
    pool = {c['name']: c for c in json.load(open(os.path.join(ROOT, 'cores', 'pool.json')))['cores']}
    names = [a for a in sys.argv[1:] if not a.startswith('-')] or list(settings)
    os.makedirs(os.path.join(HERE, 'build'), exist_ok=True)
    rows, failed = [], []
    for n in names:
        core = pool[n]
        top, files = sources(core)
        try: r, d, proof = build(files, top, do_prove='--no-prove' not in sys.argv, abc='--no-abc' not in sys.argv, **settings.get(n, {}))
        except Exception as e:
            print(f'{n}: FAILED: {e}'); failed.append(n); continue
        j = as_dict(r, d, files, {}, {}, proof)
        need = core.get('virtual_clock_hz')
        j['virtual_clock_hz'], j['most_hz'] = need, CLOCK_HZ // r.n
        json.dump(j, open(os.path.join(HERE, 'build', n + '.json'), 'w'), indent=1)
        fits = 'unknown' if not need else 'yes' if need * r.n <= CLOCK_HZ else 'NO'
        rows.append(f'| {n} | {r.n} | {len(r.words)} | {len(r.p.live)} | {need or ""} | {CLOCK_HZ // r.n} | {fits} | {"proved" if proof else "not proved"} |')
    table = '\n'.join(['| Program | Words a pass | Words in all | Flip-flops | Clock needed, Hz | Most at 60 MHz, Hz | Fits | Proof |', '|---|---|---|---|---|---|---|---|'] + rows)
    print(table)
    if os.environ.get('GITHUB_STEP_SUMMARY'): open(os.environ['GITHUB_STEP_SUMMARY'], 'a').write(table + '\n')
    sys.exit(bool(failed))


if __name__ == '__main__': main()
