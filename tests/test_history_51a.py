"""Recorder continuity on disposable volumes; no pilot data or transports."""

import asyncio
from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
from threading import Event

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    StatisticMeanType, async_import_statistics, async_update_statistics_metadata,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.eleconomy.engine.model import HOUR, bounds
from custom_components.eleconomy.engine.tariffs import date_value
from custom_components.eleconomy.recorder_port import statistical_spans
from tests.test_beta4_ha import _flush_recorder, _history_done, _repair
from tests.test_ha import ENERGY, POWER, command, complete, init, setup_ha, token

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]
ROOT = Path(__file__).resolve().parents[1]
BETA4 = "96f61e2749015afca1fc9154e83fc4b16a0140b9"
BETA5 = "38078d6ab79e21e3e7a0363200dc8533c30efd0a"
HANDOFF = "ELECONOMY_51A_TEST_CASE"


async def _install(hass, settings, **kwargs):
    return await complete(hass, await init(hass), settings, advanced={"history_days": 0}, **kwargs)


async def _source(hass, monkeypatch, name, *, edited=False, increment=1):
    first = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)-timedelta(days=8)
    registry = er.async_get(hass)
    with monkeypatch.context() as patch:
        patch.setattr(er, "utcnow", lambda: first-timedelta(days=1))
        record = registry.async_get_or_create("sensor", "fixture", name)
    object.__setattr__(record, "modified_at", record.created_at)
    entity = record.entity_id
    hass.states.async_set(entity, "5000", ENERGY)
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
        "statistic_id": entity, "unit_of_measurement": "kWh", "unit_class": "energy",
    }, [{"start": first + timedelta(hours=h), "sum": h*increment, "state": 1000+h*increment}
        for h in range(8*24)])
    if edited:
        registry.async_update_entity(entity, name="Synthetic display label")
    await _flush_recorder(hass)
    return entity, first.date()+timedelta(days=1)


async def _done(hass, entry):
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    await _history_done(hass, runtime)
    return runtime


def _durable_replay(store):
    """Include the plan, unpublished outcomes, published evidence and latest pointer."""
    with store._tx() as db:
        return (store._get(db, "import_latest:recorder"),
                db.execute("SELECT id,plan,progress FROM jobs ORDER BY id").fetchall(),
                db.execute("SELECT * FROM days ORDER BY scope,day,bridge").fetchall(),
                db.execute("SELECT * FROM packets ORDER BY scope,day,bridge,series").fetchall())


@pytest.mark.parametrize("event", [
    "removed", "registry", "unknown", "replaced", "same", "before_commit", "already_changed",
    "already_absent_unknown", "already_absent_replaced", "already_changed_durable", "old_runtime",
    "old_policy", "old_depth", "write_failure", "write_rejected", "commit_failure", "after_read", "outside",
    "zone", "midnight", "policy", "registry_all", "role_revoked", "lost_sums", "cancel", "cancel_after_decision",
    "timeout", "contended", "same_id", "missing_mirror",
])
async def test_admission_preserves_in_progress_recovery_if_review_becomes_stale(setup_ha, monkeypatch, event):
    from custom_components.eleconomy import nucleus_recorder
    from custom_components.eleconomy.history import repair_bindings
    from custom_components.eleconomy.nucleus.imports import Imports
    from custom_components.eleconomy.runtime import Runtime

    hass, _ = await setup_ha(recorder=True, history=True)
    meter, first = await _source(hass, monkeypatch, "active_meter", edited=True)
    candidate, _ = await _source(hass, monkeypatch, "candidate_meter", edited=True)
    other, _ = await _source(hass, monkeypatch, "unselected_meter", edited=True)
    entry = await _install(hass, {"energy": meter, "equipment": [candidate, other]})
    for source in (candidate, other):
        assert (await _repair(hass, entry, source, first))["type"] == "create_entry"
        await _done(hass, entry)
    runtime = entry.runtime_data
    registry = er.async_get(hass)
    flows = hass.config_entries.options
    parked, queued, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    await hass.auth.async_create_user("Owner")
    admin = await hass.auth.async_create_user("Review", group_ids=[GROUP_ID_ADMIN])

    class ObservedLock(asyncio.Lock):
        async def __aenter__(self):
            if asyncio.current_task() is runtime.history_task and not parked.is_set():
                parked.set()
                await asyncio.wait_for(release.wait(), 10)
            elif self.locked():
                queued.set()
            return await super().__aenter__()

    commit = Runtime.commit_history

    async def park_after_publication(self, operation, *args):
        outcome = await commit(self, operation, *args)
        if (self is runtime and self.history_request.get("roles") == ["energy"]
                and getattr(getattr(operation, "func", operation), "__func__", None) is Imports.publish
                and not isinstance(self.recorder_replay_lock, ObservedLock)):
            self.recorder_replay_lock = ObservedLock()
        return outcome

    async def open_repair():
        flow_id = (await flows.async_init(entry.entry_id, context={"user_id": admin.id}))["flow_id"]
        form = await flows.async_configure(flow_id, {"next_step_id": "history_only"})
        assert form["step_id"] == "history_only"
        return flow_id

    async def change_signature():
        async_update_statistics_metadata(hass, candidate, new_statistic_id="sensor.detached_candidate_statistics")
        await _flush_recorder(hass)
        start = dt_util.as_utc(dt_util.parse_datetime(f"{first}T00:00:00+00:00"))
        async_import_statistics(hass, {
            "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
            "statistic_id": candidate, "unit_of_measurement": "kWh", "unit_class": "energy",
        }, [{"start": start+timedelta(hours=h), "sum": 2*h, "state": 1 + 2*h} for h in range(72)])
        await _flush_recorder(hass)
        assert (await repair_bindings(runtime, (candidate,)))[candidate][1] != signature
        assert runtime.recorder_generation(candidate) == generation

    monkeypatch.setattr(Runtime, "commit_history", park_after_publication)
    span = {"history_range": "custom", "history_start": str(first), "history_last_day": str(first+timedelta(days=3))}
    assert (await _repair(hass, entry, meter, first, **span))["type"] == "create_entry"
    await asyncio.wait_for(parked.wait(), 8)
    try:
        initial = deepcopy(dict(entry.options))
        job = initial["history_request"]["id"]
        jobs = Imports(runtime.store)
        before = await hass.async_add_executor_job(jobs.status, job)
        assert before["status"] == "active" and before["cursor"] == 1
        durable = await hass.async_add_executor_job(_durable_replay, runtime.store)
        assert durable[0] == job and durable[2]
        assert len(next(json.loads(raw)["outcomes"] for key, _, raw in durable[1] if key == job)) == 1
        other_epoch = str(runtime.epochs[runtime.sources[other].role])
        other_authority = runtime.recorder_history[other_epoch]
        signature = (await repair_bindings(runtime, (candidate,)))[candidate][1]
        generation = runtime.recorder_generation(candidate)
        if event in ("old_runtime", "old_policy", "old_depth"):
            # Options are committed while HA still serves the old runtime.
            if event == "old_runtime":
                settings = {**initial, "sources": [s for s in initial["sources"] if s["entity"] != candidate]}
            elif event == "old_depth":
                settings = {**initial, "history_days": 6}
            else:
                settings = {**initial, "max_kw": initial["max_kw"]/2}
            hass.config_entries.async_update_entry(entry, options=settings)
            ident = (await flows.async_init(entry.entry_id))["flow_id"]
            rejected = await flows.async_configure(ident, {"next_step_id": "history_only"})
            assert rejected["type"] == "abort" and rejected["reason"] == "configuration_changed"
            assert dict(entry.options) == settings
            assert await hass.async_add_executor_job(jobs.status, job) == before
            assert await hass.async_add_executor_job(_durable_replay, runtime.store) == durable
            release.set()
            await _done(hass, entry)
            assert (await hass.async_add_executor_job(jobs.status, job))["cursor"] == 4
            return
        if event in ("already_changed", "already_changed_durable"):
            await change_signature()
            if event == "already_changed_durable":
                runtime.recorder_history.pop(str(runtime.epochs[runtime.sources[candidate].role]))
        if event.startswith("already_absent"):
            async_update_statistics_metadata(hass,candidate,new_statistic_id="sensor.detached_before_review")
            await _flush_recorder(hass)
            assert (await repair_bindings(runtime, (candidate,)))[candidate][1] is None
        flow_id = await open_repair()
        identity = ("same" if event in ("same", "before_commit", "lost_sums") else
                    "replaced" if event in ("replaced", "already_absent_replaced", "zone", "cancel",
                                            "cancel_after_decision") else "unknown")
        payload = {**span, "history_sources": [candidate], "history_identity": identity}
        if identity != "unknown":
            payload["history_identity_start"] = str(first)
        if event.startswith("already_"):
            response = await flows.async_configure(flow_id, payload)
        elif event in ("same_id", "missing_mirror"):
            # A stale HA snapshot may be internally consistent yet disagree
            # with the durable head, even with the same request identifier.
            stale = deepcopy(initial)
            if event == "same_id":
                stale["history_request"]["end"] = str(first+timedelta(days=2))
            else:
                del stale["history_request"]
            hass.config_entries.async_update_entry(entry, options=stale)
            runtime.history_request = runtime.configured_history_request
            try:
                response = await flows.async_configure(await open_repair(), payload)
                assert dict(entry.options) == stale
            finally:
                hass.config_entries.async_update_entry(entry, options=initial)
                runtime.history_request = runtime.configured_history_request
        elif event == "timeout":
            from custom_components.eleconomy import runtime as runtime_module

            admit = Runtime.admit_repair
            expired, late = asyncio.Event(), asyncio.Event()

            async def delay(self, request, review, recorded, confirm):
                async def late_confirmation():
                    try:
                        await asyncio.Future()
                    except asyncio.CancelledError:
                        expired.set()
                        await late.wait()
                    return await confirm()

                return await admit(self, request, review, recorded, late_confirmation)

            with monkeypatch.context() as patch:
                patch.setattr(runtime_module, "REPAIR_TIMEOUT", .5)
                patch.setattr(Runtime, "admit_repair", delay)
                response = await flows.async_configure(flow_id, payload)
                await asyncio.wait_for(expired.wait(), 2)
                late.set()
                await _flush_recorder(hass)
        elif event == "contended":
            from custom_components.eleconomy.nucleus_ha import WriterBusy

            transaction = runtime.store._tx
            occupied, busy, unlock = asyncio.Event(), asyncio.Event(), Event()

            def other_writer():
                with transaction(True):
                    hass.loop.call_soon_threadsafe(occupied.set)
                    assert unlock.wait(5)

            @contextmanager
            def observe(*args, **kwargs):
                try:
                    with transaction(*args, **kwargs) as db:
                        yield db
                except WriterBusy:
                    hass.loop.call_soon_threadsafe(busy.set)
                    raise

            with monkeypatch.context() as patch:
                patch.setattr(runtime.store, "_tx", observe)
                writer = hass.async_add_executor_job(other_writer)
                try:
                    await asyncio.wait_for(occupied.wait(), 2)
                    task = asyncio.create_task(flows.async_configure(flow_id, payload))
                    await asyncio.wait_for(busy.wait(), 2)
                    await change_signature()  # Native queue remains available between attempts.
                finally:
                    unlock.set()
                    await writer
                response = await task
        elif event == "write_failure":
            start = Imports.start

            def rollback(self, *args, **kwargs):
                start(self, *args, **kwargs)
                raise sqlite3.OperationalError("Synthetic disk failure")

            with monkeypatch.context() as patch:
                patch.setattr(Imports, "start", rollback)
                response = await flows.async_configure(flow_id, payload)
        elif event == "write_rejected":
            start = Imports.start

            def refuse(self, *args, **kwargs):
                db = kwargs["_db"]

                def deny(action, table, *_):
                    if action == sqlite3.SQLITE_INSERT and table == "jobs":
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                db.set_authorizer(deny)
                start(self, *args, **kwargs)

            with monkeypatch.context() as patch:
                patch.setattr(Imports, "start", refuse)
                response = await flows.async_configure(flow_id, payload)
        elif event in ("commit_failure", "cancel_after_decision"):
            transaction = runtime.store._tx
            reached_commit = Event()

            @contextmanager
            def at_commit(*args, **kwargs):
                with transaction(*args, **kwargs) as db:
                    yield db
                    if kwargs.get("wait") is False:
                        if event == "commit_failure":
                            def deny(action, operation, *_):
                                if action == sqlite3.SQLITE_TRANSACTION and operation == "COMMIT":
                                    reached_commit.set()
                                    return sqlite3.SQLITE_DENY
                                return sqlite3.SQLITE_OK

                            db.set_authorizer(deny)
                        else:
                            hass.loop.call_soon_threadsafe(task.cancel)
                            reached_commit.set()

            with monkeypatch.context() as patch:
                patch.setattr(runtime.store, "_tx", at_commit)
                task = asyncio.create_task(flows.async_configure(flow_id, payload))
                if event == "commit_failure":
                    response = await task
                else:
                    with pytest.raises(asyncio.CancelledError):
                        await task
                    assert entry.options["history_request"]["id"] != job
                    assert runtime.history_request == entry.options["history_request"]
                    assert runtime.replacement_since(runtime.sources[candidate]) > 0
            assert reached_commit.is_set()
        elif event in ("zone", "midnight", "policy", "registry_all", "role_revoked", "lost_sums", "cancel"):
            query = nucleus_recorder._series
            if event == "registry_all":
                del payload["history_sources"]  # An implicit selection includes the third meter.

            async def change_context():
                if event == "zone":
                    await hass.config.async_update(time_zone="Pacific/Auckland")
                elif event == "midnight":
                    tomorrow = runtime.now() + 24*HOUR
                    patch.setattr(runtime, "now", lambda: tomorrow)
                elif event == "policy":
                    patch.setattr(runtime.store, "policy", replace(runtime.store.policy, max_kw=Decimal(50)))
                elif event == "registry_all":
                    registry.async_update_entity(other, icon="mdi:flash")
                elif event == "role_revoked":
                    await hass.auth.async_update_user(admin, group_ids=[])
                    assert not admin.is_admin
                elif event == "cancel":
                    task.cancel()

            def last_inventory(*args):
                rows = query(*args)
                assert rows[candidate][1] == signature
                if event == "lost_sums":
                    rows[candidate] = "no_history", signature, None
                else:
                    asyncio.run_coroutine_threadsafe(change_context(), hass.loop).result(4)
                return rows

            with monkeypatch.context() as patch:
                patch.setattr(nucleus_recorder, "_series", last_inventory)
                task = asyncio.create_task(flows.async_configure(flow_id, payload))
                if event == "cancel":
                    with pytest.raises(asyncio.CancelledError):
                        await task
                else:
                    response = await task
        elif event == "after_read":
            queued_edit = Event()
            edit_done = asyncio.Event()
            query = nucleus_recorder._series

            def edit():
                async_update_statistics_metadata(hass, candidate, new_statistic_id="sensor.detached_after_read")
                queued_edit.set()

            def read_then_queue(*args):
                rows = query(*args)
                if not queued_edit.is_set():
                    hass.loop.call_soon_threadsafe(edit)
                    assert queued_edit.wait(4)
                    hass.loop.call_soon_threadsafe(edit_done.set)
                return rows

            with monkeypatch.context() as patch:
                patch.setattr(nucleus_recorder, "_series", read_then_queue)
                response = await flows.async_configure(flow_id, payload)
            assert edit_done.is_set()
            await _flush_recorder(hass)
            assert (await repair_bindings(runtime, (candidate,)))[candidate][1] is None
        elif event == "before_commit":
            admit = Runtime.admit_repair

            async def changed_before_commit(self, *args):
                await change_signature()
                return await admit(self, *args)

            monkeypatch.setattr(Runtime, "admit_repair", changed_before_commit)
            response = await flows.async_configure(flow_id, payload)
        elif event == "registry":
            registry.async_update_entity(candidate, icon="mdi:flash")
            await hass.async_block_till_done()
            assert runtime.recorder_generation(candidate) > generation and candidate not in runtime.invalid
            response = await flows.async_configure(flow_id, payload)
        else:
            async with runtime.recorder_replay_lock:
                task = asyncio.create_task(flows.async_configure(flow_id, payload))
                await asyncio.wait_for(queued.wait(), 5)
                if event == "removed":
                    registry.async_remove(candidate)
                    await hass.async_block_till_done()
                elif event == "outside":
                    registry.async_update_entity(other, icon="mdi:flash")
                    await hass.async_block_till_done()
                else:
                    await change_signature()
            response = await task
        if event in ("outside", "after_read"):
            assert response["type"] == "create_entry"
            assert runtime.recorder_history[other_epoch] == {
                **other_authority, "binding": runtime.recorder_history[other_epoch]["binding"],
            }
        elif event != "cancel_after_decision":
            if event != "cancel":
                assert response["type"] == "abort" and response["reason"] == "configuration_changed"
            assert dict(entry.options) == initial
            assert await hass.async_add_executor_job(jobs.status, job) == before
            assert await hass.async_add_executor_job(_durable_replay, runtime.store) == durable
    finally:
        release.set()
    if event == "write_failure":
        # A statement error without a SQLite classification leaves the
        # collection closed, even though the handoff itself rolled back.
        await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
        assert runtime.store.barrier.failed
        assert runtime.history_status["status"] == "interrupted"
        assert await hass.async_add_executor_job(_durable_replay, runtime.store) == durable
        return
    await _done(hass, entry)
    final = await hass.async_add_executor_job(jobs.status, job)
    if event in ("outside", "after_read", "cancel_after_decision"):
        assert final["status"] == "cancelled" and final["cursor"] == 1
    else:
        assert final["status"] in ("success", "partial") and final["cursor"] == 4


@pytest.mark.parametrize("scenario", ["interruption", "erase", "mirror_error"])
async def test_cold_start_recovers_committed_repair_before_ha_options_flush(setup_ha, monkeypatch, scenario):
    from custom_components.eleconomy.nucleus.store import Stale
    from custom_components.eleconomy.nucleus_recorder import _start
    from custom_components.eleconomy.runtime import Runtime

    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "recover_admitted", edited=True)
    entry = await _install(hass, {"energy": meter})
    before = dict(entry.options or entry.data)
    admitted = None

    def interrupt(self, request):
        nonlocal admitted
        admitted = request
        if scenario == "mirror_error":
            raise OSError("Synthetic mirror failure")
        raise asyncio.CancelledError

    with monkeypatch.context() as patch:
        patch.setattr(Runtime, "_save_repair", interrupt)
        if scenario == "mirror_error":
            assert (await _repair(hass, entry, meter, first, history_identity="replaced"))["type"] == "create_entry"
        else:
            with pytest.raises(asyncio.CancelledError):
                await _repair(hass, entry, meter, first, history_identity="replaced")
    assert dict(entry.options or entry.data) == before
    assert admitted
    runtime = entry.runtime_data
    assert runtime.history_request == admitted and not runtime.configured_history_request
    options = hass.config_entries.options
    ident = (await options.async_init(entry.entry_id))["flow_id"]
    assert (await options.async_configure(ident, {"next_step_id": "history_only"}))["reason"] == "configuration_changed"
    durable = await hass.async_add_executor_job(_durable_replay, runtime.store)
    assert durable[0] == admitted["id"]
    legacy = {"id": "initial-recorder", "range": "initial", "first": str(first), "end": str(first+timedelta(days=1))}
    with pytest.raises(Stale):
        await hass.async_add_executor_job(_start, runtime.store, legacy,
                                         {"kind": "recorder", "request": legacy, "epochs": runtime.epochs}, 0)
    assert await hass.async_add_executor_job(_durable_replay, runtime.store) == durable
    if scenario == "erase":
        async with entry.setup_lock, runtime.maintenance_lock:
            await runtime.erase("erase_now")
    restarted, _ = await setup_ha(restart_from=hass, recorder=True)
    current = restarted.config_entries.async_get_entry(entry.entry_id)
    if scenario == "erase":
        assert current.runtime_data.configured_history_request is None
        assert not current.runtime_data.replacement_since(current.runtime_data.sources[meter])
    else:
        runtime = await _done(restarted, current)
        assert current.options["history_request"] == admitted
        assert runtime.replacement_since(runtime.sources[meter]) == admitted["replacement_since"]
        assert runtime.history_status["id"] == admitted["id"]


async def _kwh(hass, runtime, day, scope="grid_import"):
    row = await hass.async_add_executor_job(runtime.store.day, day, scope)
    return Decimal(row["total"]["value"]) if row and row["total"] else None


async def test_superseded_rebuild_inventory_cannot_revoke_replacement_proof(setup_ha, monkeypatch):
    from custom_components.eleconomy import nucleus_recorder
    from custom_components.eleconomy.nucleus.imports import Imports
    from custom_components.eleconomy.runtime import Runtime

    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "original_series", edited=True)
    temporary, _ = await _source(hass, monkeypatch, "temporary_series", increment=2)
    entry = await _install(hass, {"energy": meter})
    assert (await _repair(hass, entry, meter, first))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    epoch = runtime.epochs["energy"]
    proof = deepcopy(runtime.recorder_history[str(epoch)])
    assert proof["kind"] == "administrator"

    async def evidence(core, active):
        stored, _ = await core.async_add_executor_job(active.store.recorder_history, (epoch,))
        return active.recorder_history[str(epoch)], stored[str(epoch)], await _kwh(core, active, first)

    # The preceding hour lies before the attestation: 23 usable deltas on day one.
    original = await evidence(hass, runtime)
    assert original == (proof, proof, 23)

    async def rename(old, new):
        async_update_statistics_metadata(hass, old, new_statistic_id=new)
        await _flush_recorder(hass)

    async def idle(self):
        pass  # Only the rebuild should observe the temporary metadata.

    seen, release = asyncio.Event(), Event()
    inventory = nucleus_recorder._series

    def delayed(*args):
        rows = inventory(*args)
        if not seen.is_set():
            assert rows[meter][1] != proof["series"] and rows[meter][0] == "eligible"
            hass.loop.call_soon_threadsafe(seen.set)
            assert release.wait(8)
        return rows

    parked = "sensor.parked_original_series"
    await rename(meter, parked)
    await rename(temporary, meter)
    with monkeypatch.context() as patch:
        patch.setattr(Runtime, "_import_current", idle)
        patch.setattr(nucleus_recorder, "_series", delayed)
        try:
            async with entry.setup_lock, runtime.maintenance_lock:
                await runtime.erase("erase_rebuild")
            rebuild = runtime.history_request["id"]
            await asyncio.wait_for(seen.wait(), 5)
            await rename(meter, temporary)
            await rename(parked, meter)
            assert await evidence(hass, runtime) == (proof, proof, None)
            result = await _repair(hass, entry, meter, first, history_identity="unknown",
                                   history_range="custom", history_start=str(first), history_last_day=str(first))
            assert result["type"] == "create_entry"
            assert (await hass.async_add_executor_job(Imports(runtime.store).status, rebuild))["status"] == "cancelled"
        finally:
            release.set()
        await _done(hass, entry)
    current = await evidence(hass, runtime)
    restarted, _ = await setup_ha(restart_from=hass, recorder=True)
    recovered = await _done(restarted, restarted.config_entries.async_get_entry(entry.entry_id))
    cold = await evidence(restarted, recovered)
    assert (current, cold) == (original, original)


async def _reliability(hass, url, entry, first, last):
    admin = await token(hass, "Historique synthétique", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        response = await command(session, url, admin, {"type": "eleconomy/ui", "view": "reliability",
                                                      "entry_id": entry.entry_id, "start": str(first),
                                                      "end": str(last+timedelta(days=1))})
    assert response["success"], response
    return response["result"]["ha_history"]


async def test_valid_attestation_survives_repair_of_another_source(setup_ha, monkeypatch):
    hass, url = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid", edited=True)
    device, _ = await _source(hass, monkeypatch, "fixture_device", edited=True)
    entry = await _install(hass, {"energy": meter, "equipment": [device]})

    late = first+timedelta(days=3)
    assert (await _repair(hass, entry, meter, first, history_range="custom",
                          history_start=str(late)))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    assert await _kwh(hass, runtime, first) is None
    assert await _kwh(hass, runtime, late) == 24
    kind = runtime.sources[device].scope
    assert (await _repair(hass, entry, device, first))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    assert await _kwh(hass, runtime, first, kind) == 23
    status = await _reliability(hass, url, entry, first, late)
    kept = status["previous_sources"]
    assert kept[f"{runtime.epochs['energy']}:0"]["retained_first"] == str(late)
    assert [row["role"] for row in status["sources"].values()] == [runtime.sources[device].role]
    assert all("binding" not in row and "series" not in row for row in kept.values())

    hass, _ = await setup_ha(restart_from=hass, recorder=True)
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert (await _repair(hass, entry, meter, first, history_identity="unknown"))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    assert await _kwh(hass, runtime, first) == 23
    assert await _kwh(hass, runtime, late) == 24
    assert await _kwh(hass, runtime, first, kind) == 23
    assert next(iter(runtime.history_status["sources"].values()))["identity_proof"] == "administrator"


async def test_previous_report_keeps_exclusion_without_coverage(setup_ha, monkeypatch):
    hass, url = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid", edited=True)
    device, _ = await _source(hass, monkeypatch, "fixture_device")
    entry = await _install(hass, {"energy": meter, "equipment": [device]})
    assert (await _repair(hass, entry, meter, first, history_identity="unknown", history_range="custom",
                          history_start=str(first), history_last_day=str(first)))["type"] == "create_entry"
    original = await _done(hass, entry)
    key = f"{original.epochs['energy']}:0"
    assert original.history_status["sources"][key]["reason"] == "identity_limit"
    assert (await _repair(hass, entry, device, first, history_identity="unknown"))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    status = await _reliability(hass, url, entry, first, first+timedelta(days=2))
    assert key not in status["sources"]
    assert status["previous_sources"][key]["reason"] == "identity_limit"
    assert "retained_first" not in status["previous_sources"][key]
    assert await _kwh(hass, runtime, first, runtime.sources[device].scope) == 24


@pytest.mark.parametrize("change", ["name", "icon"])
async def test_observed_cosmetic_change_keeps_earlier_recorder_boundary(setup_ha, monkeypatch, change):
    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid")
    entry = await _install(hass, {"energy": meter})
    runtime = entry.runtime_data
    assert await _kwh(hass, runtime, first) is None
    er.async_get(hass).async_update_entity(
        meter, **({"name": "Synthetic new label"} if change == "name" else {"icon": "mdi:counter"}),
    )
    await _flush_recorder(hass)
    hass, _ = await setup_ha(restart_from=hass, recorder=True)
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    for _ in range(2):
        assert (await _repair(hass, entry, meter, first, history_identity="unknown"))["type"] == "create_entry"
        runtime = await _done(hass, entry)
        assert await _kwh(hass, runtime, first) == 24


@pytest.mark.parametrize("change", ["options", "statistic_id", "statistic_unit", "rename", "recreate"])
async def test_old_proof_never_authorizes_incompatible_recorder_history(setup_ha, monkeypatch, change):
    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid", edited=True)
    entry = await _install(hass, {"energy": meter})
    late = first+timedelta(days=3)
    assert (await _repair(hass, entry, meter, first, history_range="custom",
                          history_start=str(late)))["type"] == "create_entry"
    previous = await _done(hass, entry)
    before = await hass.async_add_executor_job(previous.store.day, late, "grid_import")
    assert before["total"]["value"] == "24"

    def retained():
        with closing(sqlite3.connect(previous.store.path.as_uri()+"?mode=ro", uri=True)) as db:
            return db.execute("SELECT revision,payload FROM days WHERE scope='grid' AND day=? AND bridge=0",
                              (str(late),)).fetchone()

    kept = await hass.async_add_executor_job(retained) if change in ("rename", "recreate") else None
    registry = er.async_get(hass)
    if change == "options":
        from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
        registry.async_update_entity_options(meter, SENSOR_DOMAIN, {"unit_of_measurement": "Wh"})
        await hass.async_block_till_done()
        registry.async_update_entity(meter, name="Does not hide an options edit")
    elif change == "statistic_id":
        async_update_statistics_metadata(hass, meter, new_statistic_id="sensor.detached_history")
        await _flush_recorder(hass)
        first_hour = dt_util.as_utc(dt_util.parse_datetime(f"{first}T00:00:00+00:00"))
        async_import_statistics(hass, {
            "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
            "statistic_id": meter, "unit_of_measurement": "kWh", "unit_class": "energy",
        }, [{"start": first_hour+timedelta(hours=h), "sum": h*2, "state": 10+h*2} for h in range(24)])
    elif change == "statistic_unit":
        async_update_statistics_metadata(hass, meter, new_unit_class="energy", new_unit_of_measurement="Wh")
    elif change == "rename":
        registry.async_update_entity(meter, new_entity_id="sensor.moved_meter")
    else:
        registry.async_remove(meter)
        registry.async_get_or_create("sensor", "fixture", "fixture_grid")
    await _flush_recorder(hass)
    if change in ("rename", "recreate"):
        assert meter in previous.invalid
        for day in (first, late):
            row = await hass.async_add_executor_job(previous.store.day, day, "grid_import")
            if row is not None and not row["pending"]:
                # Only an exact copy of the already published late day may
                # survive the registry change. No new epoch acquires it.
                assert day == late and row == before
            elif row is not None:
                assert row == {"pending": True, "total": None, "local": []}
        assert kept is not None and await hass.async_add_executor_job(retained) == kept
        return
    else:
        assert (await _repair(hass, entry, meter, first, history_identity="unknown"))["type"] == "create_entry"
        previous = await _done(hass, entry)
    assert await _kwh(hass, previous, first) is None
    assert await _kwh(hass, previous, late) == 24


@pytest.mark.parametrize("event", ["new_signature", "after_replacement", "absent_at_inventory"])
async def test_new_statistic_series_cannot_inherit_an_unchanged_registry_boundary(setup_ha, monkeypatch, event):
    from custom_components.eleconomy.nucleus.imports import Imports
    from custom_components.eleconomy.runtime import Runtime

    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid")
    plug, _ = await _source(hass, monkeypatch, "fixture_plug")
    entry = await _install(hass, {"energy": meter, "equipment": [plug]})
    initial = entry.runtime_data
    await hass.async_add_executor_job(initial.finance.apply, {
        "id": "test-history-rate",
        "contract": {"effective": bounds(first, initial.store.zone)[0], "regime": "base",
                     "payload": {"supplier": "Barème synthétique", "monthly": "12", "prices": {"base": ".20"}}},
    })
    late = first+timedelta(days=3)
    if event == "after_replacement":
        assert (await _repair(hass, entry, meter, first-timedelta(days=1), history_identity="replaced",
                              history_range="custom", history_start=str(late)))["type"] == "create_entry"
        await _done(hass, entry)
    assert (await _repair(hass, entry, meter, first, history_identity="unknown", history_range="custom",
                          history_start=str(late)))["type"] == "create_entry"
    old = await _done(hass, entry)
    before = await hass.async_add_executor_job(old.store.day, late, old.scope)
    assert Decimal(before["total"]["value"]) == 24
    finance = await hass.async_add_executor_job(old.finance.history, old.scope, late, late+timedelta(days=1))
    assert finance["days"][0]["justified_energy"] is None
    assert finance["days"][0]["estimated_energy"] == Fraction(24, 5)
    async_update_statistics_metadata(hass, meter, new_statistic_id="sensor.detached_history")
    await _flush_recorder(hass)
    start = dt_util.as_utc(dt_util.parse_datetime(f"{first}T00:00:00+00:00"))

    async def insert_new_series(core):
        async_import_statistics(core, {
            "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
            "statistic_id": meter, "unit_of_measurement": "kWh", "unit_class": "energy",
        }, [{"start": start+timedelta(hours=h), "sum": h*2, "state": 10+h*2} for h in range(5*24)])
        await _flush_recorder(core)

    if event == "absent_at_inventory":
        commit = Runtime.commit_history
        inserted = False

        async def change_after_inventory(self, op, *args):
            nonlocal inserted
            if not inserted and getattr(getattr(op, "func", op), "__func__", None) is Imports.plan:
                await insert_new_series(self.hass)
                inserted = True
            return await commit(self, op, *args)

        monkeypatch.setattr(Runtime, "commit_history", change_after_inventory)
    else:
        await insert_new_series(hass)
    hass, _ = await setup_ha(restart_from=hass, recorder=True)
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert (await _repair(hass, entry, meter, first, history_identity="unknown",
                          history_sources=[meter, plug]))["type"] == "create_entry"
    current = await _done(hass, entry)
    assert current.history_status["sources"][f"{current.epochs['energy']}:0"]["reason"] == "identity_changed"
    assert await _kwh(hass, current, first) is None
    assert await hass.async_add_executor_job(current.store.day, late, current.scope) == before
    assert await hass.async_add_executor_job(current.finance.history, current.scope, late,
                                             late+timedelta(days=1)) == finance
    assert await _kwh(hass, current, first, current.sources[plug].scope) == 24


async def test_hourly_anomalies_are_not_synthetic_energy():
    # Generic adversarial input; unrelated to the unknown origin of the pilot anomaly.
    rows = [{"start": h*3600, "sum": total, "state": index}
            for h, total, index in ((0, 0, 100), (1, 1, 101), (2, 50001, 50101), (3, 2, 102),
                                     (4, 3, 103), (6, 5, 105), (7, 6, 300), (8, 7, 301))]
    result = statistical_spans(rows, "kWh", 0, 9*HOUR, Decimal(20), 0, check_reset=True)
    assert [(span.start//HOUR, span.value) for span in result] == [(1, 1), (4, 1), (8, 1)]


@pytest.mark.parametrize("event", ["first_current_import", "missed_edit_on_failed_unload"])
async def test_current_recovery_pins_the_original_statistic_signature(setup_ha, monkeypatch, event):
    hass, _ = await setup_ha(recorder=True)
    device, first = await _source(hass, monkeypatch, "fixture_device")
    start = dt_util.as_utc(dt_util.parse_datetime(f"{first}T00:00:00+00:00"))
    registry = er.async_get(hass)
    with monkeypatch.context() as age:
        age.setattr(er, "utcnow", lambda: start-timedelta(days=2))
        record = registry.async_get_or_create("sensor", "fixture", "fixture_grid")
    object.__setattr__(record, "modified_at", record.created_at)
    meter = record.entity_id
    hass.states.async_set(meter, "5000", ENERGY)

    async def statistics(day, rate):
        begin = start+timedelta(days=(day-first).days)
        async_import_statistics(hass, {
            "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
            "statistic_id": meter, "unit_of_measurement": "kWh", "unit_class": "energy",
        }, [{"start": begin+timedelta(hours=h), "sum": rate*h, "state": 1000+rate*h} for h in range(-1, 24)])
        await _flush_recorder(hass)

    if event == "missed_edit_on_failed_unload":
        await statistics(first, 1)
    entry = await _install(hass, {"energy": meter, "equipment": [device]})
    runtime = entry.runtime_data
    if event == "first_current_import":
        assert not runtime.recorder_history.get(str(runtime.epochs["energy"]))
        await statistics(first, 1)
    await hass.async_add_executor_job(runtime.finance.apply, {
        "id": "test-history-rate",
        "contract": {"effective": bounds(first, runtime.store.zone)[0], "regime": "base",
                     "payload": {"supplier": "Barème synthétique", "monthly": "12", "prices": {"base": ".20"}}},
    })

    async def recover(entity, day):
        zone = runtime.store.zone
        await runtime._recover_window(get_instance(hass), runtime.sources[entity], day, zone, False, False,
                                      until=bounds(day, zone)[1])

    persisted_before_publish = []
    import_window = runtime.store.import_window

    def require_signature(epoch, day, window, *args, **kwargs):
        if epoch == runtime.epochs["energy"] and day == first and "statistics" in window:
            saved, _ = runtime.store.recorder_history((epoch,))
            assert saved[str(epoch)]["series"][1] == "kWh"
            assert window.signature == saved[str(epoch)]["series"]
            persisted_before_publish.append(saved[str(epoch)]["series"])
        return import_window(epoch, day, window, *args, **kwargs)

    with monkeypatch.context() as publication:
        publication.setattr(runtime.store, "import_window", require_signature)
        await recover(meter, first)
    assert len(persisted_before_publish) == 1
    old_bill = await hass.async_add_executor_job(runtime.finance.history, runtime.scope, first, first+timedelta(days=1))
    old_day = await hass.async_add_executor_job(runtime.store.day, first, runtime.scope)
    assert Decimal(old_day["total"]["value"]) == 24
    assert old_bill["days"][0]["justified_energy"] is None
    assert old_bill["days"][0]["estimated_energy"] == Fraction(24, 5)
    if event == "missed_edit_on_failed_unload":
        async def refuse(target, platforms):
            assert target is entry and runtime.stopping.is_set() and not runtime.unsub
            with monkeypatch.context() as edit:
                edit.setattr(er, "utcnow", lambda: start+timedelta(hours=12))
                registry.async_update_entity(meter, name="Edited during unload")
            await hass.async_block_till_done()
            return False

        with monkeypatch.context() as unload:
            unload.setattr(hass.config_entries, "async_unload_platforms", refuse)
            assert not await hass.config_entries.async_reload(entry.entry_id)
        assert entry.runtime_data is runtime and not runtime.stopping.is_set()
    async_update_statistics_metadata(hass, meter, new_statistic_id="sensor.detached_history")
    await _flush_recorder(hass)
    later = first+timedelta(days=2)
    await statistics(later, 2)
    await recover(meter, later)
    await recover(device, later)
    assert await _kwh(hass, runtime, later) is None
    assert await _kwh(hass, runtime, later, runtime.sources[device].scope) == 24
    assert await hass.async_add_executor_job(runtime.store.day, first, runtime.scope) == old_day
    assert await hass.async_add_executor_job(runtime.finance.history, runtime.scope,
                                             first, first+timedelta(days=1)) == old_bill


@pytest.mark.parametrize("bounded", [False, True])
async def test_repair_only_selected_equipment_and_closed_interval(setup_ha, monkeypatch, bounded):
    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid")
    plug, _ = await _source(hass, monkeypatch, "new_equipment")
    entry = await _install(hass, {"energy": meter})
    opts = hass.config_entries.options
    flow = (await opts.async_init(entry.entry_id))["flow_id"]
    assert (await opts.async_configure(flow, {"next_step_id": "equipment_only"}))["step_id"] == "equipment_only"
    assert (await opts.async_configure(flow, {"equipment": [plug]}))["type"] == "create_entry"
    await hass.async_block_till_done()
    last = first+timedelta(days=1)
    window = {"history_last_day": str(last)} if bounded else {}
    assert (await _repair(hass, entry, plug, first, history_identity="unknown", history_range="custom",
                          history_start=str(first), **window))["type"] == "create_entry"
    current = await _done(hass, entry)
    scope = current.sources[plug].scope
    assert await _kwh(hass, current, first, scope) == 24
    assert await _kwh(hass, current, last, scope) == 24
    assert await _kwh(hass, current, last+timedelta(days=1), scope) == (None if bounded else 24)
    assert await _kwh(hass, current, first) is None


async def test_power_only_change_does_not_replace_energy_authority(setup_ha, monkeypatch):
    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid", edited=True)
    hp, _ = await _source(hass, monkeypatch, "fixture_peak")
    hc, _ = await _source(hass, monkeypatch, "fixture_off_peak")
    reg = er.async_get(hass)
    powers = [reg.async_get_or_create("sensor", "fixture", name).entity_id for name in ("clamp", "new_watts")]
    for entity in powers:
        hass.states.async_set(entity, "350", POWER)
    entry = await _install(hass, {"energy": meter, "power": powers[0], "regime": "hphc"},
                           tariffs={"hp": hp, "hc": hc})
    assert (await _repair(hass, entry, meter, first))["type"] == "create_entry"
    original = await _done(hass, entry)
    original_epochs = dict(original.epochs)
    original_request = original.history_request
    options = hass.config_entries.options
    flow = (await options.async_init(entry.entry_id))["flow_id"]
    assert (await options.async_configure(flow, {"next_step_id": "meter_only"}))["step_id"] == "meter_only"
    assert (await options.async_configure(flow, {
        "energy": meter, "power": powers[1], "confirm": True,
    }))["type"] == "create_entry"
    current = await _done(hass, entry)
    assert current.sources[powers[1]].kind == "power"
    assert current.epochs["power"] != original_epochs.pop("power")
    assert {role: current.epochs[role] for role in original_epochs} == original_epochs
    assert current.history_request == original_request
    assert await _kwh(hass, current, first) == 23


async def _seed_public(setup_ha, monkeypatch, lab, *, beta4):
    hass, _ = await setup_ha(fixture_dir=lab/"ha", recorder=True)
    meter, first = await _source(hass, monkeypatch, "tic_east", edited=True)
    hp, _ = await _source(hass, monkeypatch, "tic_easf01", edited=True, increment=.5)
    hc, _ = await _source(hass, monkeypatch, "tic_easf02", edited=True, increment=.5)
    entry = await _install(hass, {"energy": meter, "regime": "hphc"}, tariffs={"hp": hp, "hc": hc})
    late = first+timedelta(days=3)
    assert (await _repair(hass, entry, meter, first, history_range="custom",
                          history_start=str(late)))["type"] == "create_entry"
    await _done(hass, entry)
    assert (await _repair(hass, entry, hp, first, history_sources=[hp, hc]))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    assert await _kwh(hass, runtime, first) is None
    assert await _kwh(hass, runtime, late) == 24
    (lab/"case.json").write_text(json.dumps({"id": entry.entry_id, "first": str(first), "late": str(late),
                                            "meter": meter, "epochs": runtime.epochs}))
    await hass.async_stop(force=True)
    if beta4:
        legacy = lab/"ha"/".storage"/"eleconomy"/f"{entry.entry_id}.sqlite"
        (lab/"v10.sha").write_text(sha256(legacy.read_bytes()).hexdigest())


def _package(root, version):
    root.mkdir()
    archive = subprocess.check_output(["git", "-c", f"safe.directory={ROOT}", "archive", version], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(root, filter="data")
    shutil.copyfile(__file__, root/"tests"/Path(__file__).name)


async def _child(root, lab, action):
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short",
        f"tests/{Path(__file__).name}::test_exact_history_upgrade[beta5]", cwd=root,
        env={**os.environ, HANDOFF: action, "ELECONOMY_51A_TEST_LAB": str(lab)}, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), 40)
        assert proc.returncode == 0, output.decode()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def _replace(lab, package, name):
    installed = lab/"ha"/"custom_components"/"eleconomy"
    installed.rename(lab/name)
    shutil.copytree(package, installed, ignore=shutil.ignore_patterns("__pycache__"))


@pytest.mark.parametrize("route", ["beta5", "beta4-beta5", "beta4-beta5-foreign", "beta4"])
async def test_exact_history_upgrade(setup_ha, monkeypatch, tmp_path, route):
    assert {name for _, name in socket.if_nameindex()} == {"lo"}, "Use a dedicated loopback-only namespace"
    if action := os.environ.get(HANDOFF):
        lab = Path(os.environ["ELECONOMY_51A_TEST_LAB"])
        if action.startswith("seed"):
            await _seed_public(setup_ha, monkeypatch, lab, beta4=action == "seed4")
        else:
            from tests.test_nucleus_n4_ha import _approve

            expected = json.loads((lab/"case.json").read_text())
            hass, url = await setup_ha(fixture_dir=lab/"ha", recorder=True)
            entry = hass.config_entries.async_get_entry(expected["id"])
            assert entry.state is ConfigEntryState.SETUP_ERROR
            runtime = await _approve(hass, url, entry)
            await _history_done(hass, runtime)
            assert await _kwh(hass, runtime, date_value(expected["first"])) is None
            reports = runtime.history_status["sources"]
            assert {row["role"] for row in reports.values() if row["identity_proof"] == "administrator"} == {
                "tariff:hp", "tariff:hc",
            }
            await hass.async_stop(force=True)
        return
    lab = tmp_path
    if route != "beta5":
        _package(lab/"beta4", BETA4)
        await _child(lab/"beta4", lab, "seed4")
    if route != "beta4":
        _package(lab/"beta5", BETA5)
        if route == "beta5":
            await _child(lab/"beta5", lab, "seed5")
        else:
            _replace(lab, lab/"beta5"/"custom_components"/"eleconomy", "retired-beta4")
            await _child(lab/"beta5", lab, "transition")
    _replace(lab, ROOT/"custom_components"/"eleconomy", "retired-final")
    expected = json.loads((lab/"case.json").read_text())
    legacy = lab/"ha"/".storage"/"eleconomy"/f"{expected['id']}.sqlite"
    if route == "beta4-beta5-foreign":
        # A foreign v10 with the same entity/series binding must never unlock
        # the previous beta.5 catalogue. Only this disposable fixture is edited.
        with closing(sqlite3.connect(legacy)) as db, db:
            db.execute("UPDATE epochs SET confirmation = ?", ("a"*32,))
    legacy_hash = sha256(legacy.read_bytes()).hexdigest() if legacy.is_file() else None
    if route != "beta4":
        folder = legacy.parent
        current = folder / f"{expected['id']}.nucleus.sqlite"
        assert current.is_file()
        assert not current.with_name(current.name+"-wal").exists()
        with closing(sqlite3.connect(current.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
            assert db.execute("PRAGMA application_id").fetchone() == (0x454C4E33,)
        before = {p.name: sha256(p.read_bytes()).digest() for p in folder.iterdir() if p.is_file()}
        hass, _ = await setup_ha(fixture_dir=lab/"ha", recorder=True)
        entry = hass.config_entries.async_get_entry(expected["id"])
        assert entry.state is ConfigEntryState.SETUP_ERROR
        assert getattr(entry, "runtime_data", None) is None
        await hass.async_stop(force=True)
        assert current.is_file()
        assert all(p.is_file() for p in folder.iterdir())
        assert {p.name: sha256(p.read_bytes()).digest() for p in folder.iterdir()} == before
        if route == "beta4-beta5":
            assert legacy_hash == (lab/"v10.sha").read_text()
        return
    hass, url = await setup_ha(fixture_dir=lab/"ha", recorder=True)
    entry = hass.config_entries.async_get_entry(expected["id"])
    first = date_value(expected["first"])
    from tests.test_nucleus_n4_ha import _approve

    assert entry.state is ConfigEntryState.SETUP_ERROR
    await _approve(hass, url, entry)
    runtime = await _done(hass, entry)
    assert await _kwh(hass, runtime, first) == 23
    assert await _kwh(hass, runtime, date_value(expected["late"])) == 24
    assert sha256(legacy.read_bytes()).hexdigest() == legacy_hash
    assert legacy_hash == (lab/"v10.sha").read_text()
    request = runtime.history_request
    hass, _ = await setup_ha(restart_from=hass, recorder=True)
    current = await _done(hass, hass.config_entries.async_get_entry(expected["id"]))
    assert current.history_request == request and current.epochs == runtime.epochs
    assert await _kwh(hass, current, first) == 23
