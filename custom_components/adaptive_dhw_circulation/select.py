"""Pause or resume passive observation."""

from homeassistant.components.select import SelectEntity

from .entity import CirculationEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([CirculationMode(entry, "mode")])


class CirculationMode(CirculationEntity, SelectEntity):
    _attr_options = ["observe", "off"]

    @property
    def current_option(self):
        return self.coordinator.mode

    async def async_select_option(self, option):
        if option in self.options:
            await self.coordinator.async_set_mode(option)
