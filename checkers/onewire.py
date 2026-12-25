"""1-Wire at standard speed: decoder and checker for the one wire between a master and its slaves.

Source: Dallas Semiconductor, DS18B20 Programmable Resolution 1-Wire Digital Thermometer, data sheet of 27 pages. The parts that hold
for every 1-Wire device are ROM Functions, I/O Signaling, Read/Write Time Slots and the AC table. The function commands are those
of the DS18B20, give your own table for other devices.

Only the level of the wire is known. Who pulls it low follows from the commands: after each of them it is fixed which time slots
are written by the master and which are read.
"""
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_lsb

US = 1000.0
RESET = 480 * US            # tRSTL and tRSTH
PRESENCE_DELAY = (15 * US, 60 * US)     # tPDHIGH
PRESENCE_LOW = (60 * US, 240 * US)      # tPDLOW
LOW_1 = (1 * US, 15 * US)   # tLOW1
LOW_0 = (60 * US, 120 * US) # tLOW0
VALID = 15 * US             # tRDV
SLOT = 60 * US              # tSLOT
RECOVERY = 1 * US           # tREC

RULES = {
    "ow.idle": "The wire is high at the start. Hardware configuration, the idle state is high",
    "ow.order": "Every access starts with a reset pulse. I/O Signaling, initialization sequence",
    "ow.low": "A low time is a time slot (up to 120 us) or a reset pulse (from 480 us). AC table, tLOW0 and tRSTL",
    "ow.presence_delay": "A slave waits 15 to 60 us after the reset pulse. I/O Signaling, tPDHIGH",
    "ow.presence_low": "The presence pulse is low for 60 to 240 us. I/O Signaling, tPDLOW",
    "ow.absent": "The master goes on only after a presence pulse. Transaction sequence, initialization",
    "ow.reset_high": "The master waits 480 us after the reset pulse. AC table, tRSTH",
    "ow.start": "A time slot starts with at least 1 us low. Read Time Slots, tLOW1",
    "ow.write": "A written 1 is low for 1 to 15 us, a written 0 for 60 to 120 us. Write Time Slots, tLOW1 and tLOW0",
    "ow.slot": "A time slot takes at least 60 us and is followed by 1 us of recovery. Read/Write Time Slots, tSLOT",
    "ow.recovery": "The wire is high for at least 1 us between time slots. Read/Write Time Slots, tREC",
    "ow.command": "The first byte is a ROM command, the byte after it a command of the device. ROM Functions, table 4",
    "ow.whole": "No reset inside a command, a ROM code or data that is written. ROM Functions, table 4 note 3",
    "ow.rom_crc": "The last byte of a ROM code is the CRC of the seven before. CRC Generation",
    "ow.data_crc": "The ninth byte of the scratchpad is the CRC of the eight before. CRC Generation",
    "ow.cut": "The trace does not end inside a pulse, a command or written data.",
}

# Function commands: code -> (name, bytes written by the master, bytes read, the last one read is a CRC). None: as many as it likes.
DS18B20 = {
    0x44: ("Convert T", 0, None, False),
    0xBE: ("Read Scratchpad", 0, 9, True),
    0x4E: ("Write Scratchpad", 3, 0, False),
    0x48: ("Copy Scratchpad", 0, None, False),
    0xB8: ("Recall E2", 0, None, False),
    0xB4: ("Read Power Supply", 0, None, False),
}


def _span(start, end):
    """The time between two edges, without the rounding error of the subtraction: the shortest legal times are used exactly."""
    return round(end - start, 3)


@dataclass
class Access:
    """All that happens between two reset pulses."""
    time: float
    present: bool = False
    rom_command: int = None
    rom: bytes = None           # the ROM code that was read, matched or found, None for Skip ROM
    command: int = None
    written: bytes = b""
    read: bytes = b""           # whole bytes only
    bits: list = field(default_factory=list)        # all bits that were read after the command


@dataclass
class OneWireReport(Report):
    accesses: list = field(default_factory=list)


class _Slot(NamedTuple):
    write: bool             # who gives the bit
    whole: bool             # a reset is allowed before this slot


def crc8(data):
    """X8 + X5 + X4 + 1, low bit first, start value 0. CRC Generation"""
    value = 0
    for byte in data:
        for i in range(8):
            feed = (value ^ byte >> i) & 1
            value = value >> 1 ^ (0x8C if feed else 0)
    return value


def _written(count, first=False):
    bits = []
    for n in range(8 * count):
        bits.append((yield _Slot(True, first and n == 0)))
    return bytes(from_lsb(bits[i:i + 8]) for i in range(0, len(bits), 8))


def _session(out, access, functions):
    """The bits of one access as a generator: yields what the next slot is and gets its bit."""
    def rom_check(rom):
        access.rom = rom
        if crc8(rom[:7]) != rom[7]:
            out.flag(access.time, "ow.rom_crc", f"ROM code {rom.hex()} has CRC {rom[7]:02x}, need {crc8(rom[:7]):02x}")

    code = (yield from _written(1, first=True))[0]
    access.rom_command = code
    if code == 0x33:
        bits = []
        for _ in range(64):
            bits.append((yield _Slot(False, True)))
        rom_check(from_lsb(bits).to_bytes(8, "little"))
    elif code == 0x55:
        rom_check((yield from _written(8)))
    elif code in (0xF0, 0xEC):
        bits = []
        for _ in range(64):
            pair = (yield _Slot(False, True)), (yield _Slot(False, True))
            bits.append((yield _Slot(True, pair == (1, 1))))        # 11: there is no slave left
            if pair == (1, 1) or pair[0] != pair[1] and bits[-1] != pair[0]:
                access.rom = None                                   # nobody is selected any more
                while True:
                    yield _Slot(False, True)
        rom_check(from_lsb(bits).to_bytes(8, "little"))
    elif code != 0xCC:
        out.flag(access.time, "ow.command", f"{code:02x} is not a ROM command")
        while True:
            yield _Slot(False, True)

    code = (yield from _written(1, first=True))[0]
    access.command = code
    if code not in functions:
        out.flag(access.time, "ow.command", f"{code:02x} is not a command of the device")
        while True:
            yield _Slot(False, True)
    name, writes, reads, with_crc = functions[code]
    access.written = yield from _written(writes)
    while True:
        access.bits.append((yield _Slot(False, True)))
        if len(access.bits) % 8 == 0:
            access.read += bytes([from_lsb(access.bits[-8:])])
            if with_crc and len(access.read) == reads and crc8(access.read[:-1]) != access.read[-1]:
                out.flag(access.time, "ow.data_crc",
                         f"{name}: CRC {access.read[-1]:02x}, need {crc8(access.read[:-1]):02x}")


def check(trace, dq="dq", functions=None, multidrop=False):
    """multidrop=True allows a longer presence pulse, made by the overlapping pulses of several slaves."""
    out = OneWireReport()
    wave = trace.wave(dq)
    if wave.values[0] == 0:
        out.flag(wave.times[0], "ow.idle", "the wire is low at the start")
    falls = [t for t, _ in wave.edges(value=0)]
    access = session = slot = None
    released = None             # end of the last reset pulse, until the first slot after it
    presence = False            # the presence pulse was seen
    previous = None             # start and end of the last slot

    for n, fall in enumerate(falls):
        rise = wave.next_edge(fall)
        if rise is None:
            out.flag(trace.end, "ow.cut", "the wire is low at the end of the trace")
            return out.sort()
        low = _span(fall, rise)
        since = None if released is None else _span(released, fall)
        if released is not None and not presence and since < RESET and low < RESET:
            presence = access.present = True
            if not PRESENCE_DELAY[0] <= since <= PRESENCE_DELAY[1]:
                out.flag(fall, "ow.presence_delay", f"the presence pulse starts after {since / US:.1f} us")
            longest = PRESENCE_DELAY[1] + PRESENCE_LOW[1] - since if multidrop else PRESENCE_LOW[1]
            if not PRESENCE_LOW[0] <= low <= longest:
                out.flag(fall, "ow.presence_low", f"the presence pulse is low for {low / US:.1f} us")
            continue
        if released is not None:
            if since < RESET:
                out.flag(fall, "ow.reset_high", f"the master goes on {since / US:.0f} us after the reset pulse")
            if low < RESET and not presence:
                out.flag(fall, "ow.absent", "a time slot without a presence pulse before it")
            released = None
        if previous is not None:
            if _span(previous[1], fall) < RECOVERY:
                out.flag(fall, "ow.recovery", f"high for {(fall - previous[1]) / US:.2f} us between two slots")
            elif _span(previous[0], fall) < SLOT + RECOVERY:
                out.flag(fall, "ow.slot", f"a slot starts {(fall - previous[0]) / US:.1f} us after the one before")
            previous = None
        if low >= RESET:
            if slot is not None and not slot.whole:
                out.flag(fall, "ow.whole", "a reset pulse inside a command or written data")
            access = Access(fall)
            out.accesses.append(access)
            session = _session(out, access, DS18B20 if functions is None else functions)
            slot = next(session)
            released, presence = rise, False
            continue
        previous = (fall, rise)
        if low > LOW_0[1]:
            out.flag(fall, "ow.low", f"low for {low / US:.0f} us")
        if session is None:
            if not any(v.rule == "ow.order" for v in out.violations):
                out.flag(fall, "ow.order", "a time slot before the first reset pulse")
            continue
        if low < LOW_1[0]:
            out.flag(fall, "ow.start", f"low for {low / US:.2f} us")
        if slot.write:
            bit = int(low < 30 * US)
            if LOW_1[1] < low < LOW_0[0]:
                out.flag(fall, "ow.write", f"a written bit is low for {low / US:.1f} us")
        else:
            bit = int(low < VALID)
        slot = session.send(bit)
    if slot is not None and not slot.whole:
        out.flag(trace.end, "ow.cut", "the trace ends inside a command or written data")
    return out.sort()
