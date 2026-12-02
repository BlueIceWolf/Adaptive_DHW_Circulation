"""Exercise coordinator startup and control decisions against a simulated HA switch."""
from copy import deepcopy
from dataclasses import replace
from datetime import timezone
import importlib
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from test_observer import PACKAGE, Reading, START, run_with_immediate_switch_mock


def load_coordinator():
    modules = {}
    for path in ("homeassistant", "homeassistant.const", "homeassistant.core",
                 "homeassistant.exceptions", "homeassistant.helpers", "homeassistant.helpers.event",
                 "homeassistant.helpers.storage", "homeassistant.helpers.update_coordinator",
                 "homeassistant.util"):
        modules[path] = ModuleType(path)
    modules["homeassistant.const"].EVENT_HOMEASSISTANT_STOP = "stop"
    modules["homeassistant.core"].callback = lambda f: f
    modules["homeassistant.exceptions"].HomeAssistantError = RuntimeError
    event = modules["homeassistant.helpers.event"]
    event.async_track_time_interval = event.async_track_state_change_event = Mock()
    modules["homeassistant.helpers.storage"].Store = Mock()
    class Coordinator:
        def __init__(self, hass, logger, name, config_entry):
            self.hass = hass
            self.name = name
        def async_set_updated_data(self, data):
            self.data = data
    modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = Coordinator
    modules["homeassistant.util"].dt = SimpleNamespace(
        utcnow=lambda: START, get_time_zone=lambda _: timezone.utc)
    with patch.dict(sys.modules, modules):
        return importlib.import_module(PACKAGE + ".coordinator")


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.module = load_coordinator()
        self.entry = SimpleNamespace(entry_id="circuit", title="Warmwasser", options={},
                                     data=dict(control_type="standalone", pump="switch.pump",
                                               tank="sensor.tank", outlet="sensor.outlet",
                                               return_target=55, direct_control_approved=True))
        self.state = SimpleNamespace(state="off")
        states = SimpleNamespace(get=lambda _: self.state,
                                 is_state=lambda _, value: self.state.state == value)
        self.hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"), states=states,
                                    bus=Mock())
        self.saved = {}
        self.learned = None
        self.commands = []
        self.reading = Reading(pump=False, tank=62, outlet=28, return_temp=29)

    async def boot(self):
        c = self.module.CirculationCoordinator(self.hass, self.entry)
        async def save(payload):
            self.saved = deepcopy(payload)
        async def save_learning(payload):
            self.learned = deepcopy(payload)
        async def switch(on):
            self.commands.append(on)
            self.state.state = "on" if on else "off"
            self.reading = replace(self.reading, pump=on)
        c.store = SimpleNamespace(async_load=AsyncMock(return_value=deepcopy(self.saved)),
                                  async_save=save)
        c.learning_store = SimpleNamespace(async_load=AsyncMock(return_value=deepcopy(self.learned)),
                                           async_save=save_learning)
        c.schedule_store = SimpleNamespace(async_load=AsyncMock(return_value=None),
                                           async_save=AsyncMock())
        c._read = lambda _: self.reading
        c._set_pump_switch = c.control.invoke = switch
        await c.async_initialize()
        return c

    @run_with_immediate_switch_mock
    async def test_first_approval_calibration_and_restart(self):
        self.entry.data["direct_control_approved"] = False
        c = await self.boot()
        self.assertEqual(c.mode, "observe")
        self.entry.data["direct_control_approved"] = True
        c = await self.boot()
        self.assertEqual(c.mode, "automatic")
        c.observer.off_at -= 200
        await c._control_tick(START)
        self.assertEqual(self.commands, [True])
        self.assertEqual(c.control.request.trigger, "calibration")
        self.assertEqual(self.saved["calibration_attempt"], START.timestamp())
        await c.async_set_mode("off")
        self.assertEqual(self.commands, [True, False])
        self.assertEqual((await self.boot()).mode, "off")

    @run_with_immediate_switch_mock
    async def test_hygiene_with_missing_temperatures_survives_restart(self):
        self.entry.data["temperature_profile"] = "dvgw"
        self.reading = Reading(pump=False)
        c = await self.boot()
        await c._control_tick(START)
        self.assertEqual(self.commands, [True])
        await c.async_shutdown()
        c = await self.boot()
        await c._control_tick(START)
        self.assertEqual(self.commands, [True])
        self.assertTrue(c.data["fault"])
        self.assertIn("nicht abgesichert", c.data["outage"])

    @run_with_immediate_switch_mock
    async def test_damaged_model_preserves_base_control(self):
        await self.boot()
        self.learned = {"version": 1, "model": {"runs": None}, "backup": None}
        with self.assertLogs(self.module._LOGGER, level="ERROR"):
            c = await self.boot()
        self.assertEqual(c.mode, "automatic")
        self.assertTrue(c.data["fault"])
        c.observer.off_at -= 200
        await c._control_tick(START)
        self.assertEqual(self.commands, [True])

    @run_with_immediate_switch_mock
    async def test_learning_survives_settings_change_and_reload(self):
        first = await self.boot()
        first.observer.data["runs"].append({"seconds": 90, "usable": False, "supply": 48,
                                             "started": START.timestamp(),
                                             "ended": START.timestamp() + 90})
        first.observer.dirty = True
        await first.async_flush()
        saved_model = deepcopy(self.learned["model"])
        self.entry.options["return_target"] = 57
        restarted = await self.boot()
        self.assertEqual(restarted.observer.data, saved_model)
        self.assertTrue(self.learned["backup"])

    @run_with_immediate_switch_mock
    async def test_legacy_hash_mismatch_migrates_existing_model(self):
        legacy = self.module.initial_data()
        legacy["since"] = START.timestamp() - 86400
        self.saved = {"model": deepcopy(legacy), "inputs": "old-config-hash", "mode": "observe"}
        self.entry.options["return_target"] = 58
        c = await self.boot()
        self.assertEqual(c.observer.data["since"], legacy["since"])
        self.assertEqual(self.learned["version"], 1)

    @run_with_immediate_switch_mock
    async def test_recorder_flow_import_is_direct_and_deduplicated(self):
        c = await self.boot()
        stamp = START.timestamp() - 3600
        first = await c.async_import_history([{"start": stamp, "confidence": 100, "source": "flow"}])
        second = await c.async_import_history([{"start": stamp + 20, "confidence": 100, "source": "flow"}])
        self.assertEqual(first["imported"], 1)
        self.assertTrue(c.observer.data["draws"][-1]["direct"])
        self.assertEqual(second["imported"], 0)
        self.assertEqual(second["duplicate"], 1)

    @run_with_immediate_switch_mock
    async def test_supplementary_leaves_external_run_alone(self):
        self.entry.data["control_type"] = "supplementary"
        self.state.state = "on"
        self.reading = replace(self.reading, pump=True)
        c = await self.boot()
        await c.async_set_mode("automatic")
        await c._control_tick(START)
        await c.async_shutdown()
        self.assertEqual(self.commands, [])


    @run_with_immediate_switch_mock
    async def test_card_calibration_uses_regular_interlocks(self):
        c = await self.boot()
        await c.async_set_mode("observe")
        with self.assertRaises(RuntimeError):
            await c.async_request_now(calibrate=True)
        await c.async_set_mode("manual")
        with self.assertRaises(RuntimeError):
            await c.async_request_now(calibrate=True)
        self.assertEqual(self.commands, [])
        c.observer.off_at -= 200
        await c.async_request_now(calibrate=True)
        self.assertEqual(c.control.request.trigger, "calibration")
        self.assertEqual(self.commands, [True])
        await c.async_release_now()
        self.assertEqual(self.commands, [True, False])
