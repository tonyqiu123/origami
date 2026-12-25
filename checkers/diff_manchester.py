"""Differential Manchester code: decoder and checker for one wire.

Source: Standard ECMA-89, token ring, 2nd edition, accepted in December 1984. 1.3.3 and 6.1 are the code, figure 9 an example, 6.3 and 7.5.1 the times.
IEEE 802.5 has the same code.

The code has no start: a decoder finds the middle of the bits from the transition that every data bit has there. A wire with nothing but
zeros has a transition at each half bit, so it reads as zeros wherever the bits begin. The rate of a short trace is only known as well as the
jitter lets it, 2 * jitter / bits, and the checker adds that to the tolerance.
"""
from dataclasses import dataclass, field

from .trace import Report, straight_line

JITTER = 10 / 360           # of a bit time, 7.5.1
RATE_TOLERANCE = 1e-4       # 6.3

RULES = {
    "dm.middle": "Every data bit has a transition in its middle. ECMA-89 1.3.3, 6.1 (J and K only with nondata=True)",
    "dm.pair": "Symbols that are no data come as a pair, J and then K. ECMA-89 6.1 (with nondata=True)",
    "dm.silence": "No more than four halves of a bit in a row have the same level. ECMA-89 6.2",
    "dm.jitter": "A transition is at most 10 degrees, 1/36 bit, off its place on an even clock. ECMA-89 7.5.1, signal jitter",
    "dm.rate": "The bit rate is right to 0.01 %. ECMA-89 6.3",
    "dm.cut": "The trace has at least eight whole symbols.",
}


@dataclass
class DiffManchesterReport(Report):
    symbols: str = ""                               # "0", "1", "J" and "K"
    times: list = field(default_factory=list)       # the start of each symbol, ns
    bit_rate: float = 0.0
    jitter: float = 0.0                             # the largest distance of a transition from its place, in bits

    @property
    def bits(self):
        return [int(s) for s in self.symbols if s in "01"]


def check(trace, bit_rate, wire="txd", nondata=False, rate_tolerance=RATE_TOLERANCE, jitter=JITTER, tolerance_ns=1.0):
    out = DiffManchesterReport()
    half = 0.5e9 / bit_rate
    edges = [t for t, _ in trace.wave(wire).edges()]
    places = [0] if edges else []           # in halves of a bit from the first transition
    for a, b in zip(edges, edges[1:]):
        steps = max(round((b - a) / half), 1)
        if steps > 4:
            out.flag(a, "dm.silence", f"no transition for {(b - a) / half:.1f} halves of a bit")
            edges = edges[:len(places)]
            break
        places.append(places[-1] + steps)
    if edges and trace.end - edges[-1] > 4.5 * half and not out.violations:
        out.flag(edges[-1], "dm.silence", f"no transition for {(trace.end - edges[-1]) / half:.1f} halves of a bit")
    if not places or places[-1] < 17:
        out.flag(trace.end, "dm.cut", f"{(places[-1] if places else 0) / 2:.1f} bits")
        return out.sort()

    start, step = straight_line(list(zip(places, edges)))
    out.bit_rate = 0.5e9 / step
    if abs(out.bit_rate / bit_rate - 1) > rate_tolerance + 2 * jitter / (places[-1] / 2):
        out.flag(edges[0], "dm.rate", f"{out.bit_rate:.1f} bit/s, need {bit_rate}")
    for n, time in zip(places, edges):
        off = time - (start + n * step)
        out.jitter = max(out.jitter, abs(off) / (2 * step))
        if abs(off) > jitter * 2 * step + tolerance_ns:
            out.flag(time, "dm.jitter", f"a transition is {off:.1f} ns off its place, {off / (2 * step) * 360:.0f} degrees")

    seen, last = set(places), places[-1]
    # The middles are the places where fewer transitions are missing.
    middle = min((0, 1), key=lambda odd: sum(n not in seen for n in range(odd, last + 1, 2)))
    for n in range(middle or 2, last + 1, 2):
        symbol = {(True, True): "0", (False, True): "1", (False, False): "J", (True, False): "K"}[n - 1 in seen, n in seen]
        time = start + (n - 1) * step
        if symbol in "JK" and not nondata:
            out.flag(time, "dm.middle", "a bit has no transition in its middle")
        elif out.symbols and (symbol == "K") != (out.symbols[-1] == "J"):
            out.flag(time, "dm.pair", f"{symbol} after {out.symbols[-1]}")
        out.symbols += symbol
        out.times.append(time)
    return out.sort()
