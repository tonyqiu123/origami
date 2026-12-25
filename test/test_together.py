"""Four protocols at the same time, one open core on each sheet, on the whole chip and through its pins only.

programs/together.json names the kept program files and the places of their pins. The host loads all four, starts them, and then serves
their byte links over its one SPI port while a UART, an I2C controller, an SPI flash and a PS/2 keyboard talk to the chip.
"""
import json
import os
import re

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from chip import CLOCK_HZ, Chip, Wires, host
from checkers import i2c, ps2, spi, uart
from checkers.models import I2cController, Ps2Device, SpiFlash, UartPeer
from origami.place import orders, place

PROGRAMS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'programs')
UART, I2C, SPI, PS2 = range(4)
BAUD = 115200
# protocol wire -> pin of the shell, as in cores/pool.json
WIRES = [{'rxd': 'ui_in[0]', 'txd': 'uo_out[0]'}, {'scl': 'uio[0]', 'sda': 'uio[1]'},
         {'sck': 'uo_out[0]', 'mosi': 'uo_out[1]', 'cs_n': 'uio[0]', 'miso': 'ui_in[0]'}, {'clk': 'ui_in[0]', 'data': 'ui_in[1]'}]
FIRST = {'ui_in': ('ui', 3), 'uo_out': ('uo', 2), 'uio': ('uio', 0)}       # the host port has the pins before these


def load_set():
    """The four programs with their pins moved, and {protocol wire: chip pin}."""
    programs, pins = [], {}
    with open(os.path.join(PROGRAMS, 'together.json')) as f: chosen = json.load(f)
    for c, wires in zip(chosen, WIRES):
        with open(os.path.join(PROGRAMS, c['program'] + '.json')) as f: programs.append(place(json.load(f), c['pins']))
        o = orders(c['pins'])
        for wire, pin in wires.items():
            g, i = re.fullmatch(r'(\w+)\[(\d)\]', pin).groups()
            name, first = FIRST[g]
            pins[wire] = f'{name}{first + o[g][int(i)]}'
    assert len(set(pins.values())) == len(pins), 'two wires on one pin'
    return programs, pins


@cocotb.test()
async def four_protocols(dut):
    c = Chip(dut)
    programs, pins = load_set()
    dut._log.info(f'pins: {pins}')
    peer, bus, flash, keyboard = UartPeer(BAUD, pins={'rx': 'txd', 'tx': 'rxd'}), I2cController('standard'), SpiFlash(), Ps2Device()
    for w, p in pins.items():
        if p.startswith('ui') and not p.startswith('uio'): c.pin(int(p[2:]), 1)                 # every line is at rest before the chip wakes up
    await c.reset()
    for s, j in enumerate(programs):
        await c.send_all(host.load(s, [int(w, 16) for w in j['words']], j['image'], j['own']['uio'], j['own']['uo']))
    wires = Wires(c, pins, peer, bus, flash, keyboard)
    cocotb.start_soon(wires.run())
    for s, j in enumerate(programs): await c.send_all(host.free_run(s, CLOCK_HZ, j['virtual_clock_hz']))
    await Timer(250, 'us')
    begin = get_sim_time('us')

    text = list(b'four protocols, one chip')
    out = [text, [0x12, 0xED], [0x9F] + list(range(1, 100)), []]            # what the host sends to each sheet
    back = [list(reversed(text)), [0xA5, 0x3C, 0x00, 0xFF, 0x01, 0x80] * 3, None, [0x1C, 0xF0, 0x5A]]     # what must come back. The flash decides for itself
    want = [len(back[UART]), len(back[I2C]), len(out[SPI]), len(back[PS2])]
    peer.send(back[UART]); keyboard.send(*back[PS2])
    for n in range(0, len(back[I2C]), 3): bus.write(0x50, back[I2C][n:n + 3])
    bus.read(0x51, 1); bus.read(0x50, 2)                                    # nobody has address 0x51
    todo, got = [list(x) for x in out], [[] for _ in out]

    def done(): return all(len(g) >= n for g, n in zip(got, want)) and len(peer.received) >= len(out[UART]) and len(bus.results) == 8
    while not done():
        for s in range(4):
            r = await c.transfer(host.receive(s, 0))
            have, room = r[1] & 7, 4 - (r[1] >> 4 & 7)
            if s == SPI: room = min(room, 4 - (len(out[SPI]) - len(todo[SPI]) - len(got[SPI])))     # room for every answer
            if have: got[s] += (await c.transfer(host.receive(s, have)))[2:]
            if todo[s] and room > 0: await c.transfer(host.send(s, todo[s][:room])); todo[s] = todo[s][room:]
        assert get_sim_time('us') - begin < 8000, (got, peer.received, bus.results)
    await Timer(200, 'us')
    wires.trace.end = get_sim_time('ns')
    r = await c.transfer(host.cmd(0, 0))
    assert r[0] >> 4 == 0, 'a pass was still running at a tick'
    assert not wires.fights, wires.fights[:5]

    assert got[UART] == back[UART] and peer.received == out[UART] and not peer.errors
    assert got[I2C] == back[I2C] and [x.ok for x in bus.results] == [True] * 6 + [False, True] and bus.results[7].data == out[I2C], bus.results
    assert got[PS2] == back[PS2]
    reports = {'UART': uart.check(wires.trace, BAUD, 'txd'), 'I2C': i2c.check(wires.trace, 'standard'),
               'SPI': spi.check(wires.trace, 0, lead_ns=3, trail_ns=0, deselect_ns=50), 'PS/2': ps2.check(wires.trace)}
    for n, x in reports.items(): assert x.ok, (n, x.violations[:5])
    assert reports['SPI'].mosi == out[SPI] and reports['SPI'].miso == got[SPI]
    assert got[SPI][:1] and reports['PS/2'].to_host == back[PS2]
    span = []                                                               # first and last edge on the wires of each protocol, us
    for n, w in zip(('UART', 'I2C', 'SPI', 'PS/2'), WIRES):
        t = [x.time / 1000 - begin for x in wires.trace.changes if x.signal in w and x.time / 1000 > begin]
        span.append((t[0], t[-1])); dut._log.info(f'{n}: {len(t)} edges, the first at {t[0]:.0f} us, the last at {t[-1]:.0f} us')
    both = min(b for _, b in span) - max(a for a, _ in span)
    assert both > 1000, f'all four were active together for only {both:.0f} us'
    dut._log.info(f'all four protocols ran during the same {both:.0f} us, no pass was late, no wire had two drivers')
