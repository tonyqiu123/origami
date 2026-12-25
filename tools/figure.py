"""Draws docs/fold.svg, the picture in README.md: the example of docs/programs.md, the words that it becomes, and the chip that runs them.

  python -m origami build --top dial docs/example/dial.v --clock 1000 --search -o build/dial.json
  python tools/figure.py build/dial.json programs/uart_alexforencich.json > docs/fold.svg

The words come from the first program, and the length of the pass in the time line from the second one.
"""
import json
import os
import sys
from html import escape

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from origami import isa                                                                               # noqa: E402

INK, SOFT, LINE, BIT, BYTE, PAPER = '#1f2328', '#59636e', '#c4ccd4', '#0b5cad', '#a34a00', '#ffffff'
MONO, SANS = 'ui-monospace,Menlo,Consolas,monospace', '-apple-system,Segoe UI,Helvetica,Arial,sans-serif'
W, H = 1180, 648
out = []


def text(x, y, s, size=13, fill=INK, font=SANS, weight=400, anchor='start'):
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-family="{font}" font-weight="{weight}" text-anchor="{anchor}" xml:space="preserve">{escape(s)}</text>')


def box(x, y, w, h, fill=PAPER, stroke=LINE, r=4): out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}"/>')


def line(x1, y1, x2, y2, stroke=SOFT, both=False):
    out.append(f'<path d="M{x1} {y1}L{x2} {y2}" stroke="{stroke}" stroke-width="1.5" fill="none" marker-end="url(#tip)"{" marker-start=" + chr(34) + "url(#tail)" + chr(34) if both else ""}/>')


def head(x, title, *more):
    text(x, 34, title, 16, weight=600)
    for k, s in enumerate(more): text(x, 54 + 17 * k, s, 13, SOFT)


def slots(word):
    """The two halves of a word as text, in short."""
    parts = [p for p in word.text().split(' | ') if p != 'commit']
    bit = next((p for p in parts if ' = lut ' in p), '')
    byte = next((p for p in parts if p not in (bit, 'nop')), '')
    if bit:
        to, args = bit.split(' = lut ')
        bit = f'{to} = {args.split()[0]}({", ".join(a for a in args.split()[1:] if a != "b0.0")})'
    return bit, byte


def main():
    dial, uart = (json.load(open(a)) for a in sys.argv[1:3])
    words = [isa.Word.decode(int(w, 16)) for w in dial['words']]
    source = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs', 'example', 'dial.v')).read().split('\n')
    first = next(k for k, s in enumerate(source) if 'always @' in s)
    code = source[first:next(k for k, s in enumerate(source) if s.startswith('endmodule'))]
    out.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="Verilog is folded into a list of words, and the chip runs the list once for each clock of the design">')
    for name, d, ref in (('tip', 'M0 0L8 4L0 8z', 7), ('tail', 'M8 0L0 4L8 8z', 1)):
        out.append(f'<defs><marker id="{name}" viewBox="0 0 8 8" refX="{ref}" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="{d}" fill="{SOFT}"/></marker></defs>')
    box(.5, .5, W - 1, H - 1, r=8)
    # ---- the source
    head(24, '1. A design in Verilog', 'Pulse dialling for old telephones.', 'It knows nothing about the chip.')
    box(24, 88, 352, 18 * len(code) + 20)
    for k, s in enumerate(code): text(32, 110 + 18 * k, ' ' * ((len(s) - len(s.lstrip()) - 4) // 2) + s.lstrip(), 10, font=MONO)
    line(378, 230, 400, 230)
    # ---- the words
    n = len(words)
    head(406, f'2. One clock of it becomes {n} words', 'Each word has a slot for one bit and a slot for one byte.', 'A SAT solver proves that the list does what the Verilog does.')
    box(406, 88, 410, 18 * n + 34)
    text(440, 106, 'bit slot: table(inputs)', 11, BIT, weight=600); text(645, 106, 'byte slot: one operation', 11, BYTE, weight=600)
    for k, w in enumerate(words):
        y = 126 + 18 * k
        text(430, y, str(k), 11, SOFT, MONO, anchor='end')
        if w.is_end: text(440, y, 'end of the pass', 11, SOFT)
        for x, s, c in zip((440, 645), slots(w) if not w.is_end else ('', ''), (BIT, BYTE)): text(x, y, s, 11, c, MONO)
    line(818, 230, 842, 230)
    # ---- the chip
    head(850, '3. The chip runs the list', 'One word in each clock of 60 MHz.', 'Two sheets: two designs, or one large one.')
    box(850, 88, 306, 322)
    box(866, 104, 274, 30, '#f3f5f7'); text(1003, 124, 'host port (SPI): programs, bytes, settings', 12, anchor='middle')
    for k, x in enumerate((866, 1020)):
        line(x + 60, 134, x + 60, 156)
        box(x, 158, 120, 44, '#f3f5f7'); text(x + 60, 177, f'program memory {k}', 12, anchor='middle'); text(x + 60, 193, '256 words of 64 bits', 11, SOFT, anchor='middle')
        line(x + 60, 202, x + 60, 224)
        box(x, 226, 120, 98); text(x + 60, 245, f'sheet {k}', 13, weight=600, anchor='middle')
        text(x + 60, 263, '24 bytes of state', 11, SOFT, anchor='middle'); text(x + 60, 281, 'bit slot', 11, BIT, weight=600, anchor='middle')
        text(x + 60, 297, 'byte slot', 11, BYTE, weight=600, anchor='middle'); text(x + 60, 314, 'virtual clock', 11, SOFT, anchor='middle')
        line(x + 60, 326, x + 60, 350, both=True)
    line(988, 275, 1018, 275, both=True)
    box(866, 354, 274, 40, '#f3f5f7'); text(1003, 371, 'pins', 12, weight=600, anchor='middle'); text(1003, 387, '5 in, 6 out, 8 both ways', 11, SOFT, anchor='middle')
    # ---- the time line
    p, allowed, commit = uart['longest_pass'], 60_000_000 // uart['virtual_clock_hz'], uart['commit']
    y, x0, step = 512, 24, 283
    text(24, 452, 'In time', 16, weight=600)
    text(24, 472, f'An open UART at 115,200 baud, unchanged. Every {allowed} clocks of the chip start one pass, and that takes {p} words.', 13, SOFT)
    text(24, 489, f'The program has no branches. So its pins always change in word {commit} of a pass, whatever the data is.', 13, SOFT)
    for k in range(4):
        x = x0 + k * step
        box(x, y, step, 34, '#f3f5f7', LINE, 0)
        for i in range(p): out.append(f'<rect x="{x + i * step / allowed:.2f}" y="{y}" width="{step / allowed - .8:.2f}" height="34" fill="{BIT if i != commit else BYTE}" opacity="{1 if i == commit else .35}"/>')
        text(x + p * step / allowed + 8, y + 21, 'waits for the next tick', 11, SOFT)
        out.append(f'<path d="M{x} {y - 8}V{y + 42}" stroke="{INK}" stroke-width="1.5"/>')
    level = [1, 0, 0, 1]             # one pin, an example
    pts = [f'M{x0} {y + 62}']
    for k in range(4):
        x = x0 + (k * allowed + commit) * step / allowed
        pts.append(f'H{x:.1f}V{y + (62 if level[k] else 86)}')
    out.append(f'<path d="{"".join(pts)}H{x0 + 4 * step}" stroke="{BYTE}" stroke-width="2" fill="none"/>')
    text(24, 626, 'Black lines: ticks of the virtual clock. Blue: words. Orange: the word that changes the pins, and one pin.', 12, SOFT)
    print('\n'.join(out) + '\n</svg>')


if __name__ == '__main__': main()
