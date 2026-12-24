"""Device models that react to pins. Any simulator can call them, see base.Model."""
from .base import Model
from .can import CanMessage, CanNode
from .ethernet import EthernetPeer, make_frame
from .i2c import Eeprom, I2cController
from .spi import SpiController, SpiFlash
from .uart import UartPeer
from .usb import UsbDevice, UsbHost

__all__ = ["Model", "CanMessage", "CanNode", "Eeprom", "EthernetPeer", "I2cController", "SpiController", "SpiFlash", "UartPeer",
           "UsbDevice", "UsbHost", "make_frame"]
