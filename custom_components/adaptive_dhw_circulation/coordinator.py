"""Connect Home Assistant states to the observation model."""

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
import hashlib
import json
import logging
from math import isfinite
from time import monotonic

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import DEFAULTS, DOMAIN, INPUT_KEYS
from .controller import (
    ACTIVE_MODES, MIN_CONTROL_PAUSE, PumpControl, automatic_trigger,
    comfort_target, control_ready, control_switch, needs_warmup, start_block, temperature_advice,
)
from .observer import Observer, Reading, initial_data

_LOGGER = logging.getLogger(__name__)


class CirculationCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, name=entry.title, config_entry=entry)
        self.settings = {**DEFAULTS, **entry.data, **entry.options}
        self.zone = dt_util.get_time_zone(hass.config.time_zone)
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.observer = None
        self.mode = "observe"
        self.mode_dirty = False
        self.removers = []
        self.save_lock = asyncio.Lock()
        self.control_lock = asyncio.Lock()
        self.control = PumpControl(self.settings, self._set_pump_switch)
        self.control_closed = False
        self.revision = hashlib.sha256(json.dumps({
            key: self.settings.get(key) for key in
            (*INPUT_KEYS, "pump_feedback", "return_target", "flow_threshold", "max_age",
             *(key for key in ("tank_offset", "outlet_offset", "return_offset")
               if self.settings[key]))
        }, sort_keys=True).encode()).hexdigest()

    async def async_initialize(self):
        saved = await self.store.async_load() or {}
        data = saved.get("model") if saved.get("inputs") == self.revision else None
        self.observer = Observer(self.settings, self.zone, data or initial_data())
        self.mode = "off" if saved.get("mode") == "off" else "observe"
        self._sample(dt_util.utcnow())
        ids = [self.settings.get(key) for key in (*INPUT_KEYS, "pump_feedback", "dhw_setpoint_entity")]
        self.removers = [
            async_track_time_interval(self.hass, self._sample, timedelta(seconds=30)),
            async_track_time_interval(self.hass, self._save_tick, timedelta(minutes=2)),
            async_track_state_change_event(self.hass, list(dict.fromkeys(filter(None, ids))),
                                           self._changed),
            self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._save_on_stop),
        ]

        if control_ready(self.settings):
            self.removers.append(async_track_time_interval(
                self.hass, self._control_tick, timedelta(seconds=2)))

    @property
    def modes(self):
        return ["observe", "off", *ACTIVE_MODES] if control_ready(self.settings) else [
            "observe", "off",
        ]

    @callback
    def unsubscribe(self):
        for remove in self.removers:
            remove()
        self.removers.clear()

    @callback
    def _changed(self, event):
        changed = event.data["entity_id"]
        keys = ("tank", "return", "outlet", "pump", "pump_feedback", "flow",
                "heating", "presence", "dhw_setpoint_entity")
        if changed in {self.settings.get(key) for key in keys}:
            self._sample(dt_util.utcnow(), periodic=False)

    @callback
    def _sample(self, now, *, periodic=True):
        if self.mode == "off":
            self.async_set_updated_data({"status": "Aus", "reason": "Beobachtung pausiert"})
            return
        reading = self._read(now)
        if self.control.request:
            reading = replace(reading, command=None)
        data = self.observer.update(reading, now, periodic=periodic)
        data["status"] = {"manual": "Manuell", "automatic": "Automatik"}.get(
            self.mode, "Beobachtung")
        data["control_status"] = self._control_status(data)
        data["dhw_setpoint"] = reading.dhw_setpoint
        data["temperature_advice"] = temperature_advice(self.settings, reading)
        data["supplementary_return_target"] = (
            self.control.request.target if self.control.request is not None
            else (None if needs_warmup(reading, self.settings) else comfort_target(reading, self.settings))
        )
        self.async_set_updated_data(data)

    def _read(self, now):
        def state_for(key):
            entity_id = self.settings.get(key)
            return self.hass.states.get(entity_id) if entity_id else None

        def number(key, units, *, max_age=True):
            state = state_for(key)
            if state is None or state.state in {"unknown", "unavailable"}:
                return None
            age = (now - state.last_reported).total_seconds()
            if max_age and age > self.settings["max_age"]:
                return None
            unit = state.attributes.get("unit_of_measurement")
            if unit not in units:
                return None
            try:
                value = units[unit](float(state.state))
            except (TypeError, ValueError):
                return None
            return value if isfinite(value) else None

        def boolean(key):
            state = state_for(key)
            if state is None:
                return None
            if state.state in {"on", "home"}:
                return True
            if state.state in {"off", "not_home"} or (
                state.domain in {"person", "device_tracker"} and state.state
                not in {"on", "home", "unknown", "unavailable"}
            ):
                return False
            return None

        identity = float
        temp_units = {"°C": identity, "°F": lambda value: (value - 32) * 5 / 9,
                      "K": lambda value: value - 273.15}
        flow_units = {"L/min": identity, "l/min": identity,
                      "L/h": lambda value: value / 60, "l/h": lambda value: value / 60,
                      "m³/h": lambda value: value * 1000 / 60}
        def corrected(value, key):
            return round(value + self.settings[key], 2) if value is not None else None

        flow = number("flow", flow_units)
        outlet = number("outlet", temp_units)
        setpoint = number("dhw_setpoint_entity", {**temp_units, None: identity}, max_age=False)
        if setpoint is None or not 30 <= setpoint <= 80:
            setpoint = self.settings.get("dhw_setpoint")
        return Reading(
            tank=corrected(number("tank", temp_units), "tank_offset"),
            return_temp=corrected(number("return", temp_units), "return_offset"),
            outlet=corrected(outlet, "outlet_offset"), raw_outlet=outlet,
            dhw_setpoint=setpoint, flow=flow if flow is not None and flow >= 0 else None,
            pump=boolean("pump_feedback" if self.settings.get("pump_feedback") else "pump"),
            command=boolean("pump") if not self.settings["pump"].startswith("script.") else None,
            heating=boolean("heating"), presence=boolean("presence"),
            room=number("room", temp_units), outdoor=number("outdoor", temp_units),
            power=number("power", {"W": identity, "kW": lambda value: value * 1000}),
        )

    def _control_status(self, data=None):
        if self.control.locked:
            return f"Ansteuerung gesperrt · {self.control.status or 'Schaltfehler'}"
        data = data if data is not None else (self.data or {})
        if self.control.request is not None:
            return self.control.status or "Zusatzlauf angefordert"
        if self.mode == "automatic" and data.get("learning_progress", 0) < 100:
            return "Beobachtungszeit läuft"
        if self.mode in ACTIVE_MODES:
            return self.control.status or "Bereit für Zusatzlauf"
        if not control_ready(self.settings):
            return "Pumpenansteuerung unter Konfigurieren einrichten"
        return "Ansteuerung aus"

    def _publish_control(self):
        status = self._control_status()
        if self.data.get("control_status") != status:
            self.async_set_updated_data({**self.data, "control_status": status})

    async def _set_pump_switch(self, enabled):
        entity_id = control_switch(self.settings)
        service = "turn_on" if enabled else "turn_off"
        try:
            async with asyncio.timeout(8):
                await self.hass.services.async_call(
                    "switch", service, {"entity_id": entity_id}, blocking=True,
                )
                if not enabled:
                    while not self.hass.states.is_state(entity_id, "off"):
                        await asyncio.sleep(0.25)
        except Exception:
            _LOGGER.exception("%s: %s konnte nicht geschaltet werden", self.name, entity_id)
            raise

    def _blocked_start(self, reading, now, at, *, detailed=False):
        if self.control_closed or self.control.locked or self.control.request:
            return "Ansteuerung gesperrt oder Zusatzlauf bereits angefordert"
        if self.control.last_request is not None:
            if at - self.control.last_request < max(MIN_CONTROL_PAUSE, self.settings["min_pause"]):
                return "Mindestpause läuft"
        actuator = self.hass.states.get(control_switch(self.settings))
        if actuator is None or actuator.state not in {"on", "off"}:
            return "Pumpenschalter nicht erreichbar"
        if actuator.state == "on":
            return "Pumpenschalter ist bereits eingeschaltet"
        off_at = self.observer.off_at
        off_seconds = now.timestamp() - off_at if off_at is not None else None
        return start_block(reading, self.settings, off_seconds, detailed=detailed)

    async def _control_tick(self, _now):
        if self.mode not in ACTIVE_MODES and self.control.request is None:
            return
        if self.control_lock.locked():
            return
        async with self.control_lock:
            if self.control_closed:
                return
            now, at = dt_util.utcnow(), monotonic()
            reading = self._read(now)
            if self.control.request:
                await self.control.tick(reading, at)
            elif self.mode == "automatic":
                trigger = automatic_trigger(reading, self.data, self.settings, now,
                                            self.control.last_triggers)
                if trigger and not self._blocked_start(reading, now, at):
                    await self.control.start(at, trigger, reading=reading)
            self._publish_control()

    async def async_request_now(self):
        async with self.control_lock:
            if self.mode not in ACTIVE_MODES:
                raise HomeAssistantError("Wähle zuerst den Betriebsmodus Manuell oder Automatik.")
            now, at = dt_util.utcnow(), monotonic()
            reading = self._read(now)
            blocked = self._blocked_start(reading, now, at, detailed=True)
            if blocked:
                raise HomeAssistantError(blocked)
            trigger = automatic_trigger(reading, self.data, self.settings, now,
                                        self.control.last_triggers)
            await self.control.start(at, trigger, reading=reading)
            self._publish_control()
            if self.control.locked:
                raise HomeAssistantError(self.control.status or "Ansteuerung gesperrt")

    async def async_release_now(self):
        async with self.control_lock:
            await self.control.release("Zusatzlauf manuell beendet")
            self._publish_control()
            if self.control.locked:
                raise HomeAssistantError(self._control_status())

    async def async_set_mode(self, mode):
        if mode not in self.modes:
            raise HomeAssistantError("Die Pumpenansteuerung ist nicht freigegeben.")
        async with self.control_lock:
            if mode == self.mode:
                return
            if self.control.request:
                await self.control.release("Betriebsmodus gewechselt")
            if self.mode == "off" or mode == "off":
                self.observer = Observer(self.settings, self.zone, self.observer.data)
            self.mode = mode
            self.mode_dirty = True
            if not self.control.locked:
                self.control.status = None
            self._sample(dt_util.utcnow())
        await self.async_flush()

    async def async_shutdown(self):
        self.unsubscribe()
        async with self.control_lock:
            self.control_closed = True
            await self.control.release("Home Assistant oder Integration beendet")
        await self.async_flush()

    async def async_reset(self):
        async with self.control_lock:
            self.observer = Observer(self.settings, self.zone, initial_data())
            self.observer.dirty = True
            self._sample(dt_util.utcnow())
        await self.async_flush()

    async def _save_tick(self, _now):
        await self.async_flush()

    async def _save_on_stop(self, _event):
        await self.async_shutdown()

    async def async_flush(self):
        async with self.save_lock:
            if not (self.observer.dirty or self.mode_dirty):
                return
            self.observer.dirty = self.mode_dirty = False
            payload = {"model": deepcopy(self.observer.data), "mode": self.mode, "inputs": self.revision}
            try:
                await self.store.async_save(payload)
            except Exception:
                self.observer.dirty = True
                raise
