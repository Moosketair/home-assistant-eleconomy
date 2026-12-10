"""Recorder acquisition into the common durable import flow."""

import asyncio
from datetime import date, timedelta
from functools import partial
import logging
import sqlite3

from .engine.model import bounds, day_at
from .history import _continuity, _series
from .nucleus.imports import Imports, TERMINAL
from .nucleus.store import Stale
from .recorder_port import fetch
from .sources import recorder_identity_binding

_LOGGER = logging.getLogger(__name__)


async def replay(runtime, request):
    from homeassistant.components.recorder import get_instance

    hass, store = runtime.hass, runtime.store
    run = hass.async_add_executor_job
    jobs = Imports(store)
    job = request["id"]
    era = await run(store.era)
    sources = {s.role: s for s in runtime.sources.values() if s.kind == "energy" and
               ("roles" not in request or s.role in request["roles"])}
    proofs = request.get("continuity", {})
    if "v10_continuity" in request:
        # The old binding and series were checked in v10; they must still
        # match Recorder now. Only the epoch allocated by this store is used.
        proofs = {role: {**proof, "epoch": runtime.epochs[role]}
                  for role, proof in request["v10_continuity"].items() if role in sources}
    params = {"kind": "recorder", "request": request, "epochs": {role: runtime.epochs[role] for role in sources}}
    if "v10_continuity" in request:
        params["reconstruction"] = True
    reports = {}

    def valid():
        return (not runtime.stopping.is_set() and runtime.configured_history_request == request)

    async def publish_status():
        status = await run(jobs.status, job)
        if valid():
            progress = status.get("report_by_source", {})
            by_epoch = {}
            for role, details in (reports or status.get("source_reports", {})).items():
                stats = progress.get(role, {})
                row = {**details, **stats}
                if stats.get("retained_first") and row["reason"] not in ("identity_changed", "identity_limit"):
                    row["reason"] = "partial" if stats["partial_days"] or stats["missing_days"] else "imported"
                by_epoch[f"{runtime.epochs[role]}:0"] = row
            runtime.history_status = {**status, "id": job, "done": status["cursor"], "covered": status["published"],
                                      "sources": by_epoch}
            runtime.notify("import")
        return status

    try:
        if not valid():
            return
        def start():
            with store._tx(True) as db:
                previous = store._get(db, "import_latest:recorder")
                jobs.start(job, params, era=era, replaces=previous if previous != job else None, _db=db)
                store._set(db, "import_latest:recorder", job)

        await runtime.commit_history(start)
        p = await publish_status()
        if p["status"] in TERMINAL:
            return
        if p["status"] == "interrupted":
            await runtime.commit_history(partial(jobs.stop, job, "active", era=era))
        try:
            instance = get_instance(hass)
        except KeyError:
            instance = None
        recorded = (await instance.async_add_executor_job(_series, hass, tuple(s.entity for s in sources.values()))
                    if instance is not None and sources else {})
        bindings = {r: recorder_identity_binding(hass, s) for r, s in sources.items()}
        fences = {}
        for role, source in sources.items():
            binding = bindings[role]
            if not binding or source.entity in runtime.invalid:
                reports[role] = {"role": role, "reason": "identity_limit"}
                continue
            reason, signature, latest = recorded.get(source.entity, ("no_history", None, None))
            epoch = runtime.epochs[role]
            attested = _continuity({"continuity": proofs}, source, epoch, binding, signature)
            if role in proofs and attested is None and "v10_continuity" not in request:
                reports[role] = {"role": role, "reason": "identity_changed"}
                continue
            if attested is None and role in proofs:
                reports[role] = {"role": role, "reason": "identity_changed"}
            replacement = runtime.replacement_since(source)
            fence = fences[role] = await run(store.history_fence, epoch, max(attested or binding[2], replacement))
            reports[role] = {"role": role, "reason": reports.get(role, {}).get("reason") or
                             ("identity_limit" if latest is not None and latest < fence else reason),
                             "identity_since": fence, "earlier_excluded": fence > binding[1],
                             "identity_proof": "declared_replacement" if replacement and fence == replacement
                             else "administrator" if attested else "registry_boundary"}
        remaining = await run(jobs.pending, job)
        if remaining is None:
            today = date.fromisoformat(request["end"])
            units = ([(today, store.series(runtime.epochs[role])[0], role) for role in sources]
                     if not request.get("correct") else [])
            for role in sources:
                start = (date.fromisoformat(request["first"]) if request["first"] else
                         day_at(fences[role], store.zone) if role in fences else today)
                start = max(start, today - timedelta(days=3660))
                units.extend((start+timedelta(days=i), store.series(runtime.epochs[role])[0], role)
                             for i in range((today-start).days))
            if not valid():
                return
            await runtime.commit_history(partial(jobs.plan, job, units, era=era, today=today, reports=reports))
            remaining = await run(jobs.pending, job)
        p = await publish_status()
        index = p["cursor"]

        def admitted(role):
            source = sources[role]
            return (source.entity not in runtime.invalid
                    and recorder_identity_binding(hass, source) == bindings[role])

        async def recover(label, role):
            day, source = date.fromisoformat(label), sources[role]
            generation = runtime.recorder_generation(source.entity)
            day_start, day_end = bounds(day, store.zone)
            now = runtime.now()
            if instance is None or role not in fences or not admitted(role):
                return {}, "excluded", generation
            raw = not instance.auto_purge or (now-day_start) <= (instance.keep_days+1)*86_400_000_000
            result = await instance.async_add_executor_job(
                partial(fetch, hass, source, store.policy, day, store.zone, raw, fences[role], until=min(day_end, now)))
            if role in proofs and valid():
                refreshed = await instance.async_add_executor_job(_series, hass, (source.entity,))
                if refreshed[source.entity][1] != recorded[source.entity][1]:
                    return {}, "excluded", generation
            if not admitted(role) or runtime.recorder_generation(source.entity) != generation:
                return {}, "excluded", generation
            return result, "ok" if result else "missing", generation

        def publish_batch(start, batch):
            # Prepare and commit the bounded set against one SQLite snapshot.
            tokens = tuple((sources[role].entity, generation) for _, role, result, _, generation in batch if result)
            with store._tx(True, commit_guard=partial(runtime.recorder_commit_guard, tokens)) as db:
                store._authority(db, era)
                units = [(store._recorder_changes(db, runtime.epochs[role], date.fromisoformat(label), result,
                                                 request.get("correct", False)), outcome)
                         for label, role, result, outcome, _ in batch]
                ticket = store._ticket(db, [change for changes, _ in units for change in changes])
                jobs.publish(job, start, units, ticket, _db=db)

        offset = 0
        while offset < len(remaining):
            label, _, role = remaining[offset]
            # Today's results should surface immediately. Batch closed days
            # only for long work lists, to keep writes and cursor churn bounded.
            size = 24 if (len(remaining) >= 128 and label < request["end"]
                           and not proofs) else 1
            portion = remaining[offset:offset+size]
            async with runtime.recorder_replay_lock:
                if not valid():
                    return
                if size > 1:
                    batch = []
                    for label, _, role in portion:
                        result, outcome, generation = await recover(label, role)
                        if not valid():
                            return
                        batch.append((label, role, result, outcome, generation))
                    batch = [(label, role, result, outcome, generation) if not result or admitted(role)
                             else (label, role, {}, "excluded", generation)
                             for label, role, result, outcome, generation in batch]
                    await runtime.commit_history(publish_batch, index, batch)
                else:
                    day, epoch = date.fromisoformat(label), runtime.epochs[role]
                    result, outcome, generation = await recover(label, role)
                    tokens = ((sources[role].entity, generation),) if result else ()
                    if not valid():
                        return
                    for retry in range(3):
                        changes = await run(store.recorder_changes, epoch, day, result, request.get("correct", False))
                        ticket = await run(store.ticket, changes)
                        if ticket.era != era or not valid():
                            return
                        if result and not admitted(role):
                            raise Stale("Recorder identity changed before publication")
                        try:
                            await runtime.commit_history(partial(jobs.publish, job, index, [(changes, outcome)], ticket,
                                                                 commit_guard=partial(runtime.recorder_commit_guard, tokens)))
                        except Stale:
                            if retry == 2 or (result and not admitted(role)):
                                raise
                        else:
                            break
                index += len(portion)
                offset += len(portion)
            if size > 1 or index % 8 == 0:
                await publish_status()
                runtime.notify("days")
        if valid():
            await publish_status()
            runtime.notify("days")
            for retry in range(3):
                try:
                    await runtime.commit_history(partial(jobs.verify, job, era=era))
                except Stale:
                    if retry == 2 or not valid():
                        raise
                else:
                    break
            await publish_status()
    except (OSError, sqlite3.Error, ValueError, asyncio.CancelledError) as err:
        if valid():
            if not isinstance(err, asyncio.CancelledError):
                _LOGGER.warning("Eleconomy Recorder recovery interrupted (%s)", getattr(err, "sqlite_errorname", type(err).__name__))
            try:
                await runtime.commit_history(partial(jobs.stop, job, "interrupted", era=era))
                await publish_status()
            except (OSError, sqlite3.Error, Stale):
                runtime.recorder_failed = True
                runtime.history_status = {"id": job, "status": "interrupted"}
