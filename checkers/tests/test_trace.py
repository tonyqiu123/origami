import pytest

from ..trace import Trace, bits_lsb, bits_msb, from_lsb, from_msb


def test_samples_become_changes():
    trace = Trace.from_samples([{"a": 0, "b": 1}, {"a": 0, "b": 0}, {"a": 1, "b": 0}], 10, 5)
    assert trace.changes == [(5, "a", 0), (5, "b", 1), (15, "b", 0), (25, "a", 1)]
    assert trace.end == 35


def test_order_and_values_are_checked():
    trace = Trace([(10, "a", 0)])
    with pytest.raises(ValueError):
        trace.add(9, "a", 1)
    with pytest.raises(ValueError):
        trace.add(11, "a", 2)
    with pytest.raises(KeyError):
        trace.wave("b")


def test_wave_lookup():
    wave = Trace([(0, "a", 1), (10, "a", 0), (12, "a", 0), (20, "a", 1)], 50).wave("a")
    assert [wave.at(t) for t in (0, 9, 10, 19, 20, 99)] == [1, 1, 0, 0, 1, 1]
    assert (wave.before(10), wave.before(10.1), wave.before(0)) == (1, 0, 1)
    assert list(wave.edges()) == [(10, 0), (20, 1)]
    assert list(wave.edges(10, 20)) == [(20, 1)]
    assert (wave.next_edge(0, 1), wave.next_edge(20), wave.last_edge(20), wave.last_edge(19, 0)) == (20, None, 20, 10)


def test_two_changes_at_one_time_leave_the_last():
    assert list(Trace([(0, "a", 0), (5, "a", 1), (5, "a", 0), (9, "a", 1)]).wave("a").edges()) == [(9, 1)]


def test_wired_and():
    trace = Trace([(0, "x", 1), (0, "y", 1), (10, "x", 0), (20, "y", 0), (30, "x", 1), (40, "y", 1)])
    assert list(trace.wired_and(["x", "y"], "bus").wave("bus").edges()) == [(10, 0), (40, 1)]


def test_wired_and_does_not_glitch_when_the_driver_changes():
    trace = Trace([(0, "x", 0), (0, "y", 1), (10, "x", 1), (10, "y", 0), (20, "y", 1)])
    assert list(trace.wired_and(["x", "y"], "bus").wave("bus").edges()) == [(20, 1)]


def test_bit_order():
    assert bits_lsb(0b00010011, 8) == [1, 1, 0, 0, 1, 0, 0, 0]
    assert bits_msb(0b00010011, 8) == [0, 0, 0, 1, 0, 0, 1, 1]
    assert from_lsb([1, 1, 0]) == 3 and from_msb([1, 1, 0]) == 6
