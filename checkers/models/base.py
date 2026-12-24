"""The interface of every device model.

    drives = model.step(time_ns, pins_in)

pins_in maps pin names to their levels now, drives maps pin names to 0, 1 or None (released). Call it with times that
never go back: on every pin change, and whenever model.next_time is reached (None means nothing is planned). Calling it on a
fixed grid instead also works, the model is then late by up to one grid step.
"""


class Wait:
    """What a process of a model waits for: a time, a condition on the pins, or whichever is first."""

    def __init__(self, until=None, when=None):
        self.until, self.when = until, when


class Model:
    """Subclasses list their pins, start processes with `spawn` and may override `on_change`.

    A process is a generator that yields Wait objects. `self.now` is the time and `self.pins` are the levels in both places.
    """
    inputs = ()         # pins the model reads
    outputs = {}        # pins the model drives, with the level at the start

    def __init__(self, pins=None):
        """`pins` renames pins: {the name used by the model: the name used outside}."""
        self._names = {p: (pins or {}).get(p, p) for p in (*self.inputs, *self.outputs)}
        self.now = 0.0
        self.pins = None
        self.drives = dict(self.outputs)
        self._processes = []
        self._planned = []      # (time, order, function)
        self._order = 0

    # for subclasses

    def spawn(self, process):
        self._processes.append([process, None])

    def at(self, time, action):
        """Call `action` at `time`."""
        self._order += 1
        self._planned.append((time, self._order, action))
        self._planned.sort()

    def drive(self, pin, level, delay=0.0):
        if delay:
            self.at(self.now + delay, lambda: self.drives.__setitem__(pin, level))
        else:
            self.drives[pin] = level

    def on_change(self, old, new):
        """Some input changed. `old` and `new` map pins to levels."""

    # for the simulator

    @property
    def next_time(self):
        times = [wait.until for _, wait in self._processes if wait and wait.until is not None]
        times += [self._planned[0][0]] if self._planned else []
        return min(times, default=None)

    def step(self, time_ns, pins_in):
        asked = time_ns
        new = {p: pins_in[self._names[p]] for p in self.inputs}
        while self._planned and self._planned[0][0] <= asked:
            self.now, _, action = self._planned.pop(0)
            action()
        self.now = asked
        old, self.pins = self.pins, new
        if old is not None and old != new:
            self.on_change(old, new)
        moved = True
        while moved:
            moved = False
            for entry in list(self._processes):
                process, wait = entry
                if wait is not None:
                    due = wait.until is not None and wait.until <= asked
                    if not due and not (wait.when is not None and wait.when(new)):
                        continue
                try:
                    entry[1] = next(process)
                except StopIteration:
                    self._processes.remove(entry)
                moved = True
        return {self._names[p]: level for p, level in self.drives.items()}
