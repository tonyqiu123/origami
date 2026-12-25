"""Pin traces: a time-ordered list of (time in ns, signal, 0 or 1), and the reports checkers return."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from typing import NamedTuple


class Change(NamedTuple):
    time: float     # ns
    signal: str
    value: int      # 0 or 1


class Violation(NamedTuple):
    time: float     # ns
    rule: str       # a key of the RULES table of the checker that found it
    text: str


@dataclass
class Report:
    """What a checker returns. `violations` is in time order, `ok` means there are none."""
    violations: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.violations

    @property
    def rules(self):
        """The names of the broken rules, as a set."""
        return {v.rule for v in self.violations}

    def flag(self, time, rule, text):
        self.violations.append(Violation(time, rule, text))

    def sort(self):
        self.violations.sort(key=lambda v: v.time)
        return self


class Wave:
    """One signal: its value at any time and its edges. Repeated values are dropped."""

    def __init__(self, changes, end):
        self.times, self.values = [], []
        for time, value in changes:
            if self.times and self.times[-1] == time:
                # Two changes at one instant: the last one counts.
                self.times.pop()
                self.values.pop()
            if not self.values or self.values[-1] != value:
                self.times.append(time)
                self.values.append(value)
        self.end = end

    def at(self, time):
        """Value at `time`. A change at exactly `time` has already happened."""
        i = bisect_right(self.times, time) - 1
        return self.values[max(i, 0)]

    def before(self, time):
        """Value just before `time`."""
        i = bisect_left(self.times, time) - 1
        return self.values[max(i, 0)]

    def edges(self, start=float("-inf"), stop=float("inf"), value=None):
        """(time, new value) of the edges with start < time <= stop. The first value is not an edge."""
        i = max(bisect_right(self.times, start), 1)
        while i < len(self.times) and self.times[i] <= stop:
            if value is None or self.values[i] == value:
                yield self.times[i], self.values[i]
            i += 1

    def next_edge(self, start, value=None):
        """Time of the first edge after `start` (to `value`, if given), or None."""
        return next((t for t, _ in self.edges(start, value=value)), None)

    def last_edge(self, stop, value=None):
        """Time of the last edge at or before `stop`, or None."""
        i = bisect_right(self.times, stop) - 1
        while i >= 1:
            if value is None or self.values[i] == value:
                return self.times[i]
            i -= 1
        return None


class Trace:
    """Changes of any number of signals. The first change of a signal gives its starting level."""

    def __init__(self, changes=(), end=None):
        self.changes = []
        self._end = end
        for c in changes:
            self.add(*c)

    def add(self, time, signal, value):
        if value not in (0, 1):
            raise ValueError(f"{signal} at {time} ns: value must be 0 or 1, not {value!r}")
        if self.changes and time < self.changes[-1].time:
            raise ValueError(f"{signal} at {time} ns comes after a change at {self.changes[-1].time} ns")
        self.changes.append(Change(time, signal, int(value)))

    @property
    def end(self):
        """When the recording stopped: given by the caller, else the last change."""
        last = self.changes[-1].time if self.changes else 0
        return last if self._end is None else max(self._end, last)

    @end.setter
    def end(self, time):
        self._end = time

    @property
    def signals(self):
        return sorted({c.signal for c in self.changes})

    def wave(self, signal):
        changes = [(c.time, c.value) for c in self.changes if c.signal == signal]
        if not changes:
            raise KeyError(f"signal {signal!r} is not in the trace, it has {self.signals}")
        return Wave(changes, self.end)

    @classmethod
    def merge(cls, waves, end=None):
        """Build a trace from {signal: [(time, value), ...]}."""
        flat = [(t, s, v) for s, changes in waves.items() for t, v in changes]
        flat.sort(key=lambda c: c[0])
        return cls(flat, end)

    @classmethod
    def from_samples(cls, samples, period_ns, start_ns=0):
        """Build a trace from one {signal: value} for each clock. Sample n is taken as the value from
        start_ns + n * period_ns on."""
        trace, last = cls(), {}
        for n, row in enumerate(samples):
            for signal, value in row.items():
                if last.get(signal) != value:
                    trace.add(start_ns + n * period_ns, signal, value)
                    last[signal] = value
        trace.end = start_ns + len(samples) * period_ns
        return trace

    def rename(self, names):
        """The same trace with signals renamed by {old: new}. Signals not named are left out."""
        return Trace([(c.time, names[c.signal], c.value) for c in self.changes if c.signal in names], self.end)

    def wired_and(self, signals, name):
        """A copy with one more signal: the AND of `signals`, as on an open-drain wire with a pull-up."""
        level, out, last = {s: 1 for s in signals}, Trace(end=self.end), None
        changes = self.changes
        for i, c in enumerate(changes):
            out.add(*c)
            if c.signal in level:
                level[c.signal] = c.value
            if i + 1 < len(changes) and changes[i + 1].time == c.time:
                continue
            wire = min(level.values())
            if wire != last:
                out.add(c.time, name, wire)
                last = wire
        return out


def bits_lsb(value, count):
    return [value >> i & 1 for i in range(count)]


def bits_msb(value, count):
    return [value >> i & 1 for i in reversed(range(count))]


def from_lsb(bits):
    return sum(b << i for i, b in enumerate(bits))


def from_msb(bits):
    return from_lsb(bits[::-1])


def straight_line(points):
    """The line through (n, time) with the least squares, for the places on an even clock: (time of n = 0, time of one step)."""
    count = len(points)
    middle, mean = sum(n for n, _ in points) / count, sum(t for _, t in points) / count
    step = sum((n - middle) * (t - mean) for n, t in points) / sum((n - middle) ** 2 for n, _ in points)
    return mean - middle * step, step
