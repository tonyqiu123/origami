"""One table for all open cores: does it fit, is it proved, and does it pass its bench on the chip? From the result files of the `sweep` workflow.

  gh workflow run sweep.yaml -f ladder=true          then download its artifacts into a folder
  python programs/survey.py FOLDER ...               a later folder replaces what an earlier one says about a core

Every core goes through the same steps (python programs/sweep.py NAME --ladder), with nothing chosen for the core. Our own cores are not in this table.
"""
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def on_chip(path):
    """What test/pool/run.py printed: one line for each variant that it ran."""
    if not os.path.exists(path): return ''
    lines = re.findall(r'^(ok  |FAIL) (.*)', open(path).read(), re.M)
    bad = [text for word, text in lines if word == 'FAIL']
    return 'no result' if not lines else 'passes' if not bad else 'FAILS: ' + bad[0].split(': ', 1)[-1][:120]


def main():
    got = {}
    for folder in sys.argv[1:]:
        for f in glob.glob(os.path.join(folder, '**', 'sweep_*.json'), recursive=True):
            d = json.load(open(f))
            got[d['name']] = d, on_chip(os.path.join(os.path.dirname(f), f"chip_{d['name']}.txt"))
    pool = [c for c in json.load(open(os.path.join(os.path.dirname(HERE), 'cores', 'pool.json')))['cores'] if c['shell']]
    rows, proved, passed, missing = [], 0, 0, []
    for c in sorted(pool, key=lambda c: (c['protocol'].lower(), c['name'])):
        if c['name'] not in got: missing.append(c['name']); continue
        d, chip = got[c['name']]; b = d['best']; how = b['config'] if b else {}
        ok = bool(b and b['fits'] and d['proved']); proved += ok; passed += ok and chip == 'passes'
        what = ', '.join(filter(None, ['two sheets' if how.get('sheets') == 2 else '', f"pages by `{how['page']}`" if how.get('page') else '', f"CRC in `{how['crc']}`" if how.get('crc') else '']))
        why = 'too slow' if b and not b['fits'] else (d['why'].splitlines() or [''])[-1][:110]
        rows.append(f"| {c['protocol']} | {c['name']} | {c['role']} | {b['words_a_pass'] if b else 'none'} of {d['allowed'] or 'any'} | {d.get('step', '')}{': ' + what if what else ''} | {'yes' if ok else why} | {chip} |")
    print(f'{len(pool)} open cores: {proved} fit and are proved, {passed} of these pass on the chip.' + (f' No result yet: {", ".join(missing)}.' if missing else '') + '\n')
    print('| Protocol | Core | Role | Slots, longest pass | Step of the ladder | Fits and proved | Bench on the chip |\n|---|---|---|---|---|---|---|\n' + '\n'.join(rows))


if __name__ == '__main__': main()
