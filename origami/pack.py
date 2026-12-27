"""Puts finished programs into one file of SPI transfers, for tools/board/origami_board.py. Needs no compiler and no solver."""
import json
import sys

from . import host
from .place import place, where


def pack(programs, out, chip_hz):
    """Writes a file of SPI transfers: b'ORI1', then for each one its length in two bytes and its bytes. Prints which chip pin each program pin is on.
    A program is a file name, and after an @ the pins that move and the clock of the design if it is not that of the file: uart.json@ui_in[0]=ui_in[1],clock=76800."""
    first, free, all_words, jobs, taken = {'ui_in': ('ui', 3), 'uo_out': ('uo', 2), 'uio': ('uio', 0)}, 0, [], [], {}
    for text in programs:
        name, _, pins = text.partition('@')
        moves = dict(x.split('=') for x in pins.split(',')) if pins else {}
        hz = moves.pop('clock', None)
        with open(name) as f: j = place(json.load(f), moves)
        if hz:
            if j.get('ticks'): sys.exit(f'{name} runs at the edges of its bus, so there is no clock to set')
            j['virtual_clock_hz'] = float(hz)
            if not chip_hz / 65536 < j['virtual_clock_hz']: sys.exit(f'{name}: the slowest clock that the chip makes is {chip_hz / 65535:.0f} Hz')
        if not j.get('virtual_clock_hz') and not j.get('ticks'): sys.exit(f'{name} does not say which clock it needs. Build it with --clock HZ')
        if j.get('virtual_clock_hz', 0) * j['longest_pass'] > chip_hz: sys.exit(f'{name} needs {j["longest_pass"]} words for each clock, too many at {chip_hz / 1e6:.0f} MHz')
        n = len(j.get('sheets', [0])); sheets = list(range(free, free + n)); free += n
        jobs.append((j, sheets))
        for s, x in zip(sheets, j.get('sheets', [j])):
            for group, bits in (('uio', x['own']['uio']), ('uo_out', x['own']['uo'])):
                for i in range(8):
                    if bits >> i & 1:
                        pin = f'{first[group][0]}[{first[group][1] + i}]'
                        if pin in taken: sys.exit(f'{name} and {taken[pin]} both drive {pin}. Move one of them, for example {name}@{group}[{i}]={group}[{i + 1}]')
                        taken[pin] = name
        shown = [f'{a} is {first[g][0]}[{first[g][1] + int(i)}]' for a, b in where(moves).items() for g, i in [b.rstrip(']').split('[')] if a != b]
        print(f'{name}: sheet {" and ".join(map(str, sheets))}, drives {", ".join(p for p, x in taken.items() if x == name) or "no pin"}{f"; clock {float(hz):,.0f} Hz" if hz else ""}{"; moved: " if shown else ""}{", ".join(shown)}')
    transfers = [t for j, s in jobs for t in host.load_program(j, s)] + [t for j, s in jobs for t in host.start(j, s[0], chip_hz)]
    with open(out, 'wb') as f:
        f.write(b'ORI1')
        for t in transfers: f.write(len(t).to_bytes(2, 'big') + t)
    print(f'{out}: {len(transfers)} transfers, {sum(map(len, transfers))} bytes, needs a chip with {free} {"sheet" if free == 1 else "sheets"}')
