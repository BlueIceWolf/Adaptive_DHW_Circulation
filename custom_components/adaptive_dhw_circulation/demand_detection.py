"""Estimate demand from direct flow or consistent thermal evidence."""

from .thermal_model import slope


def detect(reading, previous, seconds, pump_quiet, config):
    """Return positive confidence, zero for observed quiet, or None."""
    if reading.flow is not None:
        return 100 if reading.flow >= config["flow_threshold"] else 0
    if (not pump_quiet or reading.heating is True or previous is None
            or (config.get("heating") and reading.heating is None)
            or not 10 <= seconds <= 180 or reading.outlet is None
            or previous.outlet is None or reading.tank is None):
        return None
    outlet_rate = slope(previous.outlet, reading.outlet, seconds)
    return_rate = slope(previous.return_temp, reading.return_temp, seconds)
    tank_rate = slope(previous.tank, reading.tank, seconds)
    if reading.heating is None and (tank_rate is None or tank_rate > -0.25):
        return None
    rise = reading.outlet - previous.outlet
    if (rise >= 0.7 and outlet_rate >= 1.3
            and abs(reading.tank - reading.outlet) <= 20
            and (return_rate is None or return_rate < 0.7)):
        return 85 if tank_rate is not None and tank_rate <= -0.25 else 70
    # A quiet pipe sensor cannot rule out a short draw between reports.
    return None
