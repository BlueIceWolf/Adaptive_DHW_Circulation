"""Expose manual pump requests and a learning reset."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory

from .entity import CirculationEntity


async def async_setup_entry(hass, entry, async_add_entities):
    buttons = [ResetButton(entry, "reset")]
    if "manual" in entry.runtime_data.modes:
        buttons.extend((RequestButton(entry, "request_now"), ReleaseButton(entry, "release_now")))
        if entry.runtime_data.settings["control_type"] == "standalone":
            buttons.append(CalibrationButton(entry, "calibrate"))
    async_add_entities(buttons)


class ResetButton(CirculationEntity, ButtonEntity):
    _attr_entity_category = EntityCategory.CONFIG

    async def async_press(self):
        await self.coordinator.async_reset()


class RequestButton(CirculationEntity, ButtonEntity):
    async def async_press(self):
        await self.coordinator.async_request_now()


class ReleaseButton(CirculationEntity, ButtonEntity):
    async def async_press(self):
        await self.coordinator.async_release_now()


class CalibrationButton(CirculationEntity, ButtonEntity):
    async def async_press(self):
        await self.coordinator.async_request_now(calibrate=True)
