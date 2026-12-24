"""A tiny event-driven bench that joins device models by pin name and records what happens on the wires."""
from .trace import Trace


class Contention(Exception):
    """Two models drove one wire to different levels."""


class Bench:
    """A wire that nobody drives has the level in `pulls`, 1 if it is not named there. The trace begins at start_ns, the models
    begin quiet_ns later, so every trace shows the wires at rest first."""

    def __init__(self, *models, pulls=None, start_ns=0.0, quiet_ns=1000.0):
        self.models = models
        self.pulls = pulls or {}
        self.now = start_ns
        self.trace = Trace()
        self._drives = [{model._names[p]: v for p, v in model.drives.items()} for model in models]
        self._level = {}
        self._record()
        self.now += quiet_ns

    def _resolve(self):
        wires = {name: set() for drives in self._drives for name in drives}
        for model in self.models:
            for pin in model.inputs:
                wires.setdefault(model._names[pin], set())
        for drives in self._drives:
            for name, level in drives.items():
                if level is not None:
                    wires[name].add(level)
        for name, levels in wires.items():
            if len(levels) > 1:
                raise Contention(f"{name} at {self.now} ns")
        return {name: levels.pop() if levels else self.pulls.get(name, 1) for name, levels in wires.items()}

    def _record(self):
        level = self._resolve()
        for name, value in level.items():
            if self._level.get(name) != value:
                self.trace.add(self.now, name, value)
        self._level = level

    def _settle(self):
        for _ in range(100):
            self._record()
            before = self._drives
            self._drives = [model.step(self.now, dict(self._level)) for model in self.models]
            if self._drives == before:
                return
        raise RuntimeError(f"the wires do not settle at {self.now} ns")

    def run(self, until):
        """Run up to the time `until` (ns), or until nothing is planned any more. Returns the trace so far."""
        self._settle()
        while True:
            planned = [t for t in (m.next_time for m in self.models) if t is not None]
            if not planned or min(planned) > until:
                break
            self.now = max(self.now, min(planned))
            self._settle()
        self.now = max(self.now, until)
        self.trace.end = self.now
        return self.trace
