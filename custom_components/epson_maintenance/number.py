"""Editable maintenance interval."""

from homeassistant.components.number import NumberEntity, NumberMode

from .entity import EpsonEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EpsonInterval(entry.runtime_data, "interval_days")])


class EpsonInterval(EpsonEntity, NumberEntity):
    _attr_native_min_value = 1
    _attr_native_max_value = 90
    _attr_native_step = 1
    _attr_native_unit_of_measurement = "d"
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self):
        return self.runtime.engine.config["interval_days"]

    async def async_set_native_value(self, value):
        await self.runtime.configure("interval_days", int(value))
