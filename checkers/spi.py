"""SPI modes 0 to 3: decoder and checker for clock, two data lines and an active-low select.

Sources
  BG     Motorola SPI Block Guide V03.06 (S12SPIV3/D). SPI has no formal standard, this is the definition the
         mode numbers come from: mode = 2 * CPOL + CPHA
  W25Q   Winbond W25Q128JV data sheet, revision F, section 9.6 (AC characteristics). The usual kind of target

CPHA = 0: data is taken on odd clock edges and moves on even ones, the first bit is out before edge 1. BG 4.4.2
CPHA = 1: data moves on odd clock edges and is taken on even ones. BG 4.4.3

The Block Guide gives half a clock cycle for the lead, trail and idle times. Set-up, hold and clock width
come from the data sheet of the part on the other side, so they are parameters. The defaults are those of the W25Q.
"""
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_lsb, from_msb

RULES = {
    "spi.idle": "The clock rests at CPOL when a select starts and when it ends. BG 4.4.1, figures 4-2 and 4-3",
    "spi.word": "A select covers whole words. BG 4.4.2: 16 clock edges for each 8 bits",
    "spi.phase": "Data moves only in the half cycle before its sampling edge, never in the one after. BG figures 4-2, 4-3",
    "spi.setup": "Data is steady for the set-up time before the sampling edge. W25Q tDVCH",
    "spi.hold": "Data is steady for the hold time after the sampling edge. W25Q tCHDX",
    "spi.lead": "tL, select to first clock edge, at least half a clock cycle. BG 4.4.2",
    "spi.trail": "tT, last clock edge to end of select, at least half a clock cycle. BG 4.4.2",
    "spi.deselect": "tI, time between two selects, at least half a clock cycle. BG 4.4.2",
    "spi.clock": "Each clock level lasts at least the shortest time the target allows. W25Q tCLH, tCLL",
    "spi.unselected": "The clock does not run while no target is selected (only if the bus is not shared).",
    "spi.cut": "The trace ends with the target not selected.",
}


class Transfer(NamedTuple):
    start: float
    end: float
    mosi: list      # words
    miso: list      # words, empty if there is no miso signal


@dataclass
class SpiReport(Report):
    transfers: list = field(default_factory=list)
    clock_hz: float = 0.0       # fastest full cycle seen inside a select

    @property
    def mosi(self):
        return [w for t in self.transfers for w in t.mosi]

    @property
    def miso(self):
        return [w for t in self.transfers for w in t.miso]


def used_transfers(report, trace, sck="sck"):
    """The transfers of a report without a select that is empty and comes before the first real transfer.

    A target gets an instruction by clocked bits, so a select with no clock edge says nothing to it. W25Q128JV, section 8. Only one
    such select, at the very start, is left out, because a controller may make it while it leaves reset. See DISPUTES.md, 1.
    """
    if len(report.transfers) > 1:
        first = report.transfers[0]
        if not any(first.start <= time <= first.end for time, _ in trace.wave(sck).edges()):
            return report.transfers[1:]
    return report.transfers


def check(trace, mode, sck="sck", mosi="mosi", miso="miso", cs="cs_n", word_bits=8, msb_first=True,
          setup_ns=1.0, hold_ns=2.0, min_half_ns=3.4, lead_ns=None, trail_ns=None, deselect_ns=None,
          shared_bus=False, strict_phase=True):
    """Decode every transfer. Give miso=None or mosi=None if that wire is not used.

    lead_ns, trail_ns and deselect_ns are the shortest tL, tT and tI. If one is None it is half a clock cycle as the Block
    Guide asks, taken from the shortest clock level seen. Give the numbers of the data sheet for a target that needs less.
    strict_phase=False accepts data that moves in the half cycle after its sampling edge if it meets the hold time.
    """
    out = SpiReport()
    cpol, cpha = mode >> 1, mode & 1
    clock, select = trace.wave(sck), trace.wave(cs)
    lines = {name: trace.wave(name) for name in (mosi, miso) if name}
    sample_level = 1 - (cpol ^ cpha)        # the clock level that the sampling edge goes to
    pack = from_msb if msb_first else from_lsb

    selects = []
    start = select.times[0] if select.values[0] == 0 else select.next_edge(select.times[0], 0)
    while start is not None:
        end = select.next_edge(start, 1)
        selects.append((start, end))
        start = None if end is None else select.next_edge(end, 0)

    levels = []
    for start, end in selects:
        edges = [t for t, _ in clock.edges(start, end if end is not None else trace.end)]
        levels += [b - a for a, b in zip(edges, edges[1:])]
    if levels:
        shortest = min(levels)
        out.clock_hz = 1e9 / min((a + b for a, b in zip(levels, levels[1:])), default=2 * shortest)
        half = shortest * 0.999         # room for rounding of the times in a trace
    else:
        half = 0.0
    lead, trail, deselect = (half if given is None else given for given in (lead_ns, trail_ns, deselect_ns))

    previous_end = None
    for start, end in selects:
        stop = trace.end if end is None else end
        if previous_end is not None and start - previous_end < deselect:
            out.flag(start, "spi.deselect", f"select was high for {start - previous_end:.1f} ns, need {deselect:.1f}")
        previous_end = end
        if clock.before(start) != cpol:
            out.flag(start, "spi.idle", f"the clock is {1 - cpol} when select falls, CPOL is {cpol}")
        if end is None:
            out.flag(stop, "spi.cut", "the target is still selected at the end of the trace")
        elif clock.at(end) != cpol:
            out.flag(end, "spi.idle", f"the clock is {1 - cpol} when select rises, CPOL is {cpol}")

        edges = list(clock.edges(start, stop))
        if clock.before(start) != clock.at(start):
            edges.insert(0, (start, clock.at(start)))
        words = {name: [] for name in lines}
        if edges:
            if edges[0][0] - start < lead:
                out.flag(edges[0][0], "spi.lead", f"first clock edge {edges[0][0] - start:.1f} ns after select, need {lead:.1f}")
            last, level = edges[-1]
            if end is not None and (end - last < trail or (end == last and level == sample_level)):
                out.flag(end, "spi.trail", f"select ends {end - last:.1f} ns after the last clock edge, need {trail:.1f}")
        for (t0, v0), (t1, _) in zip(edges, edges[1:]):
            if t1 - t0 < min_half_ns:
                out.flag(t1, "spi.clock", f"the clock was {v0} for {t1 - t0:.1f} ns, need {min_half_ns}")

        samples = [t for t, v in edges if v == sample_level]
        for name, wave in lines.items():
            bits = []
            for t in samples:
                bits.append(wave.before(t))
                changed = wave.last_edge(t)
                if changed is not None and changed > start and t - changed < setup_ns:
                    out.flag(t, "spi.setup", f"{name} moved {t - changed:.1f} ns before the sampling edge, need {setup_ns}")
                moves = wave.next_edge(t)
                if moves is None or (end is not None and moves >= end):
                    continue        # a target may let go of the line once select ends
                if moves - t < hold_ns:
                    out.flag(moves, "spi.hold", f"{name} moved {moves - t:.1f} ns after the sampling edge, need {hold_ns}")
                elif strict_phase:
                    back = clock.next_edge(t)
                    if back is None or moves < back:
                        out.flag(moves, "spi.phase", f"{name} moved {moves - t:.1f} ns after the sampling edge, "
                                                     "before the next clock edge")
            whole = len(bits) // word_bits * word_bits
            words[name] = [pack(bits[i:i + word_bits]) for i in range(0, whole, word_bits)]
        if len(samples) % word_bits:
            out.flag(stop, "spi.word", f"{len(samples)} bits in this select, not a multiple of {word_bits}")
        out.transfers.append(Transfer(start, stop, words.get(mosi, []), words.get(miso, [])))

    if not shared_bus:
        for time, _ in clock.edges():
            if select.before(time) == 1 and select.at(time) == 1:
                out.flag(time, "spi.unselected", "clock edge while no target is selected")
    return out.sort()
