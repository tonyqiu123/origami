"""Hobby servo: decoder and checker for the wire of the pulses.

Sources
  HM     Hitec, General servo information: "Pulse duration is from 0.9mS to 2.1mS with 1.5mS as center. The pulse refreshes at 50Hz (20mS)."
  HS     Hitec HS-422 specification v2.2: operating travel 900 to 2100 us, dead band 5 us

There is no standard, and neither text gives a tolerance for the 20 ms. 5 % is taken. A servo does not see a pulse that is wrong by its dead band.
"""
from dataclasses import dataclass, field

from .trace import Report

PERIOD, LIMITS, DEAD_BAND = 20e6, (0.9e6, 2.1e6), 5e3      # ns
PERIOD_TOLERANCE = 0.05

RULES = {
    "servo.period": "The pulses start 20 ms apart. HM",
    "servo.width": "A pulse is 0.9 to 2.1 ms long. HM, HS (`limits` are other ones)",
    "servo.steady": "Two pulses after each other differ by more than the dead band of 5 us only when a new width was asked for. HS (given with asked)",
    "servo.cut": "The trace has a whole pulse.",
}


@dataclass
class ServoReport(Report):
    pulses: list = field(default_factory=list)      # (time, width) in ns, whole pulses only


def check(trace, wire="pwm", limits=LIMITS, asked=None, tolerance_ns=1.0):
    """`asked` has the times when another width was asked for."""
    out = ServoReport()
    edges = list(trace.wave(wire).edges())
    out.pulses = [(a, b - a) for (a, level), (b, _) in zip(edges, edges[1:]) if level]
    if not out.pulses:
        out.flag(trace.end, "servo.cut", "no whole pulse")
    for time, width in out.pulses:
        if not limits[0] - tolerance_ns <= width <= limits[1] + tolerance_ns:
            out.flag(time, "servo.width", f"{width / 1000:.1f} us")
    for (a, first), (b, second) in zip(out.pulses, out.pulses[1:]):
        if abs(b - a - PERIOD) > PERIOD_TOLERANCE * PERIOD:
            out.flag(b, "servo.period", f"{(b - a) / 1e6:.2f} ms after the pulse before")
        if asked is not None and abs(second - first) > DEAD_BAND + tolerance_ns and not any(a < t <= b for t in asked):
            out.flag(b, "servo.steady", f"{second / 1000:.1f} us after {first / 1000:.1f}, and nothing new was asked for")
    return out.sort()
