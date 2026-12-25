"""The example of docs/programs.md on the chip: python -m origami pack makes the file, it is loaded over the host port, and the pulses are counted.

  make COCOTB_TEST_MODULES=test_example PROGRAM=../build/dial.json

The program is as in the document. Only its clock runs at 1 MHz here and not at 1 kHz, or the simulation would take hours. So 1 ms of the text is 1 us here.
"""
import json
import os
import tempfile

import cocotb
from cocotb.triggers import First, Timer, ValueChange
from cocotb.utils import get_sim_time

from chip import Chip, host
from origami.pack import pack

FAST = 1000


@cocotb.test()
async def dials(dut):
    c = Chip(dut)
    await c.reset()
    with open(os.environ['PROGRAM']) as f: j = json.load(f)
    assert j['proof'] and j['virtual_clock_hz'] == 1000, 'made as the document says'
    with tempfile.TemporaryDirectory() as d:
        fast, out = os.path.join(d, 'dial.json'), os.path.join(d, 'dial.ori')
        with open(fast, 'w') as f: json.dump({**j, 'virtual_clock_hz': 1000 * FAST}, f)
        pack([fast], out, 60e6)
        with open(out, 'rb') as f: data = f.read()
    at, transfers = 4, []                       # ORI1, then each transfer behind its length
    while at < len(data): n = int.from_bytes(data[at:at + 2], 'big'); transfers.append(data[at + 2:at + 2 + n]); at += 2 + n
    await c.send_all(transfers)
    edges = []

    async def watch():
        last = 1
        while True:
            await First(ValueChange(dut.uo_out), Timer(1, 'us'))
            await Timer(1, 'ps')
            now = int(dut.uo_out.value[2])
            if now != last: edges.append((get_sim_time('us'), now)); last = now
    await Timer(5, 'us')
    cocotb.start_soon(watch())
    digits = [3, 0, 1]
    await c.transfer(host.send(0, digits))
    await Timer(1400 + 1100 + 800 + 1500, 'us')
    opens = [t for t, level in edges if not level]
    closes = [t for t, level in edges if level]
    assert len(opens) == len(closes) == 3 + 10 + 1, edges
    assert all(abs(b - a - 60) < 0.1 for a, b in zip(opens, closes)), 'open for 60 ms'
    gaps = [round(b - a) for a, b in zip(closes, opens[1:])]
    pause = gaps[2]
    assert gaps == [40, 40, pause] + [40] * 9 + [pause] and 740 <= pause <= 745, gaps
    dut._log.info(f'{len(opens)} pulses for the digits {digits}, 60 ms open and 40 ms closed, {pause} ms between digits')
