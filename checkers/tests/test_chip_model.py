"""The model of the chip against examples worked out by hand from SPEC.md, sections 4 and 5. The chip itself is compared with it in checkers/chip."""
import random

import pytest

from checkers.chip.model import UNKNOWN, Chip, Transfer, known
from checkers.chip.programs import may_pop_or_push, program, reads_in
from checkers.chip.words import CARRY, END, NOTHING, execute, fields, is_end, ldi, word


def after(value, carry=0, **bytes_):
    """The state after a word, from a state of zeros and the given bytes: b2=5 is byte 2."""
    state = [0] * 32
    state[0] = 1
    for name, content in bytes_.items():
        state[int(name[1:])] = content
    state[25] |= carry << 7
    new = execute(state, value)
    return new, new[25] >> 7


@pytest.mark.parametrize("op, a, b, carry, need, out", [
    ("add", 200, 100, 1, 44, 1), ("adc", 200, 55, 1, 0, 1), ("adc", 1, 2, 0, 3, 0), ("sub", 5, 5, 0, 0, 1), ("sub", 5, 6, 1, 255, 0),
    ("sbc", 5, 5, 0, 255, 0), ("sbc", 5, 4, 0, 0, 1), ("sbc", 5, 4, 1, 1, 1), ("and", 12, 10, 1, 8, 1), ("or", 12, 10, 0, 14, 0), ("xor", 12, 10, 1, 6, 1),
    ("mov", 12, 10, 1, 10, 1)])
def test_two_bytes(op, a, b, carry, need, out):
    new, flag = after(word(op, 4, 2, 3), carry, b2=a, b3=b)
    assert (new[4], flag) == (need, out)


@pytest.mark.parametrize("op, a, constant, carry, need, out", [("addi", 5, 31, 0, 4, 1), ("addi", 0, 31, 1, 255, 0), ("addi", 250, 15, 0, 9, 1),
                                                               ("adci", 5, 31, 1, 5, 1), ("adci", 240, 16, 0, 224, 1)])
def test_a_signed_constant(op, a, constant, carry, need, out):
    new, flag = after(word(op, 4, 2, constant), carry, b2=a)
    assert (new[4], flag) == (need, out)


@pytest.mark.parametrize("how, a, carry, need, out", [(0, 0x81, 1, 0x40, 1), (1, 0x81, 1, 0x02, 1), (2, 0x80, 0, 0xC0, 0), (3, 0x01, 0, 0x03, 0),
                                                      (4, 0x02, 1, 0x81, 0), (5, 0x40, 1, 0x81, 0), (6, 0x01, 0, 0x80, 1), (7, 0x80, 0, 0x01, 1)])
def test_shifts(how, a, carry, need, out):
    new, flag = after(word("sh", 4, 2, how), carry, b2=a)
    assert (new[4], flag) == (need, out)


def test_bits_by_index():
    assert after(word("sh", 3, 12, 8 | 1), b3=5, b12=0x20)[0][0] == 0b1001                    # bit 5 of byte 12 into flag 3, 5 from byte 3
    assert after(word("sh", 3 | 8, 12, 8 | 1), b3=5, b12=0x04)[0][0] == 0b1001                # bit 7 - 5
    assert after(word("sh", 3 | 16, 12, 8 | 1), b3=5, b12=0x20)[0][0] == 1                    # inverted
    assert after(word("sh", 12, 0, 16 | 2), b4=0xF9, b12=0)[0][12] == 2                       # flag 0 into bit 1 of byte 12: only the low 3 bits count
    assert after(word("sh", 12, 8 | 16, 16 | 2), b4=1, b12=0xFF)[0][12] == 0xBF               # inverted flag 0 into bit 6
    assert after(word("sh", 12, 2, 24), b2=9, b12=7)[0][12] == 7                              # reserved, does nothing


def test_compares():
    def flag(value, old=0, **state):
        return after(value, b0=1 | old << 3, **state)[0][0] >> 3 & 1
    assert [flag(word("ceq", 3, 2, 4), b2=n, b4=7) for n in (6, 7, 8)] == [0, 1, 0]
    assert [flag(word("ceqi", 3, 2, 5, flag=4), b2=n) for n in (5, 0x85)] == [0, 1]           # the field of the flag holds the high bits
    assert [flag(word("ceqi", 3 | 8, 2, 5), old, b2=n) for old in (0, 1) for n in (5, 6)] == [0, 0, 1, 0]
    assert [flag(word("ceqi", 3 | 24, 2, 5), old, b2=n) for old in (0, 1) for n in (5, 6)] == [1, 1, 0, 1]       # first the and, then the inversion
    assert [flag(word("clti", 3, 2, 5), b2=n) for n in (4, 5, 6)] == [1, 0, 0]
    assert [flag(word("clti", 3 | 8, 2, 5), 1, b2=n) for n in (4, 5, 6)] == [1, 1, 0]


def test_crc_of_one_byte():
    """CRC-32 of the byte 0x00 done bit by bit in the top of the register gives the known word 0xD202EF8D when both are reversed."""
    state = [0] * 32
    state[0] = 1
    state[4:8] = [255] * 4
    state[8:12] = (0x04C1_1DB7).to_bytes(4, "little")
    for _ in range(8):
        state = execute(state, word("crc", 0, 0, 1))            # flag 1 is 0, so only the top bit counts
    register = int.from_bytes(bytes(state[4:8]), "little")
    assert int(f"{register ^ 0xFFFF_FFFF:032b}"[::-1], 2) == 0xD202_EF8D


def test_who_wins_and_what_cannot_be_written():
    both = word("ldi", 2, 0b111, 31, table=0, d=2 * 8 + 3)
    assert after(both)[0][2] == 0xF7
    assert after(word("ldi", 25, 7, 31, table=255, d=CARRY))[0][25] == 0
    assert after(word("ldi", 0, 0, 0, table=0, d=0), b0=255)[0][0] == 1
    assert after(ldi(9, 0xA5))[0][9] == 0xA5
    assert after(word(table=0b0100_0000, a=16, b=17, c=18, d=24 + 7), b2=0b110)[0][3] == 0x80           # {c, b, a} = 110 is entry 6
    assert after(NOTHING, b5=3) == after(END, b5=3)
    assert not is_end(word("crc", flag=1, invert=1)) and not is_end(word("crc")) and is_end(END)


def bits(data):
    return [byte >> 7 - n & 1 for byte in data for n in range(8)]


def play(*commands, inputs=(), end=20_000):
    """What the pins show after these transfers, one every 800 clocks, with 8 clocks a bit."""
    transfers = []
    for n, data in enumerate(commands):
        begin = 100.5 + 800 * n
        transfers.append(Transfer(begin, [begin + 4 + 8 * k for k in range(8 * len(data))], bits(data), [0] * 8 * len(data), 0))
    chip = Chip()
    return chip, chip.run(transfers, list(inputs), end)


def test_word_k_shows_its_pins_three_clocks_and_k_after_the_tick():
    program = b"".join(w.to_bytes(8, "big") for w in (ldi(28, 1), ldi(28, 2, commit=1), END))
    edge = 9000.5                                               # the chip first sees it in clock 9001, and it arrives in 9002
    chip, shown = play([0x30, 8, 255], [0x20, 0, *ldi(29, 255).to_bytes(8, "big")], [0x10, 0, *program], [0x30, 6, 0, 1], [0x30, 0, 1 | 4 | 16],
                       inputs=[(edge, 1, 255)])
    assert shown[1:] == [(9002 + 3 + 1, 0, 255, 2)]
    assert not chip.sheets[0].late


def test_an_undefined_bit_in_the_status_is_wrong():
    """No tick was late and all links are empty, so each bit of the first two answer bytes is 0. An x of the simulator is not."""
    begin = 100.5
    for place in range(16):
        for answer in (0, 1, UNKNOWN):
            back = [0] * 16
            back[place] = answer
            chip = Chip()
            chip.run([Transfer(begin, [begin + 4 + 8 * k for k in range(16)], bits([0x50, 0]), back, 0)], [], 1000)
            assert len(chip.wrong) == (0 if answer == 0 else 2 if answer == UNKNOWN else 1), (place, answer, chip.wrong)
            assert ("undefined" in " ".join(chip.wrong)) == (answer == UNKNOWN)


def test_an_answer_with_undefined_bits_is_no_answer():
    assert known("three bytes", [0, 7, 255]) == b"\0\7\xff"
    with pytest.raises(AssertionError, match="undefined bits in an answer: three bytes, byte 2 of 3"):
        known("three bytes", [0, UNKNOWN << 3 | 7, 255])


def test_random_programs_stay_inside_the_rules():
    r = random.Random(1)
    for _ in range(20):
        words = program(r, 256, 30)
        ports = 0
        for value in words:
            f = fields(value)
            ports = 0 if is_end(value) else ports + may_pop_or_push(f)
            assert ports <= 1 and (not reads_in(f) or f.flag and not f.invert)
        assert len(words) == 256 and is_end(words[-1])
