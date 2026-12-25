"""The Origami instruction word: encoding, disassembly and an executable model.

The model is written from SPEC.md section 4, not from the Verilog. The two are
compared in test/lockstep.
"""
from dataclasses import dataclass

OPS = ['mov', 'ldi', 'add', 'adc', 'sub', 'sbc', 'addi', 'adci', 'and', 'or', 'xor', 'sh', 'ceq', 'ceqi', 'clti', 'crc']
OP = {n: i for i, n in enumerate(OPS)}

# byte addresses
FLAGS, PAGE = 0, 1
PIN_UIO, PIN_UI, IN_DATA, PEER, OUT, OE, UO, OUT_DATA = 24, 25, 26, 27, 28, 29, 30, 31
SHARE = 23         # the neighbour sees this byte as its byte 27
# bit addresses
ONE = 0
IN_VALID, OUT_READY, CARRY = 8 * PIN_UI + 5, 8 * PIN_UI + 6, 8 * PIN_UI + 7
POP, PUSH = 8 * UO + 6, 8 * UO + 7

NEVER = 8          # flag field: flag 0 inverted
ALWAYS = 0
AFTER = 'after'    # what a program file says of its commit if a pass shows the pins as they are after its clock edge
BIT_NOP = dict(tt=0xFF, a=0, b=0, c=0, d=0)


@dataclass
class Word:
    commit: int = 0
    tt: int = 0xFF      # truth table, index {c, b, a}
    a: int = 0
    b: int = 0
    c: int = 0
    d: int = 0          # bit address 0 cannot be written, so d = 0 does nothing
    op: int = 0
    fl: int = NEVER     # {invert, flag}
    Y: int = 0
    A: int = 0
    B: int = 0
    note: str = ''

    def encode(self):
        v = self.commit
        for val, w in ((self.tt, 8), (self.a, 8), (self.b, 8), (self.c, 8), (self.d, 8), (self.op, 4),
                       (self.fl, 4), (self.Y, 5), (self.A, 5), (self.B, 5)):
            assert 0 <= val < (1 << w), (val, w, self)
            v = v << w | val
        return v

    @staticmethod
    def decode(v):
        f = []
        for w in (5, 5, 5, 4, 4, 8, 8, 8, 8, 8, 1):
            f.append(v & ((1 << w) - 1)); v >>= w
        B, A, Y, fl, op, d, c, b, a, tt, commit = f
        return Word(commit, tt, a, b, c, d, op, fl, Y, A, B)

    @property
    def is_end(self):
        return self.op == OP['crc'] and self.fl == NEVER

    def byte_reads(self):
        """The bytes that the byte slot reads through A and B. Not those that a bit pick finds through a number in the state."""
        n = OPS[self.op]
        if self.fl == NEVER and n not in ('ceqi', 'clti'): return ()
        if n == 'mov': return (self.B,)
        if n in ('ldi', 'crc') or n == 'sh' and self.B >> 3 > 1: return ()
        return (self.A, self.B) if n in ('add', 'adc', 'sub', 'sbc', 'and', 'or', 'xor', 'ceq') else (self.A,)

    def text(self):
        s = []
        if self.d:
            s.append(f'b{self.d // 8}.{self.d % 8} = lut {self.tt:02x} ' +
                     ' '.join(f'b{x // 8}.{x % 8}' for x in (self.a, self.b, self.c)))
        if self.is_end: s.append('end')
        elif self.fl != NEVER or self.op in (OP['ceqi'], OP['clti']):
            n = OPS[self.op]
            g = '' if self.fl == ALWAYS or n in ('ceqi', 'clti') else f'if {"!" if self.fl & 8 else ""}f{self.fl & 7} '
            if n == 'mov': t = f'B{self.Y} = B{self.B}'
            elif n == 'ldi': t = f'B{self.Y} = 0x{(self.A & 7) << 5 | self.B:02x}'
            elif n in ('addi', 'adci'): t = f'B{self.Y} = B{self.A} {n[:3]} {self.B - 32 if self.B > 15 else self.B}'
            elif n == 'sh' and self.B >> 3: t = {
                1: f'f{self.Y & 7} = {"!" if self.Y & 16 else ""}B{self.A}[{"~" if self.Y & 8 else ""}B{2 + (self.B & 7)}]',
                2: f'B{self.Y}[{"~" if self.A & 8 else ""}B{2 + (self.B & 7)}] = {"!" if self.A & 16 else ""}f{self.A & 7}'}.get(self.B >> 3, 'reserved')
            elif n == 'sh': t = f'B{self.Y} = B{self.A} {"shl" if self.B & 1 else "shr"} fill {("0", "1", "carry", "wrap")[self.B >> 1 & 3]}'
            elif n in ('ceq', 'ceqi', 'clti'):
                rhs = f'B{self.B}' if n == 'ceq' else f'0x{(self.fl & 7) << 5 | self.B:02x}'
                t = f'f{self.Y & 7} {"&" if self.Y & 8 else ""}= {"!" if self.Y & 16 else ""}(B{self.A} {"<" if n == "clti" else "=="} {rhs})'
            elif n == 'crc': t = f'crc {"shift" if self.B & 8 else "step"} f{self.B & 7}'
            else: t = f'B{self.Y} = B{self.A} {n} B{self.B}'
            s.append(g + t)
        if self.commit: s.append('commit')
        return ' | '.join(s) or 'nop'


class Model:
    """One sheet, one word at a time. Bytes 24 to 27 are inputs and must be set by the caller."""

    def __init__(self):
        self.m = [0] * 32
        self.m[0] = 1
        self.pins = 0                   # 22 bits {uo, oe, out}, as last committed
        self.popped = self.pushed = None

    def bit(self, n):
        return self.m[n >> 3] >> (n & 7) & 1

    def step(self, word):
        """Runs one word. Returns True if it ends the pass."""
        w = word if isinstance(word, Word) else Word.decode(word)
        m = self.m
        old = list(m)
        carry = self.bit(CARRY)
        lut = w.tt >> (self.bit(w.c) << 2 | self.bit(w.b) << 1 | self.bit(w.a)) & 1
        flag = lambda n: old[0] >> n & 1
        go = flag(w.fl & 7) ^ (w.fl >> 3)
        n, A, B = OPS[w.op], old[w.A], old[w.B]
        y = None
        nc = carry
        if n == 'mov': y = B
        elif n == 'ldi': y = (w.A & 7) << 5 | w.B
        elif n in ('add', 'adc', 'sub', 'sbc', 'addi', 'adci'):
            if n in ('addi', 'adci'): rhs = w.B | (0xE0 if w.B & 16 else 0)
            elif n in ('sub', 'sbc'): rhs = B ^ 0xFF
            else: rhs = B
            cin = carry if n in ('adc', 'sbc', 'adci') else int(n == 'sub')
            t = A + rhs + cin
            y, nc = t & 0xFF, t >> 8
        elif n == 'and': y = A & B
        elif n == 'or': y = A | B
        elif n == 'xor': y = A ^ B
        elif n == 'sh' and w.B >> 3 == 1:
            k = (old[2 + (w.B & 7)] & 7) ^ (7 if w.Y & 8 else 0)
            if go: m[0] = m[0] & ~(1 << (w.Y & 7)) | (A >> k & 1 ^ w.Y >> 4) << (w.Y & 7)
        elif n == 'sh' and w.B >> 3 == 2:
            k = (old[2 + (w.B & 7)] & 7) ^ (7 if w.A & 8 else 0)
            if go and not 24 <= w.Y < 28: m[w.Y] = m[w.Y] & ~(1 << k) | (flag(w.A & 7) ^ w.A >> 4) << k
        elif n == 'sh' and w.B >> 3 == 3: pass
        elif n == 'sh':
            out = A >> 7 if w.B & 1 else A & 1
            fill = (0, 1, carry, out)[w.B >> 1 & 3]
            y = (A << 1 & 0xFF | fill) if w.B & 1 else (A >> 1 | fill << 7)
            nc = out
        elif n in ('ceq', 'ceqi', 'clti'):
            rhs = B if n == 'ceq' else (w.fl & 7) << 5 | w.B
            f = w.Y & 7
            if n == 'clti': r = int(A < rhs or (A == rhs and bool(w.Y & 8) and flag(f)))
            else: r = int(A == rhs and (not w.Y & 8 or flag(f))) ^ (w.Y >> 4)
            if go or n != 'ceq': m[0] = m[0] & ~(1 << f) | r << f
        elif n == 'crc' and go:
            v = int.from_bytes(bytes(old[4:8]), 'little')
            p = int.from_bytes(bytes(old[8:12]), 'little')
            top = v >> 31
            fb = (top ^ flag(w.B & 7)) & (~w.B >> 3 & 1)
            v = (v << 1 & 0xFFFFFFFF) ^ (p if fb else 0)
            m[4:8] = list(v.to_bytes(4, 'little'))
            nc = top
        if y is not None and go and not 24 <= w.Y < 28: m[w.Y] = y
        if y is None or not go: nc = nc if n == 'crc' and go else carry
        if not 192 <= w.d < 224:
            m[w.d >> 3] = m[w.d >> 3] & ~(1 << (w.d & 7)) | lut << (w.d & 7)
        m[0] |= 1
        m[PIN_UI] = m[PIN_UI] & 0x7F | nc << 7
        # strobes act once and always read as 0
        self.popped = bool(m[UO] & 0x40)
        self.pushed = m[OUT_DATA] if m[UO] & 0x80 else None
        m[UO] &= 0x3F
        if w.commit: self.pins = m[UO] << 16 | m[OE] << 8 | m[OUT]
        return w.is_end
