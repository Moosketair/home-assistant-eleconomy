"""Bounded admin-only HA access to per-entry local data, without a frontend."""

from datetime import date
from decimal import Decimal
from fractions import Fraction
import sqlite3

import voluptuous as vol

from homeassistant.components import websocket_api as ws
from homeassistant.components.websocket_api import const

from .sources import DOMAIN
from .engine.equipment import analysis
from .engine.curves import decimal_energy
from .engine.finance import rounded
from .engine.forecast import overview
from .engine.model import day_at
from .engine.tariffs import ONE_DAY, date_value
from .nucleus.store import Stale


@ws.websocket_command({
    vol.Required("type"): f"{DOMAIN}/history",
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=64)),
    vol.Optional("day"): vol.All(str, vol.Match(r"^\d{4}-\d{2}-\d{2}$")),
    vol.Optional("start"): vol.All(str, vol.Match(r"^\d{4}-\d{2}-\d{2}$")),
    vol.Optional("end"): vol.All(str, vol.Match(r"^\d{4}-\d{2}-\d{2}$")),
    vol.Optional("scope"): vol.All(str, vol.Length(min=1, max=320)),
    vol.Optional("assets_before"): vol.All(int, vol.Range(min=1, max=2**63 - 1)),
    vol.Optional("assets"): bool,
})
@ws.async_response
async def history(hass, connection, msg):
    if not connection.user.is_admin:
        connection.send_error(msg["id"], const.ERR_UNAUTHORIZED, "Administrator required")
        return
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    runtime = getattr(entry, "runtime_data", None)
    if entry is None or entry.domain != DOMAIN or runtime is None or runtime.stopping.is_set():
        connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy entry not loaded")
        return
    reset = runtime.history_reset
    scope = msg.get("scope", runtime.scope)
    stamp = runtime.admission(scope)
    try:
        if msg.get("assets"):
            if any(key in msg for key in ("day", "start", "end", "scope")):
                raise ValueError
            def read():
                assets = runtime.store.assets(before=msg.get("assets_before", 2**63 - 1))
                # Map historic and active scopes without exposing raw registry IDs or period maps.
                return {"assets": {epoch: {key: asset[key] for key in (
                    "role", "entity", "kind", "scope", "opened", "closed",
                )} for epoch, asset in assets.items()}, "next_before": min(assets) if len(assets) == 100 else None}
        elif "day" in msg and "start" not in msg and "end" not in msg:
            day = date.fromisoformat(msg["day"])
            if not 1971 <= day.year <= 9998:
                raise ValueError
            def read():
                return runtime.store.day_report(day, scope)
        elif "start" in msg and "end" in msg and "day" not in msg:
            start, end = date.fromisoformat(msg["start"]), date.fromisoformat(msg["end"])
            if not 0 < (end - start).days <= 366:
                raise ValueError
            def read():
                return runtime.store.history_range(scope, start, end)
        elif not any(key in msg for key in ("day", "start", "end")):
            connection.send_result(msg["id"], {"scope": runtime.scope, "power": runtime.active_power()})
            return
        else:
            raise ValueError
        result = await hass.async_add_executor_job(read)
    except Stale:
        connection.send_error(msg["id"], "eleconomy_changed", "Collection under review")
        return
    except ValueError:
        connection.send_error(msg["id"], const.ERR_INVALID_FORMAT, "Invalid date or range (max 366 days)")
        return
    except (OSError, sqlite3.Error):
        connection.send_error(msg["id"], const.ERR_UNKNOWN_ERROR, "Eleconomy storage unavailable")
        return
    if (not connection.user.is_admin or runtime.stopping.is_set() or getattr(entry, "runtime_data", None) is not runtime
            or runtime.history_reset is not reset):
        connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy entry no longer loaded")
        return
    payload = _wire(result)
    with runtime.store.barrier.lock:
        if not runtime.admitted(stamp, scope):
            connection.send_error(msg["id"], "eleconomy_changed", "Collection under review")
            return
        connection.send_result(msg["id"], payload)


def _wire(value, quantity=False):
    if isinstance(value, Fraction):
        return str(decimal_energy(value)) if quantity else rounded(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return [_wire(item, quantity) for item in value]
    if isinstance(value, dict):
        return {key: _wire(item, key != "percent" and (quantity or (
                     isinstance(key, str) and (key == "kwh" or key.endswith("_kwh") or key.startswith("kwh_")))))
                 for key, item in value.items()
                 if key not in ("_support", "_series", "_energy_evidence", "_tariff_proofs")}
    return value


@ws.websocket_command({
    vol.Required("type"): f"{DOMAIN}/finance",
    vol.Required("entry_id"): vol.All(str, vol.Length(min=1, max=64)),
    vol.Required("view"): vol.In(("overview", "history", "equipment", "contracts")),
    vol.Optional("start"): vol.All(str, vol.Match(r"^\d{4}-\d{2}-\d{2}$")),
    vol.Optional("end"): vol.All(str, vol.Match(r"^\d{4}-\d{2}-\d{2}$")),
    vol.Optional("scope"): vol.All(str, vol.Length(min=1, max=320)),
    vol.Optional("contract_cursor"): vol.ExactSequence([vol.All(int, vol.Range(min=0, max=2**63-1)),
                                                         vol.All(int, vol.Range(min=1, max=2**63-1))]),
    vol.Optional("color_cursor"): vol.ExactSequence([vol.All(str, vol.Match(r"^\d{4}-\d{2}-\d{2}$")),
                                                      vol.All(int, vol.Range(min=1, max=2**63-1))]),
})
@ws.async_response
async def financial(hass, connection, msg):
    if not connection.user.is_admin:
        connection.send_error(msg["id"], const.ERR_UNAUTHORIZED, "Administrator required")
        return
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    runtime = getattr(entry, "runtime_data", None)
    if entry is None or entry.domain != DOMAIN or runtime is None or runtime.stopping.is_set():
        connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy entry not loaded")
        return
    reset = runtime.history_reset
    view = msg["view"]
    scope = msg.get("scope", runtime.scope)
    dependency = None if view == "equipment" else scope
    stamp = runtime.admission(dependency)
    try:
        contract_cursor, color_cursor = msg.get("contract_cursor"), msg.get("color_cursor")
        if view != "contracts" and (contract_cursor or color_cursor):
            raise ValueError
        if view == "overview" and not any(k in msg for k in ("start", "end", "scope")):
            now = runtime.now()
            day = day_at(now, runtime.store.zone)
            power = runtime.active_power() if scope != "site_load" else None
            period = runtime.active_period(now)

            def read():
                data = overview(runtime.finance, scope, day, runtime.finance_plan,
                                live=(now, power["value"] if power else None, period), open_at=now)
                if power:
                    data["live"]["power_observed_at"] = power["observed_at"]
                return data
        elif view in ("history", "equipment") and all(k in msg for k in ("start", "end")):
            start, end = date_value(msg["start"]), date_value(msg["end"])
            now = runtime.now()
            today = day_at(now, runtime.store.zone)
            if not 0 < (end-start).days <= (31 if view == "equipment" else 366) or end > today + ONE_DAY:
                raise ValueError
            if view == "history":
                def read():
                    return runtime.finance.history(scope, start, end, open_at=now)
            elif scope == runtime.scope:
                def read():
                    return analysis(runtime.finance, scope, start, end, graph,
                                    attested_epochs=bindings)
                graph, bindings = runtime.active_equipment_graph()
            else:
                raise ValueError
        elif view == "contracts" and not any(k in msg for k in ("start", "end", "scope")):
            if color_cursor:
                date_value(color_cursor[0])

            def read():
                return runtime.finance.revisions(contract_cursor, color_cursor)
        else:
            raise ValueError
        result = await hass.async_add_executor_job(read)
    except Stale:
        connection.send_error(msg["id"], "eleconomy_changed", "Collection under review")
        return
    except (ValueError, OverflowError):
        connection.send_error(msg["id"], const.ERR_INVALID_FORMAT, "Invalid financial query")
        return
    except (OSError, sqlite3.Error):
        connection.send_error(msg["id"], const.ERR_UNKNOWN_ERROR, "Eleconomy storage unavailable")
        return
    if (not connection.user.is_admin or runtime.stopping.is_set() or getattr(entry, "runtime_data", None) is not runtime
            or runtime.history_reset is not reset):
        connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy entry no longer loaded")
        return
    if view == "equipment" and (graph, bindings) != runtime.active_equipment_graph():
        connection.send_error(msg["id"], const.ERR_UNKNOWN_ERROR, "Equipment sources changed during calculation")
        return
    payload = {"money_unit": "EUR", "energy_unit": "kWh", **_wire(result)}
    with runtime.store.barrier.lock:
        if view != "contracts" and not runtime.admitted(stamp, dependency):
            connection.send_error(msg["id"], "eleconomy_changed", "Collection under review")
            return
        connection.send_result(msg["id"], payload)
