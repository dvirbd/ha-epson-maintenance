"""Printer reachability with a valid counter response."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity

from .entity import EpsonEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EpsonAvailability(entry.runtime_data, "printer_available")])


class EpsonAvailability(EpsonEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    @property
    def is_on(self):
        return self.runtime.engine.online
