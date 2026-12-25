"""SWD: decoder and checker for the two wires between a debugger (the host) and one debug port (the target).

Source: Arm, Debug Interface Architecture Specification ADIv5.0 to ADIv5.2, IHI 0031G, chapters B4, B5.2 and B5.3. The document has no
setup and hold times, they belong to the data sheet of each device: give them as arguments.

The trace has the level of SWDIO, high while nobody drives it (B4.3.2). Who drives it follows from the protocol.
"""
from dataclasses import dataclass, field
from statistics import median
from typing import NamedTuple

from .trace import Report, from_lsb

RESET_ONES = 50
STOP_IDLES = 8
TO_SWD = tuple(0xE79E >> i & 1 for i in range(16))         # B5.2.2, transmitted low bit first
ALERT = tuple(int(b) for b in f"{0x49CF9046_A9B4A161_97F5BBC7_45703D98:0128b}")     # B5.3.4, high bit first
WAKE_SWD = (0, 0, 0, 0) + (0, 1, 0, 1, 1, 0, 0, 0)          # four cycles low, then the code of table B5-2
OK, WAIT, FAULT = 0b001, 0b010, 0b100                       # B4.2, table B4-1
DPIDR, CTRL_STAT, SELECT, RDBUFF = 0x0, 0x4, 0x8, 0xC       # B2.1.3, reads
ABORT, TARGETSEL = 0x0, 0xC                                 # writes

RULES = {
    "swd.connect": "The host starts with a line reset. B4.3.3",
    "swd.reset_ones": "A line reset has at least 50 clocks with the line high. B4.3.3",
    "swd.reset_idle": "At least two idle cycles follow the 50 clocks of a line reset. B4.3.3",
    "swd.wake": "The Selection Alert sequence is followed by four cycles low and an activation code for SWD. B5.3.4",
    "swd.first": "After a line reset comes a read of DPIDR, or a write of TARGETSEL. B4.3.3",
    "swd.parity": "The parity bit makes the ones of APnDP, RnW, A[2:3] and parity even. B4.1.6",
    "swd.stop_bit": "The stop bit is 0. B4.2",
    "swd.park": "The park bit is 1. B4.2",
    "swd.reply": "The target does not answer a request with a wrong parity, stop or park bit. B4.2.5",
    "swd.silent": "The target answers a right request. B4.1.1",
    "swd.ack": "The answer is OK, WAIT or FAULT. B4.2, table B4-1",
    "swd.wait": "Reads of DPIDR and CTRL/STAT and writes of ABORT are never answered with WAIT. B4.2.3",
    "swd.write_parity": "The parity bit of WDATA makes the number of ones even. B4.1.6",
    "swd.read_parity": "The parity bit of RDATA makes the number of ones even. B4.1.6",
    "swd.recover": "After a request without an answer the host makes a line reset, or tries to read DPIDR. B4.2.5",
    "swd.clock_stop": "The clock stops only after 8 idle cycles behind the last transfer. B4.1.1",
    "swd.setup": "SWDIO is stable before the rising edge of SWCLK. B4.3.1",
    "swd.hold": "What the host drives is stable after the rising edge of SWCLK. B4.3.1",
    "swd.cut": "The trace does not end inside a transfer.",
}


class Transfer(NamedTuple):
    time: float             # the start bit
    ap: bool                # APACC or DPACC
    read: bool
    address: int            # A[3:2] as 0, 4, 8 or Ch
    ack: int                # OK, WAIT, FAULT or None without an answer
    data: int               # None without a data phase
    good: bool


@dataclass
class SwdReport(Report):
    transfers: list = field(default_factory=list)
    resets: list = field(default_factory=list)

    @property
    def done(self):
        """(ap, read, address, data) of the transfers that were answered with OK."""
        return [(t.ap, t.read, t.address, t.data) for t in self.transfers if t.ack == OK and t.good]


def check(trace, clk="swclk", dio="swdio", turnaround=1, overrun=False, protocol=2, setup_ns=1.0, hold_ns=1.0):
    """turnaround is the number of clocks set in DLCR, overrun=True means that ORUNDETECT is 1 and every answer has a data phase.
    protocol is the version of the target. Version 1 has no TARGETSEL: a write to DP register Ch gets an answer. Table B4-3."""
    out = SwdReport()
    clock, line = trace.wave(clk), trace.wave(dio)
    rises = [t for t, _ in clock.edges(value=1)]
    bits = [line.before(t) for t in rises]
    for rise in rises:
        last = line.last_edge(rise)
        if last is not None and rise - last < setup_ns:
            out.flag(rise, "swd.setup", f"SWDIO changes {rise - last:.1f} ns before the rising edge, need {setup_ns}")
    parser = _Parser(out, rises, bits, turnaround, overrun, protocol)
    parser.run()
    for n, rise in enumerate(rises):
        moves = line.next_edge(rise)
        if parser.host[n] and moves is not None and moves - rise < hold_ns:
            out.flag(rise, "swd.hold", f"SWDIO changes {moves - rise:.1f} ns after the rising edge, need {hold_ns}")
    _stops(out, trace, rises, bits, parser.spans)
    return out.sort()


class _End(Exception):
    """The bits are used up."""


class _Parser:
    def __init__(self, out, rises, bits, turnaround, overrun, protocol):
        self.out, self.rises, self.bits = out, rises, bits
        self.turnaround, self.overrun, self.protocol = turnaround, overrun, protocol
        self.host = [True] * len(bits)      # the host drives this bit
        self.spans = []                     # (first bit, bit after the last) of each transfer
        self.at = 0

    def take(self, count, host=True):
        if self.at + count > len(self.bits):
            self.at = len(self.bits)
            raise _End
        part = self.bits[self.at:self.at + count]
        for i in range(self.at, self.at + count):
            self.host[i] = host
        self.at += count
        return part

    def run(self):
        out = self.out
        connected = fresh = False           # there was a line reset / nothing came after it yet
        lost = False                        # the last request had no answer
        while self.at < len(self.bits):
            if self.bits[self.at] == 0:
                self.at += 1
                continue
            start, time = self.at, self.rises[self.at]
            ones = 0
            while start + ones < len(self.bits) and self.bits[start + ones]:
                ones += 1
            if ones >= 8:                   # no request has more than five ones in a row
                self.at += ones
                if self.at == len(self.bits):
                    return
                if tuple(self.bits[self.at:self.at + len(ALERT)]) == ALERT:
                    self.at += len(ALERT)
                    code = tuple(self.bits[self.at:self.at + len(WAKE_SWD)])
                    if code != WAKE_SWD:
                        out.flag(time, "swd.wake", f"{''.join(map(str, code))} after the Selection Alert sequence")
                    self.at += len(code)
                    connected = lost = False        # the target waits for a line reset now
                    continue
                if ones < RESET_ONES:
                    if not lost:
                        out.flag(time, "swd.reset_ones", f"the line is high for {ones} clocks")
                    continue
                if tuple(self.bits[self.at:self.at + 16]) == TO_SWD:
                    self.at += 13           # its last three ones belong to the line reset that follows
                    continue
                idles = 0
                while self.at < len(self.bits) and self.bits[self.at] == 0:
                    self.at += 1
                    idles += 1
                if idles < 2 and self.at < len(self.bits):
                    out.flag(time, "swd.reset_idle", f"{idles} idle cycles after a line reset")
                out.resets.append(time)
                connected, fresh, lost = True, True, False
                continue
            try:
                transfer = self.transfer()
            except _End:
                out.flag(time, "swd.cut", "the trace ends inside a transfer")
                self.spans.append((start, len(self.bits) + 1))      # it is not over, so no clock stop behind it
                return
            self.spans.append((start, self.at))
            out.transfers.append(transfer)
            identify = not transfer.ap and transfer.read and transfer.address == DPIDR
            if not connected:
                if "swd.connect" not in out.rules:
                    out.flag(time, "swd.connect", "a request before the first line reset")
            elif fresh and transfer.good and not identify and not self.targetsel(transfer):
                out.flag(time, "swd.first", "the first request after a line reset is not a read of DPIDR")
            elif lost and not identify:
                out.flag(time, "swd.recover", "the host goes on after a request without an answer")
            fresh = fresh and self.targetsel(transfer)
            lost = transfer.ack is None and not self.targetsel(transfer)

    def targetsel(self, transfer):
        return self.protocol == 2 and not transfer.ap and not transfer.read and transfer.address == TARGETSEL

    def transfer(self):
        out, time = self.out, self.rises[self.at]
        start, ap, read, a2, a3, parity, stop, park = self.take(8)
        address = a2 << 2 | a3 << 3
        good = True
        for rule, bad, text in (("swd.parity", (ap + read + a2 + a3 + parity) % 2, "odd parity in a request"),
                                ("swd.stop_bit", stop, "the stop bit is 1"), ("swd.park", not park, "the park bit is 0")):
            if bad:
                out.flag(time, rule, text)
                good = False
        self.take(self.turnaround, False)
        answer = self.take(3, False)
        ack = from_lsb(answer)
        dp = not ap
        if self.protocol == 2 and dp and not read and address == TARGETSEL and good:       # nobody answers, the data follows all the same. B4.3.4
            self.take(self.turnaround, False)
            return Transfer(time, False, False, address, None, self.data("swd.write_parity", True)[0], good)
        if answer == [1, 1, 1]:
            if good:
                out.flag(time, "swd.silent", "no answer to a request")
            return Transfer(time, bool(ap), bool(read), address, None, None, False)
        if not good:
            out.flag(time, "swd.reply", f"the target answers {ack:03b} to a wrong request")
        if ack not in (OK, WAIT, FAULT):
            out.flag(time, "swd.ack", f"the answer is {ack:03b}")
            self.take(self.turnaround, False)
            return Transfer(time, bool(ap), bool(read), address, None, None, False)
        if ack == WAIT and dp and (address == DPIDR or read and address == CTRL_STAT):
            out.flag(time, "swd.wait", "WAIT for a request that must be served at once")
        data = None
        if ack == OK or self.overrun:
            if read:
                data, right = self.data("swd.read_parity" if ack == OK else None, False)
                self.take(self.turnaround, False)
            else:
                self.take(self.turnaround, False)
                data, right = self.data("swd.write_parity" if ack == OK else None, True)
            good = good and right
            if ack != OK:
                data = None
        else:
            self.take(self.turnaround, False)
        return Transfer(time, bool(ap), bool(read), address, ack, data, good)

    def data(self, rule, host):
        time = self.rises[min(self.at, len(self.rises) - 1)]
        bits = self.take(33, host)
        right = sum(bits) % 2 == 0
        if rule and not right:
            self.out.flag(time, rule, f"odd parity for {from_lsb(bits[:32]):08x}")
        return from_lsb(bits[:32]), right


def _stops(out, trace, rises, bits, spans):
    """The clock stops where a period is more than four times as long as usual, and at the end of the trace."""
    if len(rises) < 3 or not spans:
        return
    period = median(b - a for a, b in zip(rises, rises[1:]))
    ends = rises[1:] + [trace.end]
    for n, (start, end) in enumerate(zip(rises, ends)):
        if end - start <= 4 * period:
            continue
        inside = [s for s in spans if s[0] <= n < s[1] - 1]
        before = [s for s in spans if s[1] - 1 <= n]
        if inside:
            if n < len(rises) - 1:
                out.flag(start, "swd.clock_stop", "the clock stops inside a transfer")
        elif before:
            idles = bits[before[-1][1]:n + 1]
            if len(idles) < STOP_IDLES:
                out.flag(start, "swd.clock_stop", f"the clock stops {len(idles)} cycles after a transfer")
