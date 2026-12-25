"""Several protocols at the same time, on the whole chip and through its pins only.

Each set in programs/together.json names kept program files and the places of their pins. A program takes one sheet, or two if it was split.
The host loads a whole set, starts it, and then serves every byte link over its one SPI port while a device for each protocol talks
to the chip. A set that needs more sheets than this chip has is left out, and the log says so.
"""
import json
import os
import re

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from chip import CLOCK_HZ, SHEETS, Chip, Wires, host
from checkers import i2c, ps2, spi, uart
from checkers.models import I2cController, Ps2Device, SpiFlash, UartPeer
from origami.place import orders, place

PROGRAMS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'programs')
FIRST = {'ui_in': ('ui', 3), 'uo_out': ('uo', 2), 'uio': ('uio', 0)}       # the host port has the pins before these


class Uart:
    """The host sends a text, the other side sends it back to front."""
    name, wires = 'UART', {'rxd': 'ui_in[0]', 'txd': 'uo_out[0]'}
    out = list(b'four protocols, one chip')         # what the host sends to the sheet
    back = out[::-1]                                # what the host must get from it
    BAUD = 115200

    def __init__(self): self.model = UartPeer(self.BAUD, pins={'rx': 'txd', 'tx': 'rxd'})
    def begin(self): self.model.send(self.back)
    def done(self): return len(self.model.received) >= len(self.out)
    def check(self, trace, got):
        assert got == self.back and self.model.received == self.out and not self.model.errors
        return uart.check(trace, self.BAUD, 'txd')


class I2cTarget:
    """A controller writes six times and reads twice. Nobody has the address of the first read."""
    name, wires = 'I2C', {'scl': 'uio[0]', 'sda': 'uio[1]'}
    out, back = [0x12, 0xED], [0xA5, 0x3C, 0x00, 0xFF, 0x01, 0x80] * 3

    def __init__(self): self.model = I2cController('standard')
    def begin(self):
        for n in range(0, len(self.back), 3): self.model.write(0x50, self.back[n:n + 3])
        self.model.read(0x51, 1); self.model.read(0x50, 2)
    def done(self): return len(self.model.results) == 8
    def check(self, trace, got):
        r = self.model.results
        assert got == self.back and [x.ok for x in r] == [True] * 6 + [False, True] and r[7].data == self.out, r
        return i2c.check(trace, 'standard')


class SpiController:
    """Reads the identity of a flash memory. Every byte sent brings one back, and the flash decides which."""
    name, wires = 'SPI', {'sck': 'uo_out[0]', 'mosi': 'uo_out[1]', 'cs_n': 'uio[0]', 'miso': 'ui_in[0]'}
    out, back, answers = [0x9F] + list(range(1, 100)), [None] * 100, True

    def __init__(self): self.model = SpiFlash()
    def begin(self): pass
    def done(self): return True
    def check(self, trace, got):
        r = spi.check(trace, 0, lead_ns=3, trail_ns=0, deselect_ns=50)
        assert r.mosi == self.out and r.miso == got
        return r


class Keyboard:
    name, wires = 'PS/2', {'clk': 'ui_in[0]', 'data': 'ui_in[1]'}
    out, back = [], [0x1C, 0xF0, 0x5A]

    def __init__(self): self.model = Ps2Device()
    def begin(self): self.model.send(*self.back)
    def done(self): return True
    def check(self, trace, got):
        r = ps2.check(trace)
        assert got == self.back == r.to_host
        return r


JOBS = {'uart_alexforencich': Uart, 'i2c_slave_alexforencich': I2cTarget, 'spi_master_nandland': SpiController, 'ps2_controller_jku': Keyboard}


def load_set(chosen):
    """[(job, program with its pins moved, its sheets)] and {protocol wire: chip pin}."""
    jobs, pins, free = [], {}, 0
    for c in chosen:
        with open(os.path.join(PROGRAMS, c['program'] + '.json')) as f: j = place(json.load(f), c['pins'])
        n = len(j.get('sheets', [0]))
        jobs.append((JOBS[c['program']](), j, list(range(free, free + n)))); free += n
        o = orders(c['pins'])
        for wire, pin in jobs[-1][0].wires.items():
            g, i = re.fullmatch(r'(\w+)\[(\d)\]', pin).groups()
            name, first = FIRST[g]
            assert wire not in pins, f'two jobs call a wire {wire}'
            pins[wire] = f'{name}{first + o[g][int(i)]}'
    assert len(set(pins.values())) == len(pins), 'two wires on one pin'
    return jobs, pins, free


async def together(dut, chosen):
    c = Chip(dut)
    jobs, pins, need = load_set(chosen)
    names = ', '.join(x.name for x, _, _ in jobs)
    if need > len(SHEETS): dut._log.info(f'left out: {names} need {need} sheets, this chip has {len(SHEETS)}'); return
    dut._log.info(f'{names}: pins {pins}')
    for p in pins.values():
        if p.startswith('ui') and not p.startswith('uio'): c.pin(int(p[2:]), 1)                 # every line is at rest before the chip wakes up
    await c.reset()
    for _, j, sheets in jobs: await c.send_all(host.load_program(j, sheets))
    wires = Wires(c, pins, *(x.model for x, _, _ in jobs))
    cocotb.start_soon(wires.run())
    for _, j, sheets in jobs: await c.send_all(host.free_run(sheets[0], CLOCK_HZ, j['virtual_clock_hz']))
    await Timer(250, 'us')
    begin = get_sim_time('us')

    links = [[sheets[x] for x in j.get('links', [0, 0])] for _, j, sheets in jobs]             # which of its sheets takes bytes, and which gives them
    todo, got = [list(x.out) for x, _, _ in jobs], [[] for _ in jobs]
    for x, _, _ in jobs: x.begin()
    while not all(len(g) >= len(x.back) and x.done() for (x, _, _), g in zip(jobs, got)):
        for (x, _, _), (inn, out), t, g in zip(jobs, links, todo, got):
            r = await c.transfer(host.receive(out, 0)); have = r[1] & 7
            if out != inn: r = await c.transfer(host.receive(inn, 0))
            room = 4 - (r[1] >> 4 & 7)
            if getattr(x, 'answers', False): room = min(room, 4 - (len(x.out) - len(t) - len(g)))      # room for every answer
            if have: g += (await c.transfer(host.receive(out, have)))[2:]
            if t and room > 0: await c.transfer(host.send(inn, t[:room])); del t[:room]
        assert get_sim_time('us') - begin < 8000, (got, [getattr(x.model, 'results', None) for x, _, _ in jobs])
    await Timer(200, 'us')
    wires.trace.end = get_sim_time('ns')
    r = await c.transfer(host.cmd(0, 0))
    assert r[0] >> 4 == 0, 'a pass was still running at a tick'
    assert not wires.fights, wires.fights[:5]

    span = []                                                               # first and last edge on the wires of each protocol, us
    for (x, _, _), g in zip(jobs, got):
        report = x.check(wires.trace, g)
        assert report.ok, (x.name, report.violations[:5])
        t = [e.time / 1000 - begin for e in wires.trace.changes if e.signal in x.wires and e.time / 1000 > begin]
        span.append((t[0], t[-1])); dut._log.info(f'{x.name}: {len(t)} edges, the first at {t[0]:.0f} us, the last at {t[-1]:.0f} us')
    both = min(b for _, b in span) - max(a for a, _ in span)
    assert both > 1000 or len(jobs) == 1, f'they were all active together for only {both:.0f} us'
    dut._log.info(f'{names}: {len(jobs)} protocols ran during the same {both:.0f} us, no pass was late, no wire had two drivers')


with open(os.path.join(PROGRAMS, 'together.json')) as f: SETS = json.load(f)


@cocotb.test()
@cocotb.parametrize(number=list(range(len(SETS))))
async def protocols(dut, number): await together(dut, SETS[number])
