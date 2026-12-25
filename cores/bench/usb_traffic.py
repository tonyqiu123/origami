"""Low-speed USB traffic for the bench of a receiver. It needs no simulator.

Two things are kept apart here: `Bus` makes the signal, as a trace of dp and dm in ns with nothing in it about a clock, and
`recovered_clock` makes from such a trace the clock that a receiver would get out of it.

Source: Universal Serial Bus Specification, revision 2.0. Clause numbers are from it.
"""
import random
from typing import NamedTuple

from checkers import usb
from checkers.bench import Bench
from checkers.models import UsbDevice, UsbHost
from checkers.models.usb import LEVELS, OTHER, packet_bits, stuff
from checkers.trace import Trace, bits_lsb, from_lsb

BIT = usb.BIT
SYNC = [0] * 7 + [1]
TYPES = {0b01: "token", 0b11: "data", 0b10: "handshake", 0b00: "special"}       # the two low bits of a PID, table 8-1


class Sent(NamedTuple):
    """What a receiver has to say about one packet. Bits are None for a packet with seven 1s in a row."""
    what: str
    bits: list          # as the recovered clock of this file sees them, without SYNC and stuffed bits
    fine: list          # all the lists of bits that a receiver may see
    ok: bool            # whether a host may use the packet
    start: float        # ns, the first K
    pid: float          # the end of SYNC
    se0: float
    end: float          # SE0 to J


class Bus:
    """Writes the levels of D+ and D- one after the other. `sent` holds what a receiver should find."""

    def __init__(self, seed=1):
        self.trace, self.sent, self.time, self.state = Trace(), [], 0.0, None
        self.random = random.Random(seed)
        self.idle(10)

    def _put(self, state):
        if state != self.state:
            self.state = state
            for pin, level in zip(("dp", "dm"), LEVELS[state]):
                self.trace.add(self.time, pin, level)

    def hold(self, state, ns):
        self._put(state)
        self.time += ns
        self.trace.end = self.time

    def idle(self, bits=2.0):
        """The shortest gap between two packets is two bit times of J. 7.1.18.1"""
        self.hold("J", bits * BIT)

    def packet(self, bits, ok=True, what="", wire=None, late=0.0, se0=2 * BIT, gap=2.0, rate=0.0, jitter=0.0):
        """One packet and the J after it. `wire` changes the bits after stuffing, `late` is how many ns the SE0 comes late,
        `rate` the error of the sender's clock, `jitter` how many ns each edge may be off."""
        line = SYNC + bits
        line = stuff(line)
        if wire:
            line = wire(line)
        bit, start = BIT / (1 + rate), self.time
        state, off = "J", 0.0
        for n, one in enumerate(line):
            if not one:
                state = OTHER[state]
                off = self.random.uniform(-jitter, jitter) if n else 0.0
            self.time = start + n * bit + off
            self._put(state)
        begin = self.time = start + len(line) * bit + late
        self.hold("SE0", se0)
        # A receiver samples in the middle of a bit, and must stand edges that are a quarter of a bit off, 7.1.15.1.
        more = [int(late / BIT + part) for part in (0.5, 0.25, 0.75)]
        seen = [received(line, max(n, 0)) for n in more]
        self.sent.append(Sent(what, seen[0], seen, ok, start, start + 8 * bit, begin, self.time))
        self.idle(gap)

    def send(self, name, address=0, endpoint=0, data=b"", **options):
        detail = f" {address:#x} {endpoint:#x}" if name in usb.TOKENS.values() else f" {bytes(data).hex()}" if name in usb.DATA.values() else ""
        self.packet(packet_bits(name, address, endpoint, bytes(data)), what=name + detail, **options)

    def keep_alive(self, gap=2.0):
        """11.8.4.1: an end of packet and nothing before it."""
        self.hold("SE0", 2 * BIT)
        self.idle(gap)

    def show(self, sent):
        """The levels of one packet in words, with the time of each change."""
        states = usb.bus_states(self.trace, "dp", "dm")
        return " ".join(f"{state}@{start:.0f}" for start, end, state in states if sent.start <= start <= sent.end)


def recovered_clock(trace, start=0.0):
    """Times of the rising edges, one in the middle of each bit: half a bit time after every edge of D-, then one bit time apart until
    D- moves again. SE0 after K has no edge of D-, there the clock just goes on."""
    edges = [t for t, _ in trace.wave("dm").edges(start)] + [trace.end]
    out, due = [], start + BIT / 2
    for edge in edges:
        while due < edge:
            out.append(due)
            due += BIT
        due = edge + BIT / 2
    return out


def received(line, more=0):
    """The bits behind SYNC as a receiver gets them, without the stuffed ones, if it sees the last bit `more` times more. None if there
    are seven 1s in a row, 7.1.9.1."""
    out, ones = [], 0
    for bit in line + [1] * more:
        if ones == 6:
            if bit:
                return None
            ones = 0
            continue
        ones = ones + 1 if bit else 0
        out.append(bit)
    return out[8:]


def unpack(got):
    """Undo the packing of own/usb_receiver.v. `got` is [(clock, byte)]. Returns [(clock of the end, bits or None for a broken packet)]
    and the number of bytes after the last end."""
    out, bits, count = [], [], 0
    for clock, byte in got:
        count += 1
        if byte < 128:
            bits += bits_lsb(byte, 7)
            continue
        rest = bits_lsb(byte & 127, 7)
        if 1 in rest:
            out.append((clock, bits + rest[rest.index(1) + 1:]))
        else:
            out.append((clock, None))
        bits, count = [], 0
    return out, count


def fields(bits):
    """(name, address, endpoint, data, good) of a packet by the checker, which has no code in common with usb_packets.py. One bit more than
    whole bytes is the stretched last bit of 7.1.9.1."""
    if bits is None:
        return "?", None, None, None, False
    if len(bits) % 8 == 1 and bits[-1]:
        bits = bits[:-1]
    return usb._fields(bits, lambda *_: False)


def stuffed(bits):
    """How many bits after the first bit of the PID each stuffed bit stands, counted before stuffing."""
    ones, out = 1, []
    for n, bit in enumerate(bits, 1):
        ones = ones + 1 if bit else 0
        if ones == 6:
            out.append(n)
            ones = 0
    return out


ALL_TOKENS = [(kind, a, e) for kind in usb.TOKENS.values() for a in range(128) for e in range(16)]


def every_kind():
    """Each packet of low speed, data of 0 to 8 bytes, with the shortest gap and with longer ones."""
    bus = Bus()
    for gap in (2.0, 2.5, 3.0, 7.5, 40.0):
        bus.idle(20)
        for name, address, endpoint in (("SETUP", 0, 0), ("IN", 0x15, 0xE), ("OUT", 0x3A, 0xA), ("IN", 0x70, 4), ("SETUP", 0x7F, 0xF), ("OUT", 1, 1)):
            bus.send(name, address, endpoint, gap=gap)
        for size in range(9):
            for name in usb.DATA.values():
                bus.send(name, data=bus.random.randbytes(size), gap=gap)
        for name in usb.HANDSHAKES.values():
            bus.send(name, gap=gap)
    return bus


def stuffed_bits():
    """Stuffed bits in every place that a good packet can have. The 1 of SYNC and at most four 1s of a PID are no six ones, so there
    is none before the PID is over."""
    bus = Bus(2)
    for data in (b"\xff" * 8, b"\x0f", b"\x7f\xff\xfe", b"\xfc\x0f", b"\x00\xff\x00\xff", b"\x3f\x3f\x3f", b"\xff"):
        for name in usb.DATA.values():
            bus.send(name, data=data)
    tokens = [t for t in ALL_TOKENS if stuffed(packet_bits(*t))]
    after_pid = [t for t in tokens if stuffed(packet_bits(*t))[0] in (9, 10, 11)]
    in_sum = [t for t in tokens if any(19 < n < 24 for n in stuffed(packet_bits(*t)))]
    at_end = [t for t in tokens if stuffed(packet_bits(*t))[-1] == 24]
    for group in (after_pid, in_sum, at_end):
        assert group
        for token in bus.random.sample(group, min(60, len(group))):
            bus.send(*token)
    places = set()
    for _ in range(200_000):                                    # data packets until the check sum has had one in each place
        name, data = bus.random.choice(["DATA0", "DATA1"]), bus.random.randbytes(bus.random.randrange(1, 9))
        bits = packet_bits(name, data=data)
        new = {n - len(bits) for n in stuffed(bits) if n > len(bits) - 16} - places
        if new:
            places |= new
            bus.send(name, data=data)
        if len(places) == 16:
            break
    assert places == set(range(-15, 1)), places
    return bus


def random_traffic():
    """What a receiver may meet at the end of a cable: clocks 1.5 % off (7.1.11), edges 75 ns off (table 7-10, TDJR1), SE0 40 ns early to
    100 ns late and 1.25 to 1.5 us long (TLDEOP, TLEOPT)."""
    bus, r = Bus(3), random.Random(3)
    for _ in range(600):
        kind = r.choice(["token", "data", "data", "handshake"])
        options = dict(gap=r.choice([2.0, r.uniform(2, 12)]), rate=r.uniform(-0.015, 0.015), jitter=75.0, late=r.uniform(-40, 100),
                       se0=r.uniform(1250, 1500))
        if kind == "token":
            bus.send(*r.choice(ALL_TOKENS), **options)
        elif kind == "data":
            bus.send(r.choice(["DATA0", "DATA1"]), data=bytes(r.choice([0xFF, 0x00, r.randrange(256)]) for _ in range(r.randrange(9))), **options)
        else:
            bus.send(r.choice(["ACK", "NAK", "STALL"]), **options)
    return bus


def short_and_long_se0():
    """The SE0 of a good end of packet may be as short as 670 ns at a receiver (7.1.13.2.1), and a hub may add 300 ns (table 7-11)."""
    bus = Bus(4)
    for width in (670, 1000, 1250, 1500, 1800, 2000):
        for name, options in (("ACK", {}), ("NAK", {}), ("STALL", {}), ("SETUP", {"address": 5}), ("SETUP", {"address": 6}),
                              ("DATA1", {"data": b"\x12\x01"}), ("DATA1", {"data": b""}), ("DATA0", {"data": b"\xa5\x5a\x01\x80"})):
            bus.send(name, se0=width, **options)
    for n in range(67):                                         # the shortest one, 0 to 330 ns late: at every point of a receiver's clock
        for name in ("ACK", "NAK"):                             # one ends with J, the other with K, where D- has no edge at the SE0
            bus.send(name, se0=670, late=5.0 * n)
    return bus


def full_byte_before_se0():
    """The shortest way from one packet to the next: SE0 of 670 ns (7.1.13.2.1), then two bits of J (7.1.18.1) of a sender whose clock is up to
    1.5 % off (7.1.11). Each packet ends with seven whole bits, so that a full byte and the end come out close together."""
    bus, r = Bus(9), random.Random(9)

    def data(size, fits, level):
        """A data packet of this size whose bits fit and that ends with this level."""
        while True:
            bits = packet_bits(r.choice(["DATA0", "DATA1"]), data=r.randbytes(size))
            line = stuff(SYNC + bits)
            if fits(bits, line[-7:] == [1] * 6 + [0]) and "JK"[line.count(0) % 2] == level:
                return bits

    kinds = [("the last bit is 0", 4, 0, lambda bits, stuffed: not stuffed and not bits[-1]),
             ("the last bit is 1", 4, 0, lambda bits, stuffed: not stuffed and bits[-1]),
             ("with a stuffed bit at the end", 4, 0, lambda bits, stuffed: stuffed),
             # 48 bits, and a hub stretches the last one by 0.77 to 1.25 bits, 7.1.9.1
             ("the last bit is there twice", 3, 510, lambda bits, stuffed: not stuffed and bits[-5:] != [1] * 5),
             ("the last bit is there twice, which makes six 1s", 3, 510, lambda bits, stuffed: not stuffed and bits[-6:] == [0] + [1] * 5)]
    for rate, lates in ((0.0, (0, 80, 160, 320)), (0.015, (0, 80, 160)), (-0.015, (0, 80, 160))):
        for late in lates:
            for level in "JK":
                for what, size, more, fits in kinds:
                    bus.packet(data(size, fits, level), what=f"DATA with {size} bytes, {what}, SE0 {late} ns late, after {level}", late=more + late,
                               se0=670, gap=2 / (1 + rate), rate=rate)
    return bus


def _good_after(bus, n):
    """A good packet after a bad one shows that the receiver has found its way back."""
    bus.send(*[("ACK",), ("IN", 5, 1), ("DATA1", 0, 0, b"\x80\x06\x00\x01")][n % 3])


SAMPLES = [("SETUP", 0x15, 0xE), ("OUT", 0x3A, 0xA), ("IN", 0x70, 4), ("DATA0", 0, 0, b"\x80\x06\x00\x01\x00\x00\x12\x00"), ("DATA1", 0, 0, b""),
           ("DATA1", 0, 0, b"\xff\xff"), ("ACK",), ("NAK",), ("STALL",)]


def one_wrong_bit():
    """Each bit of these packets turned round once: PID, address, endpoint, data, CRC5 and CRC16. A CRC finds every single wrong bit,
    8.3.5, and so do the check bits of the PID, 8.3.1."""
    bus = Bus(5)
    for sample in SAMPLES:
        good = packet_bits(*sample)
        for n in range(len(good)):
            bits = [b ^ (i == n) for i, b in enumerate(good)]
            bus.packet(bits, ok=False, what=f"{sample[0]} with bit {n} wrong")
            _good_after(bus, n)
    return bus


def every_pid():
    """All 256 first bytes, alone and with the rest that fits their type. Table 8-1: the PID is good if the upper half is the inverse of
    the lower. Two wrong bits in SYNC and PID can put a stuffed bit there."""
    bus = Bus(6)
    body = packet_bits("SETUP", 0x15, 0xE)[8:]
    data = packet_bits("DATA0", 0, 0, b"\xc3\x18")[8:]
    for first in range(256):
        pid = bits_lsb(first, 8)
        kind = TYPES[first & 3]
        for rest in ([], data if kind == "data" else body if kind != "handshake" else None):
            if rest is not None:
                bus.packet(pid + rest, ok=fields(pid + rest)[4], what=f"PID byte {first:#04x}{' with a rest' * bool(rest)}")
    return bus


def seven_ones():
    """A stuffed 0 that became a 1. The bits without it are a good packet with the right check sum, only the seventh 1 is wrong."""
    bus = Bus(7)
    packets = [("DATA0", 0, 0, b"\xff" * 8), ("DATA1", 0, 0, b"\x0f"), ("OUT", 7, 0), ("OUT", 0x7F, 0xF), ("DATA0", 0, 0, b"\x00\xfc\x00")]
    packets += [t for t in ALL_TOKENS if stuffed(packet_bits(*t))[-1:] == [24]][:4]             # the seventh 1 is the last bit
    n = 0
    for sample in packets:
        line, ones = stuff(SYNC + packet_bits(*sample)), 0
        for place, bit in enumerate(line):
            if ones == 6:
                bus.packet(packet_bits(*sample), ok=False, what=f"{sample[0]} with seven 1s, the last is bit {place} on the wire",
                           wire=lambda bits, place=place: [b or i == place for i, b in enumerate(bits)])
                _good_after(bus, n)
                n += 1
            ones = ones + 1 if bit and ones < 6 else 0
    return bus


def cut_short():
    """Packets that end too early, after every number of bits. By chance a check sum can still be right there."""
    bus = Bus(8)
    for sample in SAMPLES:
        bits = packet_bits(*sample)
        for n in range(len(bits)):
            bus.packet(bits[:n], ok=fields(bits[:n])[4], what=f"{sample[0]} that ends after {n} bits")
            _good_after(bus, n)
    return bus


def no_packets():
    """Keep-alives (11.8.4.1), resets (7.1.7.5) and a resume (7.1.7.7) between good packets."""
    bus = Bus(9)
    bus.keep_alive()
    bus.send("SETUP", 0x2A, 3)
    bus.keep_alive()
    bus.keep_alive(gap=30)
    bus.send("DATA0", data=b"\x00\x05\x2a\x00\x00\x00\x00\x00")
    for ms in (10, 0.0025, 0.1):
        bus.hold("SE0", ms * 1e6)                               # 10 ms is the shortest reset, 2.5 us the shortest that a device may take for one
        bus.idle(2 if ms < 1 else 20)
        bus.send("IN", 0, 0)
        bus.idle(20)
    bits = packet_bits("DATA1", data=b"\x12\x34\x56")
    bus.packet(bits[:20], ok=False, what="DATA1 cut off by a reset", se0=50e3, gap=30)
    bus.send("ACK")
    bus.idle(3e6 / BIT)                                         # suspended, 7.1.7.6
    bus.hold("K", 1e6)                                          # 20 ms in the standard, shorter here
    bus.keep_alive(gap=20)
    bus.send("DATA1", data=b"\x01\x02")
    bus.send("ACK")
    bus.idle(20)
    return bus


def extra_bit():
    """7.1.9.1 and figure 7-33: hubs may stretch the last bit so far that a receiver sees one more 1. The packet is still good."""
    bus = Bus(10)
    late = 0.6 * BIT
    five = [t for t in ALL_TOKENS if packet_bits(*t)[-6:] == [0, 1, 1, 1, 1, 1]][:3]            # the case of the figure
    six = [t for t in ALL_TOKENS if stuffed(packet_bits(*t))[-1:] == [24]][:3]
    for token in five + six + [("SETUP", 0, 0), ("IN", 5, 1), ("OUT", 3, 2), ("IN", 0x7F, 1)]:
        bus.send(*token, late=late)
        bus.send(*token)
    for name in usb.HANDSHAKES.values():
        bus.send(name, late=late)
        bus.send(name)
    for size in range(9):
        for name in usb.DATA.values():
            bus.send(name, data=bus.random.randbytes(size), late=late, se0=(670, 2 * BIT)[size % 2])
    n = 0
    for sample in SAMPLES:                                      # two bits more are no dribble
        bits = packet_bits(*sample)
        bus.packet(bits, ok=False, what=f"{sample[0]} with two more bits", late=2 * BIT)
        _good_after(bus, n)
        n += 1
    for sample in SAMPLES:                                      # and a wrong bit is still found
        good = packet_bits(*sample)
        for place in range(3, len(good), 5):
            bus.packet([b ^ (i == place) for i, b in enumerate(good)], ok=False, late=late,
                       what=f"{sample[0]} with bit {place} wrong and one bit more")
            _good_after(bus, n)
            n += 1
    return bus


# A device with one interrupt endpoint and invented numbers.
DEVICE = bytes([18, 1, 0x10, 0x01, 0, 0, 0, 8, 0x34, 0x12, 0x78, 0x56, 0x00, 0x01, 0, 0, 0, 1])
TREE = bytes([9, 2, 25, 0, 1, 1, 0, 0xA0, 50, 9, 4, 0, 0, 1, 3, 1, 1, 0, 7, 5, 0x81, 3, 8, 0, 10])


def enumeration():
    """A host model and a device model talk to each other, both with their own timing: reset, descriptors with two NAKs before each
    stage, address, configuration, a report of the interrupt endpoint and a request that is stalled."""
    host = UsbHost(debounce_ns=20e3, reset_ns=200e3, recovery_ns=20e3, address_ns=20e3, answer_bits=2.0)
    device = UsbDevice({(1, 0): DEVICE, (2, 0): TREE}, busy=2, answer_bits=2.0, speed_error=0.01)
    device.reports[1].append(b"\x01\xff\x00\x7f\xff\xff\x03\x00")
    host.enumerate(0x7F)
    host.read(1, tries=3, every_ns=50e3)
    host.read(1)
    host.control(bytes([0x80, 6, 0, 3, 0, 0, 4, 0]))            # a string descriptor that the device does not have
    bench, until = Bench(host, device, pulls={"dp": 0, "dm": 1}), 0
    while not host.idle and until < 50e6:
        until += 1e5
        bench.run(until)
    bus = Bus()
    bus.trace = bench.run(until + 20e3)
    bus.time = bus.trace.end
    statuses = [r.status for r in host.results]
    assert statuses == ["ok", "ok", "NAK", "STALL"], host.results
    report = usb.check(bus.trace, reset_ns=200e3)
    assert report.ok, report.violations[:5]
    for p in report.packets:
        bits = packet_bits(p.name, p.address or 0, p.endpoint or 0, p.data or b"")
        bus.sent.append(Sent(f"{p.name} from the {p.sender}", bits, [bits], True, p.time, p.time + 8 * BIT, p.end - 2 * BIT, p.end))
    return bus


def two_packets():
    """For a receiver that is switched on inside the first one."""
    bus = Bus(11)
    bus.send("DATA0", data=b"\x80\x06\xff\x01\x00\xff\x12\x00")
    bus.send("SETUP", 0x15, 0xE)
    bus.idle(20)
    return bus


def fast_bytes():
    """Data packets of 4 bytes without a stuffed bit and with the shortest gaps, from a sender with a clock 1.5 % fast. Their 56 bits fill the
    last byte of the first kind, and the end byte follows one bit later. No packets have seventeen bytes in a shorter time: the last eight of one
    packet and the nine of the next, 111 bit times. Real traffic has an ACK and a token in between, so this is a little worse than any."""
    bus = Bus(12)
    for n in range(24):
        bits = packet_bits("DATA1", data=b"\x40\x12\x34\x56")
        assert not stuffed(bits)
        bus.packet(bits, what="DATA with 4 bytes", rate=0.015)
    bus.idle(200)
    return bus


def long_transfer():
    """IN tokens, 8 bytes of data for each and an ACK, with the shortest gaps."""
    bus = Bus(13)
    for n in range(12):
        bus.send("IN", 5, 1)
        bus.send(["DATA0", "DATA1"][n % 2], data=bus.random.randbytes(8))
        bus.send("ACK")
    bus.idle(200)
    return bus


GOOD = {"every kind of packet": every_kind, "stuffed bits": stuffed_bits, "random traffic": random_traffic, "short and long SE0": short_and_long_se0, "a full byte before SE0": full_byte_before_se0,
        "enumeration": enumeration}
BAD = {"one wrong bit": one_wrong_bit, "every PID": every_pid, "seven 1s in a row": seven_ones, "packets cut short": cut_short,
       "one more bit before SE0": extra_bit, "keep-alive, reset and resume": no_packets}
