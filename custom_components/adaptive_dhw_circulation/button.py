"""Expose an explicit learning reset action."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory

from .entity import CirculationEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ResetButton(entry, "reset")])


class ResetButton(CirculationEntity, ButtonEntity):
    _attr_entity_category = EntityCategory.CONFIG

    async def async_press(self):
        await self.coordinator.async_reset()
