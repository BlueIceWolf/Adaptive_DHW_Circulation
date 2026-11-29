"""Adaptive hot-water circulation configuration."""

DOMAIN = "adaptive_dhw_circulation"
PROFILE_DVGW = "dvgw"
PROFILE_INDIVIDUAL = "individual"
DVGW_OUTLET = 60
DVGW_RETURN = 55
DEFAULTS = {
    "temperature_profile": PROFILE_INDIVIDUAL,
    "control_type": "supplementary",
    "base_temperature": True,
    "hysteresis": 3,
    "comfort_start": "00:00:00",
    "comfort_end": "00:00:00",
    "outlet_floor": 60,
    "outlet_tolerance": 5.5,
    "tank_offset": 0,
    "outlet_offset": 0,
    "return_offset": 0,
    "return_floor": 55,
    "return_target": 55,
    "max_age": 300,
    "min_run": 30,
    "max_run": 600,
    "min_pause": 180,
    "max_pause": 0,
    "flow_threshold": 0.4,
    "half_life": 28,
    "observe_days": 14,
    "prediction_threshold": 65,
}
TEMPERATURE_KEYS = ("tank", "return", "outlet", "room", "outdoor")
INPUT_KEYS = (*TEMPERATURE_KEYS, "pump", "flow", "heating", "presence", "power")
