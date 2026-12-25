"""Device models that react to pins. Any simulator can call them, see base.Model."""
from .base import Model
from .can import CanMessage, CanNode
from .ethernet import EthernetPeer, make_frame
from .i2c import ClockStretcher, Eeprom, I2cController
from .i2s import I2sClock, I2sReceiver, I2sTransmitter
from .jtag import JtagHost, JtagTap
from .onewire import OneWireMaster, OneWireThermometer
from .ps2 import Ps2Device, Ps2Host
from .spi import SpiController, SpiFlash
from .swd import SwdHost, SwdTarget
from .uart import UartPeer
from .usb import UsbDevice, UsbHost
from .ws2812 import Ws2812Chain, Ws2812Source

__all__ = ["Model", "CanMessage", "CanNode", "ClockStretcher", "Eeprom", "EthernetPeer", "I2cController", "I2sClock", "I2sReceiver",
           "I2sTransmitter", "JtagHost", "JtagTap", "OneWireMaster", "OneWireThermometer", "Ps2Device", "Ps2Host", "SpiController", "SpiFlash", "SwdHost",
           "SwdTarget", "UartPeer", "UsbDevice", "UsbHost", "Ws2812Chain", "Ws2812Source", "make_frame"]
