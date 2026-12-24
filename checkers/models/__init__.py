"""Device models that react to pins. Any simulator can call them, see base.Model."""
from .base import Model
from .i2c import Eeprom, I2cController
from .spi import SpiController, SpiFlash
from .uart import UartPeer

__all__ = ["Model", "Eeprom", "I2cController", "SpiController", "SpiFlash", "UartPeer"]
