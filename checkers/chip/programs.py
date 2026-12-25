"""Random programs that stay inside what SPEC.md promises: every pass ends, pops and pushes at most once, and looks at byte 26 only behind a
test of bit 5 of byte 25 and before its pop. Everything else is random bits."""
from .words import IN, LINK_IN, OPS, OUT_UO, fields, is_end, ldi, word

NO_A = {"mov", "ldi", "crc"}            # operations whose field A is no address of a byte that is read
NO_B = {"ldi", "addi", "adci", "sh", "ceqi", "clti", "crc"}


def reads_in(f):
    """Whether a word looks at byte 26, in either slot."""
    op = OPS[f.op]
    bput = op == "sh" and f.B >> 3 == 2
    return f.A == IN and op not in NO_A and not bput or f.B == IN and op not in NO_B or IN in (f.a >> 3, f.b >> 3, f.c >> 3)


def may_pop_or_push(f):
    op = OPS[f.op]
    whole = f.Y == OUT_UO and op not in ("ceq", "ceqi", "clti", "crc") and not (op == "sh" and f.B >> 3 in (1, 3))
    return whole or f.d in (OUT_UO * 8 + 6, OUT_UO * 8 + 7)


def random_word(r, port=False):
    """Any word but an end mark. With `port` it may pop and push."""
    while True:
        value = r.getrandbits(64)
        f = fields(value)
        if r.random() < 0.3:            # more words that reach the pins
            f = f._replace(Y=r.choice((28, 29, 30, 31)))
        if r.random() < 0.3:
            f = f._replace(d=r.randrange(28 * 8, 30 * 8 + 8))
        if r.random() < 0.3:
            f = f._replace(commit=1)
        if r.random() < 0.2:
            f = f._replace(flag=0, invert=0)
        value = word(**f._asdict())
        if not is_end(value) and not reads_in(f) and (port or not may_pop_or_push(f)):
            return value


def reader(r):
    """Two words that take byte 26 into the state, if there is one: a flag that says so, and a word that depends on it."""
    flag = r.randrange(1, 8)
    first = fields(random_word(r))
    if OPS[first.op] in ("ceqi", "clti", "ceq", "sh") or first.Y == 0:       # it must not write the flag as well, although the bit slot would win
        first = first._replace(op=0, Y=r.randrange(2, 24))
    first = first._replace(a=LINK_IN, table=0b10101010, d=flag)
    second = word(r.choice(("mov", "add", "adc", "sub", "sbc", "and", "or", "xor")), Y=r.randrange(2, 24), A=r.randrange(24), B=IN, flag=flag,
                  commit=r.randrange(2), table=0, d=0)
    return [word(**first._asdict()), second]


def compare(r):
    """Two words that compare a byte with a constant close to it, or with a copy of it. Random bytes are almost never equal."""
    byte, value, how = r.randrange(2, 24), r.randrange(256), r.randrange(1, 32)
    others = dict(commit=r.randrange(2), table=r.randrange(256), a=r.randrange(192), b=r.randrange(192), c=r.randrange(192), d=r.randrange(16, 192))
    if r.random() < 0.3:
        copy = r.randrange(2, 24)
        return [word("mov", byte, 0, copy), word("ceq", how, byte, copy, flag=r.randrange(8), invert=r.randrange(2), **others)]
    near = max(0, min(255, value + r.choice((-1, 0, 0, 1))))
    return [ldi(byte, value), word(r.choice(("ceqi", "clti")), how, byte, near & 31, flag=near >> 5, invert=r.randrange(2), **others)]


def page(r, length, still=False):
    """A page of so many words, the last one with the end mark. With `still` no word changes byte 1, so the next pass begins at the same address."""
    def one(port=False):
        while True:
            f = fields(value := random_word(r, port))
            if not still or f.d >> 3 != 1 and (f.Y != 1 or OPS[f.op] in ("ceq", "ceqi", "clti", "crc")):
                return value

    words = []
    if length > 6 and r.random() < 0.7:
        words += reader(r)
        still and words.__setitem__(0, word(**{**fields(words[0])._asdict(), "Y": 2}))
    port = r.randrange(len(words), length) if length > len(words) + 1 and r.random() < 0.8 else None
    while len(words) < length - 1:
        if length - len(words) > 3 and port not in (len(words), len(words) + 1) and r.random() < 0.1:
            words += compare(r)
        else:
            words.append(one(port == len(words)))
    last = fields(one())
    return [*words, word(**last._replace(op=15, flag=0, invert=1)._asdict())]


def program(r, count, longest):
    """`count` words, in pages of 1 to `longest` words. Every address is a good place to begin a pass."""
    words = []
    while len(words) < count:
        words += page(r, min(count - len(words), r.choice((1, 2, 3, r.randint(1, longest), r.randint(1, longest), longest))))
    assert is_end(words[-1])
    return words

