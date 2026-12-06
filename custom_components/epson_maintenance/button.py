"""Manual maintenance uses the same durable, verified job path."""

from homeassistant.components.button import ButtonEntity

from .entity import EpsonEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([EpsonPrintButton(entry.runtime_data, "print_page")])


class EpsonPrintButton(EpsonEntity, ButtonEntity):
    _attr_icon = "mdi:printer"

    async def async_press(self):
        await self.runtime.print_page()
