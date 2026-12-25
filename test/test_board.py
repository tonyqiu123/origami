"""The script for the demo board, tools/board/origami_board.py, talks to the chip. The script is used as it is, only its SPI pins are those of the simulation.

`python -m origami pack` makes the file that the script loads: the UART, with its pins moved to ui[4] and uo[4]. Python on the board waits while it works,
so the script runs in a thread of its own here (cocotb's bridge), and each SPI transfer waits for the simulation.
"""
import os
import sys
import tempfile

import cocotb
from cocotb.task import bridge, resume
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from chip import Chip, Wires
from checkers import uart
from checkers.models.uart import UartPeer
from origami.pack import pack

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'board'))
from origami_board import Host  # noqa: E402

BAUD = 115200


class SimulatedSpi:
    """What machine.SoftSPI does, on the pins of the simulated chip: mode 0, highest bit first."""

    def __init__(self, chip, hz=4_000_000):
        self.chip, self.half = chip, round(5e11 / hz)
        self.write_readinto, self.wait, self.select = resume(self._bytes), resume(self._wait), resume(self._select)

    async def _bytes(self, out, into):
        for n, byte in enumerate(out):
            got = 0
            for i in range(7, -1, -1):
                self.chip.pin(2, byte >> i & 1); await Timer(self.half, 'ps')
                got = got << 1 | int(self.chip.dut.uo_out.value[0])
                self.chip.pin(0, 1); await Timer(self.half, 'ps')
                self.chip.pin(0, 0)
            into[n] = got

    async def _select(self, level): self.chip.pin(1, level); await Timer(self.half * 2, 'ps')
    async def _wait(self, us): await Timer(us, 'us')


@cocotb.test()
async def board_script(dut):
    c = Chip(dut)
    c.pin(4, 1)                                 # the line is at rest before the chip wakes up
    await c.reset()
    out, back = list(b'from the board'), list(b'and back again')
    peer = UartPeer(BAUD, pins={'rx': 'txd', 'tx': 'rxd'})
    wires = Wires(c, {'txd': 'uo4', 'rxd': 'ui4'}, peer)
    spi = SimulatedSpi(c)

    async def connect(): cocotb.start_soon(wires.run())
    connect = resume(connect)

    limit = get_sim_time('ms') + 20

    def on_the_board():
        with tempfile.TemporaryDirectory() as d:
            pack([os.path.join(ROOT, 'programs', 'uart_alexforencich.json') + '@ui_in[0]=ui_in[1],uo_out[0]=uo_out[2]'], os.path.join(d, 'uart.ori'), 60e6)
            chip = Host(spi, spi.select)
            chip.load(os.path.join(d, 'uart.ori'))
        connect()                               # until a program runs, its outputs are 0, which a UART takes for a break
        spi.wait(20)
        peer.send(back)
        todo, got = list(out), []
        while (todo or len(got) < len(back) or len(peer.received) < len(out)) and get_sim_time('ms') < limit:
            todo = todo[chip.send(0, bytes(todo)):]
            got += chip.receive(0)
            spi.wait(20)
        late = chip.status(0)[0]
        chip.stop(0)
        return got, late

    got, late = await bridge(on_the_board)()
    assert got == back and peer.received == out and not peer.errors and late == 0, (got, peer.received, peer.errors, late)
    await Timer(100, 'us')
    wires.trace.end = get_sim_time('ns')
    report = uart.check(wires.trace, BAUD, 'txd')
    assert report.ok and report.data == out, report
