"""Opt-in historical replay. Recorder is read in bounded hourly batches."""

import asyncio
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date, timedelta
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant.helpers import selector

from .engine.model import Source, bounds, day_at
from .engine.tariffs import date_value
from .nucleus.store import dump
from .recorder_statistics import inventory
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
    found = inventory(hass, entities, latest=True)
    return {entity: found.get(entity, ("no_history", None, None)) for entity in entities}


def series_signatures(hass, entities):
    return inventory(hass, entities)


def repair_candidates(runtime):
    return {entity: src for entity, src in runtime.sources.items()
            if src.kind == "energy" and entity not in runtime.invalid
            and recorder_identity_binding(runtime.hass, src)}


@dataclass(frozen=True)
class RepairSource:
    source: Source
    binding: tuple
    epoch: int
    generation: int
    authority: str


@dataclass(frozen=True)
class RepairReview:
    """HA-side authority at review time. Never retain mutable option or proof values."""

    runtime: object
    store: object
    recorder: object
    user_id: str | None
    ha_zone: str
    today: date
    reset: str
    mirror: str
    effective: str
    sources: tuple[RepairSource, ...]

    def select(self, names):
        if not names:
            return self
        return replace(self, sources=tuple(row for row in self.sources if row.source.entity in names))


def repair_review(runtime, user_id):
    """Sample all loop-owned dependencies together, without yielding to another HA task."""
    from homeassistant.components.recorder import get_instance

    if (runtime is None or runtime.stopping.is_set() or runtime.hass.is_stopping or not runtime.matches_repair_config()
            or runtime.history_request != runtime.configured_history_request):
        return None
    hass = runtime.hass
    try:
        recorder = get_instance(hass) if "recorder" in hass.config.components else None
    except KeyError:
        return None
    if recorder is not None and not recorder.is_alive():
        return None
    config = runtime.entry.options or runtime.entry.data
    rows = []
    for name, source in repair_candidates(runtime).items():
        epoch = runtime.epochs[source.role]
        rows.append(RepairSource(source, recorder_identity_binding(hass, source), epoch,
                                 runtime.recorder_generation(name), dump(runtime.recorder_history.get(str(epoch)))))
    return RepairReview(
        runtime, runtime.store, recorder, user_id, hass.config.time_zone, day_at(runtime.now(), runtime.store.zone),
        dump(runtime.history_reset), dump((config.get("history_request"), config.get("history_replacements"))),
        dump(runtime.history_request), tuple(rows),
    )


def repair_series(row):
    reason, signature, _ = row
    return signature if signature else reason


def review_series(recorded):
    # Losing the last usable sum invalidates a review even if metadata survives.
    # Appending a new hour of the same eligible series does not.
    return {name: (reason, tuple(signature or ())) for name, (reason, signature, _) in recorded.items()}


async def repair_bindings(runtime, candidates):
    """Read the Recorder identity even for a request without attestation."""
    from homeassistant.components.recorder import get_instance

    if not candidates or "recorder" not in runtime.hass.config.components:
        return {}
    try:
        async with asyncio.timeout(5):
            return await get_instance(runtime.hass).async_add_executor_job(_series, runtime.hass, tuple(candidates))
    except (KeyError, OSError, TimeoutError, ValueError, sqlite3.Error):
        return None


def repair_request(request, data, review, recorded):
    runtime = review.runtime
    candidates = {row.source.entity: row for row in review.sources}
    selection = data.get("history_sources", [])
    selected = set(selection) if selection else set(candidates)
    identity = data.get("history_identity", "unknown")
    if (identity not in ("unknown", "same", "replaced") or not selected or not selected <= candidates.keys()
            or (identity != "unknown" and not selection)):
        raise ValueError("Invalid history selection")
    request["roles"] = sorted(candidates[entity].source.role for entity in selected)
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
            if recorded.get(entity, (None,))[0] != "eligible":
                raise ValueError("No Recorder series to attest")
            row = candidates[entity]
            source, binding, epoch = row.source, row.binding, row.epoch
            record_id, created, modified = binding
            signature = recorded[entity][1]
            if (not 0 < created < modified or max(created, start) >= modified
                    or since < day_at(created, runtime.store.zone)):
                raise ValueError("Continuity must start before the conservative boundary")
            proof[source.role] = {
                "entity": entity, "binding": [record_id, created, modified], "series": signature,
                "since": max(created, start), "epoch": epoch,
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
    zone = ZoneInfo(hass.config.time_zone)
    return {entity: day_at(latest, zone).isoformat()
            for entity, (_, _, latest) in _series(hass, tuple(identities)).items() if latest is not None}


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
