"""Loads programs into the Origami chip and talks to them, from the Tiny Tapeout demo board or any other controller.

It runs on MicroPython and on ordinary Python, and needs nothing else from this repository. Copy it to the board together with a file that the PC made:

    python -m origami pack programs/uart_alexforencich.json programs/i2c_slave_alexforencich.json -o set.ori

On the board:

    from origami_board import demo_board
    chip = demo_board()                     # selects the chip's project, starts its clock, resets it
    chip.load('set.ori')                    # the first program is on sheet 0, the next one on sheet 1
    chip.send(0, b'hello')                  # bytes for the design on sheet 0
    print(chip.receive(0))                  # bytes from it

A design can have no bytes to give, or give them faster than you read. Each direction holds 15 bytes on the chip.
SPEC.md section 5 describes the host port.
"""
SETTINGS, SEND, RECEIVE = 3, 4, 6
LINK = 15                       # bytes that a link holds
MAGIC = b'ORI1'
PROJECT = 'tt_um_tonyqiu123_origami'


class Host:
    """The chip behind its host port.

    spi: an object with write_readinto(out, into), as machine.SPI and machine.SoftSPI have it: mode 0, highest bit first, up to 8 MHz.
    select: a function that drives ui[1], the select line. It gets 0 for the time of a transfer and 1 after it.
    """

    def __init__(self, spi, select):
        self.spi, self.select = spi, select
        select(1)

    def transfer(self, data):
        """One transfer. Returns what the chip answered, as many bytes as were sent."""
        out, into = bytes(data), bytearray(len(data))
        self.select(0)
        self.spi.write_readinto(out, into)
        self.select(1)
        return bytes(into)

    def load(self, path):
        """Sends a file made by `python -m origami pack`: programs, their starting state, their clocks. The designs run when it returns."""
        with open(path, 'rb') as f:
            if f.read(4) != MAGIC: raise ValueError(path + ' was not made by python -m origami pack')
            while True:
                n = f.read(2)
                if not n: return
                n = n[0] << 8 | n[1]
                data = f.read(n)
                if len(data) != n: raise ValueError(path + ' ends too early')
                self.transfer(data)

    def status(self, sheet=0):
        """(late, waiting, room): sheets that missed a tick of their clock, as a bit mask; bytes to receive; bytes that can be sent."""
        a, b = self.transfer(bytes([RECEIVE << 4 | sheet, 0]))
        return a >> 4, b & 15, LINK - (b >> 4)

    def send(self, sheet, data):
        """Gives bytes to a design, as many as its link has room for now. Returns how many that were."""
        n = min(self.status(sheet)[2], len(data))
        if n: self.transfer(bytes([SEND << 4 | sheet, 0]) + bytes(data[:n]))
        return n

    def receive(self, sheet):
        """The bytes that a design has given since the last call, at most 15."""
        n = self.status(sheet)[1]
        return self.transfer(bytes([RECEIVE << 4 | sheet, 0]) + bytes(n))[2:] if n else b''

    def stop(self, sheet): self.transfer(bytes([SETTINGS << 4 | sheet, 0, 0]))


def demo_board(tt=None, clock_hz=60000000, spi_hz=1000000):
    """A Host for the chip on the Tiny Tapeout demo board. Runs on the board's own MicroPython only."""
    from machine import Pin, SoftSPI
    from ttboard.demoboard import DemoBoard
    from ttboard.mode import RPMode
    tt = tt or DemoBoard.get()
    tt.mode = RPMode.ASIC_RP_CONTROL
    getattr(tt.shuttle, PROJECT).enable()
    for n in range(3, 8): getattr(tt.pins, 'ui_in%d' % n).mode = Pin.IN         # the protocol inputs belong to your device, not to the board
    p = tt.pins
    p.ui_in1(1)
    tt.reset_project(True)
    tt.clock_project_PWM(clock_hz)
    tt.reset_project(False)
    return Host(SoftSPI(baudrate=spi_hz, polarity=0, phase=0, sck=p.ui_in0.raw_pin, mosi=p.ui_in2.raw_pin, miso=p.uo_out0.raw_pin), p.ui_in1)
