"""Recorder acquisition into the common durable import flow."""

import asyncio
from concurrent.futures import CancelledError, Future
from dataclasses import asdict
from datetime import date, timedelta
from functools import partial
import json
import logging
import sqlite3
from time import monotonic

from .engine.model import bounds, day_at
from .history import _continuity, _series, matches_history, repair_series, review_series, series_signatures
from .nucleus.imports import Imports, TERMINAL, recorder_report
from .nucleus.store import Stale, dump
from .recorder_port import SeriesChanged, fetch
from .recorder_statistics import RecorderStatisticsUnavailable
from .sources import recorder_identity_binding

_LOGGER = logging.getLogger(__name__)


def _parameters(runtime, request, sources):
    params = {"kind": "recorder", "request": request, "epochs": {s.role: runtime.epochs[s.role] for s in sources}}
    if "v10_continuity" in request:
        params["reconstruction"] = True
    return params


def _handoff(store, db, request, params, era, previous):
    job = request["id"]
    Imports(store).start(job, params, era=era, replaces=previous if previous != job else None, _db=db)
    store._set(db, "import_latest:recorder", job)


def _start(store, request, params, era):
    """Materialize or resume the initial/legacy request, never supersede another job."""
    with store._tx(True) as db:
        if store._get(db, "import_latest:recorder") not in (None, request["id"]):
            raise Stale("A newer Recorder request owns this store")
        _handoff(store, db, request, params, era, None)


def _series_conflicts(prior, binding, signature):
    return prior and (prior.get("series_changed") or
                      (prior["binding"][:2] == list(binding[:2]) and signature is not None
                       and prior["series"] != signature))


def _predecessor(db, review):
    """Compare the effective request, not the options mirror or a moving cursor."""
    store = review.store
    latest = store._get(db, "import_latest:recorder")
    expected = json.loads(review.effective)
    if dump(store._reset_state(db)) != review.reset:
        raise Stale("History reset changed")
    if latest is None:
        # A first launch may not yet have materialized its initial/rebuild job.
        if not expected:
            return None, None
        if "admission" in expected or db.execute("SELECT 1 FROM jobs WHERE id=?", (expected["id"],)).fetchone():
            raise Stale("Missing Recorder predecessor")
        return None, {"request": expected, "epochs": {row.source.role: row.epoch for row in review.sources}}
    if not expected or latest != expected["id"]:
        raise Stale("Recorder predecessor changed")
    _, progress = Imports._load(db, latest)
    params = progress["parameters"]
    if params.get("kind") != "recorder" or params["request"] != expected:
        raise Stale("Recorder predecessor no longer matches the review")
    return latest, params if progress["status"] not in TERMINAL else None


def _protect_work(review, recorded, prior, saved):
    """An unverified or conflicting series cannot displace resumable work."""
    request = prior["request"]
    for row in review.sources:
        name, role = row.source.entity, row.source.role
        reason, signature, _ = recorded.get(name, ("no_history", None, None))
        if reason != "eligible" or not signature:
            raise Stale("No eligible Recorder series for replacement")
        for authority in (json.loads(row.authority), saved.get(str(row.epoch))):
            if authority and (authority.get("series_changed") or authority["series"] != signature
                              or authority["binding"][:2] != list(row.binding[:2])):
                raise Stale("Recorder series incompatible with the source epoch")
        if prior["epochs"].get(role) == row.epoch:
            pinned = request.get("admission", {}).get("series", {}).get(name)
            proof = request.get("continuity", request.get("v10_continuity", {})).get(role)
            if (isinstance(pinned, list) and pinned != signature) or (proof and proof["series"] != signature):
                raise Stale("Recorder series incompatible with the preceding request")


def start_repair(hass, review, request, expected, decide, deadline):
    """Prepare a conditional handoff. No loop-owned state is sampled on this thread."""
    store = review.store
    epochs = {row.source.role: row.epoch for row in review.sources}
    params = {"kind": "recorder", "request": request, "epochs": epochs}
    era = json.loads(review.reset).get("era", 0)
    with store._tx(True, wait=False) as db:
        previous, prior = _predecessor(db, review)
        active = store._get(db, "active_sources", {})
        sources = store._get(db, "sources", {})
        for row in review.sources:
            record = sources.get(str(row.epoch), {})
            if (active.get(row.source.role) != row.epoch or "suspended" in record or "closed" in record
                    or record.get("source") != asdict(row.source)):
                raise Stale("Recorder source epoch changed")
        if review.recorder is not None and expected.keys() != {row.source.entity for row in review.sources}:
            raise Stale("Incomplete Recorder inventory")
        _handoff(store, db, request, params, era, previous)
        try:
            current = _series(hass, tuple(expected)) if expected else {}
        except (KeyError, RecorderStatisticsUnavailable) as exc:
            raise Stale("Recorder identity could not be checked") from exc
        if review_series(current) != expected:
            raise Stale("Recorder inventory changed before admission")
        if prior:
            _protect_work(review, current, prior, store._get(db, "recorder_history", {}))

        # Recorder's queue and the SQLite writer are reserved. Ask the loop
        # last, without holding any lock needed by HA callbacks. Only this
        # attempt consumes its answer; a timeout always rolls back.
        approval = asyncio.run_coroutine_threadsafe(decide(), hass.loop)
        try:
            if not approval.result(timeout=max(0, deadline - monotonic())):
                raise Stale("Recorder review expired before admission")
        except (CancelledError, TimeoutError) as exc:
            approval.cancel()
            raise Stale("Recorder admission decision unavailable") from exc
        # No more work here: commit immediately after the loop's decision.


def queue_repair(hass, recorder, operation):
    """Order admission with native metadata writes, not Recorder's read pool."""

    completion = Future()

    def run():
        if completion.set_running_or_notify_cancel():
            try:
                operation()
            except Exception as exc:
                completion.set_exception(exc)
            else:
                completion.set_result(None)

    if recorder is None:
        hass.async_add_executor_job(run)
    else:
        from homeassistant.components.recorder.tasks import RecorderTask

        class AdmitRepair(RecorderTask):
            def run(self, instance):
                run()

        recorder.queue_task(AdmitRepair())
    return completion


def committed_repair(store, configured):
    """Recover a committed handoff if Home Assistant had not flushed its options."""
    with store._tx() as db:
        job = store._get(db, "import_latest:recorder")
        latest = None
        while job and job != configured:
            try:
                _, progress = Imports._load(db, job)
            except Stale:
                return None
            request = progress["parameters"]["request"]
            if not (admission := request.get("admission")):
                return None
            latest = latest or request
            job = admission["previous"]
        return latest if job == configured else None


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
        prior = saved.get(key)
        if (prior and prior["entity"] == source.entity and prior["binding"][:2] == list(binding[:2])
                and source.entity not in runtime.invalid and generation == runtime.recorder_generation(source.entity)):
            if prior["binding"] == list(binding):
                runtime.recorder_history[key] = prior
            else:
                # Unknown registry edit: retain the known series guard, not
                # the right to read before the newest registry revision.
                runtime._set_recorder_history(key, {**prior, "binding": list(binding), "since": binding[2],
                                                    "kind": "registry_boundary"})
    try:
        async with asyncio.timeout(5):
            recorded = await get_instance(hass).async_add_executor_job(
                series_signatures, hass, tuple(s.entity for s, _, _ in registered.values()))
    except (KeyError, OSError, TimeoutError, sqlite3.Error, ValueError):
        recorded = {}
    for role, (source, binding, generation) in registered.items():
        epoch = epochs[role]
        signature = recorded.get(source.entity)
        if (source.entity in runtime.invalid or generation != runtime.recorder_generation(source.entity)
                or binding != recorder_identity_binding(hass, source)):
            continue
        prior = runtime.recorder_history.get(str(epoch))
        if prior:
            if signature is not None and prior["series"] != signature:
                runtime.mark_recorder_series_changed(source, binding)
            continue
        recovered = []
        for params, report in legacy:
            if (params.get("epochs", {}).get(role) != epoch
                    or report.get(role, {}).get("identity_proof") != "administrator"):
                continue
            request = params.get("request", {})
            proof = request.get("continuity", {}).get(role)
            if proof is None and (old := request.get("v10_continuity", {}).get(role)):
                proof = {**old, "epoch": epoch}
            if proof and matches_history(proof, source, epoch, binding, proof["series"]):
                recovered.append(proof)
        if recovered:
            proof = min(recovered, key=lambda p: p["since"])
            expected = proof["series"]
            runtime.remember_recorder(source, binding, expected, proof["since"], "administrator")
            if (signature is not None and signature != expected) or any(p["series"] != expected for p in recovered):
                runtime.mark_recorder_series_changed(source, binding)
        elif signature is not None:
            runtime.remember_recorder(source, binding, signature, binding[2], "registry_boundary")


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
    params = _parameters(runtime, request, sources.values())
    admitted_series = request.get("admission", {}).get("series", {})
    reports = {}

    def valid():
        return (not runtime.stopping.is_set() and runtime.replay_ready()
                and runtime.configured_history_request == request)

    async def publish_status():
        status = await run(jobs.status, job)
        if status["parameters"] != params:
            raise Stale("Recorder request no longer refers to these source epochs")
        if valid():
            progress = status.get("report_by_source", {})
            by_epoch = {}
            for role, details in (reports or status.get("source_reports", {})).items():
                epoch = runtime.epochs[role]
                if runtime.recorder_history.get(str(epoch), {}).get("series_changed"):
                    details = {**details, "reason": "identity_changed"}
                by_epoch[f"{epoch}:0"] = recorder_report(details, progress.get(role, {}))
            runtime.history_status = {**status, "id": job, "done": status["cursor"], "covered": status["published"],
                                      "sources": by_epoch}
            runtime.notify("import")
        return status

    try:
        async with runtime.recorder_replay_lock:
            if not valid():
                return
            if "admission" not in request:
                await runtime.commit_history(_start, store, request, params, era)
        p = await publish_status()
        if p["status"] in TERMINAL:
            return
        if p["status"] == "interrupted":
            await runtime.commit_history(partial(jobs.stop, job, "active", era=era))
        try:
            instance = get_instance(hass)
        except KeyError:
            instance = None
        try:
            recorded = (await instance.async_add_executor_job(_series, hass, tuple(s.entity for s in sources.values()))
                        if instance is not None and sources else {})
        except RecorderStatisticsUnavailable:
            reports.update((role, {"role": role, "reason": "unsupported_statistics"}) for role in sources)
            raise
        fences = {}
        expected_series = {}
        bindings = {}
        for role, source in sources.items():
            # The inventory can return after another job has been admitted.
            # Both granting and revoking a shared proof require ownership.
            async with runtime.recorder_replay_lock:
                if not valid():
                    return
                binding = bindings[role] = recorder_identity_binding(hass, source)
                if not binding or source.entity in runtime.invalid:
                    reports[role] = {"role": role, "reason": "identity_limit"}
                    continue
                reason, signature, latest = recorded.get(source.entity, ("no_history", None, None))
                if (source.entity in admitted_series and
                        repair_series((reason, signature, latest)) != admitted_series[source.entity]):
                    reports[role] = {"role": role, "reason": "identity_changed"}
                    continue
                epoch = runtime.epochs[role]
                attested = _continuity({"continuity": proofs}, source, epoch, binding, signature)
                prior = runtime.recorder_history.get(str(epoch))
                if _series_conflicts(prior, binding, signature):
                    if not prior.get("series_changed"):
                        runtime.mark_recorder_series_changed(source, binding)
                    reports[role] = {"role": role, "reason": "identity_changed"}
                    continue
                # A known series remains the expectation when temporarily absent
                # from the inventory. A replacement date only tightens bounds.
                expected_series[role] = prior["series"] if prior else signature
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
                if signature is not None and prior is None:
                    runtime.remember_recorder(source, binding, signature, binding[2], "registry_boundary")
                if attested is not None:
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
            prior = runtime.recorder_history.get(str(runtime.epochs[role]))
            if prior and prior.get("series_changed"):
                return {}, "excluded", generation
            raw = not instance.auto_purge or (now-day_start) <= (instance.keep_days+1)*86_400_000_000
            expected = prior["series"] if prior else expected_series[role]
            try:
                options = {"expected_series": expected} if expected is not None else {}
                result = await instance.async_add_executor_job(
                    partial(fetch, hass, source, store.policy, day, store.zone, raw, fences[role],
                            until=min(day_end, now), **options))
            except SeriesChanged as err:
                if err.present and admitted(role):
                    runtime.mark_recorder_series_changed(source, bindings[role])
                reports[role]["reason"] = "identity_changed" if err.present else "no_history"
                return {}, "excluded", generation
            except RecorderStatisticsUnavailable:
                reports[role]["reason"] = "unsupported_statistics"
                raise
            if not admitted(role) or runtime.recorder_generation(source.entity) != generation:
                return {}, "excluded", generation
            if result and not await runtime.pin_recorder_window(source, bindings[role], getattr(result, "signature", None)):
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
            if isinstance(err, RecorderStatisticsUnavailable):
                runtime.recorder_failed = True
            if not isinstance(err, asyncio.CancelledError):
                _LOGGER.warning("Eleconomy Recorder recovery interrupted (%s)", getattr(err, "sqlite_errorname", type(err).__name__))
            try:
                await runtime.commit_history(partial(jobs.stop, job, "interrupted", era=era))
                await publish_status()
            except (OSError, sqlite3.Error, Stale):
                runtime.recorder_failed = True
                runtime.history_status = {"id": job, "status": "interrupted"}
