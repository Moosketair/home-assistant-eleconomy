"""Reproduce the three failures of the first targeted counter-audit."""

import asyncio
from datetime import timedelta
from decimal import Decimal
import sqlite3
from unittest.mock import patch

import pytest

from custom_components.eleconomy import recorder_port
from custom_components.eleconomy.engine.model import HOUR, Policy, Reading, bounds, day_at, instant
from custom_components.eleconomy.nucleus.store import Stale
from tests.test_collection_p1 import DAY_HOURS, UTC, recorder_cut  # noqa: F401
from tests.test_collection_recovery import DAY, METER, configured, open_store
from tests.test_ha import ENERGY, complete, init, setup_ha  # noqa: F401

pytestmark = pytest.mark.ha


def test_next_day_first_cut_keeps_veto_seen_before_purge(recorder_cut, tmp_path):
    a = DAY_HOURS
    raw_reset = instant(a + HOUR//12).isoformat()
    hass = recorder_cut(raw=[
        (a-HOUR//3, 20, raw_reset), (a, 0), (a+HOUR//6, 1, raw_reset),
        (a+HOUR//3, 20, raw_reset), (a+HOUR//2, 21, raw_reset),
    ])
    from homeassistant.helpers.recorder import DATA_INSTANCE
    recorder = hass.data[DATA_INSTANCE]
    path = tmp_path/"entry.nucleus.sqlite"
    store, epochs = configured(path, METER)
    epoch = epochs["energy"]

    def replay(store, d):
        window = recorder_port.fetch(hass, METER, Policy(max_kw=Decimal(150)), d, UTC, True, 0,
                                     counter_boundary=store.recorder_boundary(epoch))
        store.import_day(epoch, d, "recorder", window.get("recorder", ()), physical_cut=window.physical_cut)

    replay(store, DAY)
    store.finish_collection()
    with recorder.engine.begin() as db:
        db.exec_driver_sql("DELETE FROM states WHERE last_updated_ts<?", (a/1_000_000,))
    store = open_store(path)
    store.begin_collection((METER,))
    store.configure((METER,), a, {}, None, {}, {}, {})
    following = DAY + timedelta(days=1)
    replay(store, following)
    view = store.read("grid", following).view
    assert (view.kwh, view.support) == (1, ((a+HOUR//3, a+HOUR//2),))
    store.finish_collection()


def test_recorder_commit_refuses_a_proposal_with_an_obsolete_frontier(recorder_cut, tmp_path):
    a = DAY_HOURS
    hass = recorder_cut(raw=[(0, 10), (HOUR, 11), (a, 11), (a+HOUR, 12)])
    store, epochs = configured(tmp_path/"entry.nucleus.sqlite", METER)
    epoch = epochs["energy"]
    tomorrow = DAY + timedelta(days=1)
    policy = Policy(energy_gap=HOUR)
    old = recorder_port.fetch(hass, METER, policy, tomorrow, UTC, True, 0)
    witness = recorder_port.fetch(hass, METER, policy, DAY, UTC, True, 0)
    store.import_day(epoch, DAY, "recorder", witness["recorder"], physical_cut=witness.physical_cut)
    with pytest.raises(Stale, match="frontier"):
        store.import_day(epoch, tomorrow, "recorder", old["recorder"], physical_cut=old.physical_cut)
    assert store.recorder_boundary(epoch).day == DAY
    assert store.read("grid", tomorrow).view.kwh is None
    after = recorder_port.fetch(hass, METER, policy, tomorrow, UTC, True, 0,
                                counter_boundary=store.recorder_boundary(epoch))
    store.import_day(epoch, tomorrow, "recorder", after["recorder"], physical_cut=after.physical_cut)
    assert store.read("grid", tomorrow).view.kwh == 1
    store.finish_collection()


@pytest.mark.asyncio
async def test_future_marker_saturation_does_not_stop_unrelated_writer_or_core(setup_ha):
    from homeassistant.helpers import entity_registry as er

    hass, _ = await setup_ha()
    registry = er.async_get(hass)
    noisy, other = (registry.async_get_or_create("sensor", "fixture", s, suggested_object_id=s).entity_id
                    for s in ("noisy", "separate"))
    for entity in (noisy, other):
        hass.states.async_set(entity, "20", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": noisy, "equipment": [other]}, advanced={"history_days": 0})
    runtime = entry.runtime_data
    day = day_at(runtime.now(), runtime.store.zone)
    start = bounds(day, runtime.store.zone)[0] + HOUR
    for step in range(257):
        at = start + step*1_000_000
        runtime._enqueue(noisy, Reading(at, Decimal(20), instant(at+24*HOUR).isoformat()))
    runtime._enqueue(other, Reading(start, Decimal(1)))
    runtime._enqueue(other, Reading(start+600*1_000_000, Decimal(2)))
    scope = runtime.sources[other].scope
    # Calling unload also tests that the writer drains its queue without
    # replaying the overflowing batch indefinitely.
    async with asyncio.timeout(5):
        assert await hass.config_entries.async_unload(entry.entry_id)
    reopened = open_store_for_entry(runtime)
    assert reopened.read(scope, day).view.kwh == 1
    with pytest.raises(Stale):
        reopened.read("grid", day)
    assert reopened.barrier.review == {"grid": "marker_capacity"}


def open_store_for_entry(runtime):
    store_type = type(runtime.store)
    store = store_type(runtime.store.path, entry_id=runtime.entry.entry_id, zone=runtime.store.zone.key,
                       mode="local", policy=runtime.store.policy, thresholds=runtime.store.thresholds)
    store.initialize()
    return store


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupted", [False, True])
async def test_two_save_equipment_replacement_requires_physical_authority(setup_ha, interrupted):
    from homeassistant.helpers import entity_registry as er

    hass, _ = await setup_ha()
    registry = er.async_get(hass)
    main, old, alias, other = (
        registry.async_get_or_create("sensor", "fixture", s, suggested_object_id=s).entity_id
        for s in ("main", "equipment_a", "equipment_b", "third_counter"))
    for entity in (main, old, alias, other):
        hass.states.async_set(entity, "20", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": main, "equipment": [old]}, advanced={"history_days": 0})
    first = entry.runtime_data
    a_scope = first.sources[old].scope
    e = first.epochs[first.sources[old].role]
    day = day_at(first.now(), first.store.zone)
    a = bounds(day, first.store.zone)[0]
    await hass.async_add_executor_job(first.store.ingest, [
        (e, Reading(a, Decimal(19))), (e, Reading(a+HOUR//4, Decimal(20))),
    ])
    if interrupted:
        with patch.object(first.store, "finalize_unloaded", side_effect=lambda: (
            first.store.abandon_collection() or False)):
            assert await hass.config_entries.async_unload(entry.entry_id)

    async def choose(equipment):
        await complete(hass, await hass.config_entries.options.async_init(entry.entry_id),
                       {"energy": main, "equipment": equipment, "comparisons": [other]},
                       advanced={"history_days": 0}, options=True)
        if entry.state.value == "not_loaded":
            assert await hass.config_entries.async_setup(entry.entry_id)
        return entry.runtime_data

    await choose([old, alias])
    current = await choose([alias])
    b = current.sources[alias]
    reference = current.sources[other]
    tomorrow = day + timedelta(days=1)
    at = bounds(tomorrow, current.store.zone)[0]
    await hass.async_add_executor_job(current.store.ingest, [
        (current.epochs[b.role], Reading(at, Decimal(1))),
        (current.epochs[b.role], Reading(at+HOUR//4, Decimal(20))),
        (current.epochs[reference.role], Reading(at, Decimal(1))),
        (current.epochs[reference.role], Reading(at+HOUR//4, Decimal(2))),
    ])
    with pytest.raises(Stale):
        await hass.async_add_executor_job(current.store.read, b.scope, tomorrow)
    with sqlite3.connect(current.store.path) as db:
        assert db.execute("SELECT count(*) FROM days WHERE scope=?", (a_scope,)).fetchone() == (1,)
    assert (await hass.async_add_executor_job(current.store.read, reference.role, tomorrow)).view.kwh == 1
