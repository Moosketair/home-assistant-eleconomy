"""Opt-in historical replay. Recorder is read in bounded hourly batches."""

import asyncio
from calendar import monthrange
from datetime import timedelta
from decimal import Decimal
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant.helpers import selector

from .engine.model import HOUR, TEMPO_ZONE, Source, bounds, day_at, instant
from .engine.tariffs import date_value
from .recorder_port import statistical_spans, statistics_unit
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


def history_request(data, today):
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
    return {"id": uuid4().hex, "range": selected, "first": first.isoformat() if first else None,
            "end": today.isoformat()}


def repair_schema(choices, entities):
    schema = history_schema(choices)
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
    if (proof and proof["entity"] == source.entity and proof["epoch"] == epoch
            and proof["binding"] == list(binding) and proof["series"] == signature
            and binding[1] <= proof["since"] < binding[2]):
        return proof["since"]
    return None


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


def _read(hass, source: Source, zone, left, right, since, maximum, hour):
    from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period

    ids = {source.entity}
    meta = get_metadata(hass, statistic_ids=ids)
    unit = statistics_unit(meta, source.entity)
    if unit is None:
        return None
    start, stop = bounds(left, zone, hour)[0], bounds(right, zone, hour)[0]
    rows = statistics_during_period(
        hass, instant(start-HOUR), instant(stop), ids, "hour", {"energy": unit}, {"sum", "state", "last_reset"},
    ).get(source.entity, ())
    # Recorder may normalize historical rows when its metadata unit changes.
    # Reject a racing metadata change instead of using a stale scale factor.
    current = get_metadata(hass, statistic_ids=ids)
    if statistics_unit(current, source.entity) != unit or current[source.entity][0] != meta[source.entity][0]:
        raise ValueError("Statistic metadata changed while reading")
    # In zones with a fractional UTC offset, never split a Recorder hour at midnight.
    by_day = {}
    for span in statistical_spans(rows, unit, start, stop, maximum, since, check_reset=True):
        day = day_at(span.start, zone, hour)
        if day_at(span.end-1, zone, hour) == day:
            by_day.setdefault(day, []).append(span)
    return by_day


def _record_batch(report, day, stop, result, zone, hour):
    """Keep summary counters and a bounded list of missing interval-day ranges."""
    report = {**report, "gaps": [list(r) for r in report["gaps"]]}
    while day < stop:
        spans = result.get(day, ())
        if spans:
            label = day.isoformat()
            report["first"] = report["first"] or label
            report["last"] = label
            start, end = bounds(day, zone, hour)
            covered = sum(span.end - span.start for span in spans)
            report["complete_days" if covered == end - start else "partial_days"] += 1
            report["kwh"] = str(Decimal(report.get("kwh") or 0) + sum(span.value for span in spans))
        else:
            label = day.isoformat()
            after = (day + timedelta(days=1)).isoformat()
            if not report["gaps_truncated"] and report["gaps"] and report["gaps"][-1][1] == label:
                report["gaps"][-1][1] = after
            elif len(report["gaps"]) < MAX_MISSING_RANGES:
                report["gaps"].append([label, after])
            else:
                report["gaps_truncated"] = True
            report["missing_days"] += 1
        day += timedelta(days=1)
    return report


async def replay(runtime, request):
    """Contain optional Recorder/storage failures without preventing entry unload."""
    status = "complete"
    try:
        status = await _replay(runtime, request)
    except asyncio.CancelledError:
        status = "paused"
    except Exception:  # Recorder may fail independently of Eleconomy's live writer.
        status = "failed"
    if status is None:  # completed or superseded requests need no write
        return
    try:
        async with runtime.recorder_replay_lock:
            if runtime.configured_history_request == request:
                runtime.history_status = await runtime.commit_history(runtime.store.finish_history, request["id"], status)
    except (Exception, asyncio.CancelledError):
        # Never replace the durable cursor with an in-memory copy, including
        # when this status update itself fails or is interrupted.
        if runtime.configured_history_request == request:
            runtime.history_status = {**runtime.history_status, "status": "failed"}


async def _replay(runtime, request):
    from homeassistant.components.recorder import get_instance

    hass, store = runtime.hass, runtime.store
    run = hass.async_add_executor_job
    # Publishing history options takes this same lock. Check the persisted
    # request before any write, not just the fence or the runtime snapshot.
    async with runtime.recorder_replay_lock:
        if runtime.configured_history_request != request:
            return
        job = await run(store.history_progress)
        if runtime.configured_history_request != request:
            return
        if job.get("id") != request["id"]:
            job = {"id": request["id"], "status": "running", "done": 0, "total": 0,
                   "covered": 0, "missing": 0, "unsupported": 0, "cursors": {}, "sources": {}}
        elif job["status"] == "complete":
            runtime.history_status = job
            return
        job["status"] = "running"
        runtime.history_status = job
        await runtime.commit_history(store.history_progress, job)
    instance = get_instance(hass)
    end = date_value(request["end"])
    targets = []
    job["unsupported"] = 0
    job["total"] = 0
    reports = job.setdefault("sources", {})
    roles = request.get("roles")
    series = await instance.async_add_executor_job(
        _series, hass, tuple(entity for entity, s in runtime.sources.items()
                             if s.kind == "energy" and (roles is None or s.role in roles)),
    )
    for entity, source in runtime.sources.items():
        epoch = runtime.epochs[source.role]
        key = f"{epoch}:0"
        if roles is not None and source.role not in roles:
            reports[key] = {"role": source.role, "reason": "not_selected"}
            continue
        binding = recorder_identity_binding(hass, source)
        if source.kind != "energy" or not binding or entity in runtime.invalid:
            reports[key] = {"role": source.role, "reason":
                            "unsupported_measurement" if source.kind != "energy" else "identity_limit"}
            job["unsupported"] += 1
            continue
        reason, signature, latest = series[entity]
        attested = _continuity(request, source, epoch, binding, signature)
        since = binding[2]
        if source.role in request.get("continuity", {}) and attested is None:
            reports[key] = {"role": source.role, "reason": "identity_changed"}
            job["unsupported"] += 1
            continue
        replacement = runtime.replacement_since(source)
        initial_fence = attested or since
        fence = await run(store.history_fence, epoch, max(initial_fence, replacement))
        if fence is None:
            reports[key] = {"role": source.role, "reason": "identity_limit"}
            job["unsupported"] += 1
            continue
        for zone, hour in ((store.zone, 0), (TEMPO_ZONE, 6)) if source.regime == "tempo" else ((store.zone, 0),):
            last = min(end, day_at(runtime.now(), zone, hour))
            first = day_at(fence, zone, hour)
            if request["first"]:
                first = max(first, date_value(request["first"]))
            key = f"{epoch}:{hour}"
            offset = date_value(job["cursors"][key]) if key in job["cursors"] else first
            initial = {
                "role": source.role, "tariff_day": bool(hour), "reason": "pending", "first": None, "last": None,
                "complete_days": 0, "partial_days": 0, "missing_days": 0, "gaps": [], "gaps_truncated": False,
                "identity_since": fence, "latest_statistic": day_at(latest, zone, hour).isoformat() if latest else None,
                "identity_proof": ("declared_replacement" if replacement > initial_fence and fence == replacement
                                   else "administrator" if fence < since else "registry_boundary"),
                "earlier_excluded": fence > binding[1]
                and (not request["first"] or date_value(request["first"]) < day_at(fence, zone, hour)),
            }
            if latest is not None and latest < fence:
                reports[key] = {**initial, "reason": "identity_limit"}
                continue
            if first >= last or reason == "unsupported_statistics":
                reports[key] = {**initial, "reason": "unsupported_statistics" if reason == "unsupported_statistics"
                                else "identity_limit" if day_at(fence, zone, hour) >= last else "no_closed_days"}
                continue
            reports.setdefault(key, initial)
            job["total"] += max(0, (last-first).days)
            targets.append((entity, source, epoch, binding, reason, signature, fence, replacement, zone, hour,
                            last, max(first, offset), key))
    for entity, source, epoch, binding, reason, signature, fence, replacement, zone, hour, last, day, key in targets:
        while day < last:
            # The legacy replay has the same source/origin/day keys. Keep the
            # read and commit in one ordered section, not just the SQL write.
            async with runtime.recorder_replay_lock:
                if runtime.configured_history_request != request:
                    return
                if runtime.stopping.is_set() or runtime.replacement_since(source) != replacement:
                    return "paused"
                if entity in runtime.invalid or recorder_identity_binding(hass, source) != binding:
                    job["sources"][key] = {**job["sources"][key], "reason": "identity_changed"}
                    job["unsupported"] += 1
                    break
                stop = min(last, day + timedelta(days=BATCH_DAYS))
                result = await instance.async_add_executor_job(
                    _read, hass, source, zone, day, stop, fence, store.policy.max_kw, hour,
                )
                if runtime.stopping.is_set():
                    return "paused"
                proof = request.get("continuity", {}).get(source.role)
                if proof and fence < binding[2]:
                    fresh = await instance.async_add_executor_job(_series, hass, (entity,))
                    if fresh[entity][1] != signature:
                        job["sources"][key] = {**job["sources"][key], "reason": "identity_changed"}
                        job["unsupported"] += 1
                        break
                if runtime.configured_history_request != request:
                    return
                if (runtime.stopping.is_set() or entity in runtime.invalid
                        or recorder_identity_binding(hass, source) != binding):
                    if runtime.stopping.is_set():
                        return "paused"
                    job["sources"][key] = {**job["sources"][key], "reason": "identity_changed"}
                    job["unsupported"] += 1
                    break
                unavailable = result is None
                if result is None:
                    job["unsupported"] += 1
                    stop, result = last, {}
                report = _record_batch(job["sources"][key], day, stop, result, zone, hour) if not unavailable else (
                    {**job["sources"][key], "missing_days": job["sources"][key]["missing_days"] + (stop-day).days})
                if stop == last:
                    report["reason"] = (
                        reason if unavailable and reason != "eligible" else "unsupported_statistics" if unavailable
                        else "partial" if report["first"] and (report["partial_days"] or report["missing_days"])
                        else "imported" if report["first"] else "invalid_statistics" if reason == "eligible"
                        else "no_history"
                    )
                done = (stop-day).days
                updated = {**job, "done": job["done"] + done, "covered": job["covered"] + len(result),
                            "missing": job["missing"] + done-len(result),
                            "sources": {**job["sources"], key: report},
                            "cursors": {**job["cursors"], key: stop.isoformat()}}
                # The cursor and profiles commit together; a failed write
                # cannot advance progress or make a partial batch visible.
                if proof and fence < binding[2]:
                    job = await runtime.commit_history(store.import_history_batch, epoch, result, bool(hour), fence,
                                                       updated, proof)
                else:
                    job = await runtime.commit_history(store.import_history_batch, epoch, result, bool(hour), fence, updated)
                runtime.history_status = job
                runtime.tick = True
                runtime.wake.set()
                day = stop
    # This can persist counts for a scan with no eligible sources. No batch
    # is outstanding here; `replay` writes only status when interrupted.
    async with runtime.recorder_replay_lock:
        if runtime.configured_history_request != request:
            return
        await runtime.commit_history(store.history_progress, job)
    return "complete"
