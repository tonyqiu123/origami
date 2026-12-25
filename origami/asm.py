"""The assembler: a program by hand, word for word. For the few cases in which Verilog is not wanted, and to try out an instruction.

  python -m origami asm docs/example/uart_tx.s -o build/uart_tx.json

One line is one word, in the form that `python -m origami list` prints: up to one bit operation, one byte operation, and commit, with | between them.
Nothing is proved here, because there is no Verilog to compare with.

  .name NAME      .clock HZ      .ticks ui_in[0] ui_in[2]      the name, and what starts a pass, as --clock and --ticks of `build`
  .pins uo_out[0] uio[1]                                       the pins that the program drives
  .let count = B3                                              a name for a byte (B3), a bit (b30.0) or a flag (f1, which is also the bit b0.1)
  .start count = 5                                             the state before the first pass. All the rest is 0
  shift:                                                       a page begins here. `if f1 B1 = @shift` goes to it, and the first page is the first to run

  b5.0 = (b3.0 | f2) & !b3.1       any function of up to three bits: & | ^ ! and brackets. An OR needs brackets, because | ends the operation
  b5.0 = lut 11 b3.0 b3.1 b0.0     the same with the truth table in hex, index {third, second, first}
  B2 = 0x63    B2 = B4    B2 = B4 add B5    add adc sub sbc and or xor, and add or adc with a number from -16 to 15
  B2 = B2 shr fill 0               shr or shl, with 0, 1, carry or wrap
  f3 = (B2 == 0x63)                == a number or a byte, < a number. &= in place of = for ANDs and wide comparisons, !( ) for the opposite
  f3 = B4[B2]    B4[~B2] = !f3     the bit whose number is in B2 (B2 to B9), ~ counts from the other end
  crc step f3    crc shift f3      bytes 4 to 7, polynomial in 8 to 11
  if f1 B2 = 0x63    if !f1 ...    only if the flag says so. Comparisons with a number have no condition
  end                              the last word of a pass
"""
import hashlib
import itertools
import os
import re

from . import isa
from .isa import OP, Word

BYTE, FLAG = r'B(\d+)', r'f([0-7])'


class AsmError(Exception): pass


def number(s):
    try: return int(s, 0)
    except ValueError: raise AsmError(f'{s} is not a number')


def bit(s):
    """'b30.0' or 'f1' as a bit address."""
    m = re.fullmatch(r'b(\d+)\.([0-7])|f([0-7])', s)
    if not m or m[1] and int(m[1]) > 31: raise AsmError(f'{s} is not a bit')
    return int(m[3]) if m[3] else 8 * int(m[1]) + int(m[2])


def table(text):
    """(truth table, three bit addresses) for an expression."""
    m = re.fullmatch(r'lut ([0-9a-f]{2})((?: \S+)*)', text)
    if m:
        ins = [bit(x) for x in m[2].split()]
        if len(ins) > 3: raise AsmError('a table reads three bits')
        return int(m[1], 16), (ins + [0, 0, 0])[:3]
    tokens = re.findall(r'b\d+\.\d|f\d|\S', text)
    ins = list(dict.fromkeys(bit(t) for t in tokens if t[0] in 'bf'))
    if len(ins) > 3: raise AsmError('a table reads three bits')
    if any(t[0] not in 'bf' and t not in ('&', '|', '^', '!', '(', ')', '0', '1') for t in tokens): raise AsmError(f'cannot read {text}')
    code = ''.join(f'v[{ins.index(bit(t))}]' if t[0] in 'bf' else {'!': '~'}.get(t, t) for t in tokens)
    try: rows = [eval(code, {'__builtins__': {}}, {'v': [i & 1, i >> 1 & 1, i >> 2]}) for i in range(8)]
    except SyntaxError: raise AsmError(f'cannot read {text}')
    return sum((r & 1) << i for i, r in enumerate(rows)), (ins + [0, 0, 0])[:3]


def byte_op(text, pages):
    """The byte slot of a word as {field: value}."""
    m = re.fullmatch(r'(?:if (!?)f([0-7]) )?(.*)', text)
    fl, t = (8 if m[1] else 0) | int(m[2] or 0), m[3]
    guarded = m[2] is not None

    def made(name, Y=0, A=0, B=0, fl=fl):
        if not all(0 <= x < 32 for x in (Y, A, B)): raise AsmError(f'no such byte in {text}')
        return dict(op=OP[name], fl=fl, Y=Y, A=A, B=B)
    if t == 'end': return made('crc', fl=isa.NEVER)
    m = re.fullmatch(rf'{FLAG} (&?)= (!?)\({BYTE} (==|<) (?:{BYTE}|(\w+))\)', t)
    if m:
        Y = int(m[1]) | (8 if m[2] else 0) | (16 if m[3] else 0)
        if m[6]:
            if m[5] == '<': raise AsmError('< compares with a number only')
            return made('ceq', Y, int(m[4]), int(m[6]))
        v = number(m[7])
        if guarded: raise AsmError('a comparison with a number has no condition')
        if not 0 <= v < 256: raise AsmError(f'{v} is not a byte')
        return made('ceqi' if m[5] == '==' else 'clti', Y, int(m[4]), v & 31, v >> 5)
    m = re.fullmatch(rf'{FLAG} = (!?){BYTE}\[(~?){BYTE}\]', t)
    if m: return made('sh', int(m[1]) | (8 if m[4] else 0) | (16 if m[2] else 0), int(m[3]), 8 | index(m[5]))
    m = re.fullmatch(rf'{BYTE}\[(~?){BYTE}\] = (!?){FLAG}', t)
    if m: return made('sh', int(m[1]), int(m[5]) | (8 if m[2] else 0) | (16 if m[4] else 0), 16 | index(m[3]))
    m = re.fullmatch(rf'crc (step|shift) {FLAG}', t)
    if m: return made('crc', 0, 0, int(m[2]) | (8 if m[1] == 'shift' else 0))
    m = re.fullmatch(rf'{BYTE} = (.*)', t)
    if not m: raise AsmError(f'cannot read {text}')
    Y, rest = int(m[1]), m[2]
    m = re.fullmatch(BYTE, rest)
    if m: return made('mov', Y, 0, int(m[1]))
    m = re.fullmatch(rf'{BYTE} (shr|shl) fill (0|1|carry|wrap)', rest)
    if m: return made('sh', Y, int(m[1]), (m[2] == 'shl') | ('0', '1', 'carry', 'wrap').index(m[3]) << 1)
    m = re.fullmatch(rf'{BYTE} (add|adc|sub|sbc|and|or|xor) (?:{BYTE}|(-?\w+))', rest)
    if m and m[3]: return made(m[2], Y, int(m[1]), int(m[3]))
    if m:
        v = number(m[4])
        if m[2] not in ('add', 'adc') or not -16 <= v <= 15: raise AsmError('only add and adc take a number, from -16 to 15')
        return made(m[2] + 'i', Y, int(m[1]), v & 31)
    if rest[0] == '@' and rest[1:] not in pages: raise AsmError(f'there is no page {rest[1:]}')
    v = pages[rest[1:]] if rest[0] == '@' else number(rest)
    if not 0 <= v < 256: raise AsmError(f'{v} is not a byte')
    return made('ldi', Y, v >> 5, v & 31)


def index(s):
    if not 2 <= int(s) <= 9: raise AsmError('the number of a bit is in one of the bytes B2 to B9')
    return int(s) - 2


def parse_word(line, pages=None):
    """One line as a Word."""
    parts, depth = [''], 0
    for c in line:
        depth += (c == '(') - (c == ')')
        if c == '|' and not depth: parts.append('')
        else: parts[-1] += c
    w, seen = Word(), set()
    for text in (' '.join(p.split()) for p in parts):
        if text == 'nop': continue
        if text == 'commit': kind, w.commit = 'commit', 1
        else:
            m = re.fullmatch(r'(b\d+\.\d|f\d) = (.*)', text)
            if m and not re.match(rf'!?\({BYTE} |!?{BYTE}\[', m[2]):
                kind, w.d = 'bit', bit(m[1])
                w.tt, (w.a, w.b, w.c) = table(m[2])
            else:
                kind = 'byte'
                for k, v in byte_op(text, pages or {}).items(): setattr(w, k, v)
        if kind in seen: raise AsmError(f'two {kind} operations in one word')
        seen.add(kind)
    return w


def assemble(text, name='program'):
    """The program as a dict, like the files in programs/."""
    names, lines, pages, j = {}, [], {}, {'name': name}
    start, pins = {}, []
    for k, raw in enumerate(text.split('\n'), 1):
        line = ' '.join(raw.split(';')[0].split())
        for a, b in names.items(): line = re.sub(rf'(?<![\w.@]){re.escape(a)}(?![\w.])', b, line)
        try:
            if not line: continue
            if line[0] == '.':
                what, _, rest = line.partition(' ')
                if what == '.name': j['name'] = rest
                elif what == '.clock': j['virtual_clock_hz'] = float(rest)
                elif what == '.ticks': j['ticks'] = rest.split()
                elif what == '.pins': pins += rest.split()
                elif what in ('.let', '.start'):
                    a, eq, b = rest.partition(' = ')
                    if not eq: raise AsmError('this needs an =')
                    if what == '.start': start[a] = number(b)
                    elif re.fullmatch(r'[a-zA-Z_]\w*', a) and not re.fullmatch(r'[bBf]\d+|if|nop|end|commit|lut', a): names[a] = b
                    else: raise AsmError(f'{a} cannot be a name')
                elif what == '.sheet': raise AsmError('a program on two sheets can be listed, but not assembled')
                else: raise AsmError(f'no directive {what}')
            elif re.fullmatch(r'\w+:', line): pages[line[:-1]] = len(lines)
            else: lines.append((k, line))
        except (AsmError, ValueError) as e: raise AsmError(f'line {k}: {e}')
    words = []
    for k, line in lines:
        try: words.append(parse_word(line, pages))
        except (AsmError, ValueError) as e: raise AsmError(f'line {k}: {e}')
    if not words or len(words) > 256: raise AsmError(f'{len(words)} words, and a sheet holds 1 to 256')
    starts, longest = sorted({0, *pages.values()}), 0
    for a, b in itertools.zip_longest(starts, starts[1:], fillvalue=len(words)):
        n = next((i for i, w in enumerate(words[a:b], 1) if w.is_end), None)
        if n != b - a: raise AsmError(f'the page at word {a} must have one `end`, in its last word')
        if words[b - 1].d >> 3 == isa.PAGE: raise AsmError('the last word of a page cannot choose the next page')
        longest = max(longest, n)
    image, own = [1] + [0] * 31, {'uio': 0, 'uo': 0}
    for a, v in start.items():
        if a[0] == 'B' and a[1:].isdigit() and int(a[1:]) < 32 and 0 <= v < 256: image[int(a[1:])] = v | (a == 'B0')
        elif v in (0, 1): image[bit(a) >> 3] = image[bit(a) >> 3] & ~(1 << (bit(a) & 7)) | v << (bit(a) & 7)
        else: raise AsmError(f'.start {a} = {v} is not possible')
    for p in pins:
        m = re.fullmatch(r'(uio|uo_out)\[([0-7])\]', p)
        if not m or m[1] == 'uo_out' and int(m[2]) > 5: raise AsmError(f'{p} is not a pin that a program can drive')
        own['uio' if m[1] == 'uio' else 'uo'] |= 1 << int(m[2])
    return {**j, 'words': [f'{w.encode():016x}' for w in words], 'image': image, 'longest_pass': longest, 'own': own,
            'pages': {'register': 'page', 'address_of_value': {str(v): v for v in pages.values()}} if len(starts) > 1 else None,
            'registers': {}, 'held': [], 'source': {}, 'proof': None}


def listing(j):
    """A program file as text. For a program on one sheet, assemble() makes the same words, start and pins out of it."""
    out, starts = [f'.name   {j["name"]}'], {at: v for v, at in j['pages']['address_of_value'].items()} if j['pages'] else {}
    if j.get('virtual_clock_hz'): out.append(f'.clock  {j["virtual_clock_hz"]:.12g}')
    if j.get('ticks'): out.append(f'.ticks  {" ".join(j["ticks"])}')
    for sheet, part in enumerate(j.get('sheets', [j])):
        if 'sheets' in j: out.append(f'\n.sheet  {sheet}')
        pins = [f'{g}[{i}]' for g, m in (('uio', part['own']['uio']), ('uo_out', part['own']['uo'])) for i in range(8) if m >> i & 1]
        if pins: out.append(f'.pins   {" ".join(pins)}')
        out += [f'.start  B{b} = 0x{v:02x}' for b, v in enumerate(part['image']) if v != (b == 0)]
        for k, w in enumerate(part['words']):
            if k in starts: out.append(f'\npage_{starts[k]}:' if str(starts[k]).isalnum() else f'\npage_at_{k}:')
            out.append(f'    {Word.decode(int(w, 16)).text():74} ; {k:3} {w}')
    return '\n'.join(out)


def from_file(path):
    with open(path) as f: text = f.read()
    j = assemble(text, os.path.splitext(os.path.basename(path))[0])
    j['source'] = {os.path.basename(path): hashlib.sha256(text.encode()).hexdigest()}
    return j
