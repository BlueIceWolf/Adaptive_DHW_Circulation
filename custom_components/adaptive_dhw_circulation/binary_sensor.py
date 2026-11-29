"""Expose observed activity and warnings."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity

from .entity import CirculationEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(CirculationBinarySensor(entry, key) for key in ("pump", "demand", "fault"))


class CirculationBinarySensor(CirculationEntity, BinarySensorEntity):
    def __init__(self, entry, key):
        super().__init__(entry, key)
        if key == "fault":
            self._attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self):
        if self.key == "fault":
            return bool(self.value) if self.key in self.coordinator.data else None
        return self.value

    @property
    def extra_state_attributes(self):
        return {"grund": self.value} if self.key == "fault" and self.value else None
