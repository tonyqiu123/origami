"""I2C: decoder and checker for the two bus lines.

Source
  UM     NXP UM10204, I2C-bus specification and user manual, revision 6. Times are its Table 10. Revision 7 says
         controller and target where revision 6 says master and slave

A pin trace has no rise or fall time. An edge in the trace stands for the moment the line crosses the threshold, so tr, tf
and the voltage rules are not checked.

If both lines change at one instant, SDA is taken to move after a falling SCL (zero hold time) and before a rising SCL (zero
set-up time).
"""
from dataclasses import dataclass, field
from typing import NamedTuple

from .trace import Report, from_msb


class Limits(NamedTuple):
    """UM Table 10, in ns."""
    f_scl: float        # Hz
    hd_sta: float
    low: float
    high: float
    su_sta: float
    su_dat: float
    su_sto: float
    buf: float
    vd_dat: float
    vd_ack: float


LIMITS = {
    "standard": Limits(100e3, 4000, 4700, 4000, 4700, 250, 4000, 4700, 3450, 3450),
    "fast": Limits(400e3, 600, 1300, 600, 600, 100, 600, 1300, 900, 900),
    "fast+": Limits(1e6, 260, 500, 260, 260, 50, 260, 500, 450, 450),
}

HOLD_NS = 300       # UM Table 10, note 3

RULES = {
    "i2c.fSCL": "No clock cycle, falling edge to falling edge of SCL, is shorter than the mode allows. UM Table 10, figure 38",
    "i2c.tHD_STA": "Hold time of a START before the first falling SCL. UM Table 10",
    "i2c.tLOW": "LOW time of SCL. UM Table 10",
    "i2c.tHIGH": "HIGH time of SCL. UM Table 10",
    "i2c.tSU_STA": "SCL is HIGH long enough before a repeated START. UM Table 10",
    "i2c.tHD_DAT": "SDA holds for 300 ns after SCL falls, to bridge the falling edge. UM Table 10, notes 2 and 3",
    "i2c.tSU_DAT": "SDA is steady before SCL rises. UM Table 10",
    "i2c.tSU_STO": "SCL is HIGH long enough before a STOP. UM Table 10",
    "i2c.tBUF": "Free time between a STOP and the next START. UM Table 10",
    "i2c.tVD_DAT": "Data is out in time after SCL falls, unless the device stretches the clock. UM Table 10, notes 4, 11",
    "i2c.tVD_ACK": "Acknowledge is out in time after SCL falls, unless the device stretches the clock. UM Table 10, notes 4, 12",
    "i2c.idle": "Both lines are HIGH while the bus is free. UM 3.1.1",
    "i2c.no_start": "SCL runs, and a STOP comes, only after a START. UM 3.1.4",
    "i2c.byte": "Every byte has eight bits and an acknowledge bit before a START or STOP. UM 3.1.5",
    "i2c.void": "A START is not followed at once by a STOP. UM 3.1.10, note 5",
    "i2c.after_nack": "After a not-acknowledge comes a STOP or a repeated START, no more bits. UM 3.1.6",
    "i2c.read_end": "A controller that reads sends a not-acknowledge just before the STOP or repeated START. UM 3.1.10",
    "i2c.unfinished": "The trace ends with the bus free.",
}


@dataclass
class Message:
    """From one START or repeated START to the next, or to the STOP."""
    start: float
    repeated: bool
    address: int | None = None      # the seven bits after the START
    read: bool = False
    ack: bool = False               # the address was acknowledged
    data: list = field(default_factory=list)
    acks: list = field(default_factory=list)
    end: float | None = None
    stop: bool = False              # ended by a STOP, not by a repeated START

    @property
    def address10(self):
        """The 10 bit address if this message writes one, else None. UM 3.1.11"""
        if self.address is None or self.address >> 2 != 0b11110 or self.read or not self.data:
            return None
        return (self.address & 3) << 8 | self.data[0]


@dataclass
class I2cReport(Report):
    messages: list = field(default_factory=list)


def check(trace, speed="standard", scl="scl", sda="sda", hold_ns=HOLD_NS, valid="target", stretch=None, tolerance_ns=1.0):
    """Decode every message on the bus and check it against the limits of `speed`.

    valid says which bits must meet the data valid times. "target" is the bits that the target drives. The
        controller makes the clock, so a longer LOW is its own choice and what counts for its bits is the set-up time
        (note 4). "all" is every bit, None is no bit.
    stretch is the name of a signal that is 0 while the target holds SCL LOW. Bits in such a LOW period are free of the
        data valid times, as note 4 says. The bus lines alone do not show who holds SCL.
    tolerance_ns is room for rounding of the times in the trace.
    """
    out = I2cReport()
    lim = LIMITS[speed]
    clock, data = trace.wave(scl), trace.wave(sda)
    holder = trace.wave(stretch) if stretch else None

    def need(time, rule, measured, least, what):
        if measured < least - tolerance_ns:
            out.flag(time, rule, f"{what} {measured:.0f} ns, need {least:.0f}")

    c, d = clock.values[0], data.values[0]
    if not (c and d):
        out.flag(clock.times[0], "i2c.idle", f"the trace starts with scl={c} sda={d}")

    message = None              # the open message, None while the bus is free
    bits = []                   # bits of the current byte
    dead = False                # bits after a not-acknowledge have been reported
    marked = False              # this HIGH period of SCL had a START or STOP in it, so it carries no bit
    fall = rise = stop = cycle = None      # cycle is the falling edge that began this clock cycle
    first_move = last_move = None       # SDA changes in this LOW period

    def target_drives():
        """Who drives the bit that is about to be clocked."""
        if message.address is None:
            return len(bits) == 8
        if not (message.acks[-1] if message.acks else message.ack):
            return False
        return (len(bits) == 8) != message.read

    def close(time, by_stop):
        """A START or STOP ends the open message."""
        message.end, message.stop = time, by_stop
        if bits:
            out.flag(time, "i2c.byte", f"{'STOP' if by_stop else 'START'} after {len(bits)} bits of a byte")
        if message.address is None and not bits and by_stop:
            out.flag(time, "i2c.void", "STOP right after a START")
        if message.read and message.data and message.acks[-1] and not bits:
            out.flag(time, "i2c.read_end", "the last byte read was acknowledged")

    def take_bit(time, bit):
        nonlocal dead
        if message.address is not None and not (message.acks[-1] if message.acks else message.ack):
            if not dead:
                out.flag(time, "i2c.after_nack", "the clock goes on after a not-acknowledge")
            dead = True
        bits.append(bit)
        if len(bits) < 9:
            return
        value, ack = from_msb(bits[:8]), bits[8] == 0
        if message.address is None:
            message.address, message.read, message.ack = value >> 1, bool(value & 1), ack
        else:
            message.data.append(value)
            message.acks.append(ack)
        bits.clear()

    times = sorted({t for t, _ in clock.edges()} | {t for t, _ in data.edges()})
    for t in times:
        new_c, new_d = clock.at(t), data.at(t)

        if c and not new_c:                         # SCL falls
            if message is None:
                out.flag(t, "i2c.no_start", "SCL falls while the bus is free")
            elif not marked:
                take_bit(t, d)
            if rise is not None:
                need(t, "i2c.tHIGH", t - rise, lim.high, "SCL HIGH for")
            if message is not None and marked:
                need(t, "i2c.tHD_STA", t - message.start, lim.hd_sta, "START held for")
            if cycle is not None:
                need(t, "i2c.fSCL", t - cycle, 1e9 / lim.f_scl, "SCL cycle")
            cycle = t
            fall, first_move, last_move, marked = t, None, None, False
            c = 0

        if new_d != d and not c:                    # SDA moves while SCL is LOW
            first_move = t if first_move is None else first_move
            last_move = t
            if fall is not None:
                need(t, "i2c.tHD_DAT", t - fall, hold_ns, "SDA moved after SCL fell by")
            d = new_d
        elif new_d != d:                            # SDA moves while SCL is HIGH
            if new_d == 0:                          # START
                if message is not None:
                    if rise is not None:
                        need(t, "i2c.tSU_STA", t - rise, lim.su_sta, "SCL HIGH before a repeated START for")
                    close(t, False)
                elif stop is not None:
                    need(t, "i2c.tBUF", t - stop, lim.buf, "bus free for")
                message = Message(t, message is not None)
                out.messages.append(message)
                cycle = None                    # the first cycle begins at the falling edge after the START. UM figure 38
            else:                                   # STOP
                if message is None:
                    out.flag(t, "i2c.no_start", "STOP while the bus is free")
                else:
                    if rise is not None:
                        need(t, "i2c.tSU_STO", t - rise, lim.su_sto, "SCL HIGH before a STOP for")
                    close(t, True)
                message, stop = None, t
            bits.clear()
            dead, marked = False, True
            d = new_d

        if new_c and not c:                         # SCL rises
            if fall is not None:
                need(t, "i2c.tLOW", t - fall, lim.low, "SCL LOW for")
            if last_move is not None:
                need(t, "i2c.tSU_DAT", t - last_move, lim.su_dat, "SDA steady before SCL rose for")
            if message is not None and last_move is not None and fall is not None and valid:
                by_target = target_drives()
                is_ack = len(bits) == 8
                if valid == "all":
                    judge = True
                elif is_ack:
                    judge = by_target and d == 0    # a missing acknowledge is nobody driving
                else:
                    # In the first bit after its own acknowledge the controller may be the one that let go late.
                    judge = by_target and not (not bits and message.data and d == 1)
                held = holder is not None and (holder.at(fall) == 0 or holder.next_edge(fall, 0) is not None
                                               and holder.next_edge(fall, 0) < t)
                most = lim.vd_ack if is_ack else lim.vd_dat
                if judge and not held and last_move - fall > most + tolerance_ns:
                    out.flag(last_move, "i2c.tVD_ACK" if is_ack else "i2c.tVD_DAT",
                             f"SDA valid {last_move - fall:.0f} ns after SCL fell, at most {most:.0f}")
            rise = t
            c = 1

    if message is not None:
        out.flag(trace.end, "i2c.unfinished", "no STOP before the end of the trace")
    return out.sort()
