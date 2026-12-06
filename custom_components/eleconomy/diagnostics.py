"""Administrator download via HA, with an explicit public field allowlist."""

import sqlite3

from homeassistant.const import __version__ as HA_VERSION
from homeassistant.loader import async_get_integration

from .engine.model import day_at, stamp
from .sources import DOMAIN, reading


HISTORY_REASONS = (
    "not_selected", "unsupported_measurement", "unsupported_statistics", "no_history", "identity_limit",
    "identity_changed", "no_closed_days", "invalid_statistics", "pending", "partial", "imported", "rejected_snapshot",
)


async def async_get_config_entry_diagnostics(hass, entry):
    integration = await async_get_integration(hass, DOMAIN)
    versions = {"home_assistant": HA_VERSION, "eleconomy": integration.version}
    runtime = getattr(entry, "runtime_data", None)
    if runtime is None or runtime.stopping.is_set():
        return {"versions": versions, "loaded": False}
    now = runtime.now()
    sources = []
    summary = runtime.history_status
    for i, (entity, source) in enumerate(runtime.sources.items(), 1):
        state = hass.states.get(entity)
        identity = entity not in runtime.invalid and runtime._identity_matches(source)
        age = now-stamp(state.last_reported) if state else None
        gap = runtime.store._gap(source)
        row = {
            "source": i, "role": source.role.split(":")[0], "kind": source.kind, "identity_ok": identity,
            "available": identity and reading(state, source, now).value is not None,
            "last_report": ("none" if age is None else "recent" if 0 <= age <= gap
                            else "old" if age > gap else "invalid_clock"),
        }
        if source.kind == "period":
            # Do not export the state, category, aliases, transition times, or financial data.
            row["period_status"] = runtime.period_status(source, now)["period_status"]
        report = summary.get("sources", {}).get(f"{runtime.epochs[source.role]}:0", {})
        if report:
            row["history"] = {}
            if report.get("reason") in HISTORY_REASONS:
                row["history"]["reason"] = report["reason"]
            if report.get("identity_proof") in ("administrator", "registry_boundary", "declared_replacement"):
                row["history"]["identity_proof"] = report["identity_proof"]
            fence = report.get("identity_since")
            if type(fence) is int and 0 < fence <= now:
                row["history"]["identity_boundary"] = day_at(fence, runtime.store.zone).isoformat()
        sources.append(row)
    try:
        integrity = await hass.async_add_executor_job(runtime.store.diagnostic_integrity)
    except (OSError, sqlite3.Error, ValueError):
        integrity = {"quick_check": "unavailable"}
    database = await runtime.diagnostic()
    return {
        "versions": versions, "loaded": True,
        "operation": {key: database[key] for key in (
            "mode", "storage_error", "recorder_error", "overflow", "source_needs_reconfirmation",
            "recalculation_pending", "history_correction_needs_review", "recalculation_pending_days",
            "maintenance_status", "recalculation_failures", "publication_age_seconds",
        ) if key in database},
        "storage": {key: integrity[key] for key in ("schema", "database_bytes", "sqlite_version", "quick_check")
                    if key in integrity},
        "history": {
            "status": summary.get("status") if summary.get("status") in ("running", "paused", "failed", "complete") else None,
            **{key: summary[key] for key in ("done", "total", "covered", "missing", "unsupported")
               if type(summary.get(key)) is int},
        },
        "sources": sources,
    }
