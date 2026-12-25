"""The compiled open-source UART on the whole chip: loaded over the host port, talking to a UART model from checkers/."""
import json
import os
import random

import cocotb
from cocotb.triggers import Timer

from chip import CLOCK_HZ, Chip, Wires, host
from checkers import uart
from checkers.models.uart import UartPeer

PROGRAM = os.environ.get('PROGRAM', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'programs', 'uart_alexforencich.json'))
BAUD = 115200


@cocotb.test()
async def both_ways(dut):
    begin = cocotb.utils.get_sim_time('ms')     # other tests may have run before this one
    c = Chip(dut)
    with open(PROGRAM) as f: j = json.load(f)
    peer = UartPeer(BAUD, pins={'rx': 'txd', 'tx': 'rxd'})
    c.pin(3, 1)                                 # the line is at rest before the chip wakes up
    await c.reset()
    await c.send_all(host.load(0, [int(w, 16) for w in j['words']], j['image'], j['own']['uio'], j['own']['uo']))
    wires = Wires(c, {'txd': 'uo2', 'rxd': 'ui3'}, peer)
    cocotb.start_soon(wires.run())
    await c.send_all(host.free_run(0, CLOCK_HZ, j['virtual_clock_hz']))
    await Timer(20, 'us')
    rng = random.Random(5)
    out, back = [rng.getrandbits(8) for _ in range(12)] + [0x00, 0xFF], [rng.getrandbits(8) for _ in range(12)] + [0xFF, 0x00, 0x5A]
    peer.send(back)
    todo, got = list(out), []
    while len(got) < len(back) or len(peer.received) < len(out):
        if todo:
            r = await c.transfer(host.cmd(host.SEND, 0, 0))
            room = host.room(r)
            if room: await c.transfer(host.send(0, todo[:room])); todo = todo[room:]
        r = await c.transfer(host.receive(0, 0))
        if host.waiting(r): got += (await c.transfer(host.receive(0, host.waiting(r))))[2:]
        await Timer(20, 'us')
        assert cocotb.utils.get_sim_time('ms') - begin < 10, (got, peer.received)
    assert got == back and peer.received == out and not peer.errors
    await Timer(100, 'us')
    wires.trace.end = cocotb.utils.get_sim_time('ns')
    report = uart.check(wires.trace, BAUD, 'txd')
    assert report.ok and report.data == out, report
    r = await c.transfer(host.cmd(0, 0))
    assert r[0] >> 4 == 0, 'a pass was still running at a tick'
    # stop the sheet and look at the registers of the Verilog by name
    await c.transfer(host.config(0, host.MODE, 0))
    seen = host.registers(j, [await c.peek(0, b) for b in range(32)])
    assert (seen['core.uart_rx_inst.data_reg'], seen['core.uart_tx_inst.bit_cnt'], seen['txd'], seen['out_valid']) == (0x5A, 0, 1, 0), seen
    dut._log.info(f'{len(out)} bytes out and {len(back)} back at {BAUD} baud, measured bit {report.bit_ns:.1f} ns')
