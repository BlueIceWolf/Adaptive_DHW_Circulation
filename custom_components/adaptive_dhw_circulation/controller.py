"""Plan circulation and supervise feedback for bounded pump runs."""

from dataclasses import dataclass
from datetime import datetime

from .const import DEFAULTS, DVGW_OUTLET, DVGW_RETURN, PROFILE_DVGW

ACTIVE_MODES = ("manual", "automatic")
MIN_CONTROL_PAUSE = 60
MAX_CONTROL_RUN = 600
FEEDBACK_TIMEOUT = 20
TARGET_HOLD_SECONDS = 8
OUTLET_WARMUP_LIMIT = 60
RESTART_MARGIN = 0.3
RETURN_SETPOINT_MARGIN = 5
RETURN_APPROACH = 3
INITIAL_LEAD = 120


@dataclass
class Request:
    started: float
    duration: int
    pump_seen_at: float | None = None
    stop_reason: str | None = None
    release_attempts: int = 0
    target_since: float | None = None
    target: float | None = None
    warming_outlet: bool = False
    trigger: str | None = None


def standalone(config):
    return config.get("control_type") == "standalone"


def continuous(config):
    return standalone(config) and config.get("temperature_profile") == PROFILE_DVGW


def within_window(clock, start, end):
    start, end = start[:5], end[:5]
    if start == end:
        return True
    if start < end:
        return start <= clock < end
    return clock >= start or clock < end


def comfort_window(config, now):
    clock = now.strftime("%H:%M")
    windows = config.get("comfort_windows")
    if isinstance(windows, list) and len(windows) == 7:
        # An overnight interval belongs to the day on which it starts.
        today = windows[now.weekday()]
        yesterday = windows[(now.weekday() - 1) % 7]
        def active(items, current, *, after_midnight=False):
            for item in (items if isinstance(items, list) else ()):
                if not isinstance(item, dict) or not item.get("enabled", True):
                    continue
                start, end = item.get("start"), item.get("end")
                if not isinstance(start, str) or not isinstance(end, str):
                    continue
                start, end = start[:5], end[:5]
                if start == end:
                    return True
                if start < end and not after_midnight and start <= current < end:
                    return True
                if start > end and ((not after_midnight and current >= start)
                                    or (after_midnight and current < end)):
                    return True
            return False
        return active(today, clock) or active(yesterday, clock, after_midnight=True)
    if within_window(clock, config["comfort_start"], config["comfort_end"]):
        return True
    start, end = config.get("second_start"), config.get("second_end")
    return bool(start and end and within_window(clock, start, end))


def control_switch(config):
    entity_id = config.get("control_switch") or config.get("pump")
    return entity_id if isinstance(entity_id, str) and entity_id.startswith("switch.") else None


def control_ready(config):
    return bool(config.get("direct_control_approved") and config.get("outlet")
                and control_switch(config))


def available_modes(config):
    return ["observe", "off", *ACTIVE_MODES] if control_ready(config) else ["observe", "off"]


def restore_mode(saved_mode, config):
    if saved_mode in available_modes(config):
        return saved_mode
    return "observe"


def uses_setpoint(config):
    return bool(config.get("use_dhw_setpoint") and config.get("temperature_profile") != PROFILE_DVGW)


def monitoring_limits(config):
    outlet, return_temp = config["outlet_floor"], config["return_floor"]
    if config.get("temperature_profile") == PROFILE_DVGW:
        return max(outlet, DVGW_OUTLET), max(return_temp, DVGW_RETURN)
    return outlet, return_temp


def target_temperature(config):
    return max(monitoring_limits(config)[1], config["return_target"])


def minimum_outlet(config):
    return max(monitoring_limits(config)[0], target_temperature(config))


def comfort_target(reading, config, *, use_tank=False):
    if not uses_setpoint(config):
        return target_temperature(config)
    supply = reading.tank if use_tank else outlet_temperature(reading)
    if reading.dhw_setpoint is None or supply is None:
        return None
    return round(min(config["return_target"], reading.dhw_setpoint - RETURN_SETPOINT_MARGIN,
                     supply - RETURN_APPROACH), 1)


def supplementary_outlet_minimum(config, setpoint):
    return setpoint - config.get("outlet_tolerance", DEFAULTS["outlet_tolerance"])


def outlet_temperature(reading):
    if reading.outlet is None or reading.raw_outlet is None:
        return reading.outlet
    return min(reading.outlet, reading.raw_outlet)


def needs_warmup(reading, config):
    outlet = outlet_temperature(reading)
    if standalone(config) and not uses_setpoint(config):
        return outlet is not None and outlet < minimum_outlet(config)
    return (uses_setpoint(config) and reading.dhw_setpoint is not None and outlet is not None
            and outlet < supplementary_outlet_minimum(config, reading.dhw_setpoint))


def temperature_advice(config, reading):
    setpoint = reading.dhw_setpoint
    if uses_setpoint(config):
        if setpoint is None:
            return "Warmwasser-Sollwert fehlt"
        minimum = supplementary_outlet_minimum(config, setpoint)
        return f"WW-Soll {setpoint:g} °C · Start ab {minimum:g} °C an Speicher oder Austritt"
    minimum = minimum_outlet(config)
    target = target_temperature(config)
    if setpoint is None:
        return f"Austrittsgrenze {minimum:g} °C · Rücklaufziel {target:g} °C · Sollwert fehlt"
    if setpoint < minimum:
        return f"WW-Soll {setpoint:g} °C liegt unter der Austrittsgrenze von {minimum:g} °C"
    return (f"WW-Soll {setpoint:g} °C · Austrittsgrenze {minimum:g} °C"
            f" · Rücklaufziel {target:g} °C")


def supply_block(reading, config, *, running=False, warmup=False, detailed=False):
    temperatures = (reading.tank, reading.return_temp, outlet_temperature(reading))
    if not all(value is not None and 0 <= value <= 95 for value in temperatures):
        return "Temperaturmesswert fehlt oder ist ungültig"
    if uses_setpoint(config):
        if reading.dhw_setpoint is None:
            return "Warmwasser-Sollwert fehlt"
        minimum = supplementary_outlet_minimum(config, reading.dhw_setpoint) - (1 if running else 0)
    else:
        minimum = minimum_outlet(config)
    supply = reading.tank if warmup else outlet_temperature(reading)
    if supply < minimum:
        label = "Warmwasserspeicher" if warmup else "Warmwasseraustritt"
        if detailed:
            return f"{label} {supply:g} °C · benötigt mindestens {minimum:g} °C"
        return f"{label} zu kühl" if running else f"{label} unter Startgrenze"
    return None


def start_block(reading, config, off_seconds, *, detailed=True):
    if reading.pump is None:
        return "Pumpenstatus fehlt"
    if reading.pump:
        return "Pumpe läuft bereits"
    warmup = needs_warmup(reading, config)
    if blocked := supply_block(reading, config, warmup=warmup, detailed=detailed):
        return blocked
    if (not uses_setpoint(config) and reading.dhw_setpoint is not None
            and reading.dhw_setpoint < minimum_outlet(config)):
        return "Warmwasser-Sollwert unter der Austrittsgrenze"
    if reading.return_temp >= comfort_target(reading, config, use_tank=warmup) - RESTART_MARGIN:
        return "Rücklauf bereits warm"
    if off_seconds is None or off_seconds < max(MIN_CONTROL_PAUSE, config["min_pause"]):
        return "Mindestpause läuft"
    if config.get("heating") and reading.heating is not False:
        return "Warmwasserbereitung aktiv oder Status fehlt"
    return None


def automatic_trigger(reading, data, config, now: datetime, last_triggers):
    if standalone(config) and data.get("calibration_due") and not reading.heating and (
            reading.flow is None or reading.flow < config["flow_threshold"]) and not data.get("demand"):
        return ("calibration", now.timestamp())
    if reading.presence is False:
        return None
    if (data.get("demand") is True and (
            (data.get("confidence") == 100 and reading.flow is not None
             and reading.flow >= config["flow_threshold"])
            or (reading.flow is None and data.get("confidence") in (70, 85)))):
        trigger = ("demand", data.get("draw_started"))
        if trigger[1] is not None and trigger[1] != last_triggers.get(trigger[0]):
            return trigger
    next_demand = data.get("next_demand")
    runtime = data.get("learned_runtime")
    if next_demand is not None:
        trigger = ("prediction", next_demand.timestamp())
        lead = min(runtime if runtime is not None else INITIAL_LEAD, config["max_run"], MAX_CONTROL_RUN)
        if (trigger[1] != last_triggers.get(trigger[0])
                and 0 <= (next_demand - now).total_seconds() <= lead):
            return trigger
    if standalone(config) and config["base_temperature"] and comfort_window(config, now):
        target = comfort_target(reading, config, use_tank=needs_warmup(reading, config))
        if target is not None and reading.return_temp is not None:
            if reading.return_temp <= target - config["hysteresis"]:
                return ("temperature", now.timestamp())
    return None


def step_request(request, reading, config, elapsed):
    """Use pump feedback and monotonic time for an issued request."""
    if request.stop_reason is not None:
        return request.stop_reason
    if reading.pump and request.pump_seen_at is None:
        request.pump_seen_at = elapsed
    if reading.pump is None:
        return "Pumpenstatus fehlt"
    if elapsed >= request.duration:
        return "Maximale Pumpenlaufzeit erreicht"
    if not reading.pump and (request.pump_seen_at is not None or elapsed >= FEEDBACK_TIMEOUT):
        return "Keine Pumpenrückmeldung"
    if request.warming_outlet:
        if reading.pump and not supply_block(reading, config):
            request.warming_outlet = False
            request.target = comfort_target(reading, config)
        elif blocked := supply_block(reading, config, running=True, warmup=True):
            return blocked
        elif elapsed >= (request.duration if standalone(config) else OUTLET_WARMUP_LIMIT):
            return "Austritt blieb beim Anlauf zu kühl"
        else:
            return None
    elif blocked := supply_block(reading, config, running=True):
        return blocked
    target = request.target if request.target is not None else comfort_target(reading, config)
    if reading.return_temp < target or request.pump_seen_at is None:
        request.target_since = None
    elif request.target_since is None:
        request.target_since = elapsed
    if (request.target_since is not None and elapsed - request.target_since >= TARGET_HOLD_SECONDS
            and elapsed - request.pump_seen_at >= config["min_run"]):
        return "Rücklaufziel erreicht"
    return None


class PumpControl:
    """Track ownership of the auxiliary request across service calls."""

    def __init__(self, config, invoke):
        self.config = config
        self.invoke = invoke
        self.request = None
        self.status = None
        self.locked = False
        self.last_triggers = {}
        self.last_request = None

    async def start(self, at, trigger=None, *, reading=None, estimate=None):
        if self.request or self.locked:
            return
        duration = min(int(self.config["max_run"]), MAX_CONTROL_RUN)
        if standalone(self.config) and estimate is not None and estimate > 0:
            # Allow for transport delay, sensor reporting and target hold.
            duration = min(duration, max(int(estimate * 1.5) + 30,
                                         int(self.config["min_run"]) + TARGET_HOLD_SECONDS))
        warmup = reading is not None and needs_warmup(reading, self.config)
        target = comfort_target(reading, self.config) if reading is not None and not warmup else None
        self.request = Request(at, duration, target=target, warming_outlet=warmup,
                               trigger=trigger[0] if trigger else "manual")
        self.last_request = at
        if trigger:
            self.last_triggers[trigger[0]] = trigger[1]
        try:
            await self.invoke(True)
        except Exception:
            self.locked = True
            await self.release("Startanforderung fehlgeschlagen")
            return
        self.status = "Pumpenlauf angefordert"

    async def tick(self, reading, at):
        if self.request:
            reason = step_request(self.request, reading, self.config, at - self.request.started)
            if reason:
                await self.release(reason)
                if standalone(self.config) and reason in {
                    "Maximale Pumpenlaufzeit erreicht", "Austritt blieb beim Anlauf zu kühl",
                    "Keine Pumpenrückmeldung", "Pumpenstatus fehlt",
                }:
                    self.status = "Störung: " + reason
            elif self.request.warming_outlet:
                self.status = "Anlauf · Austritt wird warm"
            elif self.request.pump_seen_at is not None:
                self.status = "Pumpenlauf aktiv"

    async def release(self, reason):
        if self.request is None:
            return
        self.request.stop_reason = reason
        self.request.release_attempts += 1
        try:
            await self.invoke(False)
        except Exception:
            self.status = "Pumpenlauf konnte nicht beendet werden"
            self.locked = True
            if self.request.release_attempts >= 3:
                self.request = None
            return
        self.request = None
        self.status = reason
