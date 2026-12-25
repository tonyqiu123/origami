"""cores/bench/usb_packets.py, the host's side of own/usb_receiver.v. Bytes in, packets out, and a bad packet for every error."""
import random
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "bench"), str(Path(__file__).resolve().parents[2])]

from checkers.models.usb import packet_bits         # noqa: E402
from checkers.trace import bits_lsb                 # noqa: E402
from usb_packets import UsbPackets, read_packet     # noqa: E402


def link_bytes(bits):
    """What the receiver sends for these bits, by the comment at the top of own/usb_receiver.v."""
    if bits is None:
        return [0x80]
    whole = len(bits) // 7 * 7
    left = bits[whole:]
    out = ["0" + "".join(str(b) for b in reversed(bits[n:n + 7])) for n in range(0, whole, 7)]
    out.append("1" + "".join(str(b) for b in reversed(left)) + "1" + "0" * (6 - len(left)))
    return [int(text, 2) for text in out]


def take_all(values):
    host = UsbPackets()
    return [packet for packet in map(host.take, values) if packet]


# An ACK is 01001011 on the wire: seven bits, lowest first, then the one that is left over, the mark and five 0s.
def test_an_ack_by_hand():
    assert take_all([0b0_1010010, 0b1_1_1_00000]) == [("ACK", None, None, None, "")]


def test_the_bytes_of_the_text():
    assert link_bytes([1, 0, 1]) == [0b1_101_1_000]
    assert link_bytes([]) == [0b1_1_000000]
    assert link_bytes([0] * 7) == [0, 0b1_1_000000]


@pytest.mark.parametrize("args, want", [
    (("OUT", 5, 1), ("OUT", 5, 1, None, "")),
    (("IN", 0x7F, 15), ("IN", 0x7F, 15, None, "")),
    (("SETUP", 0, 0), ("SETUP", 0, 0, None, "")),
    (("DATA0", 0, 0, b"\x80\x06\x00\x01\x00\x00\x12\x00"), ("DATA0", None, None, b"\x80\x06\x00\x01\x00\x00\x12\x00", "")),
    (("DATA1", 0, 0, b""), ("DATA1", None, None, b"", "")),
    (("ACK",), ("ACK", None, None, None, "")),
    (("NAK",), ("NAK", None, None, None, "")),
    (("STALL",), ("STALL", None, None, None, "")),
])
def test_good_packets(args, want):
    bits = packet_bits(*args)
    assert take_all(link_bytes(bits)) == [want]
    assert take_all(link_bytes(bits + [1])) == [want]       # a hub stretched the last bit, 7.1.9.1
    assert take_all(link_bytes(bits))[0].good


def flipped(bits, *places):
    return [bit ^ (n in places) for n, bit in enumerate(bits)]


TOKEN, REPORT = packet_bits("IN", 5, 1), packet_bits("DATA1", 0, 0, b"\x01\x02\x03")


@pytest.mark.parametrize("bits, error", [
    (None, "seven 1s in a row"),
    ([], "0 bits are no whole bytes"),
    ([1], "0 bits are no whole bytes"),
    (TOKEN[:20], "20 bits are no whole bytes"),
    (TOKEN + [1, 1], "26 bits are no whole bytes"),
    (TOKEN + [0], "25 bits are no whole bytes"),            # a stretched bit has no change of level, so it is a 1
    (flipped(TOKEN, 0), "the two halves of the PID do not agree"),
    (packet_bits("ACK") + [0] * 8, "a handshake has one byte"),
    (TOKEN[:16], "a token has three bytes"),
    (TOKEN + [0] * 8, "a token has three bytes"),
    (flipped(TOKEN, 10), "wrong CRC5"),
    (flipped(TOKEN, 23), "wrong CRC5"),
    (REPORT[:16], "a data packet with 2 bytes"),
    (packet_bits("DATA0", 0, 0, bytes(9)), "a data packet with 12 bytes"),
    (flipped(REPORT, 12), "wrong CRC16"),
    (flipped(REPORT, 47), "wrong CRC16"),
    (bits_lsb(0b0011_1100, 8), "PID 1100 is not used at low speed"),        # PRE
])
def test_bad_packets(bits, error):
    packet, = take_all(link_bytes(bits))
    assert packet.error == error and not packet.good


def test_a_bad_packet_leaves_the_next_one_alone():
    good = ("IN", 5, 1, None, "")
    for bits in (None, TOKEN[:20], flipped(TOKEN, 3), TOKEN + [1] * 6):
        assert take_all(link_bytes(bits) + link_bytes(TOKEN))[1:] == [good]


def test_a_packet_comes_with_its_last_byte():
    host = UsbPackets()
    *first, last = link_bytes(REPORT)
    assert [host.take(byte) for byte in first] == [None] * len(first)
    assert host.take(last).data == b"\x01\x02\x03"


def test_it_agrees_with_the_checker():
    """checkers/usb.py has no code in common with it."""
    from checkers.usb import _fields
    chance, good = random.Random(4), 0
    for _ in range(4000):
        name = chance.choice(["OUT", "IN", "SETUP", "DATA0", "DATA1", "ACK", "NAK", "STALL"])
        bits = packet_bits(name, chance.randrange(128), chance.randrange(16), chance.randbytes(chance.randrange(10)))
        if chance.randrange(2):
            bits = flipped(bits, *(chance.randrange(len(bits)) for _ in range(chance.randrange(1, 4))))
        bits = bits[:len(bits) - 8 * (chance.randrange(4) == 0)]
        mine, theirs = read_packet(bits), _fields(bits, lambda *_: False)
        assert mine.good == bool(theirs[4]), (bits, mine, theirs)
        assert not mine.good or mine[:4] == theirs[:4]
        good += mine.good
    assert 1000 < good < 3000
