"""Administrator-only operations scoped to a loaded Eleconomy entry."""

import asyncio
import secrets
import sqlite3
from time import monotonic
from weakref import WeakValueDictionary

import voluptuous as vol

from homeassistant.components import websocket_api as ws
from homeassistant.components.websocket_api import const

from .engine.model import day_at
from .engine.tariffs import ONE_DAY, date_value
from .gateway_secrets import remove_gateway
from .sources import DOMAIN

DESTRUCTIVE = ("erase_now", "erase_rebuild", "factory")
OPTIONS = {
    "status": set(), "verify": set(), "recalculate": {"range"}, "prepare": {"operation"},
    "statistical_review": {"scope"}, "withdraw_statistics": {"scope", "receipt"},
    **{op: {"confirmation"} for op in DESTRUCTIVE},
}


async def _erase(hass, connection, entry, runtime, action, original_options, reset):
    async with entry.setup_lock, runtime.maintenance_lock:
        if (not connection.user.is_admin or hass.config_entries.async_get_entry(entry.entry_id) is not entry
                or getattr(entry, "runtime_data", None) is not runtime or runtime.stopping.is_set()
                or runtime.history_reset is not reset
                or (entry.options or entry.data) is not original_options):
            raise ValueError("Stale maintenance confirmation")
        await runtime.erase(action)
    if action == "factory":
        return await finish_factory_reset(hass, entry)
    return {"status": "complete"}


async def finish_factory_reset(hass, entry):
    """Called only after a committed factory tombstone, also at cold startup."""
    locks = hass.data.setdefault(f"{DOMAIN}_factory_locks", WeakValueDictionary())
    lock = locks.get(entry.entry_id)
    if lock is None:
        lock = locks[entry.entry_id] = asyncio.Lock()
    async with lock:
        async with entry.setup_lock:
            if hass.config_entries.async_get_entry(entry.entry_id) is not entry:
                return {"status": "complete"}
            options = entry.options or entry.data
            # Core logs individual remove-hook failures but can still return success.
            # Cleanup must succeed before asking Core to retire the entry.
            for reference in (options.get("remote", {}).get("credential_id"), options.get("retired_gateway")):
                if reference:
                    await remove_gateway(hass, reference)
        if hass.config_entries.async_get_entry(entry.entry_id) is not entry:
            return {"status": "complete"}
        try:
            outcome = await hass.config_entries.async_remove(entry.entry_id)
        except KeyError:
            # A native HA deletion may have already removed the same entry.
            if hass.config_entries.async_get_entry(entry.entry_id) is entry:
                raise
            return {"status": "complete"}
    return {"status": "restart_required" if outcome.get("require_restart") else "complete"}


@ws.websocket_command({
    vol.Required("type"): f"{DOMAIN}/maintenance",
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=64)),
    vol.Required("action"): vol.In(tuple(OPTIONS)),
    vol.Optional("operation"): vol.In(DESTRUCTIVE),
    vol.Optional("confirmation"): vol.All(str, vol.Match(r"^[0-9a-f]{48}$")),
    vol.Optional("range"): vol.In(("today", "period", "all")),
    vol.Optional("start"): vol.All(str, vol.Match(r"^\d{4}-\d{2}-\d{2}$")),
    vol.Optional("last"): vol.All(str, vol.Match(r"^\d{4}-\d{2}-\d{2}$")),
    vol.Optional("scope"): vol.All(str, vol.Length(min=1, max=320)),
    vol.Optional("receipt"): vol.All(str, vol.Match(r"^[0-9a-f]{64}$")),
})
@ws.async_response
async def maintenance(hass, connection, msg):
    if not connection.user.is_admin:
        connection.send_error(msg["id"], const.ERR_UNAUTHORIZED, "Administrator required")
        return
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    runtime = getattr(entry, "runtime_data", None)
    if entry is None or entry.domain != DOMAIN or runtime is None or runtime.stopping.is_set():
        connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy entry not loaded")
        return
    action = msg["action"]
    keys = OPTIONS[action] | ({"start", "last"} if action == "recalculate" and msg.get("range") == "period" else set())
    if msg.keys() - {"type", "id", "entry_id", "action"} != keys:
        connection.send_error(msg["id"], const.ERR_INVALID_FORMAT, "Invalid maintenance request")
        return

    execute = hass.async_add_executor_job
    reset = runtime.history_reset
    try:
        if action == "status":
            result = await execute(runtime.store.maintenance_status)
        elif action == "verify":
            result = await execute(runtime.store.diagnostic_integrity)
        elif action == "statistical_review":
            result = await execute(runtime.store.statistical_reviews, msg["scope"])
        elif action == "withdraw_statistics":
            async with entry.setup_lock, runtime.maintenance_lock:
                if (not connection.user.is_admin or runtime.stopping.is_set()
                        or getattr(entry, "runtime_data", None) is not runtime or runtime.history_reset is not reset):
                    raise ValueError
                result = await execute(runtime.store.withdraw_statistics, msg["scope"], msg["receipt"])
                runtime.notify("proof")
        elif action == "recalculate":
            now = runtime.now()
            today = day_at(now, runtime.store.zone)
            if msg["range"] == "today":
                start = end = today
            elif msg["range"] == "period":
                start, end = date_value(msg["start"]), date_value(msg["last"])
                if not start <= end <= today or (end-start).days >= 3660:
                    raise ValueError
            else:
                start = end = None
            async with runtime.maintenance_lock:
                if runtime.stopping.is_set():
                    raise ValueError
                result = await execute(runtime.store.queue_recalculation, str(start) if start else None,
                                       str(end+ONE_DAY) if end else None, now)
                runtime.tick = True
                runtime.wake.set()
        elif action == "prepare":
            token = secrets.token_hex(24)
            runtime.maintenance_confirmation = (
                connection, msg["operation"], token, monotonic()+120, entry.options or entry.data,
            )
            result = {"confirmation": token, "expires_in": 120}
        else:
            saved = runtime.maintenance_confirmation
            if (not saved or saved[0] is not connection or saved[1] != action or saved[3] < monotonic()
                    or not secrets.compare_digest(saved[2], msg["confirmation"])):
                raise ValueError
            runtime.maintenance_confirmation = None  # consume before the first await
            task = hass.async_create_task(_erase(hass, connection, entry, runtime, action, saved[4], reset),
                                          "Eleconomy confirmed maintenance")
            result = await asyncio.shield(task)
    except ValueError:
        connection.send_error(msg["id"], const.ERR_INVALID_FORMAT, "Invalid or expired maintenance operation")
        return
    except (OSError, sqlite3.Error, RuntimeError):
        connection.send_error(msg["id"], const.ERR_UNKNOWN_ERROR, "Maintenance did not fully complete")
        return
    if (not connection.user.is_admin or (action not in DESTRUCTIVE and (
            runtime.stopping.is_set() or getattr(entry, "runtime_data", None) is not runtime
            or runtime.history_reset is not reset))):
        connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy operation no longer current")
        return
    connection.send_result(msg["id"], result)
