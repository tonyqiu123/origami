"""One table for all open cores: does it fit, is it proved, and does it pass its bench on the chip? From the result files of the `sweep` workflow.

  gh workflow run sweep.yaml -f ladder=true          then download its artifacts into a folder
  python programs/survey.py FOLDER ...               a later folder replaces what an earlier one says about a core
  python programs/survey.py --holdout FOLDER ...     the same for the five cores of the hold-out test, cores/holdout.json

Every core goes through the same steps (python programs/sweep.py NAME --ladder), with no compiler setting chosen for the core. What starts a pass of the chip
belongs to the core's entry in cores/pool.json: virtual_clock_hz, same_pass, ticks, tick_edges, lock_on and clock_pin. They follow from the protocol and from the
interface of the core, by the rule in cores/draw.py that also holds for the hold-out test. Our own cores are not in this table.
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
    lines = re.findall(r'^(ok  |FAIL|same) (.*)', open(path).read(), re.M)
    bad = [text for word, text in lines if word == 'FAIL']
    if bad: return 'FAILS: ' + bad[0].split(': ', 1)[-1][:120]
    return 'no result' if not lines else 'as its source, which fails its bench' if any(word == 'same' for word, _ in lines) else 'passes'


def like_source(path):
    """What test/compiler/source.py printed: '' if the netlist that was proved does what the source does. And reader.py, if slang sees another circuit."""
    text = open(path).read() if os.path.exists(path) else 'not run'; slang = path.replace('source_', 'slang_')
    if os.path.exists(slang) and (m := re.search(r'^WRONG (.*)', open(slang).read(), re.M)): return 'NOT THE SOURCE for slang: ' + m[1][:120]
    return '' if text.startswith('ok ') else 'the clock is a pin, not compared' if 'a pin' in text else 'NOT THE SOURCE: ' + text.strip()[:120]


def main():
    got = {}
    which = 'holdout' if '--holdout' in sys.argv else 'pool'
    for folder in [a for a in sys.argv[1:] if not a.startswith('--')]:
        for f in glob.glob(os.path.join(folder, '**', 'sweep_*.json'), recursive=True):
            d = json.load(open(f))
            got[d['name']] = d, on_chip(os.path.join(os.path.dirname(f), f"chip_{d['name']}.txt")), like_source(os.path.join(os.path.dirname(f), f"source_{d['name']}.txt"))
    pool = [c for c in json.load(open(os.path.join(os.path.dirname(HERE), 'cores', which + '.json')))['cores'] if c['shell']]
    rows, proved, passed, same, missing, misfits = [], 0, 0, 0, [], []
    for c in sorted(pool, key=lambda c: (c['protocol'].lower(), c['name'])):
        if c['name'] not in got: missing.append(c['name']); continue
        d, chip, note = got[c['name']]; b = d['best']; how = b['config'] if b else {}
        ok = bool(b and b['fits'] and d['proved'] and not note.startswith('NOT')); proved += ok; passed += ok and chip == 'passes'; same += ok and chip.startswith('as its source')
        what = ', '.join(filter(None, ['two sheets' if how.get('sheets') == 2 else '', f"pages by `{how['page']}`" if how.get('page') else '', f"CRC in `{how['crc']}`" if how.get('crc') else '']))
        why = 'too slow' if b and not b['fits'] else (d['why'].splitlines() or [''])[-1][:110]
        if not ok and 'misfit' in c: misfits.append(f"- `{c['name']}`, {c['protocol']}. {c['misfit']}"); why = 'no, see below'
        rows.append(f"| {c['protocol']} | {c['name']} | {c['role']} | {b['words_a_pass'] if b else 'none'} of {d['allowed'] or 'any'} | {d.get('step', '')}{': ' + what if what else ''} | {'yes' if ok else note if note.startswith('NOT') and b else why} | {chip} |")
    print(f'{len(pool)} open cores: {proved} fit and are proved, {passed} of these pass on the chip, and {same} fail there with the fault that their source has in an ordinary simulator.' + (f' No result yet: {", ".join(missing)}.' if missing else '') + '\n')
    print('| Protocol | Core | Role | Slots, longest pass | Step of the ladder | Fits and proved | Bench on the chip |\n|---|---|---|---|---|---|---|\n' + '\n'.join(rows))
    if misfits: print('\nWhat stopped the others:\n\n' + '\n'.join(misfits))


if __name__ == '__main__': main()
