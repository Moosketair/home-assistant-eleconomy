"""Recorder acquisition into the common durable import flow."""

import asyncio
from dataclasses import asdict
from datetime import date, timedelta
from functools import partial
from hashlib import sha256
import logging
import sqlite3

from .engine.model import bounds, day_at
from .history import _continuity, _series, matches_history, series_signatures
from .nucleus.imports import Imports, TERMINAL
from .nucleus.store import Stale, dump
from .recorder_port import SeriesChanged, fetch
from .sources import recorder_identity_binding
from .transition import admitted_after_transition, paths

_LOGGER = logging.getLogger(__name__)


async def prepare_history(runtime):
    """Bind the registry revision to an actual Recorder series before watching cosmetic edits."""
    from homeassistant.components.recorder import get_instance

    hass, store = runtime.hass, runtime.store
    registered = {s.role: (s, binding, runtime.recorder_generation(s.entity)) for s in runtime.sources.values()
                  if s.kind == "energy"
                  and s.entity not in runtime.invalid and (binding := recorder_identity_binding(hass, s))}
    if not registered:
        return
    epochs = {r: runtime.epochs[r] for r in registered}
    saved, legacy = await hass.async_add_executor_job(store.recorder_history, tuple(epochs.values()))
    for role, (source, binding, generation) in registered.items():
        key = str(epochs[role])
        if (key in saved and tuple(saved[key]["binding"]) == binding and source.entity not in runtime.invalid
                and generation == runtime.recorder_generation(source.entity)):
            runtime.recorder_history[key] = saved[key]
    try:
        async with asyncio.timeout(5):
            recorded = await get_instance(hass).async_add_executor_job(
                series_signatures, hass, tuple(s.entity for s, _, _ in registered.values()))
    except (KeyError, OSError, TimeoutError, sqlite3.Error, ValueError):
        return
    recoverable = {r for params, reports in legacy if params.get("reconstruction")
                   for r in reports if params["epochs"].get(r) == epochs.get(r)}
    archived = {}
    if store.transitioned and recoverable and not runtime.history_reset:
        candidates = {r: (asdict(s), binding, recorded[s.entity])
                      for r, (s, binding, _) in registered.items()
                      if r in recoverable and str(epochs[r]) not in saved and s.entity in recorded}
        if candidates:
            try:
                archived = await hass.async_add_executor_job(
                    admitted_after_transition, paths(hass, runtime.entry)[0], candidates)
            except (OSError, sqlite3.Error, ValueError):
                # The retired v10 file is not required for normal collection.
                pass
    for role, (source, binding, generation) in registered.items():
        epoch = epochs[role]
        signature = recorded.get(source.entity)
        if (signature is None or source.entity in runtime.invalid
                or generation != runtime.recorder_generation(source.entity)
                or binding != recorder_identity_binding(hass, source)):
            continue
        prior = saved.get(str(epoch))
        if prior and prior["binding"] == list(binding):
            if prior["series"] != signature:
                runtime.mark_recorder_series_changed(source, binding)
            continue
        recovered = [archived[role]] if role in archived else []
        for params, report in (legacy if prior is None else ()):
            if (params.get("epochs", {}).get(role) != epoch
                    or report.get(role, {}).get("identity_proof") != "administrator"):
                continue
            request = params.get("request", {})
            proof = request.get("continuity", {}).get(role)
            if proof is None and (old := request.get("v10_continuity", {}).get(role)):
                proof = {**old, "epoch": epoch}
            if matches_history(proof, source, epoch, binding, signature):
                recovered.append(proof["since"])
        runtime.remember_recorder(source, binding, signature, min(recovered) if recovered else binding[2],
                                  "administrator" if recovered else "registry_boundary")


async def recover_history(runtime, parent):
    """Resume the original job, then fill a proven v10 gap without replacing proofs."""
    await replay(runtime, parent)
    if ("v10_continuity" not in parent or runtime.history_reset or runtime.stopping.is_set()
            or runtime.configured_history_request != parent):
        return
    try:
        store = runtime.store
        job = await runtime.hass.async_add_executor_job(Imports(store).status, parent["id"])
        if job["status"] not in ("success", "partial"):
            return
        roles = {}
        for source in runtime.sources.values():
            role = source.role
            epoch = runtime.epochs[role]
            row = runtime.recorder_history.get(str(epoch))
            report = job["source_reports"].get(role, {})
            if (row and row["kind"] == "administrator" and job["parameters"]["epochs"].get(role) == epoch
                    and source.entity not in runtime.invalid and not runtime.replacement_since(source)
                    and row["since"] < report.get("identity_since", 0)):
                roles[role] = (epoch, row["since"], report["identity_since"])
        if not roles:
            return
        end = min(date.fromisoformat(parent["end"]),
                  day_at(max(value[2] for value in roles.values()), store.zone)+timedelta(days=1))
        if parent["first"] and parent["first"] >= str(end):
            return
        nonce = sha256(dump([parent["id"], roles]).encode()).hexdigest()[:32]
        request = {"id": f"v10-continuity:{nonce}", "parent": parent["id"], "range": parent["range"],
                   "first": parent["first"], "end": str(end), "roles": sorted(roles), "closed_only": True,
                   "attested_only": True}
        if not runtime.stopping.is_set() and runtime.configured_history_request == parent:
            runtime.history_followup = runtime.history_request = request
            await replay(runtime, request)
    except (OSError, sqlite3.Error, ValueError) as err:
        _LOGGER.warning("Eleconomy Recorder follow-up unavailable (%s)", type(err).__name__)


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
            prior = runtime.recorder_history.get(str(epoch))
            if prior and signature is not None and prior["series"] != signature:
                runtime.mark_recorder_series_changed(source, binding)
                prior = runtime.recorder_history[str(epoch)]
            authority = prior if matches_history(prior, source, epoch, binding, signature) else None
            # A paused job can keep an already admitted authority after a
            # witnessed cosmetic revision. Never widen its explicit interval.
            if role in proofs and attested is None and authority and authority["kind"] == "administrator":
                proof = proofs[role]
                if (proof["entity"] == source.entity and proof["epoch"] == epoch
                        and proof["series"] == signature and proof["binding"][:2] == list(binding[:2])
                        and proof["binding"][2] < binding[2] and authority["since"] <= proof["since"]):
                    attested = proof["since"]
            if role in proofs and attested is None and "v10_continuity" not in request:
                reports[role] = {"role": role, "reason": "identity_changed"}
                continue
            if attested is None and role in proofs:
                reports[role] = {"role": role, "reason": "identity_changed"}
            replacement = runtime.replacement_since(source)
            if replacement:
                if attested is not None and attested < replacement:
                    attested = None
                if authority and authority["since"] < replacement:
                    authority = None
            if ((request.get("attested_only") and not authority)
                    or (prior and prior.get("series_changed") and attested is None and not replacement)):
                reports[role] = {"role": role, "reason": "identity_changed"}
                continue
            if signature is not None and prior is None and valid():
                runtime.remember_recorder(source, binding, signature, binding[2], "registry_boundary")
            if attested is not None and valid():
                runtime.remember_recorder(source, binding, signature, attested, "administrator")
            boundary = attested if attested is not None else (authority["since"] if authority else binding[2])
            fence = fences[role] = await run(store.history_fence, epoch, max(boundary, replacement))
            reports[role] = {"role": role, "reason": reports.get(role, {}).get("reason") or
                              ("identity_limit" if latest is not None and latest < fence else reason),
                              "identity_since": fence, "earlier_excluded": fence > binding[1],
                              "identity_proof": "declared_replacement" if replacement and fence == replacement
                              else "administrator" if attested is not None else
                              authority["kind"] if authority else "registry_boundary"}
        if valid():
            await runtime.persist_recorder_history()
        remaining = await run(jobs.pending, job)
        if remaining is None:
            today = date.fromisoformat(request["end"])
            units = ([(today, store.series(runtime.epochs[role])[0], role) for role in sources]
                     if not request.get("correct") and not request.get("closed_only") else [])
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
            expected = recorded[source.entity][1]
            try:
                options = {"expected_series": expected} if expected is not None else {}
                result = await instance.async_add_executor_job(
                    partial(fetch, hass, source, store.policy, day, store.zone, raw, fences[role],
                            until=min(day_end, now), **options))
            except SeriesChanged as err:
                if err.present and admitted(role):
                    runtime.mark_recorder_series_changed(source, bindings[role])
                reports[role]["reason"] = "identity_changed"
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
