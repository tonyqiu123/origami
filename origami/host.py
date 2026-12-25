"""The host side: turns a compiled program and its settings into SPI transfers.

Every function returns bytes to send in one transfer (select low, bytes, select high), or a list of those.
What the chip answers is described in src/host_spi.v.
"""
from . import isa
from .isa import OP, Word

PROG, RUN, CFG, SEND, PEEK, RECV, READ = range(1, 8)
MODE, PERIOD, FRAC, LOCK_AT, LOCK_WIN, WATCH, OWN, SRC, STROBE, PEER = 0, 1, 3, 4, 5, 6, 8, 10, 11, 12
IRQ = 16
RUNNING, TIMER, EVENT, LOCK, RISE, FALL = 1, 2, 4, 8, 16, 32
STEP, CLEAR_LATE, CLEAR_LINKS = 1, 2, 4
FOLLOW = 4


def cmd(op, sheet, addr=0, data=b''): return bytes([op << 4 | sheet, addr]) + bytes(data)
def config(sheet, addr, *data): return cmd(CFG, sheet, addr, bytes(data))
def send(sheet, data): return cmd(SEND, sheet, 0, data)
def receive(sheet, n): return cmd(RECV, sheet, 0, bytes(n))
def run_words(sheet, words): return cmd(RUN, sheet, 0, b''.join(w.encode().to_bytes(8, 'big') for w in words))


def ldi(byte, value): return Word(op=OP['ldi'], fl=isa.ALWAYS, Y=byte, A=value >> 5, B=value & 31)


def peek(sheet, byte):
    """Two transfers. The answer is the third byte of the second."""
    return [run_words(sheet, [Word(op=OP['mov'], A=byte)]), cmd(PEEK, sheet, 0, b'\0')]


def load(sheet, words, image, own_uio=0, own_uo=0, at=0):
    """Stop the sheet, write the program and the starting state, then show the starting pin values."""
    out = [config(sheet, MODE, 0), config(sheet, STROBE, CLEAR_LATE | CLEAR_LINKS)]
    out.append(cmd(PROG, sheet, at, b''.join((w if isinstance(w, int) else w.encode()).to_bytes(8, 'big') for w in words)))
    init = [ldi(b, image[b]) for b in range(32) if not 24 <= b < 28]
    out.append(config(sheet, OWN, own_uio, own_uo))
    out.append(run_words(sheet, init + [Word(commit=1)]))
    return out


def divider(clock_hz, virtual_hz):
    """(whole clocks - 1, 1/256 clocks) for the period counter."""
    n = round(clock_hz * 256 / virtual_hz)
    assert 256 <= n < 1 << 24
    return (n >> 8) - 1, n & 255


def load_program(j, sheets):
    """Load a program file into one sheet, or into two for a design that is spread over two. The first of `sheets` is the leader."""
    parts = j.get('sheets', [j])
    assert len(sheets) == len(parts)
    out = []
    for s, x in zip(sheets, parts): out += load(s, [int(w, 16) for w in x['words']], x['image'], x['own']['uio'], x['own']['uo']) + [config(s, PEER, 0)]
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


def lock_settings(clock_hz, virtual_hz, lock):
    """(watched pins, mode bits, lock_at) for a virtual clock that restarts at edges of a pin. lock: {'pin': 'ui_in[0]', 'edges': 'rise' or 'both',
    'after': the part of a virtual clock from an edge to the next tick}. A tick samples the pins lock_at + 1 clocks after the edge."""
    return watch([lock['pin']]), RISE | FALL * (lock['edges'] == 'both'), round(clock_hz / virtual_hz * lock['after']) - 1


def locked(sheet, clock_hz, virtual_hz, lock):
    """Run on a clock that is free running at virtual_hz and restarts at every such edge of a pin."""
    p, f = divider(clock_hz, virtual_hz)
    w, edges, at = lock_settings(clock_hz, virtual_hz, lock)
    return [config(sheet, PERIOD, p & 255, p >> 8, f, at, 0xFF, w & 255, w >> 8), config(sheet, MODE, RUNNING | TIMER | LOCK | edges)]


def start(j, sheet, clock_hz):
    """Give a loaded program the clock that its file asks for: the edges of `ticks`, a clock that restarts at edges of a pin (`lock_on`), or a free one."""
    if j.get('ticks'): return on_edges(sheet, j['ticks'], j.get('tick_edges', 'both'))
    if j.get('lock_on'): return locked(sheet, clock_hz, j['virtual_clock_hz'], j['lock_on'])
    return free_run(sheet, clock_hz, j['virtual_clock_hz'])
