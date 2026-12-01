"""Replay time-series cases without a Home Assistant process."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import wraps
from importlib import machinery
from pathlib import Path
import sys
import types
import unittest
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "custom_components.adaptive_dhw_circulation"
# Use the real pure-Python modules without starting HA's platform loader.
namespace = types.ModuleType(PACKAGE)
namespace.__path__ = [str(ROOT.joinpath(*PACKAGE.split(".")))]
namespace.__spec__ = machinery.ModuleSpec(PACKAGE, loader=None, is_package=True)
sys.modules[PACKAGE] = namespace

from custom_components.adaptive_dhw_circulation.const import DEFAULTS
from custom_components.adaptive_dhw_circulation.controller import (
    PumpControl, automatic_trigger, comfort_target, comfort_window, control_ready, monitoring_limits, start_block,
    restore_mode, temperature_advice,
)
from custom_components.adaptive_dhw_circulation.learning import predict, record, week_index
from custom_components.adaptive_dhw_circulation.observer import Observer, Reading, initial_data
from custom_components.adaptive_dhw_circulation.thermal_model import cooling_projection

START = datetime(2026, 1, 5, 7, tzinfo=timezone.utc)


class ObserverTests(unittest.TestCase):
    def setUp(self):
        self.config = {**DEFAULTS, "max_run": 180}
        self.model = initial_data()
        self.observer = Observer(self.config, timezone.utc, self.model)

    def sample(self, offset, **values):
        inputs = dict(tank=61, return_temp=34, outlet=60, flow=0, heating=False, pump=False)
        return self.observer.update(Reading(**{**inputs, **values}),
                                    START + timedelta(seconds=offset))

    def test_schedule_supports_weekdays_multiple_windows_and_overnight(self):
        config = {**DEFAULTS, "comfort_windows": [
            [{"start": "05:30", "end": "07:30", "enabled": True},
             {"start": "23:00", "end": "02:00", "enabled": True}],
            [{"start": "08:00", "end": "09:00", "enabled": True}],
            [], [], [], [], [],
        ]}
        self.assertTrue(comfort_window(config, datetime(2026, 1, 5, 6, 0, tzinfo=timezone.utc)))
        self.assertTrue(comfort_window(config, datetime(2026, 1, 6, 1, 0, tzinfo=timezone.utc)))
        self.assertTrue(comfort_window(config, datetime(2026, 1, 6, 8, 30, tzinfo=timezone.utc)))
        self.assertFalse(comfort_window(config, datetime(2026, 1, 6, 6, 0, tzinfo=timezone.utc)))

    def test_cold_loop_learns_a_clean_run(self):
        self.sample(0)
        self.sample(30, pump=True)
        self.sample(60, pump=True, return_temp=39)
        result = self.sample(90, pump=True, return_temp=55)
        self.assertEqual(result["reason"], "Rücklaufziel erreicht")
        result = self.sample(120, return_temp=56)
        run = self.model["runs"][0]
        self.assertTrue(run["usable"])
        self.assertEqual(run["to_target"], 60)
        self.assertEqual(run["first_rise"], 30)
        self.assertEqual(result["today_runtime"], 90)
        self.assertEqual(self.sample(150)["learned_runtime"], 60)

    def test_calibration_records_response_and_partial_cooldown(self):
        self.sample(0, outlet=29)
        self.sample(10, pump=True, outlet=29)
        self.sample(20, pump=True, outlet=37, return_temp=34.5)
        self.sample(30, pump=True, outlet=60, return_temp=40)
        self.sample(50, pump=True, return_temp=50)
        self.sample(70, pump=True, return_temp=55)
        self.sample(80, return_temp=55)
        self.sample(380, return_temp=51)
        run = self.model["runs"][-1]
        self.assertEqual([run[key] for key in ("outlet_rise", "first_rise", "to_target",
                                               "max_change", "response_63", "seconds")],
                         [10, 20, 60, 21, 40, 70])
        self.assertEqual(self.model["cooldowns"][-1]["5"], 4)

    def test_already_warm_does_not_learn_warmup(self):
        self.sample(0, return_temp=56)
        self.sample(30, pump=True, return_temp=56)
        self.sample(60, pump=True, return_temp=57)
        self.sample(90, return_temp=57)
        self.assertFalse(self.model["runs"][0]["usable"])
        self.assertEqual(self.sample(120, return_temp=56)["reason"], "Rücklauf bereits warm")

    def test_direct_draw_while_pump_is_running_invalidates_warmup(self):
        self.sample(0)
        self.sample(30, pump=True)
        result = self.sample(60, pump=True, flow=2, return_temp=55)
        self.assertTrue(result["demand"])
        self.assertEqual(result["confidence"], 100)
        self.sample(90)
        self.assertFalse(self.model["runs"][0]["usable"])
        self.assertEqual(self.model["draws"][0]["duration"], 30)

    def test_own_heat_pulse_without_flow_is_unknown(self):
        self.sample(0, flow=None, outlet=30)
        self.sample(30, flow=None, pump=True, outlet=30)
        result = self.sample(60, flow=None, pump=True, outlet=53)
        self.assertIsNone(result["demand"])
        self.assertEqual(self.model["draws"], [])

    def test_thermal_evidence_without_a_pump_pulse(self):
        self.sample(0, flow=None, outlet=37)
        self.sample(120, flow=None, outlet=39)
        result = self.sample(150, flow=None, outlet=43)
        self.assertEqual(result["confidence"], 70)

    def test_heating_and_stale_or_missing_values_are_unknown(self):
        self.sample(0, flow=None, outlet=37)
        self.sample(120, flow=None, outlet=39)
        result = self.sample(150, flow=None, outlet=43, heating=True, return_temp=None)
        self.assertIsNone(result["demand"])
        self.assertIsNotNone(result["fault"])

    def test_low_supply_does_not_lower_target(self):
        self.sample(0, tank=42, outlet=41)
        result = self.sample(210, tank=42, outlet=41)
        self.assertEqual(result["hygiene"], "Austritt unter Prüfgrenze")
        self.assertEqual(result["reason"], "Warmwasser unter Rücklaufziel")

    def test_long_run_without_temperature_response(self):
        self.sample(0)
        self.sample(30, pump=True)
        result = self.sample(220, pump=True)
        self.assertEqual(result["fault"], "Kein deutlicher Anstieg am Rücklauf")

    def test_restart_during_pump_run_drops_partial_run(self):
        self.sample(0)
        self.sample(30, pump=True)
        self.observer = Observer(self.config, timezone.utc, self.model)
        self.assertIsNone(self.sample(100, pump=True)["runtime"])
        self.sample(120)
        self.assertEqual(self.model["runs"], [])

    def test_observed_quiet_and_absence_are_distinct(self):

        for minute in range(30):
            self.sample(minute * 60, presence=minute < 15)
        self.sample(1800, presence=True)
        start_slot = week_index(START)
        self.assertEqual(self.model["profile"][start_slot]["events"], 0)
        self.assertIsNone(self.model["profile"][start_slot + 1])

    def test_sparse_observations_are_not_counted_as_quiet(self):
        self.sample(0)
        self.sample(900)
        self.assertIsNone(self.model["profile"][week_index(START)])

    def test_cooldown_keeps_only_undisturbed_intervals(self):
        self.sample(0)
        self.sample(30, pump=True)
        self.sample(60, return_temp=56)
        self.sample(360, return_temp=51)
        self.sample(480, flow=2, return_temp=50)
        self.sample(960, return_temp=43)
        self.assertEqual(self.model["cooldowns"], [{"5": 5}])
        self.assertEqual(cooling_projection({5: 5}, 56, 2, 53), (54, 1))

    def test_missing_pump_feedback_and_pause_alarm(self):
        self.config["max_pause"] = 200
        self.sample(0)
        result = self.sample(240, return_temp=56)
        self.assertEqual(result["hygiene"], "Pumpenpause über Prüfgrenze")
        self.assertIsNotNone(self.sample(270, pump=None)["fault"])

    def test_profile_recurs_and_ages(self):
        record(self.model["profile"], START, START.timestamp(), 100, None, 28)
        result, chance = predict(self.model["profile"], START - timedelta(minutes=4),
                                 timezone.utc, 28, 65)
        self.assertEqual(result, START)
        self.assertGreater(chance, 65)
        result, _ = predict(self.model["profile"], START + timedelta(days=98),
                            timezone.utc, 28, 65)
        self.assertIsNone(result)

    def test_inferred_runtime_needs_three_consistent_samples(self):
        for cycle in range(3):
            base = cycle * 300
            self.sample(base, flow=None)
            self.sample(base + 30, flow=None, pump=True)
            self.sample(base + 60, flow=None, pump=True, return_temp=41)
            self.sample(base + 90, flow=None, pump=True, return_temp=55)
            self.sample(base + 120, flow=None, return_temp=56)
            result = self.sample(base + 150, flow=None)
            self.assertEqual(result["learned_runtime"], 60 if cycle == 2 else None)
        self.assertTrue(all(run["inferred"] for run in self.model["runs"]))

    def test_stale_flow_does_not_update_runtime_when_configured(self):
        self.config["flow"] = "test-configured"
        self.sample(0)
        self.sample(30, pump=True)
        self.sample(60, flow=None, pump=True, return_temp=41)
        self.sample(90, pump=True, return_temp=55)
        self.sample(120, return_temp=56)
        self.assertFalse(self.model["runs"][0]["usable"])

    def test_repeatable_weekday_pattern_predicts_an_unobserved_weekday(self):
        for day in range(3):
            start = START + timedelta(days=day)
            record(self.model["profile"], start, start.timestamp(), 85, None, 28)
        now = START + timedelta(days=3, minutes=-5)
        predicted, chance = predict(self.model["profile"], now, timezone.utc, 28, 65)
        self.assertEqual(predicted, START + timedelta(days=3))
        self.assertGreater(chance, 65)
        saturday = START + timedelta(days=5, minutes=-5)
        predicted, _ = predict(self.model["profile"], saturday, timezone.utc, 28, 65)
        self.assertNotEqual(predicted, START + timedelta(days=5))

    def test_temperature_detection_without_heating_entity_needs_corroboration(self):
        self.sample(0, flow=None, outlet=30, heating=None)
        self.sample(120, flow=None, outlet=31, heating=None)
        self.assertIsNone(self.sample(150, flow=None, outlet=35, heating=None)["demand"])
        result = self.sample(180, flow=None, outlet=41, heating=None, tank=60.5)
        self.assertEqual(result["confidence"], 85)

    def test_dst_gap_and_repeated_hour(self):
        try:
            zone = ZoneInfo("Europe/Berlin")
        except ZoneInfoNotFoundError:
            # Windows' standard library requires a system or packaged zone database.
            self.skipTest("IANA timezone database unavailable")
        nonexistent_label = datetime(2026, 3, 29, 2, 30, tzinfo=zone)
        now = datetime(2026, 3, 29, 0, 30, tzinfo=timezone.utc)
        record(self.model["profile"], nonexistent_label, now.timestamp(), 100, None, 28)
        result, _ = predict(self.model["profile"], now, zone, 28, 65)
        self.assertEqual(result.astimezone(zone).date().day, 5)
        fall = datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc)
        first = fall.astimezone(zone)
        second = (fall + timedelta(hours=1)).astimezone(zone)
        self.assertEqual(week_index(first), week_index(second))
        self.assertNotEqual(first.utcoffset(), second.utcoffset())


def run_with_immediate_switch_mock(test):
    """The fake switch completes immediately, so no event loop or sockets are needed."""
    @wraps(test)
    def run(self):
        with closing(test(self)) as coroutine:
            try:
                coroutine.send(None)
            except StopIteration:
                return
        self.fail("The fake switch unexpectedly suspended")
    return run


class PumpControlTests(unittest.TestCase):
    def setUp(self):
        self.actions = []
        self.config = {
            **DEFAULTS, "direct_control_approved": True, "outlet": "sensor.outlet",
            "pump": "switch.feedback", "min_run": 10,
        }
        self.control = PumpControl(self.config, self.invoke)
        self.failed_action = None

    async def invoke(self, enabled):
        self.actions.append(enabled)
        if enabled is self.failed_action:
            raise RuntimeError("simulated switch failure")

    @staticmethod
    def reading(**changes):
        return Reading(**({"tank": 62, "outlet": 61, "return_temp": 42, "pump": False} | changes))

    @run_with_immediate_switch_mock
    async def test_stop_at_target_after_confirmed_minimum_runtime(self):
        await self.control.start(0)
        await self.control.tick(self.reading(pump=True, return_temp=56), 8)
        await self.control.tick(self.reading(pump=True, return_temp=56), 12)
        self.assertIsNotNone(self.control.request)
        await self.control.tick(self.reading(pump=True, return_temp=56), 18)
        self.assertIsNone(self.control.request)
        self.assertEqual(self.control.status, "Rücklaufziel erreicht")
        self.assertEqual(self.actions, [True, False])

    @run_with_immediate_switch_mock
    async def test_temperature_spike_does_not_stop_pump(self):
        await self.control.start(0)
        await self.control.tick(self.reading(pump=True), 2)
        await self.control.tick(self.reading(pump=True, return_temp=55.2), 14)
        await self.control.tick(self.reading(pump=True, return_temp=54.9), 18)
        await self.control.tick(self.reading(pump=True, return_temp=55.2), 20)
        await self.control.tick(self.reading(pump=True, return_temp=55.1), 26)
        self.assertIsNotNone(self.control.request)
        await self.control.tick(self.reading(pump=True, return_temp=55.1), 28)
        self.assertEqual(self.actions, [True, False])

    @run_with_immediate_switch_mock
    async def test_missing_or_lost_feedback_releases_request(self):
        await self.control.start(0)
        await self.control.tick(self.reading(), 19)
        self.assertIsNotNone(self.control.request)
        await self.control.tick(self.reading(), 20)
        self.assertIsNone(self.control.request)
        await self.control.start(100)
        await self.control.tick(self.reading(pump=True), 101)
        await self.control.tick(self.reading(), 102)
        self.assertIsNone(self.control.request)
        self.assertEqual(self.control.status, "Keine Pumpenrückmeldung")

    @run_with_immediate_switch_mock
    async def test_hard_duration_limit_and_invalid_sensor(self):
        self.config["max_run"] = 900
        await self.control.start(0)
        await self.control.tick(self.reading(pump=True), 600)
        self.assertEqual(self.control.status, "Maximale Pumpenlaufzeit erreicht")
        await self.control.start(900)
        await self.control.tick(self.reading(pump=True, return_temp=None), 901)
        self.assertIsNone(self.control.request)
        self.assertEqual(self.actions.count(False), 2)

    @run_with_immediate_switch_mock
    async def test_failed_start_cancels_and_locks(self):
        self.failed_action = True
        await self.control.start(0)
        await self.control.start(8)
        self.assertTrue(self.control.locked)
        self.assertEqual(len(self.actions), 2)
        self.assertEqual(self.actions[-1], False)

    @run_with_immediate_switch_mock
    async def test_failed_stop_retries_only_three_times_and_disables_starts(self):
        await self.control.start(0)
        self.failed_action = False
        await self.control.release("Betriebsmodus gewechselt")
        for second in (10, 12, 14, 16):
            await self.control.tick(self.reading(), second)
        self.assertEqual(self.actions.count(False), 3)
        self.assertTrue(self.control.locked)
        self.assertIsNone(self.control.request)
        await self.control.start(20)
        self.assertEqual(len(self.actions), 4)

    @run_with_immediate_switch_mock
    async def test_release_without_owned_request_does_not_call_stop(self):
        await self.control.release("Betriebsmodus gewechselt")
        self.assertEqual(self.actions, [])

    def test_approval_and_start_conditions(self):
        self.assertTrue(control_ready(self.config))
        self.assertFalse(control_ready({**self.config, "direct_control_approved": False}))
        self.assertFalse(control_ready({**self.config, "pump": "binary_sensor.running"}))
        self.assertTrue(control_ready({**self.config, "pump": "binary_sensor.running",
                                      "control_switch": "switch.auxiliary"}))
        self.assertFalse(control_ready({**self.config, "direct_control_approved": False,
                                       "control_approved": True}))
        self.assertEqual(start_block(self.reading(dhw_setpoint=52), self.config, 180),
                         "Warmwasser-Sollwert unter der Austrittsgrenze")
        self.assertIsNotNone(start_block(self.reading(raw_outlet=59), self.config, 180))
        self.assertIsNotNone(start_block(self.reading(return_temp=54.8), self.config, 180))
        self.assertIsNone(start_block(self.reading(), self.config, 180))
        self.assertIsNotNone(start_block(self.reading(outlet=59), self.config, 180))
        self.assertIsNotNone(start_block(self.reading(return_temp=55), self.config, 180))
        self.assertIsNotNone(start_block(self.reading(pump=True), self.config, 180))
        self.assertIsNotNone(start_block(self.reading(pump=None), self.config, 180))
        self.assertIsNotNone(start_block(self.reading(), self.config, 179))

    def test_auto_starts_without_learning_and_deduplicates_draws(self):
        data = {"learning_progress": 99, "demand": True, "confidence": 100, "draw_started": 42}
        reading = self.reading(flow=1.5)
        self.assertEqual(automatic_trigger(reading, data, self.config, START, {}), ("demand", 42))
        data["learning_progress"] = 100
        self.assertEqual(automatic_trigger(reading, data, self.config, START, {}), ("demand", 42))
        self.assertIsNone(automatic_trigger(reading, data, self.config, START, {"demand": 42}))
        self.assertIsNone(automatic_trigger(self.reading(presence=False), data, self.config, START, {}))

    @run_with_immediate_switch_mock
    async def test_setpoint_relative_start_and_measured_target(self):
        reading = self.reading(tank=46, outlet=47.3, raw_outlet=47.3,
                               return_temp=40.4, dhw_setpoint=52)
        self.assertIsNotNone(start_block(reading, self.config, 180))
        self.config["use_dhw_setpoint"] = True
        self.assertIsNone(start_block(reading, self.config, 180))
        self.assertEqual(comfort_target(reading, self.config), 44.3)
        self.assertEqual(start_block(self.reading(outlet=47.3), self.config, 180),
                         "Warmwasser-Sollwert fehlt")
        await self.control.start(0, reading=reading)
        await self.control.tick(self.reading(pump=True, outlet=48, dhw_setpoint=52,
                                             return_temp=44.3), 2)
        await self.control.tick(self.reading(pump=True, outlet=49, dhw_setpoint=52,
                                             return_temp=44.3), 12)
        self.assertEqual(self.actions, [True, False])
        self.assertEqual(self.control.status, "Rücklaufziel erreicht")

    def test_outlet_tolerance_uses_the_configured_margin(self):
        self.config["use_dhw_setpoint"] = True
        reading = self.reading(tank=44.6, outlet=46.75, raw_outlet=46.75,
                               return_temp=38.3, dhw_setpoint=52)
        self.assertIsNone(start_block(reading, self.config, 180))
        self.assertEqual(comfort_target(reading, self.config), 43.8)
        self.assertIn("mindestens 47", start_block(
            reading, {**self.config, "outlet_tolerance": 5}, 180))
        self.assertIn("mindestens 46.5", start_block(
            self.reading(tank=46, outlet=46.49, dhw_setpoint=52), self.config, 180))
        self.assertIn("mindestens 46.5", start_block(
            self.reading(tank=46, outlet=47, raw_outlet=46.49, dhw_setpoint=52), self.config, 180))

    def test_dvgw_profile_enforces_fixed_thresholds_even_with_setpoint_option(self):
        self.config.update(use_dhw_setpoint=True, temperature_profile="dvgw",
                           outlet_floor=45, return_floor=40, return_target=43)
        reading = self.reading(outlet=47.3, return_temp=39, dhw_setpoint=52)
        self.assertEqual(monitoring_limits(self.config), (60, 55))
        self.assertEqual(comfort_target(reading, self.config), 55)
        self.assertIn("mindestens 60", start_block(reading, self.config, 180))
        self.assertEqual(
            Observer(self.config, timezone.utc, initial_data()).update(reading, START)["hygiene"],
            "Austritt unter Prüfgrenze",
        )
        self.config["temperature_profile"] = "individual"
        self.assertEqual(monitoring_limits(self.config), (45, 40))
        self.assertIsNone(start_block(reading, self.config, 180))
        self.assertEqual(
            Observer(self.config, timezone.utc, initial_data()).update(reading, START)["hygiene"],
            "Rücklauf unter Prüfgrenze",
        )

    def test_dvgw_profile_preserves_higher_limits(self):
        self.config.update(temperature_profile="dvgw", outlet_floor=64,
                           return_floor=57, return_target=58)
        self.assertEqual(monitoring_limits(self.config), (64, 57))
        self.assertEqual(comfort_target(self.reading(), self.config), 58)

    def test_flow_trigger_requires_current_flow(self):
        data = {"learning_progress": 100, "demand": True, "confidence": 100, "draw_started": 42}
        self.assertIsNone(automatic_trigger(self.reading(flow=0), data, self.config, START, {}))
        self.assertIsNone(automatic_trigger(self.reading(), data, self.config, START, {}))

    def test_activity_text_is_stable_during_small_temperature_changes(self):
        self.config["use_dhw_setpoint"] = True
        first = self.reading(tank=45.5, outlet=45.8, dhw_setpoint=52)
        second = self.reading(tank=45.5, outlet=45.7, dhw_setpoint=52)
        self.assertEqual(temperature_advice(self.config, first),
                         temperature_advice(self.config, second))
        self.assertNotEqual(comfort_target(first, self.config),
                            comfort_target(second, self.config))
        self.assertEqual(start_block(first, self.config, 180, detailed=False),
                         start_block(second, self.config, 180, detailed=False))
        self.assertIn("45.5 °C", start_block(second, self.config, 180))

    @run_with_immediate_switch_mock
    async def test_cold_outlet_can_warm_up_from_a_hot_tank(self):
        self.config["use_dhw_setpoint"] = True
        cold = self.reading(tank=49, outlet=28.56, raw_outlet=28.56,
                            return_temp=29, dhw_setpoint=52)
        self.assertIsNone(start_block(cold, self.config, 180))
        await self.control.start(0, reading=cold)
        self.assertIsNone(self.control.request.target)
        await self.control.tick(self.reading(tank=49, outlet=33, return_temp=30,
                                             dhw_setpoint=52, pump=True), 10)
        self.assertEqual(self.control.status, "Anlauf · Austritt wird warm")
        await self.control.tick(self.reading(tank=49, outlet=47.3, return_temp=38,
                                             dhw_setpoint=52, pump=True), 20)
        self.assertEqual(self.control.request.target, 44.3)
        self.assertEqual(self.control.status, "Pumpenlauf aktiv")

    @run_with_immediate_switch_mock
    async def test_cold_outlet_without_warming_times_out(self):
        self.config["use_dhw_setpoint"] = True
        cold = self.reading(tank=49, outlet=28.56, return_temp=29, dhw_setpoint=52)
        await self.control.start(0, reading=cold)
        running = self.reading(tank=49, outlet=30, return_temp=29, dhw_setpoint=52, pump=True)
        await self.control.tick(running, 59)
        self.assertEqual(self.actions, [True])
        await self.control.tick(running, 60)
        self.assertEqual(self.actions, [True, False])
        self.assertEqual(self.control.status, "Austritt blieb beim Anlauf zu kühl")

    def test_warmup_requires_hot_tank_and_does_not_apply_to_dvgw(self):
        self.config["use_dhw_setpoint"] = True
        cool_tank = self.reading(tank=44.6, outlet=28.56, return_temp=29, dhw_setpoint=52)
        self.assertIn("Warmwasserspeicher 44.6", start_block(cool_tank, self.config, 180))
        hot_tank = self.reading(tank=62, outlet=28.56, return_temp=29, dhw_setpoint=52)
        self.assertIn("Warmwasseraustritt 28.56", start_block(
            hot_tank, {**self.config, "temperature_profile": "dvgw"}, 180))

    def test_restore_saved_modes_with_and_without_control_approval(self):
        for mode in ("observe", "off", "manual", "automatic"):
            with self.subTest(mode=mode):
                self.assertEqual(restore_mode(mode, self.config), mode)
        blocked = {**self.config, "direct_control_approved": False}
        self.assertEqual(restore_mode("manual", blocked), "observe")
        self.assertEqual(restore_mode("automatic", blocked), "observe")
        self.assertEqual(restore_mode("off", blocked), "off")
        self.assertEqual(restore_mode(None, self.config), "observe")
        self.assertEqual(restore_mode("invalid", self.config), "observe")
        self.assertEqual(restore_mode("automatic", {**self.config, "outlet": None}), "observe")

    def test_standalone_calibrates_with_cold_pipes(self):
        config = {**self.config, "control_type": "standalone"}
        cold = self.reading(outlet=28, return_temp=26)
        self.assertIsNone(start_block(cold, config, 180))
        self.assertEqual(automatic_trigger(cold, {"calibration_due": True}, config,
                                           START, {})[0], "calibration")
        self.assertEqual(automatic_trigger(cold, {}, config, START, {})[0], "temperature")
        self.assertIsNone(automatic_trigger(cold, {}, {**config, "base_temperature": False},
                                            START, {}))
        self.assertIsNone(start_block(cold, config, 180))
        self.assertIsNotNone(start_block(self.reading(tank=30, outlet=28), config, 180))

    def test_overnight_window(self):
        config = {**self.config, "control_type": "standalone",
                  "comfort_start": "22:00:00", "comfort_end": "06:00:00"}
        for hour, allowed in [(0, True), (6, False), (21, False), (22, True)]:
            trigger = automatic_trigger(self.reading(), {}, config, START.replace(hour=hour), {})
            self.assertEqual(bool(trigger), allowed)

    def test_prediction_can_start_before_a_runtime_has_been_learned(self):
        future = START + timedelta(seconds=120)
        data = {"learning_progress": 100, "next_demand": future, "learned_runtime": None}
        self.assertEqual(automatic_trigger(self.reading(), data, self.config, START, {}),
                         ("prediction", future.timestamp()))

    def test_auto_uses_runtime_to_schedule_a_prediction(self):
        future = START + timedelta(seconds=65)
        data = {"learning_progress": 100, "next_demand": future, "learned_runtime": 60}
        self.assertIsNone(automatic_trigger(self.reading(), data, self.config, START, {}))
        trigger = automatic_trigger(self.reading(), data, self.config, START + timedelta(seconds=5), {})
        self.assertEqual(trigger, ("prediction", future.timestamp()))


if __name__ == "__main__":
    unittest.main()
