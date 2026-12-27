"""One compiled program at many speeds. The host sets the virtual clock, so the file, its words and its proof stay the same.

The open UART takes eight clocks a bit: `@clock=76800` makes 9,600 baud of it. Two of them run at once here, one on each sheet, each at a speed of its own.
300,000 baud is the fastest that its 25 words a pass allow.
"""
import os
import random
import tempfile

import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

from chip import SHEETS, Chip, Wires, host
from checkers import uart
from checkers.models.uart import UartPeer
from origami.pack import pack

PROGRAM = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'programs', 'uart_alexforencich.json')
PAIRS = [(1200, 230400), (2400, 115200), (4800, 57600), (9600, 38400), (19200, 300000)]


def transfers(programs):
    """What `python -m origami pack` writes for a board."""
    with tempfile.TemporaryDirectory() as d:
        pack(programs, os.path.join(d, 'set.ori'), 60e6)
        with open(os.path.join(d, 'set.ori'), 'rb') as f: data = f.read()
    assert data[:4] == b'ORI1'
    at, out = 4, []
    while at < len(data):
        n = int.from_bytes(data[at:at + 2], 'big'); out.append(data[at + 2:at + 2 + n]); at += 2 + n
    return out


@cocotb.test(skip=len(SHEETS) < 2)
@cocotb.parametrize(speeds=PAIRS if os.environ.get('GATES') != 'yes' else PAIRS[-1:])     # the slow ones take too long on the gates
async def two_speeds(dut, speeds):
    c = Chip(dut)
    c.pin(3, 1); c.pin(4, 1)                    # the lines are at rest before the chip wakes up
    await c.reset()
    await c.send_all(transfers([f'{PROGRAM}@clock={8 * speeds[0]}', f'{PROGRAM}@clock={8 * speeds[1]},ui_in[0]=ui_in[1],uo_out[0]=uo_out[1]']))
    peers = [UartPeer(baud, pins={'rx': f'txd{s}', 'tx': f'rxd{s}'}) for s, baud in enumerate(speeds)]
    wires = Wires(c, {'txd0': 'uo2', 'rxd0': 'ui3', 'txd1': 'uo3', 'rxd1': 'ui4'}, *peers)
    cocotb.start_soon(wires.run())
    await Timer(20, 'us')
    rng = random.Random(speeds[0]); size = [min(12, max(1, baud // 3200)) for baud in speeds]      # one byte at 1,200 baud is half a million clocks. 12 is less than a link holds, so the host need not hurry
    out, back, got = [[[rng.getrandbits(8) for _ in range(n)] for n in size] for _ in range(2)] + [[[], []]]
    end = get_sim_time('ms') + 3 * (12 * size[0] * 1000 / speeds[0] + 1)      # three times what the slow one needs
    for s in (0, 1): peers[s].send(back[s]); await c.transfer(host.send(s, out[s]))
    while any(len(got[s]) < size[s] or len(peers[s].received) < size[s] for s in (0, 1)):
        for s in (0, 1):
            n = host.waiting(await c.transfer(host.receive(s, 0)))
            if n: got[s] += (await c.transfer(host.receive(s, n)))[2:]
        await Timer(500, 'us')
        assert get_sim_time('ms') < end, (got, [p.received for p in peers])
    late = (await c.transfer(host.cmd(0, 0)))[0] >> 4
    await Timer(round(2e6 / speeds[0]), 'us')                           # the stop bit of the last byte ends
    wires.trace.end = get_sim_time('ns')
    for s, baud in enumerate(speeds):
        report = uart.check(wires.trace, baud, f'txd{s}')
        assert got[s] == back[s] and peers[s].received == out[s] == report.data and report.ok and not peers[s].errors, (baud, got[s], peers[s].errors, report)
        dut._log.info(f'{baud} baud: {size[s]} bytes each way, measured bit {report.bit_ns:.1f} ns of {1e9 / baud:.1f}')
    assert not late, 'a pass was still running at a tick'
