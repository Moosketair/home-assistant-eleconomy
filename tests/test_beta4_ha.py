"""Critical beta.4 regressions in isolated Home Assistant and Recorder."""

import asyncio
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("homeassistant")

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    StatisticMeanType, async_import_statistics, get_last_statistics, get_metadata,
)
from homeassistant.components.recorder.tasks import SynchronizeTask
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.eleconomy.engine.model import HOUR, Source, Span, bounds, stamp
from custom_components.eleconomy.ui_api import _context
from tests.test_ha import ENERGY, POWER, init, prepare_initial, setup_ha

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]


async def _install(hass, settings, **kwargs):
    review = await prepare_initial(hass, await init(hass), settings, **kwargs)
    entry = (await hass.config_entries.flow.async_configure(review["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    return entry


async def _history_done(hass, runtime):
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 15)
    expected = ("success", "partial") if hasattr(runtime.store, "application_id") else ("complete",)
    assert runtime.history_status["status"] in expected
    await hass.async_add_executor_job(runtime.store.maintain, runtime.now())


def _nucleus_evidence(store, origin=None, *, include_alternative=False):
    """Observe durable evidence, independently of adapters' cursors."""
    with store.transaction(write=False) as db:
        result = []
        for scope, label, bridge in db.execute("SELECT scope,day,bridge FROM days ORDER BY day,scope,bridge"):
            key = (scope, label, bridge)
            a, _ = store._domain(key)
            read = store._stored if include_alternative else store._published
            _, main, local, _, _ = read(db, key, a)
            result.extend((label, g.series.origin, scope, g.cells)
                          for g in (*main.native, *main.alternative, *local.native, *local.alternative)
                          if origin is None or g.series.origin == origin)
        return result


async def _flush_recorder(hass):
    # A dequeued statistics task may still be writing when Core sees an
    # empty event queue. Queue an explicit test barrier behind the write.
    await hass.async_block_till_done()
    done = hass.loop.create_future()
    get_instance(hass).queue_task(SynchronizeTask(done))
    await asyncio.wait_for(done, 10)


async def _browser_capture(hass, url, proof):
    script = os.environ.get("ELECONOMY_PROOF_BROWSER")
    if not script:
        return
    from aiohttp import ClientSession
    from homeassistant.auth.const import GROUP_ID_ADMIN
    from tests.test_ha import command
    from tests.test_ui import browser_tokens

    admin = await browser_tokens(hass, url, "Synthetic qualification", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        promotion = await command(session, url, admin["access_token"], {"type": "http/config/promote"})
        assert promotion["success"] or promotion.get("error", {}).get("message") == "No pending HTTP config to promote"
    proc = await asyncio.create_subprocess_exec("node", script, stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(json.dumps({
            "url": url, "admin": admin, "language": "fr", "proof": proof,
            "captures": os.environ["ELECONOMY_ONBOARDING_CAPTURES"],
        }).encode()), timeout=20)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    assert proc.returncode == 0, out.decode()


async def _fixture_cards(hass, url, cards, *, create=False):
    from aiohttp import ClientSession
    from homeassistant.auth.const import GROUP_ID_ADMIN
    from tests.test_ha import command
    from tests.test_ui import browser_tokens

    dashboard = {"views": [{"path": "preuve", "title": "Recette synthétique", "cards": cards}]}
    path = "eleconomy-r1-preuve"
    admin = await browser_tokens(hass, url, "Vérification des cartes synthétiques", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        async def send(payload):
            return await command(session, url, admin["access_token"], payload)
        if create:
            promoted = await send({"type": "http/config/promote"})
            assert promoted["success"] or promoted.get("error", {}).get("message") == "No pending HTTP config to promote"
            assert (await send({"type": "lovelace/dashboards/create", "url_path": path,
                                "title": "Recette synthétique", "show_in_sidebar": False, "require_admin": True}))["success"]
            assert (await send({"type": "lovelace/config/save", "url_path": path, "config": dashboard}))["success"]
        loaded = await send({"type": "lovelace/config", "url_path": path})
        assert loaded["success"] and loaded["result"] == dashboard


async def _meter(hass, monkeypatch, change="name", unique_id="cumulative"):
    first = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=92)
    registry = er.async_get(hass)
    with monkeypatch.context() as patch:
        patch.setattr(er, "utcnow", lambda: first - timedelta(days=2))
        record = registry.async_get_or_create("sensor", "fixture", unique_id)
    entity = record.entity_id
    hass.states.async_set(entity, "5000", ENERGY)
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
        "statistic_id": entity, "unit_of_measurement": "kWh", "unit_class": "energy",
    }, [{"start": first + timedelta(hours=h), "sum": h+1, "state": 1000+h+1}
        for h in range(-1, 92*24)])
    recorder = get_instance(hass)
    await _flush_recorder(hass)
    if change == "rename":
        updated = registry.async_update_entity(entity, new_entity_id="sensor.renamed_meter")
        entity = updated.entity_id
        hass.states.async_remove(record.entity_id)
        hass.states.async_set(entity, "5000", ENERGY)
    elif change == "recreate":
        registry.async_remove(entity)
        hass.states.async_remove(entity)
        updated = registry.async_get_or_create(
            "sensor", "fixture", "another_device", suggested_object_id=entity.split(".")[1],
        )
        assert updated.entity_id == entity and updated.id != record.id
        hass.states.async_set(entity, "10", ENERGY)
    else:
        updated = registry.async_update_entity(
            entity, **({"name": "Synthetic household meter"} if change == "name" else {"icon": "mdi:counter"}),
        )
    await _flush_recorder(hass)
    latest = await recorder.async_add_executor_job(get_last_statistics, hass, 1, entity, False, {"sum"})
    assert latest[entity][0]["sum"] == 92 * 24  # the series still exists under the active statistic ID
    assert updated.modified_at > first + timedelta(days=91)
    return entity, first.date()


async def test_cosmetic_change_requires_attestation_for_older_statistics(setup_ha, monkeypatch):
    hass, _ = await setup_ha(recorder=True)
    entity, day = await _meter(hass, monkeypatch)
    entry = await _install(hass, {"energy": entity}, history={"history_range": "all"})
    runtime = entry.runtime_data
    await _history_done(hass, runtime)
    assert runtime.history_status["covered"] == 0
    row = await hass.async_add_executor_job(runtime.store.day, day, "grid_import")
    assert row is None or row["total"] is None
    if "ELECONOMY_PUBLIC_BETA3" not in os.environ:
        assert next(iter(runtime.history_status["sources"].values()))["reason"] == "identity_limit"


async def test_recorder_rename_collision_does_not_authorize_an_existing_other_series(setup_ha, monkeypatch):
    hass, _ = await setup_ha(recorder=True)
    original, day = await _meter(hass, monkeypatch)
    occupied = "sensor.fixture_occupied_statistic"
    instance = get_instance(hass)
    start = dt_util.as_utc(dt_util.parse_datetime(f"{day.isoformat()}T00:00:00+00:00"))
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
        "statistic_id": occupied, "unit_of_measurement": "kWh", "unit_class": "energy",
    }, [{"start": start+timedelta(hours=h), "sum": h*9, "state": 500+h*9} for h in range(24)])
    await _flush_recorder(hass)
    before = await instance.async_add_executor_job(lambda: get_metadata(hass, statistic_ids={original, occupied}))
    assert before[original][0] != before[occupied][0]
    registry = er.async_get(hass)
    registry.async_update_entity(original, new_entity_id=occupied)
    hass.states.async_remove(original)
    hass.states.async_set(occupied, "5000", ENERGY)
    await _flush_recorder(hass)
    after = await instance.async_add_executor_job(lambda: get_metadata(hass, statistic_ids={original, occupied}))
    assert after[occupied][0] == before[occupied][0] and after[original][0] == before[original][0]
    entry = await _install(hass, {"energy": occupied}, history={"history_range": "all"})
    await _history_done(hass, entry.runtime_data)
    assert entry.runtime_data.history_status["covered"] == 0
    assert next(iter(entry.runtime_data.history_status["sources"].values()))["reason"] == "identity_limit"


async def _repair(hass, entry, entity, day, **params):
    options = hass.config_entries.options
    ident = (await options.async_init(entry.entry_id))["flow_id"]
    form = await options.async_configure(ident, {"next_step_id": "history_only"})
    assert form["step_id"] == "history_only"
    return await options.async_configure(ident, {
        "history_range": "all", "history_sources": [entity], "history_identity": "same",
        "history_identity_start": str(day), **params,
    })


@pytest.mark.parametrize("change", ["name", "icon", "rename", "recreate"])
async def test_repair_finished_request_preserves_epoch_and_is_idempotent(setup_ha, monkeypatch, change):
    hass, _ = await setup_ha(recorder=True)
    entity, day = await _meter(hass, monkeypatch, change)
    entry = await _install(hass, {"energy": entity}, history={"history_range": "all"})
    old = entry.runtime_data
    await _history_done(hass, old)
    assert old.history_status["covered"] == 0
    for _ in range(2):
        repaired = await _repair(hass, entry, entity, day)
        if change == "recreate":
            assert repaired.get("errors") == {"base": "invalid_history_repair"}
            assert (entry.options or entry.data)["history_request"] == old.history_request
            return
        assert repaired["type"] == "create_entry", repaired.get("errors")
        await hass.async_block_till_done()
        runtime = entry.runtime_data
        await _history_done(hass, runtime)
        assert runtime.epochs == old.epochs and runtime.store.path == old.store.path
        row = await hass.async_add_executor_job(runtime.store.day, day, "grid_import")
        assert row["total"]["origin"] == "statistics"
        # The previous hour needed for the first delta is outside attestation.
        assert Decimal(row["total"]["value"]) == 23 and row["total"]["coverage"] == 0
        report = next(iter(runtime.history_status["sources"].values()))
        assert report["complete_days"] == 91 and report["partial_days"] == 1
        assert report["identity_proof"] == "administrator"
        assert row["revision"] == 1


async def test_declared_replacement_only_tightens_recorder_fence(setup_ha, monkeypatch):
    hass, _ = await setup_ha(recorder=True)
    entity, day = await _meter(hass, monkeypatch)
    entry = await _install(hass, {"energy": entity})
    repaired = await _repair(hass, entry, entity, day+timedelta(days=7), history_identity="replaced")
    assert repaired["type"] == "create_entry"
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    await _history_done(hass, runtime)
    assert runtime.history_status["covered"] == 0
    assert "continuity" not in runtime.history_request and runtime.history_request["replacement_since"] > 0
    # That source is already more strictly fenced by the register. A recent
    # replacement tightens even that fence; it never becomes a reopening proof.
    recent = dt_util.utcnow().date()-timedelta(days=2)
    repaired = await _repair(hass, entry, entity, recent, history_identity="replaced")
    assert repaired["type"] == "create_entry"
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    await _history_done(hass, runtime)
    row = next(iter(runtime.history_status["sources"].values()))
    assert row["identity_since"] >= runtime.history_request["replacement_since"]


async def test_declared_replacement_fences_both_real_recorder_replays(setup_ha, monkeypatch):
    from custom_components.eleconomy import runtime as runtime_module
    from custom_components.eleconomy import nucleus_recorder

    hass, url = await setup_ha(recorder=True, browser=bool(os.environ.get("ELECONOMY_PROOF_BROWSER")))
    midnight = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    today = midnight.date()
    with monkeypatch.context() as patch:
        patch.setattr(er, "utcnow", lambda: midnight-timedelta(days=10))
        entity = er.async_get(hass).async_get_or_create("sensor", "fixture", "replacement_bound").entity_id
    hass.states.async_set(entity, "5000", ENERGY)
    entry = await _install(hass, {"energy": entity})
    old = entry.runtime_data
    hass.states.async_set(entity, "5000.000000001", ENERGY)
    hass.states.async_set(entity, "5000.000000002", ENERGY)
    await hass.async_block_till_done()
    assert await old.stop()
    old.subscribe()

    def profiles(store, origin):
        return _nucleus_evidence(store, "direct" if origin == "live" else origin,
                                 include_alternative=origin == "statistics")

    direct = await hass.async_add_executor_job(profiles, old.store, "live")
    assert direct and not await hass.async_add_executor_job(profiles, old.store, "statistics")
    # Load the legacy depth before injecting any series: the automatic
    # startup import must not pre-populate days preceding the declaration.
    hass.config_entries.async_update_entry(entry, options={**(entry.options or entry.data), "history_days": 6})
    assert await hass.config_entries.async_reload(entry.entry_id)
    loaded = entry.runtime_data
    assert loaded is not old and loaded.history_days == 6
    await _history_done(hass, loaded)
    assert not await hass.async_add_executor_job(profiles, loaded.store, "statistics")
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
        "statistic_id": entity, "unit_of_measurement": "kWh", "unit_class": "energy",
    }, [{"start": midnight-timedelta(days=8)+timedelta(hours=h), "sum": h, "state": 1000+h}
        for h in range(8*24)])
    await _flush_recorder(hass)
    with monkeypatch.context() as patch:
        patch.setattr(er, "utcnow", lambda: midnight-timedelta(days=9))
        er.async_get(hass).async_update_entity(entity, name="Synthetic replaced meter")
    await _flush_recorder(hass)
    reads = []
    fetch = runtime_module.fetch
    fetch_current = runtime_module.fetch_current

    def probe(ha, source, policy, day, zone, raw, since, tariff=False, **kwargs):
        result = fetch(ha, source, policy, day, zone, raw, since, tariff, **kwargs)
        reads.append((day, since, sum(map(len, result.values()))))
        return result

    def probe_current(ha, source, policy, day, zone, raw, since, until, **kwargs):
        result = fetch_current(ha, source, policy, day, zone, raw, since, until, **kwargs)
        reads.append((day, since, sum(map(len, result.values()))))
        return result

    monkeypatch.setattr(runtime_module, "fetch", probe)
    monkeypatch.setattr(runtime_module, "fetch_current", probe_current)
    monkeypatch.setattr(nucleus_recorder, "fetch", probe)
    replaced = today-timedelta(days=4)
    first_full_day = replaced+timedelta(days=1)
    fence = bounds(first_full_day, old.store.zone)[0]
    from custom_components.eleconomy.sources import recorder_identity_since
    assert 0 < recorder_identity_since(hass, old.sources[entity]) < fence
    for action in ("replaced", "unknown"):
        reads.clear()
        reply = await _repair(hass, entry, entity, replaced, history_identity=action)
        assert reply["type"] == "create_entry", reply.get("errors")
        await hass.async_block_till_done()
        runtime = entry.runtime_data
        assert runtime.epochs == old.epochs
        await _history_done(hass, runtime)
        # A targeted repair no longer reloads the integration. Exercise the
        # current-day path explicitly after the historical replay.
        assert reads and all(day < today for day, _, _ in reads)
        await runtime._recover_window(get_instance(hass), runtime.sources[entity], today,
                                      runtime.store.zone, False, True, until=runtime.now())
        assert reads[-1][0] == today
        async with runtime.recorder_replay_lock:
            kept = await hass.async_add_executor_job(profiles, runtime.store, "statistics")
            assert kept and min(date.fromisoformat(row[0]) for row in kept) == first_full_day, (
                reads, runtime.history_status)
            assert reads and all(since >= fence for _, since, _ in reads)
            assert any(n > 0 for _, _, n in reads)
            assert await hass.async_add_executor_job(profiles, runtime.store, "live") == direct
            reported = next(iter(runtime.history_status["sources"].values()))
            assert reported["identity_since"] == fence and reported["identity_proof"] == "declared_replacement"
    await _browser_capture(hass, url, "replacement-fence")


async def test_superseded_continuity_cannot_resume_after_restart(setup_ha, monkeypatch):
    from custom_components.eleconomy import nucleus_recorder
    from custom_components.eleconomy.nucleus.imports import Imports
    from custom_components.eleconomy.runtime import Runtime

    hass, _ = await setup_ha(recorder=True)
    entity, day = await _meter(hass, monkeypatch)
    entry = await _install(hass, {"energy": entity})
    runtime = entry.runtime_data
    hass.states.async_set(entity, "5000.000000001", ENERGY)
    hass.states.async_set(entity, "5000.000000002", ENERGY)
    await hass.async_block_till_done()
    assert await runtime.stop()  # Flush the direct samples before changing the request.
    runtime.subscribe()

    def snapshot(store):
        return _nucleus_evidence(store, include_alternative=True)

    direct = [row for row in await hass.async_add_executor_job(snapshot, runtime.store) if row[1] == "direct"]
    assert direct
    first = asyncio.Event()
    commit = Runtime.commit_history

    async def pause_after_first_batch(self, operation, *args):
        result = await commit(self, operation, *args)
        if getattr(getattr(operation, "func", operation), "__func__", None) is Imports.publish and not first.is_set():
            first.set()
            raise asyncio.CancelledError
        return result

    monkeypatch.setattr(Runtime, "commit_history", pause_after_first_batch)
    assert (await _repair(hass, entry, entity, day))["type"] == "create_entry"
    await asyncio.wait_for(first.wait(), 10)
    await hass.async_block_till_done()
    old = entry.runtime_data
    await asyncio.wait_for(asyncio.shield(old.history_task), 10)
    previous_request = deepcopy(old.history_request)
    previous_id = previous_request["id"]
    progress = await hass.async_add_executor_job(Imports(old.store).status, previous_id)
    assert progress["status"] == "interrupted" and progress["cursor"] == 1
    assert old.history_request["continuity"]
    profiles = await hass.async_add_executor_job(snapshot, old.store)
    assert [row for row in profiles if row[1] == "direct"] == direct
    assert len([row for row in profiles if row[1] == "statistics"]) == 1

    replacement = day+timedelta(days=12)
    original_options = deepcopy(dict(entry.options))
    inventory = nucleus_recorder._series

    def zone_after_inventory(*args):
        rows = inventory(*args)
        asyncio.run_coroutine_threadsafe(hass.config.async_update(time_zone="Pacific/Auckland"), hass.loop).result(4)
        return rows

    with monkeypatch.context() as patch:
        patch.setattr(nucleus_recorder, "_series", zone_after_inventory)
        refused = await _repair(hass, entry, entity, replacement, history_identity="replaced")
        assert refused["reason"] == "configuration_changed"
    assert dict(entry.options) == original_options
    assert await hass.async_add_executor_job(Imports(old.store).status, previous_id) == progress
    assert await hass.async_add_executor_job(snapshot, old.store) == profiles
    await hass.config.async_update(time_zone="UTC")
    assert (await _repair(hass, entry, entity, replacement, history_identity="replaced"))["type"] == "create_entry"
    assert entry.runtime_data is old
    new_request = entry.options["history_request"]
    assert new_request["id"] != previous_id and "continuity" not in new_request
    await _history_done(hass, old)
    assert (await hass.async_add_executor_job(Imports(old.store).status, previous_id)) == {
        **progress, "status": "cancelled",
    }
    assert await hass.async_add_executor_job(snapshot, old.store) == profiles

    new_hass, _ = await setup_ha(restart_from=hass, recorder=True)
    current = new_hass.config_entries.async_get_entry(entry.entry_id).runtime_data
    assert current.epochs == old.epochs
    await _history_done(new_hass, current)
    assert current.history_status["id"] == new_request["id"]
    assert current.history_status["covered"] == 0
    finished = await new_hass.async_add_executor_job(Imports(current.store).status, new_request["id"])
    await nucleus_recorder.replay(current, previous_request)  # A delayed launch must not replace the new cursor.
    assert await new_hass.async_add_executor_job(Imports(current.store).status, new_request["id"]) == finished
    assert await new_hass.async_add_executor_job(snapshot, current.store) == profiles


async def test_beta3_tariff_becomes_unavailable_without_a_new_report(setup_ha):
    if "ELECONOMY_PUBLIC_BETA3" not in os.environ:
        pytest.skip("Set ELECONOMY_PUBLIC_BETA3 to the unmodified public integration directory")
    hass, _ = await setup_ha()
    record = er.async_get(hass).async_get_or_create("sensor", "fixture", "period")
    hass.states.async_set("sensor.fixture_meter", "100", ENERGY)
    hass.states.async_set(record.entity_id, "HEURE PLEINE")
    entry = await _install(hass, {"energy": "sensor.fixture_meter", "regime": "hphc"}, tariffs={
        "period": record.entity_id, "offpeak_method": "auto",
        "state_hp": "HEURE PLEINE", "state_hc": "HEURE CREUSE",
    })
    runtime = entry.runtime_data
    hass.states.async_set(record.entity_id, "HEURE PLEINE")
    await hass.async_block_till_done()
    state = hass.states.get(record.entity_id)
    now = stamp(state.last_reported)
    assert runtime.active_period(now) == "hp"
    assert runtime.active_period(now + HOUR // 2) is None
    assert next(src for src in _context(runtime, now + HOUR // 2)["sources"]
                if src["role"] == "period")["status"] == "unavailable"


async def test_live_hphc_persistence_transition_and_power_gap(setup_ha, monkeypatch):
    hass, url = await setup_ha(browser=bool(os.environ.get("ELECONOMY_PROOF_BROWSER")))
    record = er.async_get(hass).async_get_or_create("sensor", "fixture", "period")
    meter, power, period = "sensor.fixture_meter", "sensor.fixture_power", record.entity_id
    hass.states.async_set(meter, "100", ENERGY)
    hass.states.async_set(power, "1200", POWER)
    hass.states.async_set(period, "unknown")
    entry = await _install(hass, {"energy": meter, "power": power, "regime": "hphc"}, tariffs={
        "period": period, "offpeak_method": "auto",
        "state_hp": "HEURE PLEINE", "state_hc": "HEURE CREUSE",
    })
    runtime = entry.runtime_data
    start = runtime.now()
    clock = [start]
    monkeypatch.setattr(runtime, "now", lambda: clock[0])

    async def report(state, elapsed=0, attrs=None):
        clock[0] = start + elapsed
        hass.states.async_set(period, state, attrs, timestamp=clock[0]/1_000_000)
        await hass.async_block_till_done()

    await report("HEURE PLEINE")
    hass.states.async_set(power, "1200", POWER, timestamp=start/1_000_000)
    await hass.async_block_till_done()
    assert runtime.active_power() is not None
    assert runtime.active_period(start) == "hp"
    assert runtime.active_period(start + 16 * HOUR) == "hp"
    assert runtime.active_period(start + 18 * HOUR) is None
    assert runtime.period_status(runtime.sources[period], start + HOUR)["period_status"] == "persistent"
    clock[0] += HOUR
    await _browser_capture(hass, url, "persistent")
    assert runtime.active_power() is None
    await report("HEURE CREUSE", 16 * HOUR)
    assert runtime.active_period(clock[0]) == "hc"
    assert runtime.active_period(clock[0] + 8 * HOUR) == "hc"
    await report("HEURE PLEINE", 24 * HOUR)
    assert runtime.active_period(clock[0]) == "hp"
    for i, (state, reason, attrs) in enumerate((
        ("unavailable", "unavailable", None), ("unknown", "unknown", None),
        ("other", "unmapped", None), ("HEURE CREUSE", "awaiting_report", {"restored": True}),
        ("HEURE CREUSE", "reported", {}),
    ), 25):
        await report(state, i * HOUR, attrs)
        assert runtime.period_status(runtime.sources[period], clock[0])["period_status"] == reason
    er.async_get(hass).async_remove(period)
    await hass.async_block_till_done()
    assert runtime.active_period(clock[0]) is None


async def test_tempo_reports_do_not_cross_06_or_22_or_a_core_restart(setup_ha, monkeypatch):
    from custom_components.eleconomy.runtime import Runtime

    def at(hour, minute=0):
        return stamp(dt_util.parse_datetime(f"2026-12-06T{hour:02}:{minute:02}:00+01:00"))

    clock = [at(5, 50)]
    monkeypatch.setattr(Runtime, "now", staticmethod(lambda: clock[0]))
    hass, _ = await setup_ha(zone="Europe/Paris")
    meter = "sensor.fixture_meter"
    period = er.async_get(hass).async_get_or_create("sensor", "fixture", "tempo_period").entity_id
    hass.states.async_set(meter, "100", ENERGY)
    hass.states.async_set(period, "unknown", timestamp=clock[0]/1_000_000)
    entry = await _install(hass, {"energy": meter, "regime": "tempo"}, tariffs={
        "period": period, "state_blue_hp": "BLEU JOUR", "state_blue_hc": "BLEU NUIT",
    })
    runtime = entry.runtime_data
    hass.states.async_set(period, "BLEU NUIT", timestamp=clock[0]/1_000_000)
    await hass.async_block_till_done()
    assert runtime.active_period(at(5, 59)) == "blue_hc" and runtime.active_period(at(6)) is None
    clock[0] = at(6)
    hass, _ = await setup_ha(restart_from=hass, zone="Europe/Paris")
    runtime = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
    hass.states.async_set(period, "BLEU JOUR", {"restored": True}, timestamp=clock[0]/1_000_000)
    await hass.async_block_till_done()
    assert runtime.active_period(clock[0]) is None
    clock[0] = at(6, 1)
    hass.states.async_set(period, "BLEU JOUR", timestamp=clock[0]/1_000_000)
    await hass.async_block_till_done()
    assert runtime.active_period(clock[0]) == "blue_hp"
    assert runtime.active_period(at(21, 59)) == "blue_hp" and runtime.active_period(at(22)) is None
    clock[0] = at(22)
    hass.states.async_set(period, "BLEU NUIT", timestamp=clock[0]/1_000_000)
    await hass.async_block_till_done()
    assert runtime.active_period(clock[0]) == "blue_hc"


async def test_active_tariff_reports_provenance_without_treating_calendar_as_meter(setup_ha, monkeypatch):
    from custom_components.eleconomy.runtime import Runtime
    from custom_components.eleconomy.ui_api import _live

    start = stamp(dt_util.parse_datetime("2026-12-06T14:00:00+01:00"))
    clock = [start]
    monkeypatch.setattr(Runtime, "now", staticmethod(lambda: clock[0]))
    hass, url = await setup_ha(zone="Europe/Paris", browser=bool(os.environ.get("ELECONOMY_PROOF_BROWSER")))
    meter = "sensor.r1_meter"
    period = er.async_get(hass).async_get_or_create("sensor", "fixture", "r1_period").entity_id
    hass.states.async_set(meter, "100", ENERGY)
    hass.states.async_set(period, "unknown", timestamp=start/1_000_000)
    entry = await _install(hass, {"energy": meter, "regime": "hphc"}, tariffs={
        "period": period, "state_hp": "HEURE PLEINE", "state_hc": "HEURE CREUSE",
    }, prices={"effective": "2026-01-01", "supplier": "Contrat synthétique", "confirm_ttc": True,
               "eur_hp": "0.24", "eur_hc": "0.15", "monthly_subscription": "12",
               "hc": [{"start": "22:00", "end": "06:00"}]})
    runtime = entry.runtime_data

    async def terms():
        return await hass.async_add_executor_job(_live, runtime, clock[0], None, runtime.active_period_status(clock[0]))

    assert (await terms())["category_origin"] == "manual_schedule"
    if os.environ.get("ELECONOMY_PROOF_BROWSER"):
        await _fixture_cards(hass, url, [{"type": "custom:eleconomy-card", "preset": "tariff"}], create=True)
    hass.states.async_set(period, "HEURE CREUSE", timestamp=clock[0]/1_000_000)
    await hass.async_block_till_done()
    value = await terms()
    assert (value["category"], value["category_origin"], value["period_status"]) == ("hc", "sensor", "reported")
    assert value["category_conflict"]
    await _browser_capture(hass, url, "tariff-reported")
    clock[0] += HOUR
    value = await terms()
    assert value["period_status"] == "persistent" and value["category_conflict"] and value["category"] is None
    hass.states.async_set(period, "unavailable", timestamp=clock[0]/1_000_000)
    await hass.async_block_till_done()
    value = await terms()
    assert (value["category"], value["category_origin"], value["period_status"]) == ("hp", "manual_schedule", "unavailable")
    await _browser_capture(hass, url, "tariff-calendar")


async def test_eleven_instalments_and_equipment_name_do_not_reload_or_change_sources(setup_ha):
    from custom_components.eleconomy.engine.forecast import settlement

    hass, url = await setup_ha(browser=bool(os.environ.get("ELECONOMY_PROOF_BROWSER")))
    meter, device = "sensor.fixture_meter", "sensor.fixture_device"
    hass.states.async_set(meter, "100", ENERGY)
    hass.states.async_set(device, "10", {**ENERGY, "friendly_name": "Synthetic device"})
    entry = await _install(hass, {"energy": meter, "equipment": [device]}, prices={
        "effective": "2025-01-01", "supplier": "Fixture", "confirm_ttc": True, "eur_base": "0,135828",
        "cycle_start": "2026-03-01", "cycle_end": "2027-02-28",
    })
    runtime = entry.runtime_data
    sources, epochs = entry.data["sources"], dict(runtime.epochs)
    assert runtime.finance_plan["end"] == "2027-03-01"  # initial entry end is inclusive in the form
    opts = hass.config_entries.options
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(ident, {"next_step_id": "payments_only"})
    assert (await opts.async_configure(ident, {"schedule_settings": {"monthly": "150"}}))["type"] == "create_entry"
    assert runtime.finance_plan["start"] == "2026-03-01" and runtime.finance_plan["end"] == "2027-03-01"
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(ident, {"next_step_id": "payments_only"})
    assert (await opts.async_configure(ident, {"billing_period": {"clear_billing": True},
                                             "schedule_settings": {"monthly": "150", "schedule": {
        "first": "2026-03-05", "day": 5, "count": 11, "amount": "150", "balance_date": "2027-02-05",
    }}}))["type"] == "create_entry"
    assert runtime is entry.runtime_data and runtime.epochs == epochs
    plan = runtime.finance_plan
    assert plan["scheduled_fixed_total"] == "1650" and "start" not in plan
    assert len(plan["payments"]) == 11 and plan["payments"][-1]["date"] == "2027-01-05"
    assert all(p["status"] == "planned" and p["amount"] == "150" for p in plan["payments"])
    result = settlement(None, plan, date(2026, 12, 6))
    assert result["future_planned"] == 150 and result["confirmed_paid"] is None
    assert result["presumed_paid"] == 1500 and not result["unresolved_past"]
    assert result["settlement"] is None and result["cycle_not_linked"]
    await _browser_capture(hass, url, "payments")
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(ident, {"next_step_id": "equipment_names"})
    assert (await opts.async_configure(ident, {"aliases": [{"entity": device, "name": "Atelier"}]}))[
        "type"] == "create_entry"
    assert entry.runtime_data is runtime and runtime.epochs == epochs and entry.options["sources"] == sources
    assert next(src for src in _context(runtime, runtime.now())["sources"] if src["entity"] == device)["name"] == "Atelier"


async def test_new_billing_period_requires_payment_plan_confirmation_and_retains_records():
    from custom_components.eleconomy.engine.forecast import settlement
    from custom_components.eleconomy.finance_selectors import payment_changes, to_legacy_form
    from custom_components.eleconomy.finance_flow import payment_plan_field

    today = date(2026, 1, 1)
    original = payment_changes({
        "billing_start": "2026-03-01", "billing_last_day": "2027-02-28", "confirm_billing_link": True,
        "schedule": {"first": "2026-03-05", "day": 5, "count": 11, "amount": "150"},
    }, {}, today)
    assert settlement(Fraction(1800), original["finance_plan"], today)["settlement"] == 150
    replacement = {"first": "2027-03-05", "day": 5, "count": 11, "amount": "150"}
    rescheduled = payment_changes({"schedule": replacement}, original, today)
    assert rescheduled["finance_plan"]["start"] == original["finance_plan"]["start"]
    result = settlement(Fraction(1800), rescheduled["finance_plan"], today)
    assert result["cycle_not_linked"] and result["settlement"] is None and result["replacement"] is None
    acknowledged = payment_changes({
        "schedule": {"first": "2026-03-05", "day": 5.0, "count": 11.0, "amount": "150"},
        "payments": [{"date": "2026-03-05", "status": "paid", "amount": "150"}],
    }, original, date(2026, 3, 5))
    result = settlement(Fraction(1800), acknowledged["finance_plan"], date(2026, 3, 5))
    assert result["paid"] == 150 and result["settlement"] == 150 and not result.get("cycle_not_linked")
    changed = payment_changes({"billing_start": "2027-03-01", "billing_last_day": "2028-02-29"}, original, today)
    assert changed["finance_plan"]["payments"] == original["finance_plan"]["payments"]
    result = settlement(Fraction(1800), changed["finance_plan"], today)
    assert result["cycle_not_linked"] and result["settlement"] is None and result["replacement"] is None
    assert result["future_planned"] == 1650
    confirmed = payment_changes({"confirm_billing_link": True}, changed, today)
    assert settlement(Fraction(1800), confirmed["finance_plan"], today)["settlement"] == 150
    legacy = {"finance_plan_form": {"payment_plan": json.dumps({
        "start": "2026-03-01", "end": "2027-03-01", "payments": [{"date": "2026-03-05", "status": "planned"}],
    })}}
    for edit in (
        payment_changes({"billing_start": "2027-03-01", "billing_last_day": "2028-02-29"}, legacy, today),
        {"finance_plan_form": to_legacy_form({"payment_plan": {
            "start": "2027-03-01", "end": "2028-03-01", "payments": [{"date": "2026-03-05", "status": "planned"}],
        }}, legacy)},
    ):
        from custom_components.eleconomy.engine.forecast import plan_settings
        plan = plan_settings(payment_plan_field(edit["finance_plan_form"]["payment_plan"]))
        assert settlement(Fraction(1800), plan, today)["cycle_not_linked"]


async def test_large_payment_plan_can_be_reopened_after_native_save(setup_ha):
    hass, _ = await setup_ha()
    meter = "sensor.fixture_meter"
    hass.states.async_set(meter, "100", ENERGY)
    entry = await _install(hass, {"energy": meter})
    opts = hass.config_entries.options
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(ident, {"next_step_id": "payments_only"})
    first = date(2026, 3, 5)
    rows = [{"date": str(first+timedelta(days=i)), "status": "planned", "keep": False, "amount": "999999.12345678"}
            for i in range(320)]
    assert (await opts.async_configure(ident, {
        "schedule_settings": {"schedule": {"first": str(first), "day": 5, "count": 1, "amount": "150"}},
        "payment_exceptions": {"payments": rows},
    }))["type"] == "create_entry"
    assert len(entry.options["finance_plan_form"]["payment_plan"]) > 24_000
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    reopened = await opts.async_configure(ident, {"next_step_id": "payments_only"})
    assert reopened["step_id"] == "payments_only"
    group = reopened["data_schema"].schema["payment_exceptions"]
    marker = next(key for key in group.schema.schema if key.schema == "payments")
    assert marker.description["suggested_value"] == rows


async def test_statistics_rejected_by_storage_are_not_counted_as_retained(tmp_path):
    from custom_components.eleconomy.nucleus.imports import Imports
    from tests.nucleus_fixture import configure, store_at

    store = store_at(tmp_path/"history.sqlite", "UTC")
    store.initialize()
    day = date(2026, 6, 5)
    start, end = bounds(day, store.zone)
    source = Source("energy", "sensor.fixture_meter", "registered-meter", "energy", "grid_import")
    epoch = configure(store, [source], start)["energy"]
    store.close(end, era=0)
    full = [Span(at, at+HOUR, Decimal(1), "recorder_unverified") for at in range(start, end, HOUR)]
    jobs = Imports(store)
    for label, inputs in (("initial", full), ("replay", full[:-1])):
        jobs.start(label, {"kind": "recorder"}, era=0)
        jobs.plan(label, [(day, "grid", "energy")], era=0)
        changes = store.recorder_changes(epoch, day, {"statistics": inputs})
        jobs.publish(label, 0, [(changes, "ok")], store.ticket(changes))
        jobs.verify(label, era=0)
        stats = jobs.status(label)["report_by_source"]["energy"]
        assert stats["complete_days"] == 1
        assert stats["written_days" if label == "initial" else "unchanged_days"] == 1
    assert store.day(day, "grid_import")["total"]["value"] == "24"


async def test_exact_package_replacement_then_repair(setup_ha, monkeypatch):
    """Run separate Core processes: public package, replacement, cold restore."""
    phase = os.environ.get("ELECONOMY_UPGRADE_PHASE")
    if phase not in ("before", "after", "restore"):
        pytest.skip("Run the documented two-process package qualification")
    directory = Path(os.environ["ELECONOMY_UPGRADE_LAB"])
    fixture = directory / ("restored-ha" if phase == "restore" else "ha")
    hass, url = await setup_ha(recorder=True, browser=True, fixture_dir=fixture)
    cards = [{"type": "custom:eleconomy-card", "preset": "history", "title": "Historique synthétique",
              "unit": "kWh", "period": "week", "third_party_extension": {"marker": "retained"}}]
    if phase == "before":
        from homeassistant.loader import async_get_integration

        assert str((await async_get_integration(hass, "eleconomy")).version) == "0.1.0-beta.3"
        entity, day = await _meter(hass, monkeypatch, change="rename")
        device, _ = await _meter(hass, monkeypatch, unique_id="synthetic_device")
        entry = await _install(hass, {"energy": entity, "equipment": [device]}, prices={
            "effective": str(day), "supplier": "Fixture", "confirm_ttc": True,
            "eur_base": "0.135828", "subscription_amount": "12", "supplier_monthly": "123",
        }, history={"history_range": "all"})
        runtime = entry.runtime_data
        await _history_done(hass, runtime)
        assert runtime.history_status["covered"] == 0
        await _fixture_cards(hass, url, cards, create=True)
        await _browser_capture(hass, url, "before")
        hass.states.async_set(entity, "5001", ENERGY)
        hass.states.async_set(entity, "5001.000000001", ENERGY)
        await hass.async_block_till_done()
        assert await runtime.stop()  # flush the real writer before copying the package
        def proof():
            with runtime.store.transaction(write=False) as db:
                return {"schema": db.execute("PRAGMA user_version").fetchone()[0],
                        "profiles": db.execute("SELECT * FROM profiles WHERE origin='live'").fetchall(),
                        "contracts": db.execute("SELECT * FROM contract_revisions").fetchall()}
        observed = await hass.async_add_executor_job(proof)
        assert observed["profiles"] and observed["contracts"]
        (directory / "baseline.json").write_text(json.dumps({
            "entry": entry.entry_id, "entity": entity, "device": device, "day": str(day), "epochs": runtime.epochs,
            "data": entry.data.copy(), "options": entry.options.copy(), "database": observed,
        }))
        return

    baseline = json.loads((directory / "baseline.json").read_text())
    entry, = hass.config_entries.async_entries("eleconomy")
    runtime = entry.runtime_data
    await _history_done(hass, runtime)
    assert entry.entry_id == baseline["entry"] and entry.data == baseline["data"] and runtime.epochs == baseline["epochs"]
    assert runtime.history_status["covered"] == 0  # beta.3 cursor is still valid, no destructive retry
    await _fixture_cards(hass, url, cards)

    def verify():
        with runtime.store.transaction(write=False) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == baseline["database"]["schema"] == 10
            assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
            for table, clause, key in (("profiles", " WHERE origin='live'", "profiles"),
                                       ("contract_revisions", "", "contracts")):
                assert all(tuple(row) in db.execute(f"SELECT * FROM {table}{clause}").fetchall()
                           for row in baseline["database"][key])

    if phase == "restore":
        from homeassistant.loader import async_get_integration

        assert str((await async_get_integration(hass, "eleconomy")).version) == "0.1.0-beta.3"
        assert entry.options == baseline["options"] and runtime.finance_plan["monthly"] == "123"
        await hass.async_add_executor_job(verify)
        def direct():
            with runtime.store.transaction(write=False) as db:
                return db.execute("SELECT payload FROM profiles WHERE origin='live' AND grain='day'").fetchall()
        previous = await hass.async_add_executor_job(direct)
        entity = baseline["entity"]
        hass.states.async_set(entity, "5001.000000001", ENERGY)
        await hass.async_block_till_done()
        hass.states.async_set(entity, "5001.000000002", ENERGY)
        await hass.async_block_till_done()
        assert await runtime.stop()
        assert previous and previous != await hass.async_add_executor_job(direct)
        return

    if os.environ.get("ELECONOMY_PROOF_BROWSER"):
        await _browser_capture(hass, url, "repair-form")
    assert (await _repair(hass, entry, baseline["entity"], baseline["day"],
                          history_sources=[baseline["entity"], baseline["device"]]))["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.runtime_data.epochs == baseline["epochs"]
    runtime = entry.runtime_data
    await _history_done(hass, runtime)
    day = date.fromisoformat(baseline["day"]) + timedelta(days=1)
    row = await hass.async_add_executor_job(runtime.store.day, day, "grid_import")
    assert Decimal(row["total"]["value"]) == 24 and row["total"]["origin"] == "statistics"
    history = await hass.async_add_executor_job(runtime.finance.history, "grid_import", day, day+timedelta(days=1))
    assert history["days"][0]["energy"] == Fraction("3.259872")
    assert history["days"][0]["total"] is None
    device = runtime.sources[baseline["device"]].scope
    eq = await hass.async_add_executor_job(runtime.store.day, day, device)
    assert Decimal(eq["total"]["value"]) == 24
    await _browser_capture(hass, url, "after")
    await hass.async_add_executor_job(verify)
    options = hass.config_entries.options
    ident = (await options.async_init(entry.entry_id))["flow_id"]
    await options.async_configure(ident, {"next_step_id": "payments_only"})
    assert (await options.async_configure(ident, {
        "billing_period": {"billing_start": "2026-03-01", "billing_last_day": "2027-02-28",
                           "confirm_billing_link": True},
        "schedule_settings": {"schedule": {"first": "2026-03-05", "day": 5, "count": 11, "amount": "150"}},
    }))["type"] == "create_entry"
    assert entry.runtime_data.finance_plan["billing_binding"]["dates"][-1] == "2027-01-05"
