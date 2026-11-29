"""Read-only temperature and equipment checks."""

from .const import PROFILE_DVGW
from .controller import comfort_target, monitoring_limits, needs_warmup, start_block, uses_setpoint

def hygiene_issues(reading, config, off_seconds):
    """Report each monitored condition even when another sensor is missing."""
    if config.get("temperature_profile") != PROFILE_DVGW:
        return []
    outlet, ret = monitoring_limits(config)
    issues = []
    for value, limit, missing, low in (
        (reading.outlet, outlet, "Austrittstemperatur fehlt", "Austritt unter Prüfgrenze"),
        (reading.return_temp, ret, "Rücklauftemperatur fehlt", "Rücklauf unter Prüfgrenze"),
    ):
        if value is None:
            issues.append(missing)
        elif value < limit:
            issues.append(low)
    if config["max_pause"] and off_seconds is not None and off_seconds > config["max_pause"]:
        issues.append("Pumpenpause über Prüfgrenze")
    return issues


def hygiene_status(reading, config, off_seconds):
    if reading.return_temp is None:
        return "Rücklauftemperatur fehlt"
    if reading.outlet is None:
        return "Austrittstemperatur fehlt"
    outlet_floor, return_floor = monitoring_limits(config)
    if reading.outlet < outlet_floor:
        return "Austritt unter Prüfgrenze"
    if reading.return_temp < return_floor:
        return "Rücklauf unter Prüfgrenze"
    if config["max_pause"] and off_seconds is not None:
        if off_seconds > config["max_pause"]:
            return "Pumpenpause über Prüfgrenze"
    return "Messwerte im eingestellten Bereich"


def simulation(reading, config, run, off_seconds, demand, prediction_in, lead):
    if reading.pump is None or reading.return_temp is None or reading.tank is None:
        return "Messwert oder Pumpenstatus fehlt"
    apply_control_limits = uses_setpoint(config) or config.get("temperature_profile") == PROFILE_DVGW
    target = comfort_target(reading, config) if apply_control_limits else config["return_target"]
    if reading.pump:
        if run and run["seconds"] >= config["max_run"]:
            return "Maximale Laufzeit erreicht"
        if run and run["seconds"] >= config["min_run"]:
            if (target is not None and not needs_warmup(reading, config)
                    and reading.return_temp >= target):
                return "Rücklaufziel erreicht"
        return "Pumpenlauf beobachten"
    if config["max_pause"] and off_seconds is not None:
        if off_seconds >= config["max_pause"]:
            return "Maximale Pause erreicht"
    if apply_control_limits:
        blocked = start_block(reading, config, off_seconds, detailed=False)
        if blocked:
            return blocked
    elif reading.return_temp >= config["return_target"]:
        return "Rücklauf bereits warm"
    supply = reading.outlet if reading.outlet is not None else reading.tank
    if not apply_control_limits and supply < config["return_target"]:
        return "Warmwasser unter Rücklaufziel"
    if off_seconds is None or off_seconds < config["min_pause"]:
        return "Mindestpause wird geprüft"
    if demand:
        return "Start bei erkannter Entnahme"
    if prediction_in is not None and lead is not None and prediction_in <= lead:
        return "Start vor erwartetem Bedarf"
    return "Anlauf vom warmen Speicher möglich" if needs_warmup(reading, config) else "Bereitschaft"
