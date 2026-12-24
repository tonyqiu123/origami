"""Drives the chip's pins from cocotb: clock, reset, the host SPI port and the protocol pins."""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from origami import host

CLOCK_HZ = 60_000_000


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
