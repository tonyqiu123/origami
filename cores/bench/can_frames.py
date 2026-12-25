"""The host's side of own/can_node.v: bytes of the link in, CAN frames out, and a frame into bytes for the link.

    host = CanHost()
    link.write(frame_bytes(0x123, b"\\x01\\x02"))
    for byte in link:
        frame = host.take(byte)
        if frame and frame.mine and not frame.good:
            ...                             # send the same bytes again
        if frame and frame.lost:
            ...                             # the same, somebody with a lower identifier was first
        if host.stop:
            ...                             # stop the sheet NOW, see below

An example to copy. It needs nothing but Python. Clause numbers are those of the CAN Specification 2.0, part B, of Robert Bosch GmbH.

**Counting errors.** A CAN node has to notice that it is the one that is broken, and then leave the bus alone. This is clause 8, and the
sheet leaves it to its host. A node whose count reaches 128 must not send dominant error flags any more. The sheet knows no other kind, so
from then on it has to be stopped. Whoever leaves this out has a node that can destroy every frame of everybody else.
Look at `stop` after every byte, and stop the sheet before you do anything else. Clause 8, rule 12 lets a node come back after 128 times eleven
recessive bits, with both counts at 0. A host that cannot see the bus waits for 128 of the longest frames, which is 20480 bits
(BITS_UNTIL_BACK), then takes a new CanHost and starts the sheet again.
"""
from typing import NamedTuple, Optional

ERRORS = {1: "bit error", 2: "stuff error", 3: "form error", 4: "wrong check sum", 5: "nobody acknowledged it", 6: "the host was too slow"}
PASSIVE = 128                   # 8, rule 9
BITS_UNTIL_BACK = 128 * 160     # 160: 118 bits with 8 bytes and a long identifier, 29 stuffed ones, 10 for the end and 3 for the pause


class Frame(NamedTuple):
    id: Optional[int]           # None if the frame broke before its length was known, the next fields too
    extended: Optional[bool]    # an identifier of 29 bits instead of 11
    remote: Optional[bool]      # asks for data and has none
    dlc: Optional[int]          # the length as it was sent. 9 to 15 means 8 bytes
    data: Optional[bytes]       # None too if the frame broke inside them
    good: bool
    mine: bool                  # this node sent it
    lost: bool                  # this node wanted to send too, and has to try again
    error: str                  # "" for a good frame


def bits_msb(value, count):
    return [value >> n & 1 for n in reversed(range(count))]


def number(bits):
    return sum(bit << n for n, bit in enumerate(reversed(bits)))


def frame_bits(id, data=b"", extended=False, remote=False, dlc=None):
    """The bits between the start bit and the check sum. 3.2.1. A remote frame has no data, and `dlc` is the length that it asks for."""
    dlc = len(data) if dlc is None else dlc
    if not 0 <= id < 1 << (29 if extended else 11):
        raise ValueError("an identifier has 11 bits, an extended one 29")
    if id >> (22 if extended else 4) == 127:
        raise ValueError("the seven highest bits of an identifier must not all be 1")
    if dlc > 8 or len(data) != (0 if remote else dlc):
        raise ValueError("a frame has 0 to 8 bytes, a remote one none")
    if extended:
        head = bits_msb(id >> 18, 11) + [1, 1] + bits_msb(id & 0x3FFFF, 18) + [int(remote), 0, 0]
    else:
        head = bits_msb(id, 11) + [int(remote), 0, 0]
    return head + bits_msb(dlc, 4) + [bit for byte in data for bit in bits_msb(byte, 8)]


def frame_bytes(*frame, **options):
    """What the host sends for a frame: seven bits in each byte, the first one lowest, and a 1 on top of the last byte."""
    bits = frame_bits(*frame, **options)
    parts = [bits[n:n + 7] for n in range(0, len(bits), 7)]
    out = [sum(bit << n for n, bit in enumerate(part)) for part in parts]
    out[-1] |= 0x80
    return bytes(out)


def read_bits(bits):
    """(id, extended, remote, dlc, data) of the bits behind the start bit. None for what is not there."""
    extended = len(bits) > 12 and bits[12] == 1
    head = 38 if extended else 18
    if len(bits) < head:
        return None, None, None, None, None
    if extended:
        id, remote = number(bits[:11] + bits[13:31]), bool(bits[31])
    else:
        id, remote = number(bits[:11]), bool(bits[11])
    dlc = number(bits[head - 4:head])
    size = 0 if remote else min(dlc, 8)
    body = bits[head:head + 8 * size]           # what comes after it is a part of the check sum
    data = bytes(number(body[n:n + 8]) for n in range(0, 8 * size, 8)) if len(body) == 8 * size else None
    return id, extended, remote, dlc, data


class CanHost:
    """Collects the bytes of the link until a frame is over, and counts errors for this node."""

    def __init__(self):
        self.bits = []
        self.transmit_errors = self.receive_errors = 0

    @property
    def stop(self):
        """Whether the sheet has to be stopped now."""
        return max(self.transmit_errors, self.receive_errors) >= PASSIVE

    def take(self, byte):
        """Give it each byte in turn. Returns a Frame when one is over, else None."""
        if byte & 1:
            self.bits += [byte >> n & 1 for n in range(1, 8)]           # seven more bits, the first one lowest
            return None
        bits, self.bits = self.bits, []
        code, lost, mine, good = byte >> 5, bool(byte & 16), bool(byte & 8), bool(byte & 4)
        self._count(good, mine)
        return Frame(*read_bits(bits), good, mine, lost, "" if good else ERRORS.get(code, "unknown"))

    def _count(self, good, mine):
        """Clause 8. Two rules need more than the sheet tells, and both are taken on the safe side, so the count is never too low:
        rule 2 adds 8 to the 1 of a receiver if its flag was the first one on the bus, and rule 3 leaves out some stuff errors of a sender."""
        if mine:
            self.transmit_errors = max(self.transmit_errors - 1, 0) if good else self.transmit_errors + 8       # rules 7 and 3
        elif good:
            self.receive_errors = max(min(self.receive_errors, 128) - 1, 0)                                     # rule 8
        else:
            self.receive_errors += 9                                                                            # rules 1 and 2
