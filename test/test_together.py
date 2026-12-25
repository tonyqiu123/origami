"""Several protocols at the same time, on the whole chip and through its pins only.

Each set in programs/together.json names kept program files and the places of their pins, and `clock_hz` if the virtual clock is not that of the file. A program takes one sheet, or two if it was split.
The host loads a whole set, starts it, and then serves every byte link over its one SPI port while a device for each protocol talks
to the chip. A set that needs more sheets than this chip has is no test here.
"""
import json
import os
import re

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from chip import CLOCK_HZ, SHEETS, Chip, Wires, host
from checkers import can, i2c, jtag, ps2, spi, swd, uart, usb
from checkers.models import CanNode, Eeprom, I2cController, JtagHost, Ps2Device, SpiController, SpiFlash, SwdHost, UartPeer, UsbDevice, UsbHost
from cores.bench.can_frames import CanHost, frame_bytes
from cores.bench.usb_packets import UsbPackets
from origami.place import place, where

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


class SpiMaster:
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


class OwnI2cController:
    """Our controller writes 16 bytes to a memory in two pages and reads them back. Then it calls an address that nobody has."""
    name, wires = 'I2C, chip as controller', {'scl': 'uio[0]', 'sda': 'uio[1]'}
    START, READ, STOP, LAST = 1, 2, 4, 8                                        # see cores/own/i2c_controller.v
    data = [0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x7E, 0xC3, 0x10, 0x32, 0x54, 0x76, 0x98, 0xBA, 0xDC, 0xFE]

    def __init__(self, speed='fast'):
        self.speed, self.model = speed, Eeprom(write_ns=0)
        self.out, self.back = [], []
        for page in (0x20, 0x28):
            some = self.data[page - 0x20:page - 0x18]
            self.out += [self.START, 0xA0, 0, page] + [x for b in some[:-1] for x in (0, b)] + [self.STOP, some[-1]]; self.back += [0] * 10
        self.out += [self.START, 0xA0, 0, 0x20, self.START, 0xA1] + [self.READ] * 15 + [self.READ | self.LAST | self.STOP]; self.back += [0] * 3 + self.data
        self.out += [self.START, 0x84]; self.back += [1]

    def begin(self): pass
    def done(self): return True
    def check(self, trace, got):
        assert got == self.back, got
        r = i2c.check(trace, self.speed)
        seen = [(m.address, m.read, m.ack, m.data) for m in r.messages]
        assert seen == [(0x50, False, True, [0x20] + self.data[:8]), (0x50, False, True, [0x28] + self.data[8:]), (0x50, False, True, [0x20]), (0x50, True, True, self.data), (0x42, False, False, [])], seen
        return r


class SpiTarget:
    """A controller at 1 MHz sends three bytes at a time, and the host has the answers ready before each select."""
    name, wires = 'SPI, chip as target', {'sck': 'ui_in[0]', 'mosi': 'ui_in[1]', 'cs_n': 'ui_in[2]', 'miso': 'uio[0]'}
    out = [(37 * n + 129) % 256 for n in range(24)]
    back = [(91 * n + 78) % 256 for n in range(24)]

    def __init__(self, mode=0): self.mode, self.model = mode, SpiController(mode, 1e6, gap=300)
    def begin(self):
        for n in range(0, 24, 3): self.model.transfer(self.back[n:n + 3])
    def done(self): return len(self.model.results) == 8
    def check(self, trace, got):
        answers = [b for r in self.model.results for b in r.received]
        assert got == self.back and answers == self.out, (got, answers)
        return spi.check(trace, self.mode)


class JtagTarget:
    """A host at 500 kHz reads the identity, looks at the bypass register, and then exchanges a byte with our host in every scan."""
    name, wires = 'JTAG, chip as target', {'tck': 'ui_in[0]', 'tms': 'ui_in[1]', 'tdi': 'ui_in[2]', 'tdo': 'uio[0]'}
    IDCODE, DATA, BYPASS = 1, 2, 15
    out, back = [0x96, 0x00, 0xFF, 0x01, 0x5A, 0xC3], [0x3C, 0x80, 0x01, 0xFF, 0x00, 0xA5]

    def __init__(self): self.model = JtagHost(5e5)
    def begin(self):
        m = self.model
        m.reset(); m.dr(0, 32); m.ir(self.BYPASS, 4); m.dr(0xB2, 8); m.ir(self.DATA, 4)
        for b in self.back: m.dr(b, 8); m.idle(60)
    def done(self): return len(self.model.results) == 10
    def check(self, trace, got):
        assert got == self.back and self.model.results == [0x10A11001, 1, 0x64, 1] + self.out, (got, self.model.results)
        return jtag.check(trace, 4, idcode=0x10A11001, idcode_instruction=self.IDCODE)


class SwdTarget:
    """A debugger at 1 MHz connects, switches the port on, and then exchanges a byte with our host in every read and write."""
    name, wires = 'SWD, chip as target', {'swclk': 'ui_in[0]', 'swdio': 'uio[0]'}
    DPIDR, VALID = 0x0BC1_1001, 0x8000_0000                                     # see cores/own/README.md
    out, back = [0x96, 0x00, 0xFF, 0x01, 0x5A, 0xC3, 0x80, 0x7E], [0x3C, 0x80, 0x01, 0xFF, 0x00, 0xA5, 0x18, 0x66]

    def __init__(self): self.model = SwdHost(1e6)
    def begin(self):
        m = self.model
        m.connect(); m.read(False, 0); m.write(False, 4, 0x5000_0000); m.read(False, 4); m.write(False, 8, 0)
        for b in self.back: m.read(True, 0); m.write(True, 0, 0xDEAD_BE00 | b)
        m.read(False, 12)                                                       # every read brings the result of the one before, this one the last
    def done(self): return len(self.model.results) == 21
    def check(self, trace, got):
        r = self.model.results
        assert all(ack == swd.OK for ack, _ in r) and r[0][1] == self.DPIDR and r[2][1] == 0xF000_0000, r
        assert got == self.back and [d for _, d in r[6:21:2]] == [self.VALID | b for b in self.out], (got, r)
        return swd.check(trace, protocol=1)


class UsbListener:
    """A USB host and a low-speed device talk to each other: reset, descriptors, address, configuration, and one report of a mouse. The chip
    only listens. Our host must get every packet that is on the wires, in order, with the same content."""
    name, wires = 'USB, chip listens', {'dm': 'ui_in[0]', 'dp': 'ui_in[1]'}
    out, back, low, urgent = [], [], ('dp',), True                          # a byte comes every 5.3 us and cannot wait, so our host reads this link more often
    DEVICE = bytes([18, 1, 0x10, 1, 0, 0, 0, 8, 0x34, 0x12, 0x78, 0x56, 0, 1, 0, 0, 0, 1])
    TREE = bytes([9, 2, 34, 0, 1, 1, 0, 0xA0, 50, 9, 4, 0, 0, 1, 3, 1, 2, 0, 9, 0x21, 0x11, 1, 0, 1, 0x22, 52, 0, 7, 5, 0x81, 3, 8, 0, 10])

    def __init__(self):
        self.model = UsbHost(debounce_ns=20e3, reset_ns=100e3, recovery_ns=20e3, address_ns=20e3)
        self.device = UsbDevice({(1, 0): self.DEVICE, (2, 0): self.TREE}, busy=1, speed_error=0.01)
        self.models = [self.model, self.device]

    def begin(self):
        self.device.reports[1].append(b'\x01\xFF\x00\x7F')
        self.model.enumerate(0x7F); self.model.read(1, tries=3, every_ns=20e3)
    def done(self): return self.model.idle
    def check(self, trace, got):
        r, heard = usb.check(trace, reset_ns=100e3), UsbPackets()
        packets = [p for p in map(heard.take, got) if p]
        assert [x.status for x in self.model.results] == ['ok', 'ok'], self.model.results
        bad = [(n, p) for n, p in enumerate(packets) if not p.good]
        assert not bad, f'{len(bad)} of {len(packets)} packets are damaged, the first ones: {bad[:3]}'
        assert [(p.name, p.address, p.endpoint, p.data) for p in packets] == [(p.name, p.address, p.endpoint, p.data) for p in r.packets]
        assert len(packets) > 60, len(packets)
        return r


class CanBus:
    """The transceiver of the chip and the other nodes. can_rx is 0 while the chip or anybody else sends 0."""

    def __init__(self, nodes): self.nodes, self.level = nodes, 1

    @property
    def next_time(self): return min([n.next_time for n in self.nodes if n.next_time is not None], default=None)

    def step(self, now, wires):
        for _ in range(10):
            drives = [n.step(now, {'can': self.level})['can'] for n in self.nodes]
            level = int(wires['can_tx'] == 1 and 0 not in drives)
            if level == self.level: return {'can_rx': level}
            self.level = level
        raise RuntimeError('the bus does not settle')


class CanNodeJob:
    """Two more nodes are on the bus, one 0.3 % fast and one 0.3 % slow. Everybody has frames to send from the start, so the chip loses arbitration, wins it, and
    acknowledges the others. Our host counts errors and sends a frame again that was lost."""
    name, wires = 'CAN', {'can_rx': 'ui_in[0]', 'can_tx': 'uio[0]'}
    MINE = [(0x2A5, b'\x00\xFF\x55'), (0x01234567, bytes(range(8))), (0x7EF, b'')]
    OTHERS = [[(0x100, b'\x01'), (0x300, b'\x80\x00\x00\x01'), (0x123, b'\xAA' * 8)], [(0x2A4, b'\x12\x34'), (0x1FBFFFFF, b'\x00' * 5), (0x000, b'\xFF')]]

    def __init__(self, rate=500_000):
        self.rate = rate
        self.nodes = [CanNode(rate, speed_error=e, pins={'rx': 'can', 'tx': 'can'}) for e in (0.003, -0.003)]
        self.model, self.host, self.frames = CanBus(self.nodes), CanHost(), []
        self.waiting, self.back = [frame_bytes(i, d, i > 0x7FF) for i, d in self.MINE], []
        self.out, self.losses = list(self.waiting[0]), 0

    def begin(self):
        for node, frames in zip(self.nodes, self.OTHERS):
            for i, d in frames: node.send(i, d, extended=i > 0x7FF)

    def hear(self, new):
        """What the host does with bytes of the sheet. Returns what it sends now."""
        out = []
        for byte in new:
            f = self.host.take(byte)
            if f is None: continue
            self.frames.append(f); self.losses += f.lost
            if f.mine and f.good:
                self.waiting.pop(0)
                if self.waiting: out += self.waiting[0]
            elif f.lost or f.mine: out += self.waiting[0]
        assert not self.host.stop, 'too many errors'
        return out

    def done(self): return not self.waiting and all(n.idle for n in self.nodes)
    def check(self, trace, got):
        others = [x for o in self.OTHERS for x in o]
        assert all(f.good for f in self.frames), [f for f in self.frames if not f.good]
        assert [(f.id, f.data) for f in self.frames if f.mine] == self.MINE and self.losses, (self.losses, self.frames)
        assert sorted((f.id, f.data) for f in self.frames if not f.mine) == sorted(others), self.frames
        for n, own in zip(self.nodes, self.OTHERS):
            assert not n.errors and [(m.id, m.data) for m in n.sent] == own, (n.errors, n.sent)
            assert sorted((m.id, m.data) for m in n.received) == sorted([x for x in others if x not in own] + self.MINE), n.received
        return can.check(trace, self.rate, 'can_rx', node='can_tx')


JOBS = {'uart_alexforencich': Uart, 'can_node': CanNodeJob, 'i2c_slave_alexforencich': I2cTarget, 'spi_master_nandland': SpiMaster, 'ps2_controller_jku': Keyboard,
        'i2c_controller': OwnI2cController, 'i2c_controller_FAST0': lambda: OwnI2cController('standard'), 'jtag_target': JtagTarget,
        'swd_target': SwdTarget, 'usb_receiver': UsbListener,
        'spi_target': SpiTarget, **{f'spi_target_MODE{m}': lambda m=m: SpiTarget(m) for m in (1, 2, 3)}}


def load_set(chosen):
    """[(job, program with its pins moved, its sheets)] and {protocol wire: chip pin}."""
    jobs, pins, free = [], {}, 0
    for c in chosen:
        with open(os.path.join(PROGRAMS, c['program'] + '.json')) as f: j = place(json.load(f), c['pins'])
        n = len(j.get('sheets', [0]))
        if 'clock_hz' in c: j['virtual_clock_hz'] = c['clock_hz']
        jobs.append((JOBS[c['program']](*([c['clock_hz']] if 'clock_hz' in c else [])), j, list(range(free, free + n)))); free += n
        o = where(c['pins'])
        for wire, pin in jobs[-1][0].wires.items():
            g, i = re.fullmatch(r'(\w+)\[(\d)\]', o[pin]).groups()
            name, first = FIRST[g]
            assert wire not in pins, f'two jobs call a wire {wire}'
            pins[wire] = f'{name}{first + int(i)}'
    assert len(set(pins.values())) == len(pins), 'two wires on one pin'
    return jobs, pins, free


async def together(dut, chosen):
    c = Chip(dut)
    jobs, pins, _ = load_set(chosen)
    names = ', '.join(x.name for x, _, _ in jobs)
    dut._log.info(f'{names}: pins {pins}')
    for p in pins.values():
        if p.startswith('ui') and not p.startswith('uio'): c.pin(int(p[2:]), 1)                 # every line is at rest before the chip wakes up
    low = {w for x, _, _ in jobs for w in getattr(x, 'low', ())}
    for w in low: c.pin(int(pins[w][2:]), 0)
    await c.reset()
    for _, j, sheets in jobs: await c.send_all(host.load_program(j, sheets))
    wires = Wires(c, pins, *(m for x, _, _ in jobs for m in getattr(x, 'models', [x.model])), low=low)
    cocotb.start_soon(wires.run())
    for _, j, sheets in jobs: await c.send_all(host.start(j, sheets[0], CLOCK_HZ))
    await Timer(250, 'us')
    begin = get_sim_time('us')

    links = [[sheets[x] for x in j.get('links', [0, 0])] for _, j, sheets in jobs]             # which of its sheets takes bytes, and which gives them
    todo, got = [list(x.out) for x, _, _ in jobs], [[] for _ in jobs]
    for (inn, _), t in zip(links, todo):                                                       # what a target answers has to be there first
        if t: await c.transfer(host.send(inn, t[:host.LINK])); del t[:host.LINK]
    for x, _, _ in jobs: x.begin()

    urgent = [n for n, (x, _, _) in enumerate(jobs) if getattr(x, 'urgent', False) and not os.environ.get('SAME_TURN')]
    order = [n for k in range(len(jobs)) if k not in urgent for n in urgent + [k]] or urgent
    read, gap = [None] * len(jobs), [0.0] * len(jobs)                                          # when each link was read last, and the longest time between two reads, us

    async def serve():
        """Looks at every link once, and at an urgent one before each of the others."""
        for n in order:
            (x, _, _), (inn, out), t, g = jobs[n], links[n], todo[n], got[n]
            now = get_sim_time('us')
            if read[n]: gap[n] = max(gap[n], now - read[n])
            read[n] = now
            r = await c.transfer(host.receive(out, 0)); have = host.waiting(r)
            if out != inn: r = await c.transfer(host.receive(inn, 0))
            room = host.room(r)
            if getattr(x, 'answers', False): room = min(room, host.LINK - (len(x.out) - len(t) - len(g)))      # room for every answer
            if have:
                new = (await c.transfer(host.receive(out, have)))[2:]; g += new
                if hasattr(x, 'hear'): t += x.hear(new)
            if t and room > 0: await c.transfer(host.send(inn, t[:room])); del t[:room]

    while not all(len(g) >= len(x.back) and x.done() for (x, _, _), g in zip(jobs, got)):
        await serve()
        assert get_sim_time('us') - begin < 20000, (got, [getattr(x.model, 'results', None) for x, _, _ in jobs])
    await serve()
    for (x, _, _), us in zip(jobs, gap): dut._log.info(f'{x.name}: at most {us:.1f} us between two looks of the host at its link')
    await Timer(200, 'us')
    await serve()                                                                               # and nothing more than expected may come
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
    assert both > 500 or len(jobs) == 1, f'they were all active together for only {both:.0f} us'
    dut._log.info(f'{names}: {len(jobs)} protocols ran during the same {both:.0f} us, no pass was late, no wire had two drivers')


with open(os.path.join(PROGRAMS, 'together.json')) as f: SETS = [x for x in json.load(f) if load_set(x)[2] <= len(SHEETS)]

if SETS:
    @cocotb.test()
    @cocotb.parametrize(number=list(range(len(SETS))))
    async def protocols(dut, number): await together(dut, SETS[number])
