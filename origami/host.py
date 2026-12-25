"""The host side: turns a compiled program and its settings into SPI transfers.

Every function returns bytes to send in one transfer (select low, bytes, select high), or a list of those.
What the chip answers is described in src/host_spi.v.
"""
from . import isa
from .isa import OP, Word

PROG, RUN, CFG, SEND, PEEK, RECV, READ = range(1, 8)
MODE, PERIOD, FRAC, LOCK_AT, LOCK_WIN, WATCH, OWN, SRC, STROBE, PEER, LOCK_AT_HIGH = 0, 1, 3, 4, 5, 6, 8, 10, 11, 12, 13
IRQ = 16
RUNNING, TIMER, EVENT, LOCK, RISE, FALL = 1, 2, 4, 8, 16, 32
STEP, CLEAR_LATE, CLEAR_LINKS = 1, 2, 4
FOLLOW = 4
LINK = 15                       # bytes that a host may count on in each link. The chip has room for 16, and its level says 15 for both


def cmd(op, sheet, addr=0, data=b''): return bytes([op << 4 | sheet, addr]) + bytes(data)
def waiting(answer): return answer[1] & 15                 # bytes in link out, from the first two bytes that any transfer gets back
def room(answer): return LINK - (answer[1] >> 4)           # bytes that link in takes now
def config(sheet, addr, *data): return cmd(CFG, sheet, addr, bytes(data))
def send(sheet, data): return cmd(SEND, sheet, 0, data)
def receive(sheet, n): return cmd(RECV, sheet, 0, bytes(n))
def run_words(sheet, words): return cmd(RUN, sheet, 0, b''.join(w.encode().to_bytes(8, 'big') for w in words))


def ldi(byte, value): return Word(op=OP['ldi'], fl=isa.ALWAYS, Y=byte, A=value >> 5, B=value & 31)


def peek(sheet, byte):
    """Two transfers. The answer is the third byte of the second."""
    return [run_words(sheet, [Word(op=OP['mov'], A=byte)]), cmd(PEEK, sheet, 0, b'\0')]


def registers(j, state):
    """The registers of the Verilog by name, from the bytes 0 to 31 of a stopped sheet. For a design on two sheets the bytes of both, 64 in all."""
    out = {}
    for name, bits in j['registers'].items():
        if None in bits:                        # the register that chooses the page: its value is the address of the page
            out[name] = {at: int(v) for v, at in j['pages']['address_of_value'].items()}[state[1]]
        else:
            out[name] = sum((state[b[0] >> 3] >> (b[0] & 7) & 1 ^ b[1] if isinstance(b, list) else b) << n for n, b in enumerate(bits))
    return out


def load(sheet, words, image, own_uio=0, own_uo=0, at=0):
    """Stop the sheet, write the program and the starting state, then show the starting pin values. A sheet that follows its neighbour stops only when
    it no longer follows."""
    out = [config(sheet, MODE, 0), config(sheet, PEER, 0), config(sheet, STROBE, CLEAR_LATE | CLEAR_LINKS)]
    out.append(cmd(PROG, sheet, at, b''.join((w if isinstance(w, int) else w.encode()).to_bytes(8, 'big') for w in words)))
    init = [ldi(b, image[b]) for b in range(32) if not 24 <= b < 28]
    out.append(config(sheet, OWN, own_uio, own_uo))
    out.append(run_words(sheet, init + [Word(commit=1)]))
    return out


def divider(clock_hz, virtual_hz):
    """(whole clocks - 1, 1/256 clocks) for the period counter. 65535 whole clocks at most, so never the setting that takes no fraction (SPEC.md section 7)."""
    n = round(clock_hz * 256 / virtual_hz)
    assert 256 <= n < 1 << 24
    return (n >> 8) - 1, n & 255


def load_program(j, sheets):
    """Load a program file into one sheet, or into two for a design that is spread over two. The first of `sheets` is the leader."""
    parts = j.get('sheets', [j])
    assert len(sheets) == len(parts)
    out = []
    for s, x in zip(sheets, parts): out += load(s, [int(w, 16) for w in x['words']], x['image'], x['own']['uio'], x['own']['uo'])
    if len(parts) == 2:                         # each sees the other, and the second starts its passes with the first
        out += [config(sheets[0], PEER, sheets[1]), config(sheets[1], PEER, FOLLOW | sheets[0]), config(sheets[1], MODE, RUNNING)]
    return out


def free_run(sheet, clock_hz, virtual_hz):
    p, f = divider(clock_hz, virtual_hz)
    return [config(sheet, PERIOD, p & 255, p >> 8, f), config(sheet, MODE, RUNNING | TIMER)]


def watch(pins):
    """The mask of watched pins for ['ui_in[0]', 'uio[3]', ...]."""
    return sum(1 << int(bit) + {'uio': 0, 'ui_in': 8}[group] for group, bit in (p.rstrip(']').split('[') for p in pins))


def on_edges(sheet, pins, edges='both'):
    """Run one pass for every edge of these pins. 'both': the design samples the pins, so it gets one pass now to see their levels at rest.
    'rise': the pin is the clock of the design, and only rising edges count."""
    w = watch(pins)
    if edges == 'rise': return [config(sheet, WATCH, w & 255, w >> 8), config(sheet, MODE, RUNNING | EVENT | RISE)]
    return [config(sheet, WATCH, w & 255, w >> 8), config(sheet, MODE, RUNNING | EVENT | RISE | FALL), config(sheet, STROBE, STEP)]


def commit_words(j):
    """The number of the first word that shows the pins, for each page of a program file."""
    out = []
    for part in j.get('sheets', [j]):
        words = [Word.decode(int(w, 16)) for w in part['words']]
        for at in (j['pages']['address_of_value'].values() if j['pages'] else [0]):
            while not (words[at].commit or words[at].is_end): at += 1
            if words[at].commit: out.append(at)
    starts = sorted(j['pages']['address_of_value'].values()) if j['pages'] else [0]
    return [at - max(s for s in starts if s <= at) for at in out]


def lock_settings(clock_hz, virtual_hz, j):
    """(watched pins, mode bits, lock_at) for a virtual clock that restarts at edges of a pin. j['lock_on']: {'pin': 'ui_in[0]', 'edges': 'rise', 'fall'
    or 'both', 'after': the part of a virtual clock from an edge to the next tick}. A tick samples the pins lock_at + 1 clocks after the edge.
    With 'to': 'output' the time counts from the edge at the pin to the change that the tick makes at the pins. The way in takes 1 to 2 clocks, and
    word k of a pass shows its pins 3 + k clocks after the tick. The longer way, 5 + k, is taken off."""
    lock = j['lock_on']
    way = 5 + max(commit_words(j)) if lock.get('to') == 'output' else 0
    at = round(clock_hz / virtual_hz * lock['after']) - 1 - way
    if not 0 <= at < 65536: raise ValueError(f'{at + 1} clocks from an edge to the next pass, and the chip can count 1 to 65536')
    return watch([lock['pin']]), {'rise': RISE, 'fall': FALL, 'both': RISE | FALL}[lock['edges']], at


def locked(sheet, clock_hz, j):
    """Run on a clock that is free running and restarts at every such edge of a pin."""
    p, f = divider(clock_hz, j['virtual_clock_hz'])
    w, edges, at = lock_settings(clock_hz, j['virtual_clock_hz'], j)
    return [config(sheet, PERIOD, p & 255, p >> 8, f, at & 255, 0xFF, w & 255, w >> 8), config(sheet, LOCK_AT_HIGH, at >> 8), config(sheet, MODE, RUNNING | TIMER | LOCK | edges)]


def start(j, sheet, clock_hz):
    """Give a loaded program the clock that its file asks for: the edges of `ticks`, a clock that restarts at edges of a pin (`lock_on`), or a free one."""
    if j.get('ticks'): return on_edges(sheet, j['ticks'], j.get('tick_edges', 'both'))
    if j.get('lock_on'): return locked(sheet, clock_hz, j)
    return free_run(sheet, clock_hz, j['virtual_clock_hz'])
