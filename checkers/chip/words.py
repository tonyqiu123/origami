"""The instruction word of the chip and what one word does to a state, written from SPEC.md section 4 alone."""
from collections import namedtuple

OPS = "mov ldi add adc sub sbc addi adci and or xor sh ceq ceqi clti crc".split()
Word = namedtuple("Word", "commit table a b c d op invert flag Y A B")
PLACES = dict(commit=(63, 63), table=(62, 55), a=(54, 47), b=(46, 39), c=(38, 31), d=(30, 23), op=(22, 19), invert=(18, 18), flag=(17, 15),
              Y=(14, 10), A=(9, 5), B=(4, 0))
CARRY = 25 * 8 + 7                      # the address of a bit, as for all bits: byte times 8, plus the bit
LINK_IN, LINK_OUT = 25 * 8 + 5, 25 * 8 + 6
READ_ONLY = (24, 25, 26, 27)
UIO, UI, IN, NEIGHBOUR, OUT_VALUE, OUT_ENABLE, OUT_UO, OUT = range(24, 32)


def word(op="mov", Y=0, A=0, B=0, flag=0, invert=0, commit=0, table=0, a=0, b=0, c=0, d=0):
    """64 bits. With nothing else given the bit slot writes a 0 to bit 0 of byte 0, which always reads 1, so it does nothing."""
    fields = dict(locals(), op=OPS.index(op) if isinstance(op, str) else op)
    out = 0
    for name, (high, low) in PLACES.items():
        assert 0 <= fields[name] < 2 << high - low, f"{name} = {fields[name]}"
        out |= fields[name] << low
    return out


def fields(value):
    return Word(**{name: value >> low & (2 << high - low) - 1 for name, (high, low) in PLACES.items()})


def ldi(Y, value, **others):
    """Y = an 8 bit constant."""
    return word("ldi", Y, value >> 5, value & 31, **others)


def look(byte):
    """Has byte as operand A and does nothing: the byte slot runs if flag 0, which is always 1, is 0."""
    return word("mov", 0, byte, 0, invert=1)


NOTHING = look(0)
END = word("crc", invert=1)


def is_end(value):
    f = fields(value)
    return OPS[f.op] == "crc" and f.flag == 0 and f.invert == 1


def execute(state, value):
    """The state after a word. `state` is a list of 32 bytes. Both slots read the state from before the word, and the bit slot wins."""
    f = fields(value)
    new = list(state)

    def bit(n):
        return state[n >> 3] >> (n & 7) & 1

    def put(n, level):
        new[n >> 3] = new[n >> 3] & ~(1 << (n & 7)) | level << (n & 7)

    op, carry, out, a, b = OPS[f.op], bit(CARRY), None, state[f.A], state[f.B]
    target, small = f.Y & 7, f.B - 32 if f.B & 16 else f.B              # a flag, and the signed constant
    if op in ("ceqi", "clti"):
        limit = f.flag << 5 | f.B
        result = int(a == limit)
        if op == "clti":
            result = bit(target) if a == limit and f.Y & 8 else int(a < limit)
        else:
            result = _joined(result, f.Y, bit(target))
        put(target, result)
    elif bit(f.flag) ^ f.invert and not is_end(value):
        total = {"add": a + b, "adc": a + b + carry, "sub": a + 255 - b + 1, "sbc": a + 255 - b + carry,
                 "addi": a + (small & 255), "adci": a + (small & 255) + carry}.get(op)
        if total is not None:
            new[f.Y], out = total & 255, total >> 8
        elif op == "sh" and f.B >> 3 == 0:
            falls = a >> 7 if f.B & 1 else a & 1
            fill = (0, 1, carry, falls)[f.B >> 1 & 3]
            new[f.Y] = (a << 1 & 255 | fill) if f.B & 1 else (a >> 1 | fill << 7)
            out = falls
        elif op == "sh" and f.B >> 3 < 3:
            place = state[2 + (f.B & 7)] & 7
            if f.B >> 3 == 1:
                put(target, a >> (7 - place if f.Y & 8 else place) & 1 ^ f.Y >> 4)
            else:
                put(f.Y * 8 + (7 - place if f.A & 8 else place), bit(f.A & 7) ^ f.A >> 4)
        elif op == "ceq":
            put(target, _joined(int(a == b), f.Y, bit(target)))
        elif op == "crc":
            register, poly = (sum(state[k + n] << 8 * n for n in range(4)) for k in (4, 8))
            top = register >> 31
            register = register << 1 & 0xFFFF_FFFF
            if not f.B & 8 and top ^ bit(f.B & 7):
                register ^= poly
            new[4:8] = register.to_bytes(4, "little")
            out = top
        elif op != "sh":
            new[f.Y] = {"mov": b, "ldi": (f.A & 7) << 5 | f.B, "and": a & b, "or": a | b, "xor": a ^ b}[op]
    # The bytes that a program cannot write keep their values. Only the operations that set the carry change it.
    for n in READ_ONLY:
        new[n] = state[n]
    if out is not None:
        put(CARRY, out)
    if f.d >> 3 not in READ_ONLY:
        put(f.d, f.table >> (bit(f.c) << 2 | bit(f.b) << 1 | bit(f.a)) & 1)
    new[0] |= 1
    return new


def _joined(result, how, old):
    """What ceq and ceqi write: Y[3] joins the result with the old flag by and, then Y[4] inverts it."""
    return (result & old if how & 8 else result) ^ how >> 4
