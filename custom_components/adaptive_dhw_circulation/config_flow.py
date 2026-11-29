"""Configure a separate observer for each circulation circuit."""

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import selector

from .const import DEFAULTS, DOMAIN, PROFILE_DVGW, PROFILE_INDIVIDUAL, TEMPERATURE_KEYS
from .controller import MAX_CONTROL_RUN, control_ready, control_switch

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
OPTIONAL_NUMBERS = {"dhw_setpoint": (30, 80, 0.5)}
RANGES = {
    "hysteresis": (1, 10, 0.5),
    "outlet_tolerance": (0, 10, 0.1),
    "tank_offset": (-2, 2, 0.1), "outlet_offset": (-2, 2, 0.1),
    "return_offset": (-2, 2, 0.1),
    "outlet_floor": (40, 80, 1), "return_floor": (35, 80, 1),
    "return_target": (35, 80, 1), "max_age": (30, 3600, 1),
    "min_run": (5, 900, 1), "max_run": (10, 3600, 1),
    "min_pause": (0, 3600, 1), "max_pause": (0, 28800, 1),
    "flow_threshold": (0.1, 40, 0.1), "half_life": (7, 180, 1),
    "prediction_threshold": (30, 95, 1),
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
        fields[vol.Required("control_type")] = selector.SelectSelector(
            selector.SelectSelectorConfig(options=["standalone", "supplementary"],
                                          translation_key="control_type"))
        fields[vol.Required("base_temperature")] = selector.BooleanSelector()
        fields[vol.Required("comfort_start")] = selector.TimeSelector()
        fields[vol.Required("comfort_end")] = selector.TimeSelector()
        fields[vol.Optional("second_start")] = selector.TimeSelector()
        fields[vol.Optional("second_end")] = selector.TimeSelector()
        fields[vol.Required("temperature_profile")] = selector.SelectSelector(
            selector.SelectSelectorConfig(options=[PROFILE_DVGW, PROFILE_INDIVIDUAL],
                                          translation_key="temperature_profile"))
        fields[vol.Optional("control_switch")] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="switch"))
        fields[vol.Required("direct_control_approved", default=False)] = selector.BooleanSelector()
        fields[vol.Required("use_dhw_setpoint", default=False)] = selector.BooleanSelector()
        fields[vol.Optional("dhw_setpoint_entity")] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=["number", "input_number", "sensor"]))
        for key, (minimum, maximum, step) in {**RANGES, **OPTIONAL_NUMBERS}.items():
            field = vol.Optional if key in OPTIONAL_NUMBERS else vol.Required
            fields[field(key)] = selector.NumberSelector(selector.NumberSelectorConfig(
                min=minimum, max=maximum, step=step, mode=selector.NumberSelectorMode.BOX,
            ))
    return vol.Schema(fields)


def validate(values):
    if bool(values.get("second_start")) != bool(values.get("second_end")):
        return {"base": "incomplete_window"}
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
                values["control_type"] = "standalone"
                values["temperature_profile"] = PROFILE_INDIVIDUAL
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
        if not values.get("direct_control_approved"):
            return {}
        if not control_ready(values) or values["min_run"] > MAX_CONTROL_RUN:
            return {"base": "invalid_control"}
        channels = {control_switch(values), values.get("pump_feedback") or values["pump"]}
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.entry_id == self.config_entry.entry_id:
                continue
            config = {**entry.data, **entry.options}
            if control_ready(config) and channels.intersection(
                {control_switch(config), config.get("pump_feedback") or config.get("pump")}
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
                    data={**dict.fromkeys((*SENSORS, "control_switch", "dhw_setpoint_entity",
                                         *OPTIONAL_NUMBERS)), **user_input},
                )
        values = user_input or {**DEFAULTS, **self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema(limits=True), values),
            errors=errors,
        )
