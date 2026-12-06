"""Persistent enable switch stored in config-entry options."""

from homeassistant.components.switch import SwitchEntity

from .entity import EpsonEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EpsonEnabled(entry.runtime_data, "enabled")])


class EpsonEnabled(EpsonEntity, SwitchEntity):
    @property
    def is_on(self):
        return self.runtime.engine.config["enabled"]

    async def async_turn_on(self, **kwargs):
        await self.runtime.configure("enabled", True)

    async def async_turn_off(self, **kwargs):
        await self.runtime.configure("enabled", False)
