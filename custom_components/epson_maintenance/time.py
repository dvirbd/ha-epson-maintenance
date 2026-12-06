"""Editable daily print-check time in Home Assistant's configured timezone."""

from datetime import time

from homeassistant.components.time import TimeEntity

from .entity import EpsonEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EpsonPrintTime(entry.runtime_data, "print_time")])


class EpsonPrintTime(EpsonEntity, TimeEntity):
    @property
    def native_value(self):
        return time.fromisoformat(self.runtime.engine.config["print_time"])

    async def async_set_value(self, value):
        await self.runtime.configure("print_time", value.replace(microsecond=0).isoformat())
