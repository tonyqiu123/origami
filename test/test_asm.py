"""The program written by hand, docs/example/uart_tx.s: `python -m origami asm` and `pack` make a file for a board, and the UART model of checkers/ listens to the chip.

  make COCOTB_TEST_MODULES=test_asm
"""
import os
import random
import tempfile

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from chip import ROOT, Chip, Wires, host
from checkers import uart
from checkers.models.uart import UartPeer
from origami import asm
from origami.__main__ import write
from origami.pack import pack


async def sends(dut, baud):
    begin, bit, c = get_sim_time('us'), round(1e12 / baud), Chip(dut)
    await c.reset()
    j = asm.from_file(os.path.join(ROOT, 'docs', 'example', 'uart_tx.s'))
    assert j['virtual_clock_hz'] == 115200 and j['longest_pass'] == 6
    with tempfile.TemporaryDirectory() as d:
        program, out = os.path.join(d, 'uart_tx.json'), os.path.join(d, 'uart_tx.ori')
        write({**j, 'virtual_clock_hz': baud}, program)
        pack([program], out, 60e6)
        with open(out, 'rb') as f: data = f.read()
    at, transfers = 4, []                       # ORI1, then each transfer behind its length
    while at < len(data): n = int.from_bytes(data[at:at + 2], 'big'); transfers.append(data[at + 2:at + 2 + n]); at += 2 + n
    await c.send_all(transfers)
    peer = UartPeer(baud, pins={'rx': 'txd', 'tx': 'unused'})
    wires = Wires(c, {'txd': 'uo2'}, peer)
    cocotb.start_soon(wires.run())
    await Timer(20 * bit, 'ps')
    text = [0x00, 0xFF, 0x55, *(random.Random(1).getrandbits(8) for _ in range(27))]
    for at in range(0, len(text), 15):          # as many as a link holds
        await c.transfer(host.send(0, text[at:at + 15]))
        while len(peer.received) < min(at + 15, len(text)):
            await Timer(5 * bit, 'ps')
            assert get_sim_time('us') - begin < 1000 + 400e6 / baud, peer.received
    await Timer(20 * bit, 'ps')
    wires.trace.end = get_sim_time('ns')
    report = uart.check(wires.trace, baud, 'txd')
    assert report.ok and report.data == peer.received == text and not peer.errors, report
    assert (await c.transfer(host.cmd(0, 0)))[0] >> 4 == 0, 'a pass was still running at a tick'
    dut._log.info(f'{len(text)} bytes heard at {baud} baud, from a program of {j["longest_pass"]} words')


@cocotb.test()
async def as_written(dut): await sends(dut, 115200)


@cocotb.test()
async def fast(dut): await sends(dut, 6_000_000)
