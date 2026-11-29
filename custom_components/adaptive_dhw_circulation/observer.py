"""Measure system response, cooldown and water use independently of pump control."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import mean

from .const import PROFILE_DVGW
from .controller import continuous, comfort_target, monitoring_limits, needs_warmup, uses_setpoint
from .demand_detection import detect
from .learning import SLOT_SECONDS, UTC, new_profile, predict, record, week_index
from .safety import hygiene_status, simulation
from .thermal_model import (
    COOLDOWN_MINUTES, cooldown_values, cooling_projection, estimate_runtime, slope,
)


@dataclass(frozen=True)
class Reading:
    tank: float | None = None
    return_temp: float | None = None
    outlet: float | None = None
    flow: float | None = None
    pump: bool | None = None
    heating: bool | None = None
    presence: bool | None = None
    command: bool | None = None
    room: float | None = None
    outdoor: float | None = None
    power: float | None = None
    dhw_setpoint: float | None = None
    raw_outlet: float | None = None


def initial_data():
    return {
        "profile": new_profile(), "runs": [], "cooldowns": [], "draws": [],
        "since": None,
    }


class Observer:
    def __init__(self, config, zone, data):
        self.config = config
        self.zone = zone
        self.data = data
        self.dirty = False
        self.previous = None
        self.previous_time = None
        self.pump = None
        self.off_at = None
        self.run = None
        self.cooldown = None
        self.slot = None
        self.coverage = set()
        self.confidence = None
        self.slot_duration = None
        self.draw = None
        self.last_draw_sample = None
        self.cooldown_origin = None
        self.mismatch_at = None
        self.forecast_minute = None
        self.forecast = (None, None)

    def _save_run(self, now, reason):
        self.run["ended"] = now
        self.run["seconds"] = round(now - self.run["started"])
        self.run["reason"] = reason
        self.run["rate"] = slope(self.run["return_start"], self.run["return_end"],
                                 self.run["seconds"])
        self.run["usable"] = bool(
            self.run["usable"] and self.run["to_target"] is not None
            and self.config["min_run"] <= self.run["to_target"] <= self.config["max_run"]
            and self.run["first_rise"] is not None
            and self.run["supply"] is not None
            and self.run["seconds"] >= self.config["min_run"]
        )
        samples = self.run.pop("response_samples", [])
        if samples and self.run["max_change"] >= 1:
            self.run["response_63"] = next(
                t for t, rise in samples if rise >= 0.632 * self.run["max_change"])
        if self.run["usable"]:
            self.run["quality"] = "Temperaturmodell" if self.run["inferred"] else "Volumenstrom geprüft"
        else:
            self.run["quality"] = "Nicht auswertbar"
        self.data["runs"] = [*self.data["runs"][-2047:], self.run]
        self.dirty = True
        self.run = None

    def _pump_update(self, reading, now):
        if reading.pump is self.pump:
            return
        if self.run:
            self.run["usable"] &= reading.pump is False
            self._save_run(now, "Pumpe aus" if reading.pump is False else "Pumpenstatus fehlt")
        if self.cooldown:
            self._save_cooldown()
        if reading.pump is False:
            self.off_at = now
            if (self.pump is True and reading.return_temp is not None
                    and (reading.flow is None or reading.flow < self.config["flow_threshold"])
                    and reading.heating is not True):
                self.cooldown = {"start": now, "initial": reading.return_temp, "losses": {}}
            if self.cooldown:
                # Store the partial curve too, in case HA stops before the final sample.
                self.data["cooldowns"] = [*self.data["cooldowns"][-255:], self.cooldown["losses"]]
                self.dirty = True
            self.cooldown_origin = (now, reading.return_temp) if self.cooldown else None
        else:
            self.off_at = None
            self.cooldown_origin = None
        if reading.pump is True and self.pump is False:
            target = self._run_target(reading)
            supply = reading.outlet if reading.outlet is not None else reading.tank
            self.run = {
                "started": now, "ended": None, "seconds": 0,
                "tank": reading.tank, "outlet": reading.outlet,
                "supply": reading.outlet if reading.outlet is not None else reading.tank,
                "return_start": reading.return_temp, "return_end": reading.return_temp,
                "outlet_rise": None, "max_change": 0, "response_63": None,
                "response_samples": [], "first_rise": None, "to_target": None, "inferred": reading.flow is None,
                "target": target,
                "warming_outlet": needs_warmup(reading, self.config),
                "estimate": self._runtime_estimate(reading, supply),
                "usable": reading.return_temp is not None
                and (needs_warmup(reading, self.config) or (target is not None
                     and reading.return_temp < target)),
            }
        self.pump = reading.pump

    def _run_target(self, reading):
        if uses_setpoint(self.config) or self.config.get("temperature_profile") == PROFILE_DVGW:
            if needs_warmup(reading, self.config):
                return None
            return comfort_target(reading, self.config)
        return self.config["return_target"]

    def _runtime_estimate(self, reading, supply):
        if needs_warmup(reading, self.config):
            target = comfort_target(reading, self.config, use_tank=True)
        else:
            target = self._run_target(reading)
        if target is None:
            return None
        runs = self.data["runs"]
        if not uses_setpoint(self.config):
            runs = [run for run in runs if run.get("target", target) == target]
        return estimate_runtime(runs, reading.return_temp, supply,
                                target=target if uses_setpoint(self.config) else None)

    def _update_run(self, reading, now, confidence):
        if not self.run:
            return
        run = self.run
        run["seconds"] = round(now - run["started"])
        run["return_end"] = reading.return_temp
        if reading.return_temp is None or run["return_start"] is None:
            run["usable"] = False
            return
        if (confidence or reading.heating is True
                or (reading.heating is None and self.config.get("heating"))):
            run["usable"] = False
        if reading.heating is None:
            run["inferred"] = True
            if reading.tank is None or run["tank"] is None or abs(reading.tank - run["tank"]) > 1:
                run["usable"] = False
        if reading.flow is None:
            run["inferred"] = True
            if (self.config.get("flow") or reading.tank is None or run["tank"] is None
                    or abs(reading.tank - run["tank"]) > 2):
                run["usable"] = False
        if run["warming_outlet"] and not needs_warmup(reading, self.config):
            run["target"] = self._run_target(reading)
            run["warming_outlet"] = False
        if reading.outlet is not None and run["outlet"] is not None:
            if run["outlet_rise"] is None and reading.outlet - run["outlet"] >= 1:
                run["outlet_rise"] = run["seconds"]
        rise = reading.return_temp - run["return_start"]
        if rise > run["max_change"] and run["seconds"] <= self.config["max_run"]:
            run["max_change"] = rise
            run["response_samples"].append((run["seconds"], rise))
        if run["first_rise"] is None and reading.return_temp - run["return_start"] >= 1:
            run["first_rise"] = run["seconds"]
        if (run["to_target"] is None and run["target"] is not None
                and reading.return_temp >= run["target"]):
            run["to_target"] = run["seconds"]
            if continuous(self.config):
                # Continuous circulation has no deliberate stop for calibration.
                self.data["continuous_response"] = {
                    key: run[key] for key in ("started", "outlet_rise", "first_rise", "to_target",
                                               "max_change")
                }
                samples = run["response_samples"]
                self.data["continuous_response"]["response_63"] = next(
                    (t for t, rise in samples if rise >= 0.632 * run["max_change"]), None)
                self.dirty = True

    def _save_cooldown(self):
        if self.cooldown["losses"]:
            self.dirty = True
        elif self.data["cooldowns"] and self.data["cooldowns"][-1] is self.cooldown["losses"]:
            self.data["cooldowns"].pop()
            self.dirty = True
        self.cooldown = None

    def _update_cooldown(self, reading, now, confidence):
        if not self.cooldown:
            return
        cooldown = self.cooldown
        if (confidence or reading.heating is True or reading.return_temp is None
                or (self.config.get("heating") and reading.heating is None)
                or (self.config.get("flow") and reading.flow is None)
                or reading.return_temp > cooldown["initial"] + 1):
            self._save_cooldown()
            self.cooldown_origin = None
            return
        elapsed = now - cooldown["start"]
        for minute in COOLDOWN_MINUTES:
            if minute * 60 <= elapsed <= minute * 60 + 35:
                key = str(minute)
                if key not in cooldown["losses"]:
                    self.data["cooling_updated"] = now
                    cooldown["losses"][key] = round(cooldown["initial"] - reading.return_temp, 2)
                    self.dirty = True
        if elapsed >= 3600:
            self._save_cooldown()

    def _update_slot(self, now, confidence, periodic, presence):
        slot = int(now) // SLOT_SECONDS
        if self.slot is not None and slot != self.slot:
            if self.confidence or len(self.coverage) >= 15:
                start = datetime.fromtimestamp(self.slot * SLOT_SECONDS, UTC)
                record(self.data["profile"], start.astimezone(self.zone), start.timestamp(),
                       self.confidence, self.slot_duration, self.config["half_life"])
                self.forecast_minute = None
                self.dirty = True
            self.coverage.clear()
            self.confidence = self.slot_duration = None
        self.slot = slot
        if presence is False:
            self.coverage.clear()
            return
        if confidence:
            self.confidence = max(self.confidence or 0, confidence)
        elif confidence == 0 and periodic:
            self.coverage.add(int(now) // 60)

    def _update_draw(self, now, confidence, direct):
        if confidence:
            if self.draw is None or now - self.last_draw_sample > 90:
                self.draw = {"start": now, "confidence": confidence, "duration": None,
                             "direct": direct}
                self.data["draws"] = [*self.data["draws"][-2047:], self.draw]
                self.dirty = True
            self.last_draw_sample = now
        elif self.draw and (confidence == 0 or now - self.last_draw_sample > 90):
            if confidence == 0 and self.draw["direct"]:
                self.draw["duration"] = round(max(0, now - self.draw["start"]))
                if int(self.draw["start"]) // SLOT_SECONDS == self.slot:
                    self.slot_duration = self.draw["duration"]
                self.dirty = True
            self.draw = None

    def update(self, reading, now, *, periodic=True):
        ts = now.timestamp()
        if self.data["since"] is None:
            self.data["since"] = ts
            self.dirty = True
        self._pump_update(reading, ts)
        quiet = reading.pump is False and self.off_at is not None and ts - self.off_at >= 120
        gap = ts - self.previous_time if self.previous_time is not None else 0
        confidence = detect(reading, self.previous, gap, quiet, self.config)
        self._update_draw(ts, confidence, reading.flow is not None)
        self._update_slot(ts, confidence, periodic, reading.presence)
        self._update_run(reading, ts, confidence)
        self._update_cooldown(reading, ts, confidence)
        rate = slope(self.previous.return_temp, reading.return_temp, gap) if self.previous else None
        if periodic:
            self.previous, self.previous_time = reading, ts

        runs = self.data["runs"]
        profile = self.data["profile"]
        cooldowns = cooldown_values(self.data["cooldowns"])
        off_seconds = round(ts - self.off_at) if self.off_at is not None else None
        supply = reading.outlet if reading.outlet is not None else reading.tank
        lead = self._runtime_estimate(reading, supply)
        expected, crossing = (None, None)
        if self.cooldown_origin:
            origin, initial = self.cooldown_origin
            expected, crossing = cooling_projection(
                cooldowns, initial, (ts - origin) / 60, monitoring_limits(self.config)[1])
        minute = int(ts) // 60
        if self.forecast_minute != minute:
            self.forecast = predict(profile, now, self.zone, self.config["half_life"],
                                    self.config["prediction_threshold"])
            self.forecast_minute = minute
        next_use, chance = self.forecast
        time_to_demand = (next_use - now).total_seconds() if next_use else None
        local = now.astimezone(self.zone)
        day_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = day_start - timedelta(days=local.weekday())
        actual = [*runs, {**self.run, "ended": ts}] if self.run else runs
        start_today = day_start.timestamp()
        last = runs[-1] if runs else None
        response = self.data.get("continuous_response") if continuous(self.config) else None
        response = response or last or {}
        difference = (round(supply - reading.return_temp, 1)
                      if supply is not None and reading.return_temp is not None else None)
        if (reading.command is not None and reading.pump is not None
                and reading.command != reading.pump):
            if self.mismatch_at is None:
                self.mismatch_at = ts
        else:
            self.mismatch_at = None
        fault = self._fault(reading, off_seconds, ts)
        if confidence or reading.heating is True:
            self.cooldown_origin = None
        return {
            "outlet_rise": response.get("outlet_rise"),
            "first_rise": response.get("first_rise"),
            "to_target": response.get("to_target"),
            "max_change": response.get("max_change"),
            "response_63": response.get("response_63"),
            "status": "Beobachtung",
            "reason": simulation(reading, self.config, self.run, off_seconds,
                                 confidence, time_to_demand, lead),
            "tank": reading.tank, "outlet": reading.outlet, "return": reading.return_temp,
            "difference": difference, "return_rate": rate, "pump": reading.pump,
            "demand": None if confidence is None else bool(confidence),
            "confidence": confidence, "draw_started": self.draw["start"] if self.draw else None,
            "runtime": self.run["seconds"] if self.run else
            (0 if reading.pump is False else None),
            "last_runtime": last["seconds"] if last else None,
            "last_estimate": last.get("estimate") if last else None,
            "avg_runtime": round(mean(run["seconds"] for run in runs)) if runs else None,
            "learned_runtime": lead,
            "today_runtime": self._runtime_since(actual, start_today, ts),
            "week_runtime": self._runtime_since(actual, week_start.timestamp(), ts),
            "today_starts": sum(run["started"] >= start_today for run in actual),
            "today_draws": sum(draw["start"] >= start_today for draw in self.data["draws"]),
            "next_demand": next_use, "probability": chance,
            "cooling_rate": round(cooldowns[15] / 15, 2) if 15 in cooldowns else None,
            "expected_return": expected, "minutes_to_floor": crossing,
            "learning_progress": round(100 * sum(bool(cell and cell["observations"])
                                                 for cell in profile) / len(profile)),
            "learning_samples": sum(cell["observations"] for cell in profile if cell),
            "learned_runs": sum(run["usable"] for run in runs),
            "hygiene": hygiene_status(reading, self.config, off_seconds),
            "fault": fault,
        }

    @staticmethod
    def _runtime_since(runs, start, now):
        return round(sum(max(0, min(now, run["ended"]) - max(start, run["started"]))
                         for run in runs))

    def _fault(self, reading, off_seconds, now):
        if self.mismatch_at is not None and now - self.mismatch_at >= 60:
            return "Pumpenanforderung und Rückmeldung weichen ab"
        if continuous(self.config) and reading.pump and hygiene_status(reading, self.config, off_seconds) != "Messwerte im eingestellten Bereich":
            return hygiene_status(reading, self.config, off_seconds)
        if reading.tank is None or reading.return_temp is None or reading.pump is None or (
                self.config.get("outlet") and reading.outlet is None):
            return "Pflichtmesswert fehlt oder ist veraltet"
        if self.run and not continuous(self.config) and self.run["seconds"] >= self.config["max_run"]:
            if self.run["first_rise"] is None:
                return "Kein deutlicher Anstieg am Rücklauf"
            return "Pumpenlauf über Prüfgrenze"
        if self.config["max_pause"] and off_seconds is not None:
            if off_seconds > self.config["max_pause"]:
                return "Pumpenpause über Prüfgrenze"
        return None
