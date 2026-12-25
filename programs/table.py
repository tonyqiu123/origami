"""The kept programs as one table for VERIFIED.md: python programs/table.py

Reads programs/*.json, and the clock that each core needs from the lists in cores/. `python programs/build.py --published` proves the same files.
"""
import json
import os

from build import CLOCK_HZ, HERE, cores

print('| Program | Whose | Protocol | Slots, longest pass, of those allowed | Words in all | Compiled for | Proof |\n|---|---|---|---|---|---|---|')
kept = [(n, c, os.path.join(HERE, n + '.json')) for n, c in cores().items() if os.path.exists(os.path.join(HERE, n + '.json'))]
for name, core, path in sorted(kept, key=lambda x: ('own' not in x[1]['shell'], x[1]['protocol'].lower(), x[0])):
    j, need = json.load(open(path)), core['virtual_clock_hz']
    parts = j.get('sheets', [j])
    how = ', '.join(filter(None, ['two sheets' if len(parts) == 2 else '', f'{len(j["pages"]["address_of_value"])} pages' if j['pages'] else '']))
    print(f'| {name} | {"ours" if "own" in core["shell"] else core["repository"].split("/")[3]} | {core["protocol"]}, {core["role"]} | {j["longest_pass"]} of {CLOCK_HZ // need if isinstance(need, int) else "any"}{", " + how if how else ""} '
          f'| {sum(len(p["words"]) for p in parts)} | {core["speed"]} | proved, {j["proof"]["seconds"]:.0f} s |')
