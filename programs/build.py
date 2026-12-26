"""Compile and prove programs from the core pool: python programs/build.py [NAME ...] [--no-prove] [--no-abc] [--publish]
                                                 python programs/build.py --published [NAME ...]
                                                 python programs/build.py --keep NAME ...

Reads cores/pool.json (open cores) and cores/own.json (ours) for the sources (get them first with cores/fetch.py) and settings.json for compiler options.
Writes programs/build/NAME.json: the program, its starting state, the address of every register, and the proof report.
With --publish a proved program is also written to programs/NAME.json, which is kept in the repository. A program is made from its core,
so the file carries the core's own licence text. Only cores with a licence of PERMISSIVE are published; the others are built when needed.
A core of ours can have variants, parameter sets. NAME is the first of them, and NAME_FAST0, NAME_MODE3 and so on are the others.
With --published nothing is compiled: the files programs/NAME.json themselves are proved again, and once more with the pins moved as in
together.json. So a change in the compiler cannot change or
break a published program.
--keep publishes what is in programs/build already, for example a program that GitHub compiled. Run --published on it afterwards.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)                    # the compiler is imported where it is needed: test/pool/run.py only wants the lists

CLOCK_HZ = 60_000_000
PERMISSIVE = {'MIT', 'MIT-0', 'ISC', '0BSD', 'BSD-2-Clause', 'BSD-3-Clause', 'Apache-2.0'}


def cores():
    """{name of a program: its core, with the parameters, the clock and the number of its variant}, from the lists: open cores, ours, and those of the hold-out test."""
    out = {}
    for f in ('pool', 'own', 'holdout'):
        path = os.path.join(ROOT, 'cores', f + '.json')
        for c in json.load(open(path))['cores'] if os.path.exists(path) else []:
            for k, params in enumerate(c.get('variants', [{}])):
                name = '_'.join([c['name'], *(f'{a}{v}' for a, v in params.items())]) if k else c['name']
                out[name] = {**c, 'parameters': params, 'variant': k, 'virtual_clock_hz': c.get('variant_hz', {k: c.get('virtual_clock_hz')})[k]}
    return out


def options(core, settings):
    """How to compile it. A core that answers a bus clock must show its pins in the same pass, and always in the same word if the chip counts on
    the time that this takes. clock_pin in its entry says that its port clk is that pin of the chip, and not the virtual clock."""
    after = {'after': True, 'level': core.get('lock_on', {}).get('to') == 'output'} if core.get('same_pass') else {}
    pin = {'clock_pin': core['clock_pin']} if core.get('clock_pin') else {}
    return {**pin, **settings, **after}


def sources(core):
    """The shell first, then the core's own files."""
    out = subprocess.run([sys.executable, os.path.join(ROOT, 'cores', 'fetch.py'), '--files', core['name']], capture_output=True, text=True, check=True).stdout
    from origami.pads import with_pad
    return os.path.basename(core['shell'])[:-2], with_pad([f for f in out.splitlines() if f.endswith(('.v', '.sv'))])


def published(names, pool):
    """Proves the kept files. One of a paged program's words, its starting state, or a register's place being wrong makes the proof fail."""
    from origami.build import total
    from origami.place import place
    from origami.prove import Held, prove
    rows, failed = [], []
    kept = [(n, {}) for n in names or sorted(f[:-5] for f in os.listdir(HERE) if f.endswith('.json') and f[:-5] in pool)]
    moved = {json.dumps(c, sort_keys=True): c for s in json.load(open(os.path.join(HERE, 'together.json'))) for c in s if c['pins']}
    kept += [(c['program'], c['pins']) for c in moved.values() if not names or c['program'] in names]
    for n, moves in kept:
        j, shown = json.load(open(os.path.join(HERE, n + '.json'))), n + ' with its pins moved' * bool(moves)
        if moves: j = place(j, moves)
        top, files = sources(pool[n])
        try:
            r = Held(j, files)
            proof, need = prove(r, files, top, j['parameters'], keep=os.path.join(ROOT, 'build', 'proof', 'published_' + n + '_moved' * bool(moves))), j['virtual_clock_hz']
            if not need or need * r.n > CLOCK_HZ: raise RuntimeError(f'{r.n} words a pass are too slow for {need} Hz')
            rows.append(f'| {shown} | {r.n} | {total(r)} | {CLOCK_HZ // need} | proved, {proof["seconds"]:.0f} s |')
        except Exception as e:
            rows.append(f'| {shown} | | | | FAILED |'); failed.append(shown); print(f'{shown}: FAILED: {e}')
    return '\n'.join(['| Published program | Words a pass | Words in all | Allowed | Proof of the file |', '|---|---|---|---|---|'] + rows), failed


def save(n, core, r, d, files, how, proof):
    """Writes programs/build/NAME.json: a compiled program with all that the host and the benches need."""
    from origami.build import as_dict
    j = as_dict(r, d, files, core['parameters'], {}, proof, how.get('clock_pin'))
    j.update({k: core[k] for k in ('ticks', 'tick_edges', 'lock_on') if k in core})
    j['virtual_clock_hz'], j['most_hz'] = core.get('virtual_clock_hz'), CLOCK_HZ // r.n
    os.makedirs(os.path.join(HERE, 'build'), exist_ok=True)
    json.dump(j, open(os.path.join(HERE, 'build', n + '.json'), 'w'), indent=1)
    return j


def keep(n, core, j):
    """Writes programs/NAME.json, with the origin and the licence of the core."""
    sys.path.insert(0, os.path.join(ROOT, 'cores'))
    import fetch
    ours = core.get('ours')
    text = open(os.path.join(ROOT, 'LICENSE') if ours else os.path.join(fetch.repo_dir(core), core['licence_file']), encoding='utf-8').read()
    about = {'made_from': 'our own core cores/' + core['shell'] if ours else f"{core['repository']} at commit {core['commit']}, unchanged", 'licence': core['licence'], 'licence_text': text.splitlines()}
    json.dump({**about, **j}, open(os.path.join(HERE, n + '.json'), 'w'), indent=1)


def main():
    settings = json.load(open(os.path.join(HERE, 'settings.json')))
    pool = cores()
    if {a for a in sys.argv[1:] if a.startswith('-')} - {'--no-prove', '--no-abc', '--publish', '--published', '--keep'}: print(__doc__); sys.exit(2)
    names = [a for a in sys.argv[1:] if not a.startswith('-')]
    if '--keep' in sys.argv:
        for n in names: keep(n, pool[n], json.load(open(os.path.join(HERE, 'build', n + '.json'))))
        return
    if '--published' in sys.argv:
        table, failed = published(names, pool)
        print(table)
        if os.environ.get('GITHUB_STEP_SUMMARY'): open(os.environ['GITHUB_STEP_SUMMARY'], 'a').write(table + '\n')
        sys.exit(bool(failed))
    from origami.build import build, total
    names = names or list(settings)
    rows, failed = [], []
    for n in names:
        core = pool[n]
        top, files = sources(core)
        how = options(core, settings.get(n, {})); need = how.pop('virtual_clock_hz', core.get('virtual_clock_hz'))
        try: r, d, proof = build(files, top, params=core['parameters'], do_prove='--no-prove' not in sys.argv, **{'abc': False if '--no-abc' in sys.argv else None, **how})
        except Exception as e:
            print(f'{n}: FAILED: {e}'); failed.append(n); continue
        j = save(n, {**core, 'virtual_clock_hz': need}, r, d, files, how, proof)
        if '--publish' in sys.argv and proof and core['licence'] in PERMISSIVE: keep(n, core, j)
        fits = 'unknown' if not need else 'yes' if need * r.n <= CLOCK_HZ else 'NO'
        rows.append(f'| {n} | {r.n} | {total(r)} | {len(r.p.live)} | {need or ""} | {CLOCK_HZ // r.n} | {fits} | {"proved" if proof else "not proved"} |')
    table = '\n'.join(['| Program | Words a pass | Words in all | Flip-flops | Clock needed, Hz | Most at 60 MHz, Hz | Fits | Proof |', '|---|---|---|---|---|---|---|---|'] + rows)
    print(table)
    if os.environ.get('GITHUB_STEP_SUMMARY'): open(os.environ['GITHUB_STEP_SUMMARY'], 'a').write(table + '\n')
    sys.exit(bool(failed))


if __name__ == '__main__': main()
