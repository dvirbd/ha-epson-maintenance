"""Useful Notes or minimal ink-exercise page."""

from homeassistant.components.select import SelectEntity

from .entity import EpsonEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EpsonPageType(entry.runtime_data, "page_type")])


class EpsonPageType(EpsonEntity, SelectEntity):
    _attr_options = ["notes", "minimal"]

    @property
    def current_option(self):
        return self.runtime.engine.config["page_type"]

    async def async_select_option(self, option):
        await self.runtime.configure("page_type", option)
