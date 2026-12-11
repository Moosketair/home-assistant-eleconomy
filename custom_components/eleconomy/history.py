"""Opt-in historical replay. Recorder is read in bounded hourly batches."""

import asyncio
from calendar import monthrange
from datetime import timedelta
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant.helpers import selector

from .engine.model import bounds, day_at
from .engine.tariffs import date_value
from .recorder_port import statistics_unit
from .review import _name
from .sources import recorder_identity_binding, recorder_identity_since

RANGES = ("none", "all", "year", "quarter", "custom")
BATCH_DAYS = 7
MAX_MISSING_RANGES = 16


def history_schema(choices):
    return {
        vol.Required("history_range", default="none"): choices(RANGES, "history_range"),
        vol.Optional("history_start"): selector.DateSelector(),
    }


def history_request(data, today, *, last_day=None):
    selected = data["history_range"]
    if selected == "none":
        return None
    if selected == "custom":
        first = date_value(data.get("history_start"))
        if first >= today:
            raise ValueError("Expected a closed day")
    elif selected == "all":
        first = None
    else:
        months = {"year": 12, "quarter": 3}[selected]
        year, month = divmod(today.year * 12 + today.month - 1 - months, 12)
        first = today.replace(year=year, month=month+1, day=min(today.day, monthrange(year, month+1)[1]))
    end = date_value(last_day) + timedelta(days=1) if last_day else today
    if end > today or (first is not None and end <= first):
        raise ValueError("Invalid closed history period")
    return {"id": uuid4().hex, "range": selected, "first": first.isoformat() if first else None,
            "end": end.isoformat()}


def repair_schema(choices, entities):
    schema = history_schema(choices)
    schema[vol.Optional("history_last_day")] = selector.DateSelector()
    if entities:
        sources = selector.EntitySelector(selector.EntitySelectorConfig(include_entities=entities, multiple=True))
        schema.update({
            vol.Optional("history_sources"): sources,
            vol.Optional("history_identity", default="unknown"): choices(("unknown", "same", "replaced"), "history_identity"),
            vol.Optional("history_identity_start"): selector.DateSelector(),
        })
    return schema


def _series(hass, entities):
    from homeassistant.components.recorder.statistics import get_last_statistics, get_metadata

    meta = get_metadata(hass, statistic_ids=set(entities))
    result = {}
    for entity in entities:
        unit = statistics_unit(meta, entity)
        if unit is None:
            result[entity] = ("unsupported_statistics" if entity in meta else "no_history", None, None)
            continue
        rows = get_last_statistics(hass, 1, entity, False, {"sum"}).get(entity, ())
        signature = [meta[entity][0], unit]
        result[entity] = ("eligible", signature, round(rows[0]["start"] * 1_000_000)) if rows else (
            "no_history", signature, None)
    return result


def series_signatures(hass, entities):
    from homeassistant.components.recorder.statistics import get_metadata

    meta = get_metadata(hass, statistic_ids=set(entities))
    return {entity: [meta[entity][0], unit] for entity in entities
            if (unit := statistics_unit(meta, entity)) is not None}


def repair_candidates(runtime):
    return {entity: src for entity, src in runtime.sources.items()
            if src.kind == "energy" and entity not in runtime.invalid
            and recorder_identity_binding(runtime.hass, src)}


async def repair_bindings(runtime, candidates):
    """Snapshot exactly what the form refers to, before offering attestation."""
    from homeassistant.components.recorder import get_instance

    bindings = {entity: recorder_identity_binding(runtime.hass, src) for entity, src in candidates.items()}
    if not bindings:
        return {}
    try:
        async with asyncio.timeout(5):
            series = await get_instance(runtime.hass).async_add_executor_job(_series, runtime.hass, tuple(bindings))
    except (KeyError, TimeoutError, ValueError, sqlite3.Error):
        return {}
    return {
        entity: [*binding, series[entity][1]]
        for entity, binding in bindings.items()
        if binding and series[entity][0] == "eligible"
        and binding == recorder_identity_binding(runtime.hass, candidates[entity])
    }


def repair_request(request, data, runtime, rendered, current, candidates):
    selection = data.get("history_sources", [])
    selected = set(selection) if selection else set(candidates)
    identity = data.get("history_identity", "unknown")
    if (identity not in ("unknown", "same", "replaced") or not selected <= candidates.keys()
            or (identity != "unknown" and not selection)):
        raise ValueError("Invalid history selection")
    if selection:
        request["roles"] = sorted(runtime.sources[entity].role for entity in selected)
    if identity == "replaced":
        replacement = date_value(data.get("history_identity_start"))
        first_full_day = replacement + timedelta(days=1)
        if first_full_day >= date_value(request["end"]):
            raise ValueError("No closed day since replacement")
        # A civil date does not prove which device produced any hour on that
        # day. Only tighten the normal fence, never attest earlier statistics.
        request["replacement_since"] = bounds(first_full_day, runtime.store.zone)[0]
    if identity == "same":
        since = date_value(data.get("history_identity_start"))
        start = bounds(since, runtime.store.zone)[0]
        if since >= date_value(request["end"]):
            raise ValueError("Continuity requires a closed day")
        proof = request["continuity"] = {}
        for entity in selected:
            if entity not in current or current[entity] != rendered.get(entity):
                raise ValueError("Source or Recorder series changed")
            source = candidates[entity]
            record_id, created, modified, signature = current[entity]
            if (not 0 < created < modified or max(created, start) >= modified
                    or since < day_at(created, runtime.store.zone)):
                raise ValueError("Continuity must start before the conservative boundary")
            proof[source.role] = {
                "entity": entity, "binding": [record_id, created, modified], "series": signature,
                "since": max(created, start), "epoch": runtime.epochs[source.role],
            }
    return request


def _continuity(request, source, epoch, binding, signature):
    proof = request.get("continuity", {}).get(source.role)
    if matches_history(proof, source, epoch, binding, signature) and proof["since"] < binding[2]:
        return proof["since"]
    return None


def matches_history(proof, source, epoch, binding, signature):
    return bool(proof and not proof.get("series_changed") and binding and signature is not None
                and proof.get("entity") == source.entity
                and proof.get("epoch") == epoch and proof.get("binding") == list(binding)
                and proof.get("series") == signature and type(proof.get("since")) is int
                and binding[1] <= proof["since"] <= binding[2])


def _inspect(hass, identities):
    from homeassistant.components.recorder.statistics import get_last_statistics, get_metadata

    meta = get_metadata(hass, statistic_ids=set(identities))
    zone = ZoneInfo(hass.config.time_zone)
    result = {}
    for entity in identities:
        if statistics_unit(meta, entity) is None:
            continue
        rows = get_last_statistics(hass, 1, entity, False, {"sum"}).get(entity, ())
        if rows and rows[0].get("sum") is not None:
            result[entity] = day_at(round(rows[0]["start"] * 1_000_000), zone).isoformat()
    return result


async def history_preview(hass, sources):
    from homeassistant.components.recorder import get_instance

    identities = {s.entity: since for s in sources if s.kind == "energy"
                  and (since := recorder_identity_since(hass, s)) is not None}
    try:
        instance = get_instance(hass)
        async with asyncio.timeout(5):
            found = await instance.async_add_executor_job(_inspect, hass, identities) if identities else {}
    except (KeyError, TimeoutError, ValueError, sqlite3.Error):
        found = {}
    # Show the date actually detected, never the identity fence as a reading.
    available = "; ".join(f"{_name(hass, entity)} ({last})" for entity, last in list(found.items())[:5])
    unavailable_sources = [s for s in sources if s.entity not in found]
    unavailable = "; ".join(_name(hass, s.entity) for s in unavailable_sources[:5])
    if len(found) > 5:
        available += f" (+{len(found)-5})"
    if len(unavailable_sources) > 5:
        unavailable += f" (+{len(unavailable_sources)-5})"
    return {"available": available or "—", "unavailable": unavailable or "—"}, bool(found)
