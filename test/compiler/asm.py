"""Tests of the assembler, origami/asm.py. No solver and no simulator are needed.

1. `list` and `asm` are opposites: every kept program on one sheet comes back with the same words, start and pins, and every word of the others too.
2. 20,000 random words: the text of a word, assembled again, does the same thing in the model of the instruction set (origami/isa.py).
3. 2,000 random expressions of bits get the right truth table.
4. Lines with a mistake are refused, each with the line in the message.
"""
import glob
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from origami import asm                                                                               # noqa: E402
from origami.isa import Model, Word                                                                   # noqa: E402

BAD = {
    'a byte that does not exist': 'B32 = B1', 'a table of four bits': 'b2.0 = b2.1 & b2.2 & b2.3 & b2.4', 'a number too large': 'B2 = 256', 'an addition too large': 'B2 = B2 add 16',
    'two bit operations': 'b2.0 = b2.1 | b2.2 = b2.3', 'two byte operations': 'B2 = B3 | B3 = B2', 'an OR without brackets': 'b2.0 = b2.1 | b2.2', 'a condition on a comparison with a number': 'if f1 f2 = (B2 == 5)',
    'a name nobody gave': 'if f1 count = 5', 'an unknown operation': 'B2 = B3 mul B4', 'a page nobody wrote': 'B1 = @nowhere', 'a number of a bit in the wrong byte': 'f1 = B2[B10]',
}
WHOLE = {'no end': 'nop', 'a word behind the end': 'end\nnop', 'the next page chosen too late': 'b1.0 = f1 | end', 'too many words': 'nop\n' * 256 + 'end', 'no words': '', 'an input as an output': '.pins ui_in[0]\nend',
         'a level that is no level': '.start b2.0 = 2\nend', 'a directive nobody knows': '.speed 5\nend', 'a program for two sheets': '.sheet 0\nend'}


def main():
    rnd, programs, words = random.Random(1), 0, 0
    for f in sorted(glob.glob(os.path.join(ROOT, 'programs', '*.json'))):
        j = json.load(open(f))
        if 'words' not in j and 'sheets' not in j: continue
        for part in j.get('sheets', [j]):
            for w in part['words']:
                assert asm.parse_word(Word.decode(int(w, 16)).text()).encode() == int(w, 16), (f, w); words += 1
        if 'sheets' in j: continue
        k = asm.assemble(asm.listing(j)); programs += 1
        for x in ('name', 'words', 'image', 'own', 'longest_pass'): assert j[x] == k[x], (f, x)
        for x in ('virtual_clock_hz', 'ticks'): assert j.get(x) == k.get(x), (f, x)
        assert sorted((j['pages'] or {'address_of_value': {'': 0}})['address_of_value'].values()) == sorted((k['pages'] or {'address_of_value': {'': 0}})['address_of_value'].values()), f
    print(f'ok   {words} words of the kept programs come back as they were, and {programs} whole programs')
    for _ in range(20000):
        a = Word.decode(rnd.getrandbits(64)); b = asm.parse_word(a.text()) if 'reserved' not in a.text() else a
        x, y = Model(), Model(); x.m = [rnd.getrandbits(8) for _ in range(32)]; x.m[0] |= 1; y.m = list(x.m)
        assert x.step(a) == y.step(b) and (x.m, x.pins, x.popped, x.pushed) == (y.m, y.pins, y.popped, y.pushed), (a.text(), b.text())
    print('ok   20000 random words do the same after `list` and `asm`')
    def grow(depth):
        """A random expression: (text, function of the state)."""
        if not depth or rnd.random() < .2: n = rnd.choice(ins); return f'b{n >> 3}.{n & 7}', lambda m: m >> n & 1
        if rnd.random() < .3: t, f = grow(depth - 1); return f'!{t}', lambda m: 1 - f(m)
        (t, f), (u, g), op = grow(depth - 1), grow(depth - 1), rnd.choice('&|^')
        return f'({t} {op} {u})', lambda m: {'&': min(f(m), g(m)), '|': max(f(m), g(m)), '^': (f(m) + g(m)) % 2}[op]
    for _ in range(2000):
        ins = rnd.sample(range(1, 256), 3)
        (text, value), m = grow(3), 0
        tt, at = asm.table(text)
        for i in range(8):
            m = sum((i >> k & 1) << n for k, n in enumerate(ins)) | 1
            assert tt >> sum((m >> n & 1) << k for k, n in enumerate(at)) & 1 == value(m), text
    print('ok   2000 random expressions have the right table')
    for what, text in [*((k, v + '\nend') for k, v in BAD.items()), *WHOLE.items()]:
        try: asm.assemble(text)
        except asm.AsmError as e:
            assert what not in BAD or str(e).startswith('line 1: '), (what, e); print(f'ok   refused, {what}: {str(e)[:100]}')
        else: raise SystemExit(f'WRONG: {what} was accepted: {text[:60]}')


if __name__ == '__main__': main()
