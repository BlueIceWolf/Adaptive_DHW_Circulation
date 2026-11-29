"""Configure a separate observer for each circulation circuit."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import selector

from .const import DEFAULTS, DOMAIN, TEMPERATURE_KEYS
from .controller import MAX_CONTROL_RUN, control_ready

SENSORS = {
    **dict.fromkeys(TEMPERATURE_KEYS, ["sensor"]),
    "pump": ["switch", "binary_sensor", "script"],
    "flow": ["sensor"],
    "pump_feedback": ["binary_sensor", "switch"],
    "heating": ["binary_sensor", "switch"],
    "presence": ["person", "device_tracker", "binary_sensor", "group"],
    "power": ["sensor"],
}
REQUIRED = {"tank", "return", "pump"}
CONTROL_KEYS = ("start_request", "stop_request")
RANGES = {
    "outlet_floor": (40, 80, 1), "return_floor": (35, 80, 1),
    "return_target": (35, 80, 1), "max_age": (30, 3600, 1),
    "min_run": (5, 900, 1), "max_run": (10, 3600, 1),
    "min_pause": (0, 3600, 1), "max_pause": (0, 28800, 1),
    "flow_threshold": (0.1, 40, 0.1), "half_life": (7, 180, 1),
    "observe_days": (14, 90, 1), "prediction_threshold": (30, 95, 1),
}


def schema(title=False, limits=False):
    fields = {vol.Required("title"): selector.TextSelector()} if title else {}
    for key, domains in SENSORS.items():
        field = vol.Required if key in REQUIRED else vol.Optional
        filters = [
            selector.EntityFilterSelectorConfig(domain=domain, device_class="temperature")
            if key in TEMPERATURE_KEYS else selector.EntityFilterSelectorConfig(domain=domain)
            for domain in domains
        ]
        fields[field(key)] = selector.EntitySelector(selector.EntitySelectorConfig(filter=filters))
    if limits:
        for key in CONTROL_KEYS:
            fields[vol.Optional(key)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain="script"))
        fields[vol.Required("control_approved", default=False)] = selector.BooleanSelector()
        for key, (minimum, maximum, step) in RANGES.items():
            fields[vol.Required(key)] = selector.NumberSelector(selector.NumberSelectorConfig(
                min=minimum, max=maximum, step=step, mode=selector.NumberSelectorMode.BOX,
            ))
    return vol.Schema(fields)


def validate(values):
    if values["pump"].startswith("script.") and not values.get("pump_feedback"):
        return {"pump_feedback": "feedback_required"}
    temps = [values[k] for k in ("tank", "return", "outlet") if values.get(k)]
    if len(temps) != len(set(temps)):
        return {"base": "duplicate_temperature"}
    if "min_run" in values and (values["min_run"] > values["max_run"]
            or values["return_target"] < values["return_floor"]
            or values["outlet_floor"] < values["return_floor"]
            or 0 < values["max_pause"] < values["min_pause"]):
        return {"base": "invalid_limits"}
    return {}


class CirculationConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    @staticmethod
    def async_get_options_flow(config_entry):
        return CirculationOptionsFlow()

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            errors = validate(user_input)
            if not errors:
                values = {key: val for key, val in user_input.items() if key != "title"}
                observed_pump = values.get("pump_feedback") or values["pump"]
                self._async_abort_entries_match({"tank": values["tank"],
                                                 "return": values["return"],
                                                 "observed_pump": observed_pump})
                return self.async_create_entry(title=user_input["title"],
                                               data={**values, "observed_pump": observed_pump})
        return self.async_show_form(
            step_id="user", data_schema=self.add_suggested_values_to_schema(
                schema(title=True), user_input or {}),
            errors=errors,
        )


class CirculationOptionsFlow(config_entries.OptionsFlowWithReload):
    def _control_errors(self, values):
        if not values.get("control_approved"):
            return {}
        if not control_ready(values) or values["min_run"] > MAX_CONTROL_RUN:
            return {"base": "invalid_control"}
        scripts = {values[key] for key in CONTROL_KEYS}
        pump = values.get("pump_feedback") or values["pump"]
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.entry_id == self.config_entry.entry_id:
                continue
            config = {**entry.data, **entry.options}
            if control_ready(config) and (
                scripts.intersection(config[key] for key in CONTROL_KEYS)
                or pump == (config.get("pump_feedback") or config.get("pump"))
            ):
                return {"base": "duplicate_control"}
        return {}

    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            errors = validate(user_input) or self._control_errors(user_input)
            if not errors:
                # Store explicit empties so a removed optional input stays removed.
                return self.async_create_entry(
                    data={**dict.fromkeys((*SENSORS, *CONTROL_KEYS)), **user_input},
                )
        values = user_input or {**DEFAULTS, **self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema(limits=True), values),
            errors=errors,
        )
