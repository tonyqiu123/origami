"""cores/bench/can_frames.py, the host's side of own/can_node.v. Frames to bytes and back, broken frames, and the counts of clause 8."""
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "bench"), str(Path(__file__).resolve().parents[2])]

from can_frames import CanHost, frame_bytes                     # noqa: E402
from checkers.models.can import CanMessage                      # noqa: E402

GOOD, MINE, LOST = 4, 8, 16


def from_sheet(bits, end):
    """What the sheet sends for these bits and this last byte, by the comment at the top of own/can_node.v."""
    return [int("".join(str(b) for b in reversed(bits[n:n + 7])) + "1", 2) for n in range(0, len(bits) // 7 * 7, 7)] + [end]


def take_all(values, host=None):
    host = host or CanHost()
    return [frame for frame in map(host.take, values) if frame]


def test_a_frame_by_hand():
    # Identifier 0x123 is 00100100011, then RTR, IDE and r0 are 0, the length 1 is 0001, the byte 0x80 is 10000000.
    # In sevens, the first bit lowest:  0010010  0011000  0001100  00000
    assert list(frame_bytes(0x123, b"\x80")) == [0b0_0100100, 0b0_0001100, 0b0_0011000, 0b1_0000000]
    values = [0b0100100_1, 0b0001100_1, 0b0011000_1, 0b0100000_1, 0b000_001_00]         # the fourth byte ends with two bits of the check sum
    assert take_all(values) == [(0x123, False, False, 1, b"\x80", True, False, False, "")]


MESSAGES = [
    dict(id=0x7EF), dict(id=0, data=bytes(8)), dict(id=0x555, data=b"\xaa\x55\xff"), dict(id=0x100, remote=True, dlc=0),
    dict(id=0x100, remote=True, dlc=8), dict(id=0x1BFFFFFF, extended=True, data=b"\xff" * 8), dict(id=1, extended=True),
    dict(id=0x0ABCDEF1, extended=True, remote=True, dlc=5),
]


@pytest.mark.parametrize("message", MESSAGES)
def test_there_and_back(message):
    """The model in checkers/models/can.py has its own code for the bits. It counts the start bit too."""
    want = CanMessage(**{"data": b"", **message})
    bits = [byte >> n & 1 for byte in frame_bytes(**message) for n in range(7)]
    last = frame_bytes(**message)
    assert all(byte < 128 for byte in last[:-1]) and last[-1] >= 128
    body = want.bits()[1:-15]
    assert bits[:len(body)] == body and not any(bits[len(body):]) and len(bits) - len(body) < 7
    frame, = take_all(from_sheet(want.bits()[1:], GOOD | MINE))
    dlc = message.get("dlc", len(message.get("data", b"")))
    assert frame == (want.id, want.extended, want.remote, dlc, want.data, True, True, False, "")


def test_lengths_above_eight_have_eight_bytes():
    for dlc in range(9, 16):
        bits = CanMessage(0x321, bytes(range(8)), False, False, dlc).bits()[1:]
        assert take_all(from_sheet(bits, GOOD))[0][3:5] == (dlc, bytes(range(8)))


@pytest.mark.parametrize("message", [
    dict(id=0x800), dict(id=-1), dict(id=1 << 29, extended=True), dict(id=0x7F0), dict(id=0x1FC00000, extended=True), dict(id=1, data=bytes(9)),
    dict(id=1, remote=True, data=b"\x01"), dict(id=1, remote=True, dlc=9), dict(id=1, data=b"\x01", dlc=2)])
def test_what_no_node_may_send(message):
    with pytest.raises(ValueError):
        frame_bytes(**message)


@pytest.mark.parametrize("code, text", [(1, "bit"), (2, "stuff"), (3, "form"), (4, "check sum"), (5, "acknowledged"), (6, "slow")])
def test_broken_frames(code, text):
    bits = CanMessage(0x123, b"\x01\x02").bits()[1:]
    for count in range(0, len(bits), 7):
        host = CanHost()
        frame, = take_all(from_sheet(bits[:count], code << 5), host)
        assert text in frame.error and not frame.good
        assert (frame.id is None) == (count < 18) and (frame.data is None) == (count < 18 + 16)
        assert take_all(from_sheet(bits, GOOD), host)[0][:5] == (0x123, False, False, 2, b"\x01\x02")


def test_a_lost_frame_shows_the_winner():
    frame, = take_all(from_sheet(CanMessage(0x10, b"\x07").bits()[1:], LOST | GOOD))
    assert frame.lost and frame.good and not frame.mine and (frame.id, frame.data) == (0x10, b"\x07")


def ends(*values):
    host = CanHost()
    seen = []
    for value in values:
        host.take(value)
        seen.append((host.transmit_errors, host.receive_errors, host.stop))
    return seen


def test_counts_of_a_sender():
    bad, good = 5 << 5 | MINE, GOOD | MINE
    assert ends(good, bad, good, good) == [(0, 0, False), (8, 0, False), (7, 0, False), (6, 0, False)]
    assert [stop for _, _, stop in ends(*[bad] * 16)] == [False] * 15 + [True]
    assert ends(*[bad] * 15, good, bad)[-1] == (127, 0, False)


def test_counts_of_a_receiver():
    bad = 2 << 5
    assert ends(GOOD, bad, GOOD, bad | LOST) == [(0, 0, False), (0, 9, False), (0, 8, False), (0, 17, False)]
    assert [stop for _, _, stop in ends(*[bad] * 15)] == [False] * 14 + [True]
    assert ends(*[bad] * 20, GOOD)[-1] == (0, 127, False)


def test_a_broken_receiver_is_stopped_soon():
    """Every frame of the others looks broken to it. It has to go after 15 of them."""
    host, seen = CanHost(), 0
    while not host.stop:
        host.take((seen % 4 + 1) << 5)
        seen += 1
    assert seen == 15
