"""Helpers for the tests of the checkers. The waves are built here by hand and not by the device models, so a mistake in
a model cannot hide a mistake in a checker."""
from ..trace import Trace


def line(levels, bit_ns, signal="txd", start_ns=1000.0, tail_bits=4):
    """One wire from a string of bits, for example "0 1000001 0 1", idle at 1 before and after. Blanks are ignored."""
    changes = [(0.0, 1)]
    t = start_ns
    for ch in levels.replace(" ", ""):
        changes.append((t, int(ch)))
        t += bit_ns
    changes.append((t, 1))
    return Trace([(time, signal, v) for time, v in changes], end=t + tail_bits * bit_ns)


def drawing(rows, step_ns, start_ns=0.0):
    """A trace from strings of 0 and 1, one for each signal and one character for each step. Blanks are ignored."""
    rows = {name: text.replace(" ", "") for name, text in rows.items()}
    lengths = {len(text) for text in rows.values()}
    assert len(lengths) == 1, {name: len(text) for name, text in rows.items()}
    return Trace.from_samples([{name: int(text[n]) for name, text in rows.items()} for n in range(lengths.pop())],
                              step_ns, start_ns)


def assert_all_rules_have_a_bad_trace(rules, bad):
    """A rule without a trace that breaks it does not count as checked."""
    assert set(bad) == set(rules)


def assert_rejected(report, rule, also=()):
    """The report has this rule broken, and nothing else that was not expected."""
    assert rule in report.rules, f"{rule} was not reported, got {report.violations}"
    assert report.rules <= {rule, *also}, report.violations
