"""Connect Home Assistant states to the observation model."""

import asyncio
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
import logging
from math import isfinite

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import DEFAULTS, DOMAIN, INPUT_KEYS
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
        self.revision = hashlib.sha256(json.dumps({
            key: self.settings.get(key) for key in
            (*INPUT_KEYS, "pump_feedback", "return_target", "flow_threshold", "max_age")
        }, sort_keys=True).encode()).hexdigest()

    async def async_initialize(self):
        saved = await self.store.async_load() or {}
        data = saved.get("model") if saved.get("inputs") == self.revision else None
        self.observer = Observer(self.settings, self.zone, data or initial_data())
        self.mode = "off" if saved.get("mode") == "off" else "observe"
        self._sample(dt_util.utcnow())
        ids = [self.settings.get(key) for key in (*INPUT_KEYS, "pump_feedback")]
        self.removers = [
            async_track_time_interval(self.hass, self._sample, timedelta(seconds=30)),
            async_track_time_interval(self.hass, self._save_tick, timedelta(minutes=2)),
            async_track_state_change_event(self.hass, list(dict.fromkeys(filter(None, ids))),
                                           self._changed),
            self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._save_on_stop),
        ]

    @callback
    def unsubscribe(self):
        for remove in self.removers:
            remove()
        self.removers.clear()

    @callback
    def _changed(self, event):
        changed = event.data["entity_id"]
        keys = ("tank", "return", "outlet", "pump", "pump_feedback", "flow", "heating", "presence")
        if changed in {self.settings.get(key) for key in keys}:
            self._sample(dt_util.utcnow(), periodic=False)

    @callback
    def _sample(self, now, *, periodic=True):
        if self.mode == "off":
            self.async_set_updated_data({"status": "Aus", "reason": "Beobachtung pausiert"})
            return
        reading = self._read(now)
        self.async_set_updated_data(self.observer.update(reading, now, periodic=periodic))

    def _read(self, now):
        def state_for(key):
            entity_id = self.settings.get(key)
            return self.hass.states.get(entity_id) if entity_id else None

        def number(key, units):
            state = state_for(key)
            if state is None or state.state in {"unknown", "unavailable"}:
                return None
            age = (now - state.last_reported).total_seconds()
            if age > self.settings["max_age"]:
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
        flow = number("flow", flow_units)
        return Reading(
            tank=number("tank", temp_units), return_temp=number("return", temp_units),
            outlet=number("outlet", temp_units), flow=flow if flow is not None and flow >= 0 else None,
            pump=boolean("pump_feedback" if self.settings.get("pump_feedback") else "pump"),
            command=boolean("pump") if not self.settings["pump"].startswith("script.") else None,
            heating=boolean("heating"), presence=boolean("presence"),
            room=number("room", temp_units), outdoor=number("outdoor", temp_units),
            power=number("power", {"W": identity, "kW": lambda value: value * 1000}),
        )

    async def async_set_mode(self, mode):
        if mode != self.mode:
            self.mode = mode
            self.mode_dirty = True
            self.observer = Observer(self.settings, self.zone, self.observer.data)
            self._sample(dt_util.utcnow())
            await self.async_flush()

    async def async_reset(self):
        self.observer = Observer(self.settings, self.zone, initial_data())
        self.observer.dirty = True
        self._sample(dt_util.utcnow())
        await self.async_flush()

    async def _save_tick(self, _now):
        await self.async_flush()

    async def _save_on_stop(self, _event):
        await self.async_flush()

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
