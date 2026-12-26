"""Does reader.py let two circuits differ only where the source leaves a value open?

    python test/compiler/undefined.py           needs Icarus Verilog, and a Yosys with read_slang

Each design of undefined.v is read by the compiler's own reader and by slang. Then the first reader gets a changed one: with WRONG = 1 it differs where the
source says x, and that has to be accepted. With WRONG = 2 it differs in one more place, and that has to be rejected. Source and netlist run side by side in
a simulator too, and the program is compiled and proved.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
import reader                                                                         # noqa: E402
import source                                                                         # noqa: E402
from origami.build import build                                                       # noqa: E402

FILES = [os.path.join(HERE, 'undefined.v')]
OPEN = {'past_array': True, 'past_vector': True, 'said_x': True, 'two_the_same': False}      # does it leave a value open?


def main():
    wrong = 0

    def say(ok, what, text):
        nonlocal wrong
        wrong += not ok; print(f'{"ok   " if ok else "WRONG"} {what}: {text}', flush=True)
    for top, leaves in OPEN.items():
        ok, text = source.same('undefined_' + top, top, FILES, {}, 20000); say(ok, f'{top}, simulation', text)
        r, _, proof = build(FILES, top); say(proof['proved'], f'{top}, program', f'{r.n} words, proved')
        slang, ones = (reader.read(FILES, top, {}, False, True, '', x) for x in (False, True))
        for fault in range(3):
            a = reader.read(FILES, top, {'WRONG': fault}, False, False)
            strict, _, _ = reader.prove(a, slang); ok, text, _ = reader.prove(a, slang, True, False, lambda: ones)
            say(ok == (fault < 2), f'{top}, {("as it is", "changed where it is open", "changed elsewhere")[fault]}', f'{"accepted" if ok else "rejected"}, {text}')
            if fault == 1: say(strict != leaves, f'{top}, the same without the rule for open values', 'accepted' if strict else 'rejected')
    sys.exit(bool(wrong))


if __name__ == '__main__':
    main()
