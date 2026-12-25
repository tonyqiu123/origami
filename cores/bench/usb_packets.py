"""The host's side of own/usb_receiver.v: bytes of the link in, USB packets out.

    receiver = UsbPackets()
    for byte in link:
        packet = receiver.take(byte)
        if packet:
            print(packet.name, packet.data if packet.good else packet.error)

An example to copy. It needs nothing but Python, and nothing here has to be fast: the chip did all that has to happen at the speed of
the bus. Clause numbers are those of the Universal Serial Bus Specification, revision 2.0.
"""
from typing import NamedTuple, Optional

# Table 8-1, the packets that a low-speed device can meet
TOKENS = {0b0001: "OUT", 0b1001: "IN", 0b1101: "SETUP"}
DATA = {0b0011: "DATA0", 0b1011: "DATA1"}
HANDSHAKES = {0b0010: "ACK", 0b1010: "NAK", 0b1110: "STALL"}
MOST_DATA = 8               # bytes in a low-speed data packet, 5.5.3 and 5.7.3


class Packet(NamedTuple):
    name: str               # "" if the PID cannot be read
    address: Optional[int]  # of a token
    endpoint: Optional[int]
    data: Optional[bytes]   # of a data packet
    error: str              # "" for a good packet. A receiver ignores all others, 8.7.1

    @property
    def good(self):
        return not self.error


def number(bits):
    """Everything but the check sums is sent lowest bit first. 8.1"""
    return sum(bit << n for n, bit in enumerate(bits))


def check_sum(bits, polynomial, width):
    """What is left in the shift register of 8.3.5 after these bits. It starts with all ones, and the check sum of the packet goes in
    too, so for a good packet the result is always the same number."""
    rest = (1 << width) - 1
    for bit in bits:
        feedback = rest >> width - 1 ^ bit
        rest = rest << 1 & (1 << width) - 1
        if feedback:
            rest ^= polynomial
    return rest


def read_packet(bits):
    """The packet that these bits are. They begin with the PID and end with the last bit before SE0. None stands for a packet with
    seven 1s in a row."""
    def bad(error, name=""):
        return Packet(name, None, None, None, error)

    if bits is None:
        return bad("seven 1s in a row")
    if len(bits) % 8 == 1 and bits[-1] == 1:
        bits = bits[:-1]            # a hub has stretched the last bit, and it was seen twice. The packet is good. 7.1.9.1
    if len(bits) % 8 or not bits:
        return bad(f"{len(bits)} bits are no whole bytes")
    pid = number(bits[:4])
    if pid ^ number(bits[4:8]) != 0b1111:
        return bad("the two halves of the PID do not agree")        # 8.3.1
    rest = bits[8:]
    if pid in HANDSHAKES:
        return Packet(HANDSHAKES[pid], None, None, None, "" if not rest else "a handshake has one byte")            # 8.4.5
    if pid in TOKENS:
        if len(rest) != 16:
            return bad("a token has three bytes", TOKENS[pid])                                                      # 8.4.1
        right = check_sum(rest, 0b00101, 5) == 0b01100                                                              # 8.3.5.1
        return Packet(TOKENS[pid], number(rest[:7]), number(rest[7:11]), None, "" if right else "wrong CRC5")
    if pid in DATA:
        data = bytes(number(rest[n:n + 8]) for n in range(0, len(rest) - 16, 8))
        if len(rest) < 16 or len(data) > MOST_DATA:
            return bad(f"a data packet with {len(bits) // 8} bytes", DATA[pid])                                     # 8.4.4
        right = check_sum(rest, 0b1000000000000101, 16) == 0b1000000000001101                                       # 8.3.5.2
        return Packet(DATA[pid], None, None, data, "" if right else "wrong CRC16")
    return bad(f"PID {pid:04b} is not used at low speed")


class UsbPackets:
    """Collects the bytes of the link until a packet is whole."""

    def __init__(self):
        self.bits = []

    def take(self, byte):
        """Give it each byte in turn. Returns a Packet when one has ended, else None."""
        if byte < 0x80:
            self.bits += [byte >> n & 1 for n in range(7)]          # seven more bits, the first one lowest
            return None
        bits, self.bits = self.bits, []
        if byte == 0x80:
            return read_packet(None)
        mark = (byte & -byte).bit_length() - 1                      # the lowest 1. Above it are the bits that were left over
        return read_packet(bits + [byte >> n & 1 for n in range(mark + 1, 7)])
