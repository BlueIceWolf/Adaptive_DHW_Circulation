"""Decide when to request and release a supplementary pump run."""

from dataclasses import dataclass
from datetime import datetime

ACTIVE_MODES = ("manual", "automatic")
MIN_CONTROL_PAUSE = 60
MAX_CONTROL_RUN = 600
FEEDBACK_TIMEOUT = 20
TARGET_HOLD_SECONDS = 8
RESTART_MARGIN = 0.3


@dataclass
class Request:
    started: float
    duration: int
    pump_seen_at: float | None = None
    stop_reason: str | None = None
    release_attempts: int = 0
    target_since: float | None = None


def control_switch(config):
    entity_id = config.get("control_switch") or config.get("pump")
    return entity_id if isinstance(entity_id, str) and entity_id.startswith("switch.") else None


def control_ready(config):
    return bool(config.get("direct_control_approved") and config.get("outlet")
                and control_switch(config))


def target_temperature(config):
    return max(55, config["return_floor"], config["return_target"])


def minimum_outlet(config):
    return max(60, config["outlet_floor"], target_temperature(config))


def temperature_advice(config, setpoint):
    minimum = minimum_outlet(config)
    target = target_temperature(config)
    if setpoint is None:
        return f"Austrittsgrenze {minimum:g} °C · Rücklaufziel {target:g} °C · Sollwert fehlt"
    if setpoint < minimum:
        return f"WW-Soll {setpoint:g} °C liegt unter der Austrittsgrenze von {minimum:g} °C"
    return (f"WW-Soll {setpoint:g} °C · Austrittsgrenze {minimum:g} °C"
            f" · Rücklaufziel {target:g} °C")


def supply_ok(reading, config):
    temperatures = (reading.tank, reading.return_temp, reading.outlet)
    return (
        all(value is not None and 0 <= value <= 95 for value in temperatures)
        and reading.outlet >= minimum_outlet(config)
        and (reading.raw_outlet is None or reading.raw_outlet >= minimum_outlet(config))
    )


def start_block(reading, config, off_seconds):
    if reading.pump is None:
        return "Pumpenstatus fehlt"
    if reading.pump:
        return "Pumpe läuft bereits"
    if not supply_ok(reading, config):
        return "Warmwasser zu kühl oder Messwert fehlt"
    if reading.dhw_setpoint is not None and reading.dhw_setpoint < minimum_outlet(config):
        return "Warmwasser-Sollwert unter der Austrittsgrenze"
    if reading.return_temp >= target_temperature(config) - RESTART_MARGIN:
        return "Rücklauf bereits warm"
    if off_seconds is None or off_seconds < max(MIN_CONTROL_PAUSE, config["min_pause"]):
        return "Mindestpause läuft"
    if config.get("heating") and reading.heating is not False:
        return "Warmwasserbereitung aktiv oder Status fehlt"
    return None


def automatic_trigger(reading, data, config, now: datetime, last_triggers):
    if reading.presence is False or data.get("learning_progress", 0) < 100:
        return None
    if config.get("presence") and reading.presence is None:
        return None
    if data.get("demand") is True and data.get("confidence") == 100:
        trigger = ("demand", data.get("draw_started"))
        if trigger[1] is not None and trigger[1] != last_triggers.get(trigger[0]):
            return trigger
    next_demand = data.get("next_demand")
    runtime = data.get("learned_runtime")
    if next_demand is not None and runtime is not None:
        trigger = ("prediction", next_demand.timestamp())
        lead = min(runtime, config["max_run"], MAX_CONTROL_RUN)
        if (trigger[1] != last_triggers.get(trigger[0])
                and 0 <= (next_demand - now).total_seconds() <= lead):
            return trigger
    return None


def step_request(request, reading, config, elapsed):
    """Use pump feedback and monotonic time for an issued request."""
    if request.stop_reason is not None:
        return request.stop_reason
    if reading.pump and request.pump_seen_at is None:
        request.pump_seen_at = elapsed
    if not supply_ok(reading, config) or reading.pump is None:
        return "Messwert fehlt oder Warmwasser zu kühl"
    if elapsed >= request.duration:
        return "Maximale Zusatzlaufzeit erreicht"
    if not reading.pump and (request.pump_seen_at is not None or elapsed >= FEEDBACK_TIMEOUT):
        return "Keine Pumpenrückmeldung"
    if reading.return_temp < target_temperature(config) or request.pump_seen_at is None:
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

    async def start(self, at, trigger=None):
        if self.request or self.locked:
            return
        duration = min(int(self.config["max_run"]), MAX_CONTROL_RUN)
        self.request = Request(at, duration)
        self.last_request = at
        if trigger:
            self.last_triggers[trigger[0]] = trigger[1]
        try:
            await self.invoke(True)
        except Exception:
            self.locked = True
            await self.release("Startanforderung fehlgeschlagen")
            return
        self.status = "Zusatzlauf angefordert"

    async def tick(self, reading, at):
        if self.request:
            reason = step_request(self.request, reading, self.config, at - self.request.started)
            if reason:
                await self.release(reason)
            elif self.request.pump_seen_at is not None:
                self.status = "Zusatzlauf aktiv"

    async def release(self, reason):
        if self.request is None:
            return
        self.request.stop_reason = reason
        self.request.release_attempts += 1
        try:
            await self.invoke(False)
        except Exception:
            self.status = "Zusatzanforderung konnte nicht beendet werden"
            self.locked = True
            if self.request.release_attempts >= 3:
                self.request = None
            return
        self.request = None
        self.status = reason
