"""Replay time-series cases without a Home Assistant process."""

from datetime import datetime, timedelta, timezone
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


if __name__ == "__main__":
    unittest.main()
