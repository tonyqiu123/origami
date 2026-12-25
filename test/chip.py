"""Drives the chip's pins from cocotb: clock, reset, the host SPI port and the protocol pins."""
import os
import re
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from origami import host

CLOCK_HZ = 60_000_000
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, 'src', 'project.v')) as f: SHEETS = list(range(int(re.search(r'`define ORIGAMI_SHEETS (\d)', f.read())[1])))


class Chip:
    def __init__(self, dut, spi_hz=8_000_000):
        self.dut, self.half = dut, round(1e12 / spi_hz / 2)
        self.ui = 0b010                 # select high

    async def reset(self):
        d = self.dut
        cocotb.start_soon(Clock(d.clk, 16666, 'ps').start())
        d.ena.value = 1; d.ui_in.value = self.ui; d.uio_in.value = 0; d.rst_n.value = 0
        await ClockCycles(d.clk, 5)
        await Timer(3, 'ns')
        d.rst_n.value = 1
        await ClockCycles(d.clk, 5)

    def pin(self, bit, v):
        self.ui = self.ui & ~(1 << bit) | v << bit
        self.dut.ui_in.value = self.ui

    async def transfer(self, data):
        """One SPI transfer, mode 0. Returns what the chip answered."""
        out = []
        self.pin(1, 0); await Timer(self.half * 2, 'ps')
        for byte in data:
            r = 0
            for i in range(7, -1, -1):
                self.pin(2, byte >> i & 1); await Timer(self.half, 'ps')
                b = self.dut.uo_out.value[0]; r = r << 1 | int(b)
                self.pin(0, 1); await Timer(self.half, 'ps')
                self.pin(0, 0)
            out.append(r)
        await Timer(self.half * 2, 'ps')
        self.pin(1, 1); await Timer(self.half * 2, 'ps')
        return bytes(out)

    async def send_all(self, transfers):
        for t in transfers: await self.transfer(t)

    async def peek(self, sheet, byte):
        a, b = host.peek(sheet, byte)
        await self.transfer(a)
        return (await self.transfer(b))[2]


class Wires:
    """Joins device models (checkers/models) to the chip's pins and records every wire.

    pins: {wire: 'ui3', 'uio0', 'uo2', ...}. A wire that nobody drives is pulled to 1, or to 0 if it is in `low`.
    """

    def __init__(self, chip, pins, *models, low=()):
        from checkers.trace import Trace
        self.chip, self.pins, self.models, self.trace = chip, pins, models, Trace()
        self.level, self.low = {}, low
        self.fights = []

    def _chip_drives(self, wire):
        d, p = self.chip.dut, self.pins[wire]
        if p.startswith('uio'):
            b = int(p[3:])
            return int(d.uio_out.value[b]) if str(d.uio_oe.value[b]) == '1' else None
        return int(d.uo_out.value[int(p[2:])]) if p.startswith('uo') else None

    def _settle(self, now):
        for _ in range(50):
            drives = [m.step(now, dict(self.level)) for m in self.models] if self.level else [dict() for _ in self.models]
            new = {}
            for w in self.pins:
                v = {x for x in [self._chip_drives(w)] + [d.get(w) for d in drives] if x is not None}
                if len(v) > 1: self.fights.append((now, w, self._chip_drives(w)))
                new[w] = min(v) if v else int(w not in self.low)
            for w, x in new.items():
                if self.level.get(w) != x: self.trace.add(now, w, x)
            same, self.level = new == self.level, new
            if same: return
        raise RuntimeError('the wires do not settle')

    async def run(self):
        from cocotb.triggers import First, ValueChange
        from cocotb.utils import get_sim_time
        d = self.chip.dut
        while True:
            now = get_sim_time('ps') / 1000
            self._settle(now)
            uio = 0
            for w, x in self.level.items():
                p = self.pins[w]
                if p.startswith('uio'): uio |= x << int(p[3:])
                elif p.startswith('ui'): self.chip.pin(int(p[2:]), x)
            d.uio_in.value = uio
            # models can be given work at any time, so look at them again at least every microsecond
            wait = [m.next_time - now for m in self.models if m.next_time is not None]
            ns = min([1000.0] + [max(w, 0.001) for w in wait])
            await First(ValueChange(d.uo_out), ValueChange(d.uio_out), ValueChange(d.uio_oe), Timer(max(1, round(ns * 1000)), 'ps'))
            await Timer(1, 'ps')                # uio_out and uio_oe change in one clock edge, but the simulator reports them one after the other
