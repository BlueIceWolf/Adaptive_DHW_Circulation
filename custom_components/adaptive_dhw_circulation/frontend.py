"""Serve the local card and resolve only entities visible to the current user."""

from hashlib import sha256
import logging
from pathlib import Path
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.components.lovelace.resources import ResourceStorageCollection
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN
from .thermal_model import cooldown_values

FILE = Path(__file__).parent / "www" / "adaptive-dhw-circulation-card.js"
URL = "/adaptive_dhw_circulation/adaptive-dhw-circulation-card.js"
_LOGGER = logging.getLogger(__name__)


async def async_setup_card(hass):
    await hass.http.async_register_static_paths([StaticPathConfig(URL, str(FILE), False)])
    websocket_api.async_register_command(hass, installations)
    websocket_api.async_register_command(hass, statistics)
    websocket_api.async_register_command(hass, schedule)
    websocket_api.async_register_command(hass, save_schedule)
    websocket_api.async_register_command(hass, import_history)
    resources = hass.data[LOVELACE_DATA].resources
    if isinstance(resources, ResourceStorageCollection):
        version = await hass.async_add_executor_job(lambda: sha256(FILE.read_bytes()).hexdigest()[:16])
        try:
            await resources.async_get_info()
            item = next((r for r in resources.async_items() if urlsplit(r["url"]).path == URL), None)
            url = f"{URL}?v={version}"
            if item is None:
                await resources.async_create_item({"res_type": "module", "url": url})
            elif item["url"] != url or item.get("type") != "module":
                await resources.async_update_item(item["id"], {"res_type": "module", "url": url})
        except Exception:
            _LOGGER.exception("Kartenressource konnte nicht registriert werden: %s", URL)


def visible_systems(hass, user):
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        device = devices.async_get_device(identifiers={(DOMAIN, entry.entry_id)})
        if not device or not getattr(entry, "runtime_data", None):
            continue
        entities = {
            row.unique_id.removeprefix(entry.entry_id + "_"): row.entity_id
            for row in er.async_entries_for_config_entry(registry, entry.entry_id)
            if row.platform == DOMAIN and row.device_id == device.id and not row.disabled_by
            and row.unique_id.startswith(entry.entry_id + "_")
            and user.permissions.check_entity(row.entity_id, POLICY_READ)
        }
        if entities:
            settings = entry.runtime_data.settings
            inputs = {key: entity_id for key, entity_id in settings.items()
                      if key in {"tank", "outlet", "return", "heating", "flow", "power", "presence"}
                      and isinstance(entity_id, str)
                      and user.permissions.check_entity(entity_id, POLICY_READ)}
            pump_input = settings.get("pump_feedback") or settings.get("pump")
            if isinstance(pump_input, str) and user.permissions.check_entity(pump_input, POLICY_READ):
                inputs["pump"] = pump_input
            yield entry, {"id": device.id, "name": device.name_by_user or entry.title,
                          "entities": entities, "profile": entry.runtime_data.settings["temperature_profile"],
                          "inputs": inputs,
                          "flow_threshold": settings.get("flow_threshold", 0.4),
                          "standalone": entry.runtime_data.settings["control_type"] == "standalone"}


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/installations"})
@callback
def installations(hass, connection, msg):
    connection.send_result(msg["id"], [row for _, row in visible_systems(hass, connection.user)])


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/statistics", vol.Required("device"): str})
@callback
def statistics(hass, connection, msg):
    for entry, row in visible_systems(hass, connection.user):
        if row["id"] != msg["device"]:
            continue
        model = entry.runtime_data.observer.data
        entities = row["entities"]
        result = {}
        if "learned_runs" in entities:
            result["runs"] = [{k: run.get(k) for k in ("started", "ended", "seconds", "estimate",
                               "to_target", "usable", "inferred")} for run in model["runs"]]
        if "cooling_rate" in entities:
            curves = [c for c in model["cooldowns"] if any(k in c for k in ("5","15","30","60"))]
            result["cooling"] = {"count": len(curves), "points": cooldown_values(curves),
                                 "updated": model.get("cooling_updated")}
        if "learning_samples" in entities and "today_draws" in entities:
            result["profile"] = [None if not c else [c["observations"], c["events"], c["updated"]]
                                 for c in model["profile"]]
            result["draws"] = [{k: d.get(k) for k in ("start", "duration", "direct")} for d in model["draws"]]
        connection.send_result(msg["id"], result)
        return
    connection.send_error(msg["id"], "not_found", "Device unavailable")


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/schedule",
                                  vol.Required("device"): str})
@callback
def schedule(hass, connection, msg):
    for entry, row in visible_systems(hass, connection.user):
        if row["id"] == msg["device"]:
            coordinator = entry.runtime_data
            data = {"version": 1, "days": coordinator.settings.get("comfort_windows")}
            if not coordinator._valid_schedule(data):
                data = {"version": 1, "days": [[] for _ in range(7)]}
            connection.send_result(msg["id"], data)
            return
    connection.send_error(msg["id"], "not_found", "Device unavailable")


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/schedule/save",
                                  vol.Required("device"): str,
                                  vol.Required("schedule"): dict})
@websocket_api.async_response
async def save_schedule(hass, connection, msg):
    for entry, row in visible_systems(hass, connection.user):
        if row["id"] != msg["device"]:
            continue
        try:
            await entry.runtime_data.async_set_schedule(msg["schedule"])
        except Exception as err:
            connection.send_error(msg["id"], "invalid_format", str(err))
            return
        connection.send_result(msg["id"], msg["schedule"])
        return
    connection.send_error(msg["id"], "not_found", "Device unavailable")


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/history/import",
                                  vol.Required("device"): str,
                                  vol.Required("draws"): list})
@websocket_api.async_response
async def import_history(hass, connection, msg):
    for entry, row in visible_systems(hass, connection.user):
        if row["id"] != msg["device"]:
            continue
        try:
            result = await entry.runtime_data.async_import_history(msg["draws"])
        except Exception as err:
            connection.send_error(msg["id"], "invalid_format", str(err))
            return
        connection.send_result(msg["id"], result)
        return
    connection.send_error(msg["id"], "not_found", "Device unavailable")
