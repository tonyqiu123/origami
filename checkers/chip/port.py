"""The host port of the chip, written from SPEC.md section 5 alone: SPI mode 0, highest bit first."""
from collections import namedtuple

from cocotb.triggers import Timer

from .model import SHEETS, UNKNOWN, known
from .words import IN

Status = namedtuple("Status", "late ready into out")        # two sets of sheets, and how many bytes wait in the links of the chosen sheet
WRITE, RUN, SET, SEND, LOOK, TAKE, READ = range(1, 8)


class Port:
    def __init__(self, dut, half=66_664):
        """`half` is half a period of the SPI clock in ps. The other times can be changed later: `lead` from the fall of select to the first rising
        edge, `tail` from the last rising edge to the rise of select, `gap` to the next fall. With `valid`, data in has its value only for that long
        before and after a rising edge, and the wrong one at all other times."""
        self.dut, self.half, self.lead, self.tail, self.gap, self.valid = dut, half, half, 2 * half, half, None
        self.status = None          # of the last transfer
        self.log = []               # every transfer as (ps of the fall of select, ps of each rise of the clock, bits, bits back, ps of the rise of select)

    async def transfer(self, data, bits=None):
        """One transfer, or only its first `bits` bits. Returns the whole bytes that came back."""
        dut, count = self.dut, len(data) * 8 if bits is None else bits
        sent, back, begin = [data[n >> 3] >> (7 - n % 8) & 1 for n in range(count)], [], self.time()
        rises = [begin + self.lead + 2 * self.half * n for n in range(count)]
        end = rises[-1] + self.tail if rises else begin + self.lead
        todo = [(begin, "cs_n", 0), (end, "cs_n", 1)]
        for bit, rise in zip(sent, rises):
            todo += [(rise, "sck", 1), (rise + self.half, "sck", 0)]
            if self.valid is None:
                todo.append((max(begin, rise - self.half), "mosi", bit))
            else:
                todo += [(rise - self.valid, "mosi", bit), (rise + self.valid, "mosi", 1 - bit)]
        for when, name, level in sorted(todo):
            if when > self.time():
                await Timer(when - self.time(), "ps")
            if name == "sck" and level:
                seen = str(dut.miso.value)                  # what the wire carries when the clock rises
                back.append(int(seen) if seen in "01" else UNKNOWN)
            getattr(dut, name).value = level
        self.log.append((begin, rises, sent, back, end))
        await Timer(max(begin, end + self.gap) - self.time(), "ps")
        out = [sum(bit << 7 - n for n, bit in enumerate(back[k:k + 8])) for k in range(0, count - 7, 8)]
        # The bytes that the model compares in every transfer. The second one has no meaning for a sheet that the chip does not have.
        known(f"late flags and links with data, before the bytes {bytes(data[:2]).hex(' ')}", out[:1])
        if count >= 16:
            if data[0] & 3 < SHEETS:
                known(f"bytes in the links of sheet {data[0] & 3}", out[1:2])
            sheets = lambda nibble: {n for n in range(4) if nibble >> n & 1}
            self.status = Status(sheets(out[0] >> 4), sheets(out[0] & 15), out[1] >> 4, out[1] & 15)
        return out

    @staticmethod
    def time():
        from cocotb.utils import get_sim_time
        return round(get_sim_time("ps"))

    async def command(self, operation, sheet, address=0, data=b""):
        """Returns what came back behind the two bytes of status."""
        return (await self.transfer([operation << 4 | sheet, address, *data]))[2:]

    async def write(self, sheet, words, at=0):
        await self.command(WRITE, sheet, at, b"".join(w.to_bytes(8, "big") for w in words))

    async def read(self, sheet, count, at=0):
        back = known(f"the program of sheet {sheet} from word {at} on", (await self.command(READ, sheet, at, bytes(1 + 8 * count)))[1:])
        return [int.from_bytes(back[n:n + 8], "big") for n in range(0, len(back), 8)]

    async def run(self, sheet, *words):
        await self.command(RUN, sheet, 0, b"".join(w.to_bytes(8, "big") for w in words))

    async def set(self, sheet, address, *values):
        await self.command(SET, sheet, address, bytes(values))

    async def look(self, sheet, byte=None):
        """Operand A of the last word. If that was byte 26, it has no meaning while the link is empty."""
        seen = await self.command(LOOK, sheet, 0, b"\0")
        return seen[0] if byte == IN else known(f"operand A of sheet {sheet}", seen)[0]

    async def send(self, sheet, *data):
        await self.command(SEND, sheet, 0, bytes(data))

    async def take(self, sheet, count):
        return await self.command(TAKE, sheet, 0, bytes(count))

    async def ask(self):
        """The status, by a transfer that does nothing: it ends behind the address."""
        await self.transfer([LOOK << 4, 0])
        return self.status
