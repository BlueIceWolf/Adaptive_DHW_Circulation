"""Coordinate pump ownership, independent base control and thermal learning."""

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta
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
    ACTIVE_MODES, MIN_CONTROL_PAUSE, PumpControl, automatic_trigger, available_modes,
    continuous, standalone, comfort_target, control_ready, control_switch, needs_warmup, restore_mode, start_block, temperature_advice,
)
from .safety import hygiene_issues, hygiene_status
from .observer import Observer, Reading, initial_data
from .learning import record

_LOGGER = logging.getLogger(__name__)


class CirculationCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, name=entry.title, config_entry=entry)
        self.settings = {**DEFAULTS, **entry.data, **entry.options}
        self.zone = dt_util.get_time_zone(hass.config.time_zone)
        # Operational state and learned observations have separate lifetimes.  In
        # particular, changing an entity or a control option must never invalidate
        # the learned model.
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.learning_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.learning")
        self.schedule_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.schedule")
        self.observer = None
        self.mode = "observe"
        self.mode_dirty = False
        self.removers = []
        self.save_lock = asyncio.Lock()
        self.control_lock = asyncio.Lock()
        self.control = PumpControl(self.settings, self._set_pump_switch)
        self.control_closed = False
        self.calibration_attempt = 0
        self.model_warning = None
        self.continuous_command = None
        self.reconcile = True
        self.model_corrupt = False
        self.learning_backup = None

    async def async_initialize(self):
        storage_failed = False
        try:
            saved = await self.store.async_load() or {}
        except (HomeAssistantError, ValueError, OSError):
            _LOGGER.exception("Gespeicherter Betriebszustand konnte nicht geladen werden")
            self.model_warning = "Speicherfehler: Betriebsmodus prüfen"
            storage_failed = True
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        learning = None
        if not storage_failed:
            try:
                learning = await self.learning_store.async_load()
            except (HomeAssistantError, ValueError, OSError):
                _LOGGER.exception("Lernmodell konnte nicht geladen werden")
                self.model_warning = "Lernspeicher beschädigt; Sicherung wird geprüft"
        try:
            schedule = await self.schedule_store.async_load()
        except (HomeAssistantError, ValueError, OSError):
            _LOGGER.exception("Zeitplanung konnte nicht geladen werden")
            schedule = None
        if self._valid_schedule(schedule):
            self.settings["comfort_windows"] = schedule["days"]
        else:
            days = [[] for _ in range(7)]
            for key in ("comfort_start", "second_start"):
                start = self.settings.get(key)
                end = self.settings.get("comfort_end" if key == "comfort_start" else "second_end")
                if start and end:
                    for day in days:
                        day.append({"start": str(start)[:5], "end": str(end)[:5], "enabled": True})
            schedule = {"version": 1, "days": days}
            self.settings["comfort_windows"] = days
            try:
                await self.schedule_store.async_save(schedule)
            except (HomeAssistantError, ValueError, OSError):
                _LOGGER.exception("Standard-Zeitplan konnte nicht gesichert werden")
        # One-time recovery from the former combined store.  Deliberately ignore
        # its inputs hash: it was the source of ordinary settings edits erasing data.
        if not isinstance(learning, dict) and isinstance(saved, dict):
            legacy = saved.get("model")
            if isinstance(legacy, dict):
                learning = {"version": 1, "model": legacy, "backup": None}
        if isinstance(learning, dict):
            candidate = learning.get("model")
            backup = learning.get("backup")
            if learning.get("version") != 1:
                candidate = None
                self.model_corrupt = True
                self.model_warning = "Lernmodell-Version nicht unterstützt; Speicher bleibt erhalten"
            if self._valid_model(candidate):
                self.learning_backup = deepcopy(candidate)
            elif self._valid_model(backup):
                candidate = backup
                self.learning_backup = deepcopy(backup)
                self.model_warning = "Lernmodell aus letzter Sicherung wiederhergestellt"
            else:
                candidate = None
                self.model_corrupt = True
                self.model_warning = "Lernmodell beschädigt; unverändert zur Wiederherstellung erhalten"
                _LOGGER.error("Lernmodell und Sicherung sind ungültig; Speicher bleibt unangetastet")
            if candidate is not None:
                self.observer = Observer(self.settings, self.zone, candidate)
        if self.observer is None:
            self.observer = Observer(self.settings, self.zone, initial_data())
        self.mode = restore_mode(saved.get("mode"), self.settings)
        if not storage_failed and standalone(self.settings) and control_ready(self.settings) and (
                saved.get("control_type") != "standalone" or not saved.get("approved")):
            self.mode = "automatic"
            self.mode_dirty = True
        self.calibration_attempt = saved.get("calibration_attempt", 0) or 0
        if saved.get("approved") != control_ready(self.settings):
            self.mode_dirty = True
        self._sample(dt_util.utcnow())
        if not storage_failed and not self.model_corrupt:
            await self.async_flush()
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
        return available_modes(self.settings)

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
            reading = self._read(now)
            self.async_set_updated_data({
                "status": "Aus", "reason": "Beobachtung pausiert", "tank": reading.tank,
                "return": reading.return_temp, "outlet": reading.outlet, "pump": reading.pump,
                "hygiene": hygiene_status(reading, self.settings, None),
                "hygiene_issues": hygiene_issues(reading, self.settings, None),
            })
            return
        reading = self._read(now)
        if self.control.request:
            reading = replace(reading, command=None)
        try:
            data = self.observer.update(reading, now, periodic=periodic)
        except (KeyError, TypeError, ValueError, IndexError, ArithmeticError):
            _LOGGER.exception("Ungültige Lernwerte verworfen")
            self.model_warning = "Lernmodell beschädigt; neue Messung läuft ohne Überschreiben des Speichers"
            self.model_corrupt = True
            # Keep control alive with an in-memory fallback, but never persist it
            # over the unreadable model or its backup.
            self.observer = Observer(self.settings, self.zone, initial_data())
            data = self.observer.update(reading, now, periodic=periodic)
        runs = self.observer.data["runs"]
        data["calibration_due"] = (not any(run.get("usable") and "max_change" in run
                                           for run in runs)
                                   and now.timestamp() - self.calibration_attempt >= 86400)
        data["outage"] = ("HA-Ausfall: hygienischer Dauerbetrieb nicht abgesichert"
                          if continuous(self.settings) else
                          "HA-Ausfall: eigenständige Regelung unterbrochen"
                          if standalone(self.settings) else "Externe Grundregelung erforderlich")
        if (self.control.status or "").startswith("Störung"):
            data["fault"] = self.control.status
        if self.control.locked or self.model_warning:
            data["fault"] = self.control.status if self.control.locked else self.model_warning
        data["status"] = {"manual": "Manuell", "automatic": "Automatik"}.get(
            self.mode, "Beobachtung")
        data["control_status"] = self._control_status(data)
        off_at = self.observer.off_at
        off_seconds = now.timestamp() - off_at if off_at is not None else None
        data["hygiene_issues"] = hygiene_issues(reading, self.settings, off_seconds)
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
        if self.control.request is not None and self.control.request.trigger == "calibration":
            return "Kalibrierung läuft"
        if self.control.request is not None:
            return self.control.status or "Pumpenlauf angefordert"
        if self.mode in ACTIVE_MODES:
            return self.control.status or "Bereit für Pumpenlauf"
        if not control_ready(self.settings):
            return "Pumpenansteuerung unter Konfigurieren einrichten"
        return "Ansteuerung aus"

    def _publish_control(self):
        status = self._control_status()
        fault = self.data.get("fault")
        if self.control.locked or status.startswith("Störung"):
            fault = status
        if self.data.get("control_status") != status or self.data.get("fault") != fault:
            self.async_set_updated_data({**self.data, "control_status": status, "fault": fault})

    async def _set_pump_switch(self, enabled):
        entity_id = control_switch(self.settings)
        service = "turn_on" if enabled else "turn_off"
        try:
            async with asyncio.timeout(8):
                await self.hass.services.async_call(
                    "switch", service, {"entity_id": entity_id}, blocking=True,
                )
                if not enabled:
                    while (not self.hass.states.is_state(entity_id, "off") or
                           (standalone(self.settings) and self.settings.get("pump_feedback")
                            and not self.hass.states.is_state(self.settings["pump_feedback"], "off"))):
                        await asyncio.sleep(0.25)
        except Exception:
            _LOGGER.exception("%s: %s konnte nicht geschaltet werden", self.name, entity_id)
            raise

    def _blocked_start(self, reading, now, at, *, detailed=False):
        if self.control_closed or self.control.locked or self.control.request:
            return "Ansteuerung gesperrt oder Pumpenlauf bereits angefordert"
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

    async def _continuous_tick(self, reading, at):
        """Maintain circulation even if a temperature sensor or the model fails."""
        actuator = self.hass.states.get(control_switch(self.settings))
        if actuator is None or actuator.state not in {"on", "off"}:
            self.control.status = "Störung: Pumpenschalter nicht erreichbar"
            return
        if actuator.state == "on":
            self.control.status = ("Hygienischer Dauerbetrieb" if reading.pump is True
                                   else "Störung: Pumpenrückmeldung fehlt")
            return
        if self.continuous_command is None or at - self.continuous_command >= 30:
            self.continuous_command = at
            try:
                await self._set_pump_switch(True)
                self.control.status = ("Dauerbetrieb angefordert"
                                       if self.hass.states.is_state(control_switch(self.settings), "on")
                                       else "Störung: Einschaltung noch nicht bestätigt")
            except Exception:
                self.control.status = "Störung: Dauerbetrieb konnte nicht starten"
        elif at - self.continuous_command >= 8:
            self.control.status = "Störung: Einschaltung nicht bestätigt"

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
            # Recover a latched control lock only after both the command switch and
            # the configured pump feedback confirm that circulation is stopped.
            if self.control.locked:
                actuator = self.hass.states.get(control_switch(self.settings))
                if actuator is not None and actuator.state == "off" and reading.pump is False:
                    self.control.locked = False
                    self.control.request = None
                    self.control.status = None
                    self.reconcile = False
            if continuous(self.settings) and self.mode == "automatic":
                await self._continuous_tick(reading, at)
                self._publish_control()
                return
            if (standalone(self.settings) and not self.control.locked and not self.control.request
                    and (self.reconcile or reading.pump is True)):
                actuator = self.hass.states.get(control_switch(self.settings))
                if actuator is None or actuator.state not in {"on", "off"}:
                    self.control.status = "Störung: Pumpenschalter nicht erreichbar"
                    self._publish_control()
                    return
                if reading.pump is True and actuator.state == "off":
                    self.control.status = "Störung: Pumpe läuft trotz ausgeschaltetem Schalter"
                    self._publish_control()
                    return
                if actuator.state == "on":
                    try:
                        await self._set_pump_switch(False)
                    except Exception:
                        self.control.locked = True
                        self.control.status = "Störung: laufende Pumpe konnte nicht gestoppt werden"
                self.reconcile = False
            if self.control.request:
                await self.control.tick(reading, at)
            elif self.mode == "automatic":
                trigger = automatic_trigger(reading, self.data, self.settings, now.astimezone(self.zone),
                                            self.control.last_triggers)
                blocked = self._blocked_start(reading, now, at)
                if trigger and not blocked:
                    if trigger[0] == "calibration":
                        self.calibration_attempt = now.timestamp()
                        self.mode_dirty = True
                        await self.async_flush()
                    await self.control.start(at, trigger, reading=reading,
                                             estimate=self.data.get("learned_runtime"))
                    if not self.control.locked:
                        self.control.status = {
                            "calibration": "Kalibrierung läuft", "temperature": "Rücklauf wird erwärmt",
                            "prediction": "Erwartete Entnahme", "demand": "Entnahme erkannt",
                        }[trigger[0]]
                elif not self.control.locked:
                    if blocked == "Pumpenschalter nicht erreichbar":
                        self.control.status = "Störung: Pumpenschalter nicht erreichbar"
                    elif not (self.control.status or "").startswith("Störung") or (
                            self.control.status == "Störung: Pumpenschalter nicht erreichbar"):
                        self.control.status = blocked or "Bereit"
            self._publish_control()

    async def async_request_now(self, *, calibrate=False):
        async with self.control_lock:
            if self.mode not in ACTIVE_MODES:
                raise HomeAssistantError("Wähle zuerst den Betriebsmodus Manuell oder Automatik.")
            now, at = dt_util.utcnow(), monotonic()
            reading = self._read(now)
            blocked = self._blocked_start(reading, now, at, detailed=True)
            if blocked:
                raise HomeAssistantError(blocked)
            if continuous(self.settings) and self.mode == "automatic":
                raise HomeAssistantError("Hygienischer Dauerbetrieb ist gewählt.")
            self.reconcile = False
            trigger = None
            if calibrate:
                if not standalone(self.settings) or continuous(self.settings):
                    raise HomeAssistantError("Kalibrierung erfordert individuellen eigenständigen Betrieb.")
                self.calibration_attempt = now.timestamp()
                self.mode_dirty = True
                await self.async_flush()
                trigger = ("calibration", self.calibration_attempt)
            await self.control.start(at, trigger, reading=reading, estimate=self.data.get("learned_runtime"))
            self._publish_control()
            if self.control.locked:
                raise HomeAssistantError(self.control.status or "Ansteuerung gesperrt")

    async def async_release_now(self):
        async with self.control_lock:
            if continuous(self.settings) and self.mode == "automatic":
                raise HomeAssistantError("Für eine Betriebsunterbrechung den Betriebsmodus ändern.")
            await self.control.release("Pumpenlauf manuell beendet")
            self._publish_control()
            if self.control.locked:
                raise HomeAssistantError(self._control_status())

    async def async_set_mode(self, mode):
        if mode not in self.modes:
            raise HomeAssistantError("Die Pumpenansteuerung ist nicht freigegeben.")
        async with self.control_lock:
            if mode == self.mode:
                return
            if continuous(self.settings) and self.mode == "automatic":
                await self._set_pump_switch(False)
                self.continuous_command = None
            if self.control.request:
                await self.control.release("Betriebsmodus gewechselt")
            if self.mode == "off" or mode == "off":
                self.observer = Observer(self.settings, self.zone, self.observer.data)
            self.reconcile = True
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
            self.calibration_attempt = 0
            self.model_warning = None
            self.observer.dirty = True
            self._sample(dt_util.utcnow())
        await self.async_flush()

    async def _save_tick(self, _now):
        await self.async_flush()

    async def _save_on_stop(self, _event):
        await self.async_shutdown()

    async def async_flush(self):
        async with self.save_lock:
            if self.model_corrupt:
                return
            if not (self.observer.dirty or self.mode_dirty):
                return
            model = deepcopy(self.observer.data)
            if not self._valid_model(model):
                self.model_warning = "Ungültiges Lernmodell nicht gespeichert"
                return
            model_payload = {"version": 1, "model": model,
                             "backup": deepcopy(self.learning_backup or model)}
            state_payload = {"mode": self.mode,
                       "control_type": self.settings["control_type"],
                       "approved": control_ready(self.settings),
                       "calibration_attempt": self.calibration_attempt}
            try:
                # Persist the model first.  The store's previous valid model is
                # retained as a rollback copy in the same atomic HA Store write.
                await self.learning_store.async_save(model_payload)
                self.learning_backup = model
                await self.store.async_save(state_payload)
                self.observer.dirty = self.mode_dirty = False
            except (HomeAssistantError, ValueError, OSError):
                self.observer.dirty = True
                self.model_warning = "Speicherfehler: Änderungen noch nicht gesichert"
                _LOGGER.exception("Betriebszustand konnte nicht gesichert werden")

    @staticmethod
    def _valid_model(model):
        """Reject partial/corrupt models instead of replacing them with empties."""
        return (isinstance(model, dict)
                and isinstance(model.get("profile"), list)
                and len(model["profile"]) > 0
                and isinstance(model.get("runs"), list)
                and isinstance(model.get("cooldowns"), list)
                and isinstance(model.get("draws"), list))

    @staticmethod
    def _valid_schedule(schedule):
        if not isinstance(schedule, dict) or schedule.get("version") != 1:
            return False
        days = schedule.get("days")
        if not isinstance(days, list) or len(days) != 7:
            return False
        for day in days:
            if not isinstance(day, list) or len(day) > 24:
                return False
            for item in day:
                if (not isinstance(item, dict)
                        or not isinstance(item.get("enabled", True), bool)
                        or any(not isinstance(item.get(key), str)
                               or len(item[key]) != 5 or item[key][2] != ":"
                               for key in ("start", "end"))):
                    return False
                for key in ("start", "end"):
                    if not item[key][:2].isdigit() or not item[key][3:].isdigit():
                        return False
                    hour, minute = map(int, item[key].split(":"))
                    if hour > 23 or minute > 59:
                        return False
        return True

    async def async_set_schedule(self, schedule):
        if not self._valid_schedule(schedule):
            raise HomeAssistantError("Ungültiger Wochenplan.")
        async with self.save_lock:
            await self.schedule_store.async_save(schedule)
            self.settings["comfort_windows"] = deepcopy(schedule["days"])

    async def async_import_history(self, draws):
        """Merge well-corroborated, recorder-derived draw candidates once."""
        if self.model_corrupt:
            raise HomeAssistantError("Lernspeicher ist beschädigt und wird nicht überschrieben.")
        if not isinstance(draws, list) or len(draws) > 500:
            raise HomeAssistantError("Ungültige Recorder-Auswertung.")
        now = dt_util.utcnow().timestamp()
        prepared = []
        for item in draws:
            if not isinstance(item, dict):
                continue
            try:
                stamp = float(item["start"])
                confidence = min(100, max(50, int(item.get("confidence", 65))))
                source = item.get("source", "thermal")
                if source not in {"thermal", "flow"}:
                    source = "thermal"
            except (KeyError, TypeError, ValueError):
                continue
            if now - 14 * 86400 <= stamp <= now:
                prepared.append((stamp, confidence, source))
        if not prepared:
            return {"imported": 0}
        added = 0
        async with self.save_lock:
            existing = [d.get("start") for d in self.observer.data["draws"]
                        if isinstance(d, dict) and d.get("start") is not None]
            added = 0
            for stamp, confidence, source in sorted(prepared):
                if any(abs(stamp - old) < 300 for old in existing):
                    continue
                local = datetime.fromtimestamp(stamp, self.zone)
                record(self.observer.data["profile"], local, stamp, confidence, None,
                       self.settings["half_life"])
                self.observer.data["draws"].append({"start": stamp, "duration": None,
                                                    "direct": source == "flow",
                                                    "source": "recorder_flow" if source == "flow" else "recorder_thermal"})
                existing.append(stamp)
                added += 1
            if added:
                self.observer.data["draws"] = self.observer.data["draws"][-2048:]
                self.observer.dirty = True
        if added:
            await self.async_flush()
        return {"imported": added, "duplicate": len(prepared) - added}
