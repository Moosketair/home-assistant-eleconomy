"""Bounded UI adapter. The browser never supplies trusted financial results."""

from asyncio import shield
from dataclasses import asdict
from functools import partial
import sqlite3

import voluptuous as vol

from homeassistant.components import websocket_api as ws
from homeassistant.components.recorder import get_instance
from homeassistant.components.websocket_api import const
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .api import _wire
from .engine.equipment import analysis, roots, separate_branches
from .engine.evidence import catalog_from
from .engine.model import HOUR, day_at, stamp
from .engine.tariffs import ONE_DAY, date_value, effective_at
from .nucleus.store import Stale
from .recorder_port import power_samples
from .runtime import UPDATE_EVENT
from .sources import DOMAIN, reading, recorder_identity_since, state_kind
from .ui_analysis import (background, calendar_detail, calendar_month, compare_series, comparison,
                          equipment_report, export_csv, home_observed, provenance_month)
from .ui_data import (annual_trial, current_terms, dashboard, device_period, home_forecast, reliability, settings_values,
                      simulation, timeline)
from .ui_equipment import assets, equipment_graph as _equipment_graph

VIEWS = ("context", "live", "instant", "assets", "power", "dashboard", "timeline", "equipment", "device", "annual_trial",
         "compare_series", "equipment_report",
         "reliability", "simulate", "comparison", "calendar", "calendar_detail", "background", "csv",
         "remote_status", "remote_sync", "remote_index", "remote_contract", "rate_edit",
         "home_observed", "home_forecast", "provenance", "settings")
DATE = vol.All(str, vol.Match(r"^\d{4}-\d{2}-\d{2}$"))
HOME_PERIOD = ("today", "yesterday", "month", "year")
HEAVY_VIEWS = frozenset({
    "dashboard", "live", "timeline", "equipment", "equipment_report", "device", "reliability", "annual_trial",
    "simulate", "comparison", "compare_series", "calendar", "calendar_detail", "background", "csv",
    "home_observed", "home_forecast", "provenance",
})
PARAMETERS = {
    "annual_trial": {"monthly", "count"},
    "compare_series": {"start", "end", "resolution", "lag", "reference"},
    "equipment_report": {"start", "end", "resolution", "lag", "detail"},
    "context": set(), "live": set(), "instant": set(), "assets": set(), "power": {"minutes"}, "dashboard": set(),
    "timeline": {"start", "end", "resolution"}, "equipment": {"start", "end"},
    "device": {"asset"}, "reliability": {"start", "end"}, "simulate": {"monthly"},
    "comparison": {"start", "end", "lag"}, "calendar": {"day"}, "calendar_detail": {"day"},
    "background": set(), "csv": {"start", "end", "language"},
    "remote_status": set(), "remote_sync": set(), "remote_index": set(), "remote_contract": set(),
    "rate_edit": {"rate_edit"},
    "home_observed": {"periods"}, "home_forecast": {"forecasts"}, "provenance": {"day"}, "settings": set(),
}

class ReadBusy(Exception):
    """Do not enqueue another expensive projection for a saturated entry."""


class ReadInvalidated(Exception):
    """An authority change overtook a submitted read."""


def _safe_source(runtime, src):
    name = src.entity
    return (name not in runtime.invalid and runtime._identity_matches(src)
            and (name not in runtime.watches or runtime._proof_matches(name)))


@ws.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def subscribe(hass, connection, msg):
    """Entry-scoped invalidation hints only; all data still use ACL-checked reads."""
    if not connection.user.is_admin:
        connection.send_error(msg["id"], const.ERR_UNAUTHORIZED, "Administrator required")
        return

    @callback
    def changed(data):
        if connection.user.is_admin:
            connection.send_event(msg["id"], data)

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, UPDATE_EVENT, changed)
    connection.send_result(msg["id"])


def _live_power(runtime, source, now):
    if runtime.store.mode == "enedis" or source is None or not _safe_source(runtime, source):
        return None
    state = runtime.hass.states.get(source.entity)
    if state is None:
        return None
    at = stamp(state.last_reported)
    if at < runtime.history_reset.get("at", 0):
        return None
    point = reading(state, source, at)
    if not 0 <= now-at <= runtime.store.policy.power_gap or (
        point.value is None or point.value > runtime.store.policy.max_kw
    ):
        return None
    return {"value": str(point.value * 1000), "unit": "W", "observed_at": at,
            "valid_until": at + runtime.store.policy.power_gap}


def _context(runtime, now):
    sources = []
    for entity, src in runtime.sources.items():
        state = runtime.hass.states.get(entity)
        watch = entity in runtime.watches
        at = stamp(state.last_reported) if state else None
        period = runtime.period_status(src, now) if src.kind == "period" else None
        stale = src.kind == "power" and at is not None and not 0 <= now-at <= runtime.store.policy.power_gap
        incompatible = (state is not None and state.state not in ("unknown", "unavailable")
                        and src.kind != "period" and (state_kind(state) != src.kind or (
                            src.kind == "energy" and state.attributes.get("state_class") != src.semantics)))
        status = ("reconfirm" if watch and not runtime._proof_matches(entity) else
                  "suspended" if not _safe_source(runtime, src) else
                  ("available" if period["category"] else "unavailable") if period is not None else
                  "available" if not stale and reading(state, src, now).value is not None else "unavailable")
        sources.append({
            "role": src.role, "scope": src.scope, "entity": entity, "kind": src.kind,
            "issue": "incompatible" if incompatible else "stale" if stale else None,
            "epoch": runtime.epochs[src.role], "status": status, "last_report": at if status == "available" else None,
            "name": runtime.equipment_aliases.get(src.scope) or (state.name if state else entity),
            **(period or {}),
        })
    limits = runtime.store.thresholds
    return {
        "zone": runtime.store.zone.key, "today": day_at(now, runtime.store.zone).isoformat(),
        "scope": runtime.scope, "sources": sources, "thresholds": asdict(limits),
        "retention_days": runtime.store.policy.half_days, "billing": {
            k: runtime.finance_plan[k] for k in ("start", "end") if k in runtime.finance_plan
        },
        "mode": runtime.store.mode,
        "rate_status": runtime.rate_status,
        "history_status": runtime.history_status.get("status"),
        "history_attention": sum(row.get("earlier_excluded", False) or
                                 row["reason"] in ("partial", "identity_limit", "identity_changed",
                                                   "invalid_statistics", "no_history", "rejected_snapshot")
                                 for row in runtime.history_status.get("sources", {}).values()),
        "recorder_ok": ("recorder" in runtime.hass.config.components
                         and get_instance(runtime.hass).is_alive()
                         and not (runtime.recorder_failed or runtime.current_recorder_failed)),
    }


def _live(runtime, now, watts, period):
    with runtime.store.transaction(write=False) as db:
        catalog = catalog_from(db, runtime.store.zone)
        terms = current_terms(catalog, now, watts, period["category"],
                              prefer_observed=runtime.offpeak_method == "both" and period["period_status"] == "reported")
        return {**terms, "period_status": period["period_status"]}


def _live_day(runtime, now, watts, period):
    with runtime.store.transaction(write=False) as db:
        catalog = catalog_from(db, runtime.store.zone)
        terms = current_terms(catalog, now, watts, period["category"],
                              prefer_observed=runtime.offpeak_method == "both" and period["period_status"] == "reported")
        today = runtime.finance.day_row(db, catalog, runtime.scope, day_at(now, catalog.zone), open_at=now)
        return {**terms, "period_status": period["period_status"]}, today


@ws.websocket_command({
    vol.Required("type"): f"{DOMAIN}/ui",
    vol.Required("view"): vol.In(VIEWS),
    vol.Optional("entry_id"): vol.All(str, vol.Length(min=1, max=64)),
    vol.Optional("minutes"): vol.In((15, 30, 60, 180, 360, 1440)),
    vol.Optional("start"): DATE,
    vol.Optional("end"): DATE,
    vol.Optional("day"): DATE,
    vol.Optional("lag"): vol.In(("day", "week", "month", "year", "custom")),
    vol.Optional("reference"): vol.Any(None, DATE),
    vol.Optional("count"): vol.All(int, vol.Range(min=1, max=24)),
    vol.Optional("detail"): vol.All(str, vol.Length(max=96)),
    vol.Optional("focus"): bool,
    vol.Optional("language"): vol.In(("fr", "en")),
    vol.Optional("rate_edit"): {
        vol.Required("action"): vol.In(("prices", "contract", "correct", "reschedule", "cancel")),
        vol.Required("at"): vol.Any(DATE, vol.All(int, vol.Range(min=0, max=2**53-1))),
        vol.Required("expected"): vol.Any([], vol.ExactSequence([int, int])),
        vol.Required("confirmed"): bool,
        vol.Required("fields"): {
            vol.Optional("supplier"): vol.All(str, vol.Length(max=120)),
            vol.Optional("offer"): vol.All(str, vol.Length(max=120)),
            vol.Optional("regime"): vol.In(("base", "hphc", "tempo")),
            vol.Optional("monthly"): vol.All(str, vol.Length(max=18)),
            vol.Optional("prices"): {vol.In(("base", "hp", "hc", "blue_hp", "blue_hc",
                                           "white_hp", "white_hc", "red_hp", "red_hc")):
                                     vol.All(str, vol.Length(max=18))},
            vol.Optional("hc"): vol.All(str, vol.Length(max=160)),
        },
    },
    vol.Optional("resolution"): vol.In(("half", "day", "month")),
    vol.Optional("asset"): vol.All(str, vol.Match(r"^equipment:[a-f0-9]{24}$")),
    vol.Optional("monthly"): vol.All(str, vol.Match(r"^\d{1,7}(\.\d{1,8})?$")),
    vol.Optional("periods"): vol.All([vol.In(HOME_PERIOD)], vol.Length(min=1, max=4), vol.Unique()),
    vol.Optional("compare"): bool,
    vol.Optional("include_curve"): bool,
    vol.Optional("include_statistics"): bool,
    vol.Optional("share_only"): bool,
    vol.Optional("forecasts"): vol.All([vol.In(("month", "year", "cycle"))], vol.Length(min=1, max=3), vol.Unique()),
})
@ws.async_response
async def interface(hass, connection, msg):
    if not connection.user.is_admin:
        connection.send_error(msg["id"], const.ERR_UNAUTHORIZED, "Administrator required")
        return
    view = msg["view"]
    optional = {"equipment_report":{"focus"}, "home_observed":{"compare"},
                "calendar_detail":{"include_curve"}, "device":{"share_only"},
                "timeline":{"include_statistics"}}.get(view, set())
    if msg.keys() - ({"type", "id", "view", "entry_id"} | optional) != PARAMETERS[view]:
        connection.send_error(msg["id"], const.ERR_INVALID_FORMAT, "Invalid UI parameters")
        return
    if "entry_id" in msg:
        entry = hass.config_entries.async_get_entry(msg["entry_id"])
    else:
        entry = next(iter(hass.config_entries.async_entries(DOMAIN)), None)
    runtime = getattr(entry, "runtime_data", None)
    if entry is None or entry.domain != DOMAIN or runtime is None or runtime.stopping.is_set():
        connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy entry not loaded")
        return
    reset = runtime.history_reset
    now = runtime.now()
    today = day_at(now, runtime.store.zone)
    scope = runtime.scope
    source = next((s for s in runtime.sources.values() if s.role == "power"), None)
    context = None
    graph = None
    recorder_fence = None
    generation = runtime.ui_generation
    dependency = scope if view in ("home_observed", "home_forecast", "live", "instant", "provenance", "timeline",
                                   "power", "dashboard", "annual_trial", "background", "compare_series") else None
    admission = runtime.admission(dependency)

    def authorized():
        return (connection.user.is_admin and not runtime.stopping.is_set()
                and getattr(entry, "runtime_data", None) is runtime and runtime.history_reset is reset)

    async def execute(func, *args):
        if view not in HEAVY_VIEWS:
            return await hass.async_add_executor_job(func, *args)
        if runtime.ui_pending >= 12:
            raise ReadBusy
        runtime.ui_pending += 1
        submitted = False
        try:
            await runtime.ui_workers.acquire()
            try:
                if not authorized() or generation != runtime.ui_generation:
                    raise ReadInvalidated
                job = hass.async_add_executor_job(func, *args)
            except BaseException:
                runtime.ui_workers.release()
                raise
            submitted = True

            def finished(future):
                runtime.ui_workers.release()
                runtime.ui_pending -= 1
                if not future.cancelled():
                    future.exception()  # the client may have disconnected during executor work

            job.add_done_callback(finished)
            return await shield(job)
        finally:
            if not submitted:
                runtime.ui_pending -= 1

    try:
        if "start" in msg:
            start, end = date_value(msg["start"]), date_value(msg["end"])
            span = (end-start).days
            extended = view in ("timeline", "comparison", "csv", "compare_series", "equipment_report")
            if not 0 < span <= (366 if extended else 31):
                raise ValueError
            if msg.get("resolution") == "half" and span != 1:
                raise ValueError
            if extended and end > today + ONE_DAY:
                raise ValueError
        if "day" in msg:
            day = date_value(msg["day"])
        if view in ("calendar", "calendar_detail", "csv"):
            # Export stable pseudonyms rather than HA names/IDs; user-supplied
            # names can contain meter numbers or other private information.
            equipment = {s.scope: f"device_{i}" for i, s in enumerate(
                (s for s in runtime.sources.values() if s.role.startswith("equipment:")), 1)}
        if view == "context":
            result = _context(runtime, now)
            job = runtime.configured_history_request or {}
            result["imports"] = await execute(runtime.store.import_statuses, job.get("id"))
        elif view == "settings":
            result = settings_values(runtime.finance_plan)
        elif view == "home_observed":
            result = await execute(home_observed, runtime.finance, scope, today, now, msg["periods"], msg.get("compare", True))
        elif view == "home_forecast":
            result = await execute(home_forecast, runtime.finance, scope, today, runtime.finance_plan, now, msg["forecasts"])
        elif view == "provenance":
            result = await execute(provenance_month, runtime.finance, scope, day, now)
        elif view == "assets":
            result = {"assets": [asdict(asset) for asset in assets(runtime).values()]}
        elif view in ("live", "instant"):
            power = _live_power(runtime, source, now)
            period = runtime.active_period_status(now)
            args = (runtime, now, power["value"] if power and scope != "site_load" else None, period)
            if view == "live":
                terms, today_result = await execute(_live_day, *args)
            else:
                terms, today_result = await execute(_live, *args), None
            if source and not _safe_source(runtime, source):
                power = None
                terms["eur_per_hour"] = None
            result = {"power": power, "tariff": terms, "today": today_result}
        elif view == "power":
            result = {"samples": [], "status": "unavailable"}
            if runtime.store.mode != "enedis" and source and _safe_source(runtime, source) and "recorder" in hass.config.components:
                recorder_fence = recorder_identity_since(hass, source)
                if recorder_fence and get_instance(hass).is_alive():
                    samples = await get_instance(hass).async_add_executor_job(
                        power_samples, hass, source, max(recorder_fence, reset.get("at", 0),
                                                         now - msg["minutes"] * HOUR // 60),
                        now, runtime.store.policy.power_gap, runtime.store.policy.max_kw,
                    )
                    result = {"samples": samples, "status": "measured" if samples else "unavailable"}
        elif view == "dashboard":
            result = await execute(dashboard, runtime.finance, scope, today, runtime.finance_plan, now)
        elif view == "timeline":
            result = await execute(partial(timeline, runtime.finance, scope, start, end, msg["resolution"], now,
                                           include_statistics=msg.get("include_statistics", False)))
        elif view == "equipment_report":
            graph = _equipment_graph(runtime)
            result = await execute(partial(equipment_report, runtime.finance, scope, start, end, *graph,
                                           now, msg["lag"], msg["detail"], msg["resolution"],
                                           focus=msg.get("focus", False)))
            result["metadata"] = {key: node for key, node in graph[0]["devices"].items() if key in result["devices"]}
        elif view == "equipment":
            graph = _equipment_graph(runtime)
            result = await execute(partial(analysis, runtime.finance, scope, start, end, graph[0],
                                           attested_epochs=graph[1], with_shares=True))
            result["metadata"] = graph[0]["devices"]
        elif view == "device":
            graph = _equipment_graph(runtime)
            asset = msg["asset"]
            current = next((s for s in runtime.sources.values() if s.scope == asset), None)
            # Archived scopes are browsed separately through per-entry history.
            if current is None:
                raise ValueError
            nodes = graph[0].get("devices", {})
            top = roots([node for node, row in nodes.items() if row["include"]], nodes)
            if (not graph[0].get("disjoint") or graph[0].get("reference") != scope
                    or not separate_branches(top, nodes)):
                top = []
            result = await execute(device_period, runtime.finance, scope, asset, top, today, graph[1],
                                   msg.get("share_only", False))
            if current and current.kind == "power":
                power = _live_power(runtime, current, now)
                live = (await execute(_live, runtime, now, power["value"], runtime.active_period_status(now))
                        if power else None)
                if not _safe_source(runtime, current):
                    power = live = None
                result.update(power=power, eur_per_hour=live["eur_per_hour"] if live else None)
        elif view == "reliability":
            request = runtime.configured_history_request or {}
            result = {"days": await execute(reliability, runtime.store, scope, start, end),
                      "imports": await execute(runtime.store.import_statuses, request.get("id")),
                      "ha_history": {key: value for key, value in runtime.history_status.items()
                                      if key in ("status", "done", "total", "covered", "missing", "unsupported",
                                                  "sources")}}
            if request.get("roles"):
                result["ha_history"]["previous_sources"] = await execute(
                    runtime.store.previous_recorder_reports, request,
                    {s.role: runtime.epochs[s.role] for s in runtime.sources.values() if s.kind == "energy"},
                )
        elif view == "annual_trial":
            result = await execute(annual_trial, runtime.finance, scope, today, runtime.finance_plan,
                                   now, msg["monthly"], msg["count"])
        elif view == "compare_series":
            reference = date_value(msg["reference"]) if msg["reference"] else None
            if (msg["lag"] == "custom") != bool(reference) or (reference and reference + span*ONE_DAY > start):
                raise ValueError
            result = await execute(compare_series, runtime.finance, scope, start, end, now, msg["lag"],
                                   msg["resolution"], reference)
        elif view == "comparison":
            if msg["lag"] == "custom":
                raise ValueError
            result = await execute(comparison, runtime.finance, scope, start, end, now, msg["lag"])
        elif view == "background":
            result = await execute(background, runtime.finance, scope, now)
        elif view == "calendar":
            result = await execute(calendar_month, runtime.finance, scope, day, now, equipment,
                                   runtime.finance_plan.get("budget"))
        elif view == "calendar_detail":
            result = await execute(calendar_detail, runtime.finance, scope, day, now, equipment,
                                   msg.get("include_curve", True))
        elif view == "csv":
            result = await execute(export_csv, runtime.finance, scope, start, end, now, equipment,
                                   msg["language"] == "fr")
        elif view in ("remote_status", "remote_sync", "remote_index", "remote_contract"):
            if view != "remote_status" and runtime.remote:
                kind = {"remote_sync": None, "remote_index": "index", "remote_contract": "contract"}[view]
                if kind and runtime.remote.ledger.gateway != {
                    "index": "conso_api", "contract": "myelectricaldata",
                }[kind]:
                    raise ValueError
                await runtime.remote.sync(kind)
            result = {"remote": await runtime.remote.status() if runtime.remote else None}
        elif view == "rate_edit":
            edit = msg["rate_edit"]
            if runtime.automatic_rate:
                raise ValueError
            at = edit["at"]
            if not edit["confirmed"] or (isinstance(at, int) != (edit["action"] in ("correct", "reschedule", "cancel"))):
                raise ValueError
            async with runtime.rate_lock:
                if (not connection.user.is_admin or runtime.stopping.is_set()
                        or getattr(entry, "runtime_data", None) is not runtime or runtime.history_reset is not reset):
                    connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy entry no longer loaded")
                    return
                result = await execute(runtime.finance.edit_tariff, edit["action"],
                                       effective_at(at, runtime.store.zone) if isinstance(at, str) else at,
                                        list(edit["expected"]), edit["fields"], edit["confirmed"], runtime.now())
            runtime.notify("plan")
        else:
            if len(msg["monthly"].partition(".")[2]) > 2:
                raise ValueError
            result = await execute(simulation, runtime.finance, scope, today, runtime.finance_plan, msg["monthly"], now)
    except ReadBusy:
        connection.send_error(msg["id"], "eleconomy_busy", "Eleconomy reads are busy")
        return
    except (ReadInvalidated, Stale):
        connection.send_error(msg["id"], "eleconomy_changed", "Eleconomy read invalidated")
        return
    except (ValueError, OverflowError):
        connection.send_error(msg["id"], const.ERR_INVALID_FORMAT, "Invalid or oversized UI query")
        return
    except (OSError, sqlite3.Error):
        connection.send_error(msg["id"], "eleconomy_storage", "Eleconomy storage unavailable")
        return
    if not authorized():
        connection.send_error(msg["id"], const.ERR_NOT_FOUND, "Eleconomy entry no longer loaded")
        return
    if (view not in ("context", "settings", "assets", "rate_edit") and not runtime.admitted(admission, dependency)
            or view != "rate_edit" and generation != runtime.ui_generation
            or graph is not None and graph != _equipment_graph(runtime)):
        connection.send_error(msg["id"], "eleconomy_changed", "Eleconomy read invalidated")
        return
    if recorder_fence is not None and (not _safe_source(runtime, source)
                                      or recorder_identity_since(hass, source) != recorder_fence):
        result = {"samples": [], "status": "unavailable"}
    payload = {"entry_id": entry.entry_id, **_wire(result)}
    with runtime.store.barrier.lock:
        if view not in ("context", "settings", "assets", "rate_edit") and not runtime.admitted(admission, dependency):
            connection.send_error(msg["id"], "eleconomy_changed", "Eleconomy read invalidated")
            return
        connection.send_result(msg["id"], payload)
