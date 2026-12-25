"""Damages the published program files and checks that programs/build.py --published would notice: python test/compiler/planted_file.py

Each fault changes the file, never the source, so an accepted fault means that the check on kept files is blind to it.
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'programs')]
from build import sources
from origami import isa
from origami.prove import Held, prove

NAME = 'spi_master_nandland'


def flip_bit(j, word, bit): j['words'][word] = f"{int(j['words'][word], 16) ^ 1 << bit:016x}"


def swap_places(j):
    (a, x), (b, y) = [(n, i) for n, bits in j['registers'].items() for i, v in enumerate(bits) if isinstance(v, list)][:2]
    r = j['registers']; r[a][x], r[b][y] = r[b][y], r[a][x]


def table_word(j): return next(k for k, w in enumerate(j['words']) if isa.Word.decode(int(w, 16)).d)


FAULTS = {
    'a table entry of one word is flipped': lambda j: flip_bit(j, table_word(j), 63),
    'a word is missing': lambda j: j['words'].pop(3),
    'a register starts with a wrong bit': lambda j: j['image'].__setitem__(next(v[0] >> 3 for b in j['registers'].values() for v in b if isinstance(v, list)), 0xFF),
    'two registers have changed places': swap_places,
    'the pins are copied in another word': lambda j: j.update(commit=j['commit'] + 1),
    'the source is another version': lambda j: j['source'].update({k: '0' * 64 for k in j['source']}),
    'a held bit is one that changes': lambda j: j['held'].append(next(v[0] for b in j['registers'].values() for v in b if isinstance(v, list))),
    'the pass is said to be shorter': lambda j: j.update(longest_pass=j['longest_pass'] - 1),
}


def main():
    core = next(c for c in json.load(open(os.path.join(ROOT, 'cores', 'pool.json')))['cores'] if c['name'] == NAME)
    top, files = sources(core)
    good = json.load(open(os.path.join(ROOT, 'programs', NAME + '.json')))
    wrong = 0
    for what, fault in {'the file as it is': None, **FAULTS}.items():
        j = copy.deepcopy(good)
        if fault: fault(j)
        try: prove(Held(j, files), files, top, j['parameters']); ok, why = True, ''
        except RuntimeError as e: ok, why = False, str(e).strip().splitlines()[0][:110]
        right = ok == (fault is None); wrong += not right
        print(f'{"ok   " if right else "WRONG"} {what}: {"accepted" if ok else "rejected, " + why}', flush=True)
    sys.exit(bool(wrong))


if __name__ == '__main__': main()
