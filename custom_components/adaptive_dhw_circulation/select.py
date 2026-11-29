"""Select observation or a permitted circulation mode."""

from homeassistant.components.select import SelectEntity

from .entity import CirculationEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([CirculationMode(entry, "mode")])


class CirculationMode(CirculationEntity, SelectEntity):
    @property
    def options(self):
        return self.coordinator.modes

    @property
    def current_option(self):
        return self.coordinator.mode

    async def async_select_option(self, option):
        if option in self.options:
            await self.coordinator.async_set_mode(option)
