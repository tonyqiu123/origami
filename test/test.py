"""Whole-chip tests through the pins only, so the same file runs on the RTL and on the finished layout's netlist."""
import random

import cocotb
from cocotb.triggers import ClockCycles

from chip import CLOCK_HZ, SHEETS, Chip, host
from origami import isa
from origami.isa import OP, Word

AND = 0x88


@cocotb.test()
async def memory(dut):
    """Every bit of the program memory holds both values, and addresses do not alias."""
    c = Chip(dut); await c.reset()
    rng = random.Random(1)
    for s in SHEETS:
        words = [rng.getrandbits(64) for _ in range(256)]
        for flip in (0, (1 << 64) - 1):
            data = b''.join((w ^ flip).to_bytes(8, 'big') for w in words)
            await c.transfer(host.cmd(host.PROG, s, 0, data))
            got = await c.transfer(host.cmd(host.READ, s, 0, bytes(1 + len(data))))
            assert got[3:] == data


@cocotb.test()
async def state(dut):
    """All state bytes can be written and read back, through words that the host runs."""
    c = Chip(dut); await c.reset()
    rng = random.Random(2)
    for s in SHEETS:
        img = [rng.getrandbits(8) for _ in range(32)]
        img[0] |= 1; img[30] &= 0x3F
        await c.send_all(host.load(s, [0], img))
        for b in list(range(24)) + list(range(28, 32)): assert await c.peek(s, b) == img[b], b


def echo():
    """Sends back every byte plus one, and counts passes on the uio pins."""
    return [
        Word(op=OP['addi'], fl=0, Y=isa.OUT_DATA, A=isa.IN_DATA, B=1),
        Word(op=OP['addi'], fl=0, Y=isa.OUT, A=isa.OUT, B=1, tt=AND, a=isa.IN_VALID, b=isa.OUT_READY, c=0, d=isa.PUSH, commit=1),
        Word(tt=AND, a=isa.IN_VALID, b=isa.OUT_READY, c=0, d=isa.POP),
        Word(op=OP['crc'], fl=isa.NEVER),
    ]


@cocotb.test()
async def links_and_clock(dut):
    """Bytes go in and out in order, and the virtual clock has the right average rate."""
    c = Chip(dut); await c.reset()
    rng = random.Random(3)
    for s in SHEETS:
        img = [0] * 32; img[0] = 1; img[isa.OE] = 0xFF; img[isa.OUT] = 0xA5
        await c.send_all(host.load(s, echo(), img, own_uio=0xFF))
        assert int(dut.uio_oe.value) == 0xFF and int(dut.uio_out.value) == 0xA5
        await c.send_all(host.free_run(s, CLOCK_HZ, 7_000_000))
        await ClockCycles(dut.clk, 20)
        a = int(dut.uio_out.value); await ClockCycles(dut.clk, 1200); b = int(dut.uio_out.value)
        assert abs((b - a) % 256 - 140) <= 1, (a, b)
        sent, got = [rng.getrandbits(8) for _ in range(40)], []
        for i in range(0, 40, 4):
            r = await c.transfer(host.send(s, sent[i:i + 4]))
            assert r[1] == 0x00
            r = await c.transfer(host.receive(s, 3))        # a byte that is not read stays in the link
            assert host.waiting(r) == 4 and r[0] == 1 << s, r.hex()
            got += r[2:]
            r = await c.transfer(host.receive(s, 1))
            assert host.waiting(r) == 1 and r[0] == 1 << s, r.hex()
            got += r[2:]
            r = await c.transfer(host.receive(s, 0))
            assert r[1] == 0 and r[0] == 0, r.hex()
        assert got == [(x + 1) & 255 for x in sent]
        await c.transfer(host.config(s, host.OWN, 0, 0))
        assert int(dut.uio_oe.value) == 0


@cocotb.test()
async def full_links(dut):
    """Both links hold what the host may count on, in order, and nothing is lost when both are full."""
    c = Chip(dut); await c.reset()
    rng = random.Random(4)
    for s in SHEETS:
        img = [0] * 32; img[0] = 1
        await c.send_all(host.load(s, echo(), img))
        sent = [rng.getrandbits(8) for _ in range(2 * host.LINK)]
        r = await c.transfer(host.send(s, sent[:host.LINK]))                # the sheet does not run yet, so they stay in link in
        assert host.room(r) == host.LINK and host.waiting(r) == 0
        r = await c.transfer(host.receive(s, 0))
        assert host.room(r) == 0 and host.waiting(r) == 0, r.hex()
        await c.send_all(host.free_run(s, CLOCK_HZ, 7_000_000))
        await ClockCycles(dut.clk, 20 * host.LINK)
        r = await c.transfer(host.send(s, sent[host.LINK:]))                # now link out is full
        assert host.room(r) == host.LINK and host.waiting(r) == host.LINK, r.hex()
        got = []
        while len(got) < len(sent):
            r = await c.transfer(host.receive(s, 0)); n = host.waiting(r)
            assert n
            got += (await c.transfer(host.receive(s, n)))[2:]
            await ClockCycles(dut.clk, 20 * host.LINK)
        assert got == [(x + 1) & 255 for x in sent]
        await c.transfer(host.config(s, host.MODE, 0))


@cocotb.test()
async def lock_delay(dut):
    """After an edge the next pass of a locked clock comes exactly the lock delay later, also when the delay needs more than 8 bits."""
    c = Chip(dut); await c.reset()
    for s in SHEETS:
        img = [0] * 32; img[0] = 1; img[isa.OE] = 0xFF
        took = {}
        for delay in (100, 255, 256, 1500):
            await c.send_all(host.load(s, echo(), img, own_uio=0xFF))
            c.pin(3, 0); await ClockCycles(dut.clk, 5)
            w = host.watch(['ui_in[0]'])
            await c.send_all([host.config(s, host.PERIOD, 0xFF, 0xFF, 0, delay & 255, 0xFF, w & 255, w >> 8), host.config(s, host.LOCK_AT_HIGH, delay >> 8),
                              host.config(s, host.MODE, host.RUNNING | host.TIMER | host.LOCK | host.RISE)])
            await ClockCycles(dut.clk, 20)
            before = int(dut.uio_out.value)
            c.pin(3, 1); n = 0
            while int(dut.uio_out.value) == before and n < 2000: await ClockCycles(dut.clk, 1); n += 1
            assert int(dut.uio_out.value) == before + 1
            took[delay] = n - delay
        assert len(set(took.values())) == 1 and 0 < took[100] < 12, took
        await c.transfer(host.config(s, host.OWN, 0, 0))


def count():
    """Adds one to the uio pins in every pass."""
    return [Word(op=OP['addi'], fl=isa.ALWAYS, Y=isa.OUT, A=isa.OUT, B=1, commit=1), Word(op=OP['crc'], fl=isa.NEVER)]


@cocotb.test()
async def new_owner(dut):
    """A uio pin that changes its owner is not driven before the new owner commits, so nothing of the old program shows."""
    c = Chip(dut); await c.reset()
    for old in SHEETS:
        for new in SHEETS:
            for s, out in ((old, 0x5A), (new, 0xC3)):
                img = [0] * 32; img[0] = 1; img[isa.OE] = 0xFF; img[isa.OUT] = out
                *before, commit = host.load(s, [0], img, own_uio=0xFF)
                await c.send_all(before)
                assert int(dut.uio_oe.value) == 0, 'driven by a sheet that has not committed'
                await c.transfer(commit)
                assert int(dut.uio_oe.value) == 0xFF and int(dut.uio_out.value) == out
                await c.transfer(host.config(s, host.OWN, 0, 0))
                assert int(dut.uio_oe.value) == 0


@cocotb.test()
async def follower(dut):
    """A sheet that follows ignores its own clock and strobe, also afterwards. And it can get a new program while its neighbour runs on."""
    if len(SHEETS) < 2: return
    c = Chip(dut); await c.reset()
    rng = random.Random(5)
    for a, b in ((0, 1), (1, 0)):
        img = [0] * 32; img[0] = 1; img[isa.OE] = 0xFF
        await c.send_all(host.load(a, count(), img) + host.load(b, count(), img, own_uio=0xFF))
        await c.send_all([host.config(b, host.PEER, host.FOLLOW | a), host.config(b, host.PERIOD, 50, 0, 0), host.config(b, host.MODE, host.RUNNING | host.TIMER)])
        await c.transfer(host.config(b, host.STROBE, host.STEP))
        await c.send_all([host.config(b, host.MODE, 0), host.config(b, host.PEER, 0)])
        await ClockCycles(dut.clk, 20)
        r = await c.transfer(host.receive(b, 0))
        assert int(dut.uio_out.value) == 0 and r[0] >> 4 == 0, (int(dut.uio_out.value), r.hex())

        await c.transfer(host.config(b, host.PEER, host.FOLLOW | a))
        await c.send_all(host.free_run(a, CLOCK_HZ, 7_000_000))
        await ClockCycles(dut.clk, 50)
        assert int(dut.uio_out.value) > 0                   # it does follow
        words = [rng.getrandbits(64) for _ in range(40)]
        await c.send_all(host.load(b, words, img))
        data = await c.transfer(host.cmd(host.READ, b, 0, bytes(1 + 8 * len(words))))
        assert data[3:] == b''.join(w.to_bytes(8, 'big') for w in words)
        await c.transfer(host.config(a, host.MODE, 0))
