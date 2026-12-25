"""Quadrature: decoder and checker for the channels A and B of an incremental encoder.

Source: Avago HEDR-5xxx data sheet, AV02-3823EN: page 4, output waveform, and page 5, encoding characteristics. A cycle has four states S1 to S4,
each nominally a quarter of it, S. Counter-clockwise A leads B, clockwise B leads A.
"""
from dataclasses import dataclass, field

from .trace import Report

CYCLE = [(0, 0), (1, 0), (1, 1), (0, 1)]        # (A, B) while A leads

RULES = {
    "quad.both": "The channels change one after the other, never at once. AV02-3823EN, output waveform",
    "quad.state": "At a constant speed a state lasts S/2 to 3S/2. AV02-3823EN, encoding characteristics, logic state width (given with state_ns)",
}


@dataclass
class QuadratureReport(Report):
    steps: list = field(default_factory=list)       # (time, +1 while A leads or -1 while B leads)

    @property
    def position(self):
        return sum(step for _, step in self.steps)


def check(trace, a="a", b="b", state_ns=None, tolerance_ns=1.0):
    out = QuadratureReport()
    first, second = trace.wave(a), trace.wave(b)
    times = sorted({t for wave in (first, second) for t, _ in wave.edges()})
    for n, t in enumerate(times):
        before, after = (CYCLE.index(pair) for pair in ((first.before(t), second.before(t)), (first.at(t), second.at(t))))
        turn = (after - before) % 4
        if turn == 2:
            out.flag(t, "quad.both", "A and B change at once")
            continue
        out.steps.append((t, 1 if turn == 1 else -1))
        if state_ns and n and not state_ns / 2 - tolerance_ns <= t - times[n - 1] <= 1.5 * state_ns + tolerance_ns:
            out.flag(t, "quad.state", f"a state of {t - times[n - 1]:.0f} ns, need {state_ns / 2:.0f} to {1.5 * state_ns:.0f}")
    return out
