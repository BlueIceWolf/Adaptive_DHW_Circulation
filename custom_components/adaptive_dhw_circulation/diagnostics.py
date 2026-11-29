"""Provide a local export through Home Assistant diagnostics."""

from copy import deepcopy
from datetime import datetime, timezone

from homeassistant.helpers import entity_registry as er

from .controller import monitoring_limits, uses_setpoint
from .learning import probability


async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = entry.runtime_data
    model = deepcopy(coordinator.observer.data)
    now = datetime.now(timezone.utc).timestamp()
    half_life = coordinator.settings["half_life"]
    prefix = f"{entry.entry_id}_"
    entities = {
        item.unique_id.removeprefix(prefix): item.entity_id
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if item.unique_id.startswith(prefix)
    }
    outlet_floor, return_floor = monitoring_limits(coordinator.settings)
    return {
        "entities": entities,
        "temperature_profile": coordinator.settings["temperature_profile"],
        "setpoint_control_active": uses_setpoint(coordinator.settings),
        "effective_temperature_limits": {"outlet": outlet_floor, "return": return_floor},
        "mode": coordinator.mode,
        "control_type": coordinator.settings["control_type"],
        "ha_outage": coordinator.data.get("outage"),
        "last_calibration_attempt": coordinator.calibration_attempt,
        "limits": {key: value for key, value in coordinator.settings.items()
                   if isinstance(value, (int, float))},
        "timezone": str(coordinator.zone),
        "matrix_percent": [probability(cell, now, half_life) for cell in model["profile"]],
        "model": model,
    }
