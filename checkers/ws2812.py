"""WS2812B: decoder and checker for the one-wire input of a chain of colour LEDs.

Source: Worldsemi, WS2812B Intelligent control LED integrated light source, data sheet (5 pages, 800 kbit/s). Pages 4 and 5. Later
parts differ, some need a reset code of 280 us: give reset_ns.
"""
from dataclasses import dataclass, field

from .trace import Report, from_msb

T0H = (250.0, 550.0)        # ns, 0.4 us +- 150 ns
T1H = (650.0, 950.0)        # 0.8 us +- 150 ns
T0L = (700.0, 1000.0)       # 0.85 us +- 150 ns
T1L = (300.0, 600.0)        # 0.45 us +- 150 ns
RESET = 50_000.0            # above 50 us

RULES = {
    "ws.idle": "The line is low before the first bit, as in a reset code. Data sheet, page 5, data transmission method",
    "ws.high": "The high time of a bit is 250 to 550 ns for a 0 and 650 to 950 ns for a 1. Data sheet, page 4, T0H and T1H",
    "ws.low_0": "The low time after a 0 is 700 to 1000 ns. Data sheet, page 4, T0L",
    "ws.low_1": "The low time after a 1 is 300 to 600 ns. Data sheet, page 4, T1L",
    "ws.reset": "A longer low time is a reset code and lasts more than 50 us. Data sheet, page 4, RES",
    "ws.pixel": "The data between two reset codes is a whole number of 24-bit colours. Data sheet, page 5",
    "ws.cut": "The trace ends with a reset code, without it the LEDs do not take the colours over.",
}


@dataclass
class Ws2812Report(Report):
    frames: list = field(default_factory=list)      # one list of (red, green, blue) for each reset code


def check(trace, din="din", reset_ns=RESET):
    out = Ws2812Report()
    wave = trace.wave(din)
    if wave.values[0] != 0:
        out.flag(wave.times[0], "ws.idle", "the line is high at the start")
    rises = [t for t, _ in wave.edges(value=1)]
    bits = []

    def finish(time):
        if len(bits) % 24:
            out.flag(time, "ws.pixel", f"{len(bits)} bits before the reset code")
        words = [from_msb(bits[i:i + 8]) for i in range(0, len(bits) // 24 * 24, 8)]
        out.frames.append([(r, g, b) for g, r, b in zip(words[::3], words[1::3], words[2::3])])     # green comes first
        bits.clear()

    for n, rise in enumerate(rises):
        fall = wave.next_edge(rise)
        if fall is None:
            out.flag(rise, "ws.cut", "the trace ends on a high level")
            return out.sort()
        high = fall - rise
        bit = int(high > (T0H[1] + T1H[0]) / 2)
        if not (T0H[0] <= high <= T0H[1] or T1H[0] <= high <= T1H[1]):
            out.flag(rise, "ws.high", f"high for {high:.0f} ns")
        bits.append(bit)
        end = rises[n + 1] if n + 1 < len(rises) else trace.end
        low = end - fall
        if low > reset_ns:
            finish(fall)
        elif n + 1 == len(rises):
            out.flag(end, "ws.cut", f"the line was low for only {low / 1000:.1f} us at the end of the trace")
        elif low > 2 * T0L[1]:
            out.flag(fall, "ws.reset", f"low for {low / 1000:.1f} us, neither a bit nor a reset code of {reset_ns / 1000:.0f} us")
        else:
            limits = T1L if bit else T0L
            if not limits[0] <= low <= limits[1]:
                out.flag(fall, f"ws.low_{bit}", f"low for {low:.0f} ns after a {bit}")
    return out.sort()
