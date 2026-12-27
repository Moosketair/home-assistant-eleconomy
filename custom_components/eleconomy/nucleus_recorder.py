"""Recorder acquisition into the common durable import flow."""

import asyncio
from concurrent.futures import CancelledError, Future
from dataclasses import asdict
from datetime import UTC, date, timedelta
from functools import partial
import json
import logging
import sqlite3
from time import monotonic

from .engine.model import bounds, day_at, stamp
from .history import _continuity, _series, matches_history, repair_series, review_series, series_signatures
from .nucleus.imports import Imports, TERMINAL, recorder_report
from .nucleus.store import Stale, dump
from .recorder_port import RecorderWindow, SeriesChanged, SnapshotBudgetExceeded, fetch, fetch_batch
from .recorder_statistics import RecorderStatisticsUnavailable
from .sources import recorder_identity_binding

_LOGGER = logging.getLogger(__name__)


def _parameters(runtime, request, sources):
    params = {"kind": "recorder", "request": request, "epochs": {s.role: runtime.epochs[s.role] for s in sources}}
    if "v10_continuity" in request:
        params["reconstruction"] = True
    return params


def _smaller_portion(portion):
    """Keep (day, scope) intact when reducing an oversized snapshot."""
    splits = [i for i in range(1, len(portion)) if portion[i-1][:2] != portion[i][:2]]
    return portion[:min(splits, key=lambda i: abs(2*i - len(portion)))] if splits else portion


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
    with store._tx(True, wait=False, repair_admission=True) as db:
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

        def first_raw_day():
            if instance is None:
                return date.max
            manager = instance.recorder_runs_manager
            starts = (run.start for run in (manager.first, manager.current) if run is not None)
            return min((day_at(stamp(t if t.tzinfo else t.replace(tzinfo=UTC)), store.zone)
                        for t in starts), default=date.min)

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
            before = None
            if instance and len(units) >= 128 and not proofs:
                before = first_raw_day()
                if instance.auto_purge:
                    before = max(before, today - timedelta(days=instance.keep_days+2))
            await runtime.commit_history(partial(jobs.plan, job, units, era=era, today=today, reports=reports,
                                                 statistics_before=before))
            remaining = await run(jobs.pending, job)
        p = await publish_status()
        index = p["cursor"]

        def admitted(role):
            source = sources[role]
            return (source.entity not in runtime.invalid
                    and not store.barrier.recorder_excluded(store.signal_scope(source))
                    and recorder_identity_binding(hass, source) == bindings[role])

        def permits_raw(day_start, now):
            return instance is not None and (
                not instance.auto_purge or now-day_start <= (instance.keep_days+1)*86_400_000_000)

        def prepare(label, role, now):
            day, source = date.fromisoformat(label), sources[role]
            generation = runtime.recorder_generation(source.entity)
            day_start, day_end = bounds(day, store.zone)
            if instance is None or role not in fences or not admitted(role):
                return generation, None
            prior = runtime.recorder_history.get(str(runtime.epochs[role]))
            if prior and prior.get("series_changed"):
                return generation, None
            raw = permits_raw(day_start, now)
            expected = prior["series"] if prior else expected_series[role]
            options = {"until": min(day_end, now)}
            if expected is not None:
                options["expected_series"] = expected
            if raw:
                options["load_counter_boundary"] = partial(store.recorder_boundary, runtime.epochs[role])
            return generation, (fetch, (hass, source, store.policy, day, store.zone, raw, fences[role]), options)

        async def accept(role, generation, result):
            source = sources[role]
            if result is None:
                return {}, "excluded", generation
            if isinstance(result, SeriesChanged):
                if result.present and admitted(role):
                    runtime.mark_recorder_series_changed(source, bindings[role])
                reports[role]["reason"] = "identity_changed" if result.present else "no_history"
                return {}, "excluded", generation
            if not admitted(role) or runtime.recorder_generation(source.entity) != generation:
                return {}, "excluded", generation
            if result and not await runtime.pin_recorder_window(source, bindings[role], getattr(result, "signature", None)):
                return {}, "excluded", generation
            if not admitted(role) or runtime.recorder_generation(source.entity) != generation:
                return {}, "excluded", generation
            outcome = "partial" if getattr(result, "raw_limited", False) else ("ok" if result else "missing")
            return result, outcome, generation

        async def recover(portion, *, statistics_only=False):
            batch = []
            now = runtime.now()
            planned = [(label, role, *prepare(label, role, now)) for label, _, role in portion]
            requests = [item for _, _, _, item in planned if item]
            if statistics_only:
                # All linked lanes are reread together. Keep the identity,
                # time fence and signature, but do not use a partial raw guard.
                requests = [(reader, (core, source, policy, day, zone, False, since), options)
                            for reader, (core, source, policy, day, zone, _, since), options in requests]
            try:
                if requests and (statistics_only or len(requests) > 1):
                    results = await instance.async_add_executor_job(fetch_batch, hass, requests)
                elif requests:
                    reader, args, options = requests[0]
                    results = [await instance.async_add_executor_job(partial(reader, *args, **options))]
                else:
                    results = []
            except SeriesChanged as err:
                results = [err]
            except SnapshotBudgetExceeded:
                raise
            except RecorderStatisticsUnavailable:
                for _, role, _, item in planned:
                    if item:
                        reports[role]["reason"] = "unsupported_statistics"
                raise
            answers = iter(results)
            for label, role, generation, item in planned:
                if not valid():
                    raise Stale("Recorder request superseded")
                result = next(answers) if item else None
                if statistics_only and isinstance(result, RecorderWindow):
                    result.raw_limited = item[1][5]
                accepted = await accept(role, generation, result)
                batch.append((label, role, *accepted))
            return batch

        def publish_batch(start, batch):
            # Prepare and commit the bounded set against one SQLite snapshot.
            tokens = tuple((sources[role].entity, generation) for _, role, result, _, generation in batch
                           if result or getattr(result, "physical_cut", False))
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
            limit = 24 if (len(remaining) >= 128 and label < request["end"] and not proofs) else 1
            # A civil day and scope are contiguous in the durable plan. Do
            # not split the linked registers even for today's or a repair job.
            stop = min(offset+limit, len(remaining))
            if limit == 1:
                while stop < len(remaining) and remaining[stop][:2] == remaining[offset][:2]:
                    stop += 1
            elif stop < len(remaining):
                while stop > offset and remaining[stop-1][:2] == remaining[stop][:2]:
                    stop -= 1
            if not 0 < stop-offset <= 24:
                raise ValueError("Recorder scope exceeds snapshot budget")
            portion = remaining[offset:stop]
            if limit > 1:
                # A raw window must see the frontier committed by its
                # predecessor for the same counter. Unrelated epochs do not
                # share a frontier, even when HP and HC share the same day.
                epochs = set()
                now = runtime.now()
                earliest = first_raw_day()
                for position, (next_day, _, next_role) in enumerate(portion):
                    epoch = runtime.epochs[next_role]
                    next_date = date.fromisoformat(next_day)
                    if (epoch in epochs and next_date >= earliest
                            and permits_raw(bounds(next_date, store.zone)[0], now)):
                        while position and portion[position-1][:2] == portion[position][:2]:
                            position -= 1
                        portion = portion[:position]
                        break
                    epochs.add(epoch)
            async with runtime.recorder_replay_lock:
                while valid():
                    try:
                        batch = await recover(portion)
                        break
                    except SnapshotBudgetExceeded:
                        smaller = _smaller_portion(portion)
                        if len(smaller) < len(portion):
                            portion = smaller
                            continue
                        if not valid():
                            return
                        try:
                            batch = await recover(portion, statistics_only=True)
                        except SnapshotBudgetExceeded:
                            # No usable snapshot for this group. Record the
                            # gap without publishing evidence or stalling the plan.
                            _LOGGER.warning("Eleconomy Recorder read budget exhausted for %s (%s units)", label,
                                            len(portion))
                            batch = [(day, lane, {}, "snapshot_timeout", None) for day, _, lane in portion]
                        break
                else:
                    return
                if not valid():
                    return
                size = len(portion)
                if size > 1:
                    batch = [(label, role, result, outcome, generation)
                             if not (result or getattr(result, "physical_cut", False)) or admitted(role)
                             else (label, role, {}, "excluded", generation)
                             for label, role, result, outcome, generation in batch]
                    await runtime.commit_history(publish_batch, index, batch)
                else:
                    day, epoch = date.fromisoformat(label), runtime.epochs[role]
                    _, _, result, outcome, generation = batch[0]
                    has_cut = bool(result) or getattr(result, "physical_cut", False)
                    tokens = ((sources[role].entity, generation),) if has_cut else ()
                    if not valid():
                        return
                    for retry in range(3):
                        changes = await run(store.recorder_changes, epoch, day, result, request.get("correct", False))
                        ticket = await run(store.ticket, changes)
                        if ticket.era != era or not valid():
                            return
                        if has_cut and not admitted(role):
                            raise Stale("Recorder identity changed before publication")
                        try:
                            await runtime.commit_history(partial(jobs.publish, job, index, [(changes, outcome)], ticket,
                                                                 commit_guard=partial(runtime.recorder_commit_guard, tokens)))
                        except Stale:
                            if retry == 2 or (has_cut and not admitted(role)):
                                raise
                        else:
                            break
                index += len(portion)
                offset += len(portion)
            if size > 1 or index % 8 == 0:
                await publish_status()
                if jobs.publication_changed:
                    runtime.notify("days", scoped=True)
                    jobs.publication_changed = False
        if valid():
            await publish_status()
            if jobs.publication_changed:
                runtime.notify("days", scoped=True)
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
