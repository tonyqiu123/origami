"""TM1637: decoder and checker for the two wires of this LED and key driver.

Source: Titan Micro Electronics, TM1637, LED drive control special circuit, V2.4. The bus looks like I2C, but it has no address and
sends the low bit first.

The data sheet leaves four things open, and this is what the checker takes:
  - It gives no time for a START and a STOP. They need the set-up and the hold time of data, 100 ns, or no chip can see them.
  - "Waiting time tWAIT, CLK up to CLK down, 1 us" cannot be meant for every clock, since a pulse of 400 ns is allowed. As in the
    other drivers of this maker it is the pause before the chip gives data: the ninth clock of the command that reads the keys.
  - The clock may be 500 kHz (switching characteristics), and less than 250 kHz while the keys are read (page 3).
  - The key byte is acknowledged by the chip too, as drawn on page 3, and not by the controller as in I2C.
  - The chip holds DIO low until the ninth clock ends. The controller may pull it low as well before that, for the STOP: the wire does not change.
    It has to let go for the rising edge, or nobody can tell whether the chip answers.
"""
from dataclasses import dataclass, field

from .trace import Report, from_lsb

RULES = {
    "tm.idle": "Both lines are high while the bus is free, and the clock runs only after a START. Page 3",
    "tm.restart": "A START comes only after a STOP. Page 4, figures 2 and 3",
    "tm.byte": "Every byte has eight bits and an acknowledge clock before the STOP. Page 3",
    "tm.ack": "The chip pulls DIO low in the ninth clock. Page 3",
    "tm.release": "The controller leaves DIO alone when the clock rises for the ninth time, and for each bit of a key byte. Page 3 (given with host)",
    "tm.pulse": "The clock is high and low for at least 400 ns, PWCLK. Page 10, timing",
    "tm.fmax": "The clock is not faster than 500 kHz, and 250 kHz while the keys are read. Page 10 and page 3",
    "tm.setup": "DIO is steady for 100 ns before the clock rises, and CLK is high for 100 ns before a START or STOP. Page 10, tSETUP",
    "tm.hold": "DIO holds for 100 ns after the clock rises, and a START for 100 ns before the clock falls. Page 10, tHOLD",
    "tm.wait": "1 us from the ninth rising edge of the read command to the next falling edge. Page 10, tWAIT",
    "tm.command": "The first byte after a START has 01, 10 or 11 in its two high bits. Page 4, data command",
    "tm.zero": "The unused bits of a command are 0, and so is the test mode bit. Pages 4 and 5",
    "tm.mode": "A data command has 00 or 10 in its two low bits. Page 4",
    "tm.address": "Data goes to the six registers C0H to C5H only. Page 5",
    "tm.data": "Data bytes come after an address, one of them in fixed address mode, and none after other commands. Page 4, figures 2, 3",
    "tm.cut": "The trace ends with the bus free.",
}
PULSE, SETUP, HOLD, WAIT = 400, 100, 100, 1000      # ns, page 10
REGISTERS = 6


@dataclass
class Transfer:
    """From a START to the STOP."""
    start: float
    data: list = field(default_factory=list)        # every whole byte, the command first
    acks: list = field(default_factory=list)
    end: float | None = None


@dataclass
class Tm1637Report(Report):
    transfers: list = field(default_factory=list)
    registers: list = field(default_factory=lambda: [None] * REGISTERS)     # what the display shows, None is never written
    writes: list = field(default_factory=list)      # (register, value) in order
    keys: list = field(default_factory=list)        # key bytes, FFH is no key
    on: bool = False
    brightness: int | None = None                   # 0 to 7: 1, 2, 4, 10, 11, 12, 13 or 14 sixteenths

    @property
    def bytes(self):
        return [t.data for t in self.transfers]


def check(trace, clk="clk", dio="dio", host=None, tolerance_ns=1.0):
    """`host` names a signal with the level that the controller itself gives to DIO, 1 while it leaves the line alone."""
    out = Tm1637Report()
    clock, data, own = trace.wave(clk), trace.wave(dio), trace.wave(host) if host else None
    if not (clock.values[0] and data.values[0]):
        out.flag(clock.times[0], "tm.idle", f"the trace starts with clk={clock.values[0]} dio={data.values[0]}")

    def need(time, rule, measured, least, what):
        if measured < least - tolerance_ns:
            out.flag(time, rule, f"{what} {measured:.0f} ns, need {least}")

    transfer, bits, reading, fixed, address = None, [], False, False, 0
    rise = fall = None              # the last edges of the clock
    cycle = None                    # the falling edge before
    moved = data.times[0]           # the last change of DIO
    marked = False                  # a START or a STOP was in this high period, so it has no bit
    told = False                    # the controller has been caught on the line in this byte

    def key_byte():
        return reading and len(transfer.data) >= 1

    def take_command(time, value):
        nonlocal reading, fixed, address
        reading = False
        kind = value >> 6
        spare = {0: 0, 1: 0x38, 2: 0x30, 3: 0x30}[kind]
        if kind == 0:
            out.flag(time, "tm.command", f"{value:02X}H is no command")
        if value & spare:
            out.flag(time, "tm.zero", f"{value:02X}H has bits set that must be 0")
        if kind == 1:
            if value & 1:
                out.flag(time, "tm.mode", f"{value:02X}H")
            reading, fixed = value & 3 == 2, bool(value & 4)
        elif kind == 2:
            out.on, out.brightness = bool(value & 8), value & 7
        elif kind == 3:
            address = value & 0xF
            if address >= REGISTERS:
                out.flag(time, "tm.address", f"{value:02X}H")

    def take_byte(time, value, ack):
        nonlocal address
        transfer.data.append(value)
        transfer.acks.append(ack)
        if not ack:
            out.flag(time, "tm.ack", f"DIO is high in the ninth clock after {value:02X}H")
        first, count = transfer.data[0], len(transfer.data) - 1
        if count == 0:
            take_command(time, value)
        elif first >> 6 == 3:
            if fixed and count > 1:
                out.flag(time, "tm.data", f"byte {count} after one address in fixed address mode")
            elif address < REGISTERS:
                out.registers[address] = value
                out.writes.append((address, value))
                address += 0 if fixed else 1
            elif first & 0xF < REGISTERS:
                out.flag(time, "tm.address", f"{value:02X}H goes past the last register")
        elif reading and count == 1:
            out.keys.append(value)
        else:
            out.flag(time, "tm.data", f"{value:02X}H after the command {first:02X}H")

    c, d = clock.values[0], data.values[0]
    for t in sorted({t for t, _ in clock.edges()} | {t for t, _ in data.edges()}):
        new_c, new_d = clock.at(t), data.at(t)
        if c and not new_c:                                     # CLK falls
            if transfer is None:
                out.flag(t, "tm.idle", "the clock runs while the bus is free")
            elif marked:
                need(t, "tm.hold", t - transfer.start, HOLD, "a START held for")
            else:
                bits.append(d)
                if own and (len(bits) == 9 or key_byte()) and not told and not own.at(rise):
                    out.flag(rise, "tm.release", f"the controller holds DIO low in clock {len(bits)}")
                    told = True
                if len(bits) == 9:
                    take_byte(rise, from_lsb(bits[:8]), not bits[8])
                    bits, told = [], False
                    if reading and len(transfer.data) == 1:
                        need(t, "tm.wait", t - rise, WAIT, "the clock before the key byte is high for")
            if rise is not None:
                need(t, "tm.pulse", t - rise, PULSE, "CLK high for")
            if cycle is not None:
                need(t, "tm.fmax", t - cycle, 4000 if transfer and key_byte() and bits else 2000, "a clock cycle of")
            fall = cycle = t
            marked, c = False, 0
        if new_d != d and c:                                    # DIO moves while CLK is high
            if new_d and transfer is None:
                out.flag(t, "tm.idle", "a STOP while the bus is free")
            elif rise is not None and t - rise < SETUP - tolerance_ns:
                out.flag(t, "tm.hold" if len(bits) else "tm.setup", f"DIO moves {t - rise:.0f} ns after the clock rose, need {HOLD}")
            if not new_d:
                if transfer is not None:
                    out.flag(t, "tm.restart", "a START before the STOP")
                    transfer.end = t
                transfer = Transfer(t)
                out.transfers.append(transfer)
            elif transfer is not None:
                if bits or not transfer.data:
                    out.flag(t, "tm.byte", f"a STOP after {len(bits)} bits of a byte")
                transfer.end, transfer = t, None
            bits, marked, cycle, moved, d, told = [], True, None, t, new_d, False
        elif new_d != d:
            moved, d = t, new_d
        if new_c and not c:                                     # CLK rises
            if fall is not None:
                need(t, "tm.pulse", t - fall, PULSE, "CLK low for")
            if transfer is not None:
                need(t, "tm.setup", t - moved, SETUP, "DIO steady before the clock rises for")
            rise, c, marked = t, 1, False
    if transfer is not None or not (c and d):
        out.flag(trace.end, "tm.cut", "the trace ends inside a transfer")
    return out.sort()
