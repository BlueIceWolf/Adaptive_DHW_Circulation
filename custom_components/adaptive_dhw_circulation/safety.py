"""Read-only temperature and equipment checks."""

from .controller import comfort_target, start_block

def hygiene_status(reading, config, off_seconds):
    if reading.return_temp is None:
        return "Rücklauftemperatur fehlt"
    if reading.outlet is None:
        return "Austrittstemperatur fehlt"
    if reading.outlet < config["outlet_floor"]:
        return "Austritt unter Prüfgrenze"
    if reading.return_temp < config["return_floor"]:
        return "Rücklauf unter Prüfgrenze"
    if config["max_pause"] and off_seconds is not None:
        if off_seconds > config["max_pause"]:
            return "Pumpenpause über Prüfgrenze"
    return "Messwerte im eingestellten Bereich"


def simulation(reading, config, run, off_seconds, demand, prediction_in, lead):
    if reading.pump is None or reading.return_temp is None or reading.tank is None:
        return "Messwert oder Pumpenstatus fehlt"
    target = comfort_target(reading, config) if config.get("use_dhw_setpoint") else config["return_target"]
    if reading.pump:
        if run and run["seconds"] >= config["max_run"]:
            return "Maximale Laufzeit erreicht"
        if run and run["seconds"] >= config["min_run"]:
            if target is not None and reading.return_temp >= target:
                return "Rücklaufziel erreicht"
        return "Pumpenlauf beobachten"
    if config["max_pause"] and off_seconds is not None:
        if off_seconds >= config["max_pause"]:
            return "Maximale Pause erreicht"
    if config.get("use_dhw_setpoint"):
        blocked = start_block(reading, config, off_seconds)
        if blocked:
            return blocked
    elif reading.return_temp >= config["return_target"]:
        return "Rücklauf bereits warm"
    supply = reading.outlet if reading.outlet is not None else reading.tank
    if not config.get("use_dhw_setpoint") and supply < config["return_target"]:
        return "Warmwasser unter Rücklaufziel"
    if off_seconds is None or off_seconds < config["min_pause"]:
        return "Mindestpause wird geprüft"
    if demand:
        return "Start bei erkannter Entnahme"
    if prediction_in is not None and lead is not None and prediction_in <= lead:
        return "Start vor erwartetem Bedarf"
    return "Bereitschaft"
