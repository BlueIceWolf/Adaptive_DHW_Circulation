"""Expose temperatures, statistics and simulation results."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass

from .entity import CirculationEntity

SENSORS = {
    "outage": (None, None),
    "outlet_rise": ("s", SensorDeviceClass.DURATION),
    "first_rise": ("s", SensorDeviceClass.DURATION),
    "to_target": ("s", SensorDeviceClass.DURATION),
    "response_63": ("s", SensorDeviceClass.DURATION),
    "max_change": ("K", None),
    "control_status": (None, None),
    "temperature_advice": (None, None),
    "dhw_setpoint": ("°C", SensorDeviceClass.TEMPERATURE),
    "supplementary_return_target": ("°C", SensorDeviceClass.TEMPERATURE),
    "status": (None, None),
    "reason": (None, None),
    "tank": ("°C", SensorDeviceClass.TEMPERATURE),
    "outlet": ("°C", SensorDeviceClass.TEMPERATURE),
    "return": ("°C", SensorDeviceClass.TEMPERATURE),
    "difference": ("K", None),
    "return_rate": ("K/min", None),
    "confidence": ("%", None),
    "runtime": ("s", SensorDeviceClass.DURATION),
    "last_runtime": ("s", SensorDeviceClass.DURATION),
    "avg_runtime": ("s", SensorDeviceClass.DURATION),
    "last_estimate": ("s", SensorDeviceClass.DURATION),
    "learned_runtime": ("s", SensorDeviceClass.DURATION),
    "today_runtime": ("s", SensorDeviceClass.DURATION),
    "week_runtime": ("s", SensorDeviceClass.DURATION),
    "today_starts": (None, None),
    "today_draws": (None, None),
    "next_demand": (None, SensorDeviceClass.TIMESTAMP),
    "probability": ("%", None),
    "cooling_rate": ("K/min", None),
    "expected_return": ("°C", SensorDeviceClass.TEMPERATURE),
    "minutes_to_floor": ("min", SensorDeviceClass.DURATION),
    "learning_progress": ("%", None),
    "learning_samples": (None, None),
    "learned_runs": (None, None),
    "hygiene": (None, None),
}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(CirculationSensor(entry, key) for key in SENSORS)


class CirculationSensor(CirculationEntity, SensorEntity):
    def __init__(self, entry, key):
        super().__init__(entry, key)
        self._attr_native_unit_of_measurement, self._attr_device_class = SENSORS[key]
        if key in {"tank", "outlet", "return", "difference", "return_rate",
                   "expected_return", "supplementary_return_target"}:
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        return self.value


    @property
    def extra_state_attributes(self):
        if self.key != "hygiene":
            return None
        return {"issues": self.coordinator.data.get("hygiene_issues", [])}
