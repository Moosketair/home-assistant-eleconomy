"""Opt-in historical replay. Recorder is read in bounded hourly batches."""

import asyncio
from calendar import monthrange
from datetime import timedelta
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant.helpers import selector

from .engine.model import HOUR, TEMPO_ZONE, Source, bounds, day_at, instant
from .engine.tariffs import date_value
from .recorder_port import statistical_spans, statistics_unit
from .review import _name
from .sources import recorder_identity_since

RANGES = ("none", "all", "year", "quarter", "custom")
BATCH_DAYS = 7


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


def _inspect(hass, identities):
    from homeassistant.components.recorder.statistics import get_last_statistics, get_metadata

    meta = get_metadata(hass, statistic_ids=set(identities))
    zone = ZoneInfo(hass.config.time_zone)
    result = {}
    for entity, since in identities.items():
        if statistics_unit(meta, entity) is None:
            continue
        rows = get_last_statistics(hass, 1, entity, False, {"sum"}).get(entity, ())
        if rows and rows[0].get("sum") is not None and rows[0]["start"] * 1_000_000 >= since:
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
    available = "; ".join(f"{_name(hass, entity)} ({last})" for entity, last in found.items())
    unavailable = "; ".join(_name(hass, s.entity) for s in sources if s.entity not in found)
    return {"available": available or "—", "unavailable": unavailable or "—"}, bool(found)


def _read(hass, source: Source, zone, left, right, since, maximum, hour):
    from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period

    ids = {source.entity}
    unit = statistics_unit(get_metadata(hass, statistic_ids=ids), source.entity)
    if unit is None:
        return None
    start, stop = bounds(left, zone, hour)[0], bounds(right, zone, hour)[0]
    rows = statistics_during_period(
        hass, instant(start-HOUR), instant(stop), ids, "hour", {"energy": unit}, {"sum", "state", "last_reset"},
    ).get(source.entity, ())
    # Recorder may normalize historical rows when its metadata unit changes.
    # Reject a racing metadata change instead of using a stale scale factor.
    if statistics_unit(get_metadata(hass, statistic_ids=ids), source.entity) != unit:
        raise ValueError("Statistic unit changed while reading")
    # In zones with a fractional UTC offset, never split a Recorder hour at midnight.
    by_day = {}
    for span in statistical_spans(rows, unit, start, stop, maximum, since, check_reset=True):
        day = day_at(span.start, zone, hour)
        if day_at(span.end-1, zone, hour) == day:
            by_day.setdefault(day, []).append(span)
    return by_day


async def replay(runtime, request):
    """Contain optional Recorder/storage failures without preventing entry unload."""
    status = "complete"
    try:
        status = await _replay(runtime, request)
    except asyncio.CancelledError:
        status = "paused"
    except Exception:  # Recorder may fail independently of Eleconomy's live writer.
        status = "failed"
    if status is None:  # a completed request needs no write on reload
        return
    try:
        runtime.history_status = await runtime.commit_history(runtime.store.finish_history, request["id"], status)
    except (Exception, asyncio.CancelledError):
        # Never replace the durable cursor with an in-memory copy, including
        # when this status update itself fails or is interrupted.
        runtime.history_status = {**runtime.history_status, "status": "failed"}


async def _replay(runtime, request):
    from homeassistant.components.recorder import get_instance

    hass, store = runtime.hass, runtime.store
    run = hass.async_add_executor_job
    job = await run(store.history_progress)
    if job.get("id") != request["id"]:
        job = {"id": request["id"], "status": "running", "done": 0, "total": 0,
               "covered": 0, "missing": 0, "unsupported": 0, "cursors": {}}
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
    for entity, source in runtime.sources.items():
        epoch = runtime.epochs[source.role]
        since = recorder_identity_since(hass, source)
        if source.kind != "energy" or since is None or entity in runtime.invalid:
            job["unsupported"] += 1
            continue
        fence = await run(store.history_fence, epoch, since)
        if fence is None:
            job["unsupported"] += 1
            continue
        for zone, hour in ((store.zone, 0), (TEMPO_ZONE, 6)) if source.regime == "tempo" else ((store.zone, 0),):
            last = min(end, day_at(runtime.now(), zone, hour))
            first = day_at(fence, zone, hour)
            if request["first"]:
                first = max(first, date_value(request["first"]))
            key = f"{epoch}:{hour}"
            offset = date_value(job["cursors"][key]) if key in job["cursors"] else first
            job["total"] += max(0, (last-first).days)
            targets.append((entity, source, epoch, since, fence, zone, hour, last, max(first, offset), key))
    for entity, source, epoch, since, fence, zone, hour, last, day, key in targets:
        while day < last:
            # The legacy replay has the same source/origin/day keys. Keep the
            # read and commit in one ordered section, not just the SQL write.
            async with runtime.recorder_replay_lock:
                if runtime.stopping.is_set():
                    return "paused"
                if entity in runtime.invalid or recorder_identity_since(hass, source) != since:
                    job["unsupported"] += 1
                    break
                stop = min(last, day + timedelta(days=BATCH_DAYS))
                result = await instance.async_add_executor_job(
                    _read, hass, source, zone, day, stop, fence, store.policy.max_kw, hour,
                )
                if runtime.stopping.is_set():
                    return "paused"
                if entity in runtime.invalid or recorder_identity_since(hass, source) != since:
                    job["unsupported"] += 1
                    break
                if result is None:
                    job["unsupported"] += 1
                    stop, result = last, {}
                done = (stop-day).days
                updated = {**job, "done": job["done"] + done, "covered": job["covered"] + len(result),
                           "missing": job["missing"] + done-len(result),
                           "cursors": {**job["cursors"], key: stop.isoformat()}}
                # The cursor and profiles commit together; a failed write
                # cannot advance progress or make a partial batch visible.
                await runtime.commit_history(store.import_history_batch, epoch, result, bool(hour), fence, updated)
                job = updated
                runtime.history_status = job
                runtime.tick = True
                runtime.wake.set()
                day = stop
    # This can persist counts for a scan with no eligible sources. No batch
    # is outstanding here; `replay` writes only status when interrupted.
    await runtime.commit_history(store.history_progress, job)
    return "complete"
