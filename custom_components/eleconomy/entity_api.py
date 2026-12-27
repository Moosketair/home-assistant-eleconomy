"""Administrator-only catalogue, scalar previews and explicit registry changes."""

import asyncio
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
import sqlite3

import voluptuous as vol

from homeassistant.components import websocket_api as ws
from homeassistant.components.websocket_api import const
from homeassistant.helpers.translation import async_get_translations

from .entity_data import ASSET_METRICS, CATALOG, catalogue, dependency, read_values
from .sensor import INTERVALS
from .sources import DOMAIN
from .ui_equipment import assets

KEY = vol.All(str, vol.Length(min=1, max=96))


async def _select(entry, runtime, collection, current, reset, changes, records):
    async with entry.setup_lock, runtime.maintenance_lock:
        if not current() or runtime.history_reset is not reset:
            raise ValueError
        await collection.select(changes, records)
        return {key: {"id": row.entity_id, "enabled": not row.disabled}
                for key in changes if (row := collection.registered(key))}


def _wire_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (Fraction, Decimal)):
        return float(value)
    return value


@ws.websocket_command({
    vol.Required("type"): f"{DOMAIN}/entities",
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=64)),
    vol.Required("action"): vol.In(("catalogue", "preview", "select")),
    vol.Optional("language"): vol.In(("fr", "en")),
    vol.Optional("keys"): vol.All([KEY], vol.Length(max=36)),
    vol.Optional("changes"): vol.All({KEY: bool}, vol.Length(min=1, max=36)),
    vol.Optional("confirm_financial"): bool,
})
@ws.async_response
async def entities(hass, connection, msg):
    if not connection.user.is_admin:
        connection.send_error(msg["id"], const.ERR_UNAUTHORIZED, "Administrator required")
        return
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    runtime = getattr(entry, "runtime_data", None)
    collection = getattr(runtime, "entity_collection", None)

    def current():
        return (connection.user.is_admin and collection is not None
                and getattr(entry, "runtime_data", None) is runtime and not runtime.stopping.is_set())

    if not current():
        connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy entry not loaded")
        return
    action = msg["action"]
    expected = {"catalogue": {"language"}, "preview": {"keys"},
                "select": {"changes", "confirm_financial"}}
    if msg.keys() - {"type", "id", "entry_id", "action"} != expected[action]:
        connection.send_error(msg["id"], const.ERR_INVALID_FORMAT, "Invalid entity parameters")
        return
    choices = assets(runtime)
    reset = runtime.history_reset
    records = catalogue(runtime, choices)
    try:
        if action == "catalogue":
            translations = await async_get_translations(hass, msg["language"], "entity", {DOMAIN})
            selected = {key: {"id": row.entity_id, "enabled": not row.disabled and
                              (not metric.financial or key in collection.authorized)}
                        for key, (metric, _) in records.items() if (row := collection.registered(key))}
            result = {
                "metrics": [{"key": m.key, "category": m.category, "unit": m.unit, "financial": m.financial,
                             "name": translations[f"component.{DOMAIN}.entity.sensor.{m.key}.name"]}
                            for m in (*CATALOG, *ASSET_METRICS)],
                "assets": [{"key": a.key, "name": a.name, "detail": a.detail} for a in choices.values()],
                "selected": selected,
            }
        elif action == "preview":
            keys = set(msg["keys"])
            if keys - records.keys():
                raise ValueError
            scopes = {dependency(runtime, records[key]) for key in keys}
            stamps = {scope: runtime.admission(scope) for scope in scopes}
            result = {}
            for lane in INTERVALS:
                requests = {k: records[k] for k in keys if records[k][0].lane == lane}
                if requests:
                    values, _ = await read_values(runtime, lane, requests)
                    result.update({k: {"value": _wire_value(v.value), **v.attributes} for k, v in values.items()})
        else:
            changes = msg["changes"]
            if changes.keys() - records.keys() or (not msg["confirm_financial"] and any(
                    active and records[key][0].financial for key, active in changes.items())):
                raise ValueError
            result = await asyncio.shield(hass.async_create_task(
                _select(entry, runtime, collection, current, reset, changes, records),
                "Eleconomy entity selection"))
    except (ValueError, OverflowError):
        connection.send_error(msg["id"], const.ERR_INVALID_FORMAT, "Invalid selection or missing financial consent")
        return
    except (OSError, sqlite3.Error):
        connection.send_error(msg["id"], const.ERR_UNKNOWN_ERROR, "Eleconomy storage unavailable")
        return
    if not current() or runtime.history_reset is not reset:
        connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy entry no longer loaded")
        return
    if action == "preview" and any(not runtime.admitted(v, k) for k, v in stamps.items()):
        connection.send_error(msg["id"], "eleconomy_changed", "Collection under review")
        return
    connection.send_result(msg["id"], result)
