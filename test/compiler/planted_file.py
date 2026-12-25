"""Damages kept program files and checks that programs/build.py --published would notice: python test/compiler/planted_file.py [NAME ...]

Each fault changes the file, never the source, so an accepted fault means that the check on kept files is blind to it.
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'programs')]
from build import cores, sources
from origami import isa
from origami.prove import Held, prove

NAMES = ['spi_master_nandland']


def first(j): return j['sheets'][0] if 'sheets' in j else j                     # the part that a fault goes into: the first of two sheets
def flip_bit(j, word, bit): w = first(j)['words']; w[word] = f"{int(w[word], 16) ^ 1 << bit:016x}"
def place(j): return next(v[0] for b in j['registers'].values() for v in b if isinstance(v, list) and v[0] < 256)    # a state bit in that sheet


def swap_places(j):
    (a, x), (b, y) = [(n, i) for n, bits in j['registers'].items() for i, v in enumerate(bits) if isinstance(v, list)][:2]
    r = j['registers']; r[a][x], r[b][y] = r[b][y], r[a][x]


def table_word(j): return next(k for k, w in enumerate(first(j)['words']) if isa.Word.decode(int(w, 16)).d)


FAULTS = {
    'a table entry of one word is flipped': lambda j: flip_bit(j, table_word(j), 63),
    'a word is missing': lambda j: first(j)['words'].pop(3),
    'a register starts with a wrong bit': lambda j: first(j)['image'].__setitem__(place(j) >> 3, first(j)['image'][place(j) >> 3] ^ 1 << (place(j) & 7)),
    'two registers have changed places': swap_places,
    'the pins are said to be shown at another time': lambda j: j.update(commit=0 if j['commit'] == isa.AFTER else j['commit'] + 1),
    'the source is another version': lambda j: j['source'].update({k: '0' * 64 for k in j['source']}),
    'a held bit is one that changes': lambda j: j['held'].append(place(j)),
    'the pass is said to be shorter': lambda j: j.update(longest_pass=j['longest_pass'] - 1),
}


PAIR = {
    'the sheets have changed places': lambda j: j['sheets'].reverse(),
    'a pin is said to belong to the other sheet': lambda j: j['owner'].update({k: 1 - v for k, v in list(j['owner'].items())[:1]}),
}


def trial(name):
    top, files = sources(cores()[name])
    good = json.load(open(os.path.join(ROOT, 'programs', name + '.json')))
    wrong = 0
    for what, fault in {f'{name}, the file as it is': None, **FAULTS, **(PAIR if 'sheets' in good else {})}.items():
        j = copy.deepcopy(good)
        if fault: fault(j)
        try: prove(Held(j, files), files, top, j['parameters']); ok, why = True, ''
        except RuntimeError as e: ok, why = False, str(e).strip().splitlines()[0][:110]
        right = ok == (fault is None); wrong += not right
        print(f'{"ok   " if right else "WRONG"} {what}: {"accepted" if ok else "rejected, " + why}', flush=True)
    return wrong


if __name__ == '__main__': sys.exit(bool(sum(map(trial, sys.argv[1:] or NAMES))))
