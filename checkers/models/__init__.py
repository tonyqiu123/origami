"""Device models that react to pins. Any simulator can call them, see base.Model."""
from .base import Model
from .can import CanMessage, CanNode
from .diff_manchester import DiffManchesterSource
from .ethernet import EthernetPeer, make_frame
from .i2c import ClockStretcher, Eeprom, I2cController
from .i2s import I2sClock, I2sReceiver, I2sTransmitter
from .jtag import JtagHost, JtagTap
from .mdio import MdioHost, MdioPhy
from .onewire import OneWireMaster, OneWireThermometer
from .ps2 import Ps2Device, Ps2Host
from .quadrature import QuadratureEncoder
from .spdif import SpdifSource
from .spi import SpiController, SpiFlash, SpiPeer
from .swd import SwdHost, SwdTarget
from .tm1637 import Tm1637, Tm1637Host
from .uart import UartPeer
from .usb import UsbDevice, UsbHost
from .ws2812 import Ws2812Chain, Ws2812Source

__all__ = ["Model", "CanMessage", "CanNode", "ClockStretcher", "DiffManchesterSource", "Eeprom", "EthernetPeer", "I2cController", "I2sClock",
           "I2sReceiver", "I2sTransmitter", "JtagHost", "JtagTap", "MdioHost", "MdioPhy", "OneWireMaster", "OneWireThermometer", "Ps2Device", "Ps2Host",
           "QuadratureEncoder", "SpdifSource", "SpiController", "SpiFlash", "SpiPeer", "SwdHost", "SwdTarget", "Tm1637", "Tm1637Host", "UartPeer", "UsbDevice", "UsbHost",
           "Ws2812Chain", "Ws2812Source", "make_frame"]
