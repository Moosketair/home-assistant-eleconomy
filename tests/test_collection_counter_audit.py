"""Reproduce the three independent counterexamples on the product entry points."""

import asyncio
from datetime import timedelta
from decimal import Decimal
import sqlite3
from unittest.mock import patch

import pytest

from custom_components.eleconomy import recorder_port
from custom_components.eleconomy.engine.model import HOUR, Policy, Reading, bounds, day_at, instant
from custom_components.eleconomy.nucleus.imports import Imports
from custom_components.eleconomy.nucleus.store import Stale
from tests.test_collection_p1 import DAY_HOURS, UTC, recorder_cut  # noqa: F401
from tests.test_collection_recovery import DAY, METER, configured, open_store, samples
from tests.test_ha import ENERGY, complete, init, report_delta, setup_ha  # noqa: F401

pytestmark = pytest.mark.ha


def test_recorder_purge_cannot_expand_a_published_raw_cut(recorder_cut, tmp_path):
    a = DAY_HOURS
    marker = instant(a + HOUR//12).isoformat()
    hass = recorder_cut(raw=[
        (a-HOUR//3, 20, marker), (a, 0), (a+HOUR//6, 1, marker),
        (a+HOUR//3, 20, marker), (a+HOUR//2, 21, marker),
    ])
    from homeassistant.helpers.recorder import DATA_INSTANCE
    recorder = hass.data[DATA_INSTANCE]
    d = DAY + timedelta(days=1)
    path = tmp_path/"entry.nucleus.sqlite"
    store, epochs = configured(path, METER)
    epoch = epochs["energy"]

    def replay(store):
        window = recorder_port.fetch(hass, METER, Policy(max_kw=Decimal(150)), d, UTC, True, 0,
                                     counter_boundary=store.recorder_boundary(epoch))
        store.import_day(epoch, d, "recorder", window.get("recorder", ()), physical_cut=window.physical_cut)

    replay(store)
    assert store.read("grid", d).view.kwh == 1
    store.finish_collection()
    with recorder.engine.begin() as db:
        db.exec_driver_sql("DELETE FROM states WHERE last_updated_ts<?", (a/1_000_000,))
    store = open_store(path)
    store.begin_collection((METER,))
    store.configure((METER,), a, {}, None, {}, {}, {})
    replay(store)
    assert store.read("grid", d).view.kwh == 1
    store.finish_collection()


def test_distinct_attested_reset_does_not_inherit_veto(tmp_path):
    path = tmp_path/"entry.nucleus.sqlite"
    store, epochs = configured(path, METER)
    e = epochs["energy"]
    store.ingest([(e, Reading(0, Decimal(20), instant(48*HOUR).isoformat())),
                  (e, Reading(HOUR, Decimal(20)))])
    store.finish_collection()
    store = open_store(path)
    store.begin_collection((METER,))
    store.configure((METER,), HOUR, {}, None, {}, {}, {})
    good = instant(2*HOUR).isoformat()
    store.ingest([(e, Reading(2*HOUR, Decimal(0), good)), (e, Reading(3*HOUR, Decimal(1), good))])
    assert store.read("grid", DAY).view.kwh == 1
    store.finish_collection()


def test_statistics_admit_a_distinct_reset_earlier_than_the_rejected_one(recorder_cut):
    a = 24
    hass = recorder_cut(hourly=[
        (a-2, 20, 100, 48*3600), (a-1, 20, 100, None),
        (a, 0, 100, a*3600), (a+1, 1, 101, a*3600),
    ])
    window = recorder_port.fetch(hass, METER, Policy(), DAY+timedelta(days=1), UTC, False, 0)
    assert [(s.start, s.value) for s in window["statistics"]] == [((a+1)*HOUR, 1)]


def test_empty_physical_cut_and_progress_commit_together(recorder_cut, tmp_path):
    a = DAY_HOURS
    source = recorder_cut(raw=[(a-HOUR//3, 20), (a, 0), (a+HOUR//6, 1)])
    day = DAY + timedelta(days=1)
    store, epochs = configured(tmp_path/"entry.nucleus.sqlite", METER)
    e = epochs["energy"]
    jobs = Imports(store)
    jobs.start("w", {"kind": "recorder"}, era=0)
    jobs.plan("w", [(day, "grid", METER.role)], era=0)

    def changes():
        window = recorder_port.fetch(source, METER, Policy(), day, UTC, True, 0)
        return store.recorder_changes(e, day, window)

    cuts = changes()
    assert len(cuts) == 1 and not cuts[0].cells
    tick = store.ticket(cuts)

    def before_commit():
        raise RuntimeError("interrupted recorder publication")

    with pytest.raises(RuntimeError, match="interrupted"):
        jobs.publish("w", 0, [(cuts, "missing")], tick, before_commit=before_commit)
    assert store.recorder_boundary(e) is None
    assert jobs.status("w")["cursor"] == 0
    assert jobs.publish("w", 0, [(cuts, "missing")], tick)
    assert not jobs.publish("w", 0, [(cuts, "missing")], tick)
    assert jobs.status("w")["cursor"] == 1
    assert store.recorder_boundary(e).day == day
    assert store.read("grid", day).view.kwh is None
    store.finish_collection()


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupted", [False, True])
async def test_native_equipment_replacement_keeps_other_counter_available(setup_ha, interrupted):
    from homeassistant.helpers import entity_registry as er

    hass, _ = await setup_ha()
    registry = er.async_get(hass)
    main, old, alias, independent = (
        registry.async_get_or_create("sensor", "fixture", s, suggested_object_id=s).entity_id
        for s in ("counter_main", "counter_a", "counter_b", "counter_independent"))
    for entity in (main, old, alias, independent):
        hass.states.async_set(entity, "20", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": main, "equipment": [old]}, advanced={"history_days": 0})
    runtime = entry.runtime_data
    old_scope = runtime.sources[old].scope
    day = day_at(runtime.now(), runtime.store.zone)
    seen = bounds(day, runtime.store.zone)[0]
    old_epoch = runtime.epochs[runtime.sources[old].role]
    await hass.async_add_executor_job(runtime.store.ingest, [
        (old_epoch, Reading(seen, Decimal(19))), (old_epoch, Reading(seen+HOUR//4, Decimal(20))),
    ])
    assert await hass.async_add_executor_job(lambda: runtime.store.read(old_scope, day).view.kwh) == 1
    # Keep a marker via actual Core unload but skip the clean finalization.
    # Subprocess loss before writing a signal is covered separately.
    if interrupted:
        with patch.object(runtime.store, "finalize_unloaded", side_effect=lambda: (
            runtime.store.abandon_collection() or False)):
            assert await hass.config_entries.async_unload(entry.entry_id)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await complete(hass, flow, {"energy": main, "equipment": [alias], "comparisons": [independent]},
                   advanced={"history_days": 0}, options=True)
    if entry.state.value == "not_loaded":
        assert await hass.config_entries.async_setup(entry.entry_id)
    current = entry.runtime_data
    assert current.sources[alias].scope != old_scope
    e = current.epochs[current.sources[alias].role]
    separate = current.sources[independent].role
    third_epoch = current.epochs[separate]
    at = current.now()
    await hass.async_add_executor_job(current.store.ingest, [
        (e, Reading(at, Decimal(1))), (e, Reading(at+HOUR//4, Decimal(20))),
        (third_epoch, Reading(at, Decimal(1))), (third_epoch, Reading(at+HOUR//4, Decimal(2))),
    ])
    with pytest.raises(Stale):
        await hass.async_add_executor_job(current.store.read, current.sources[alias].scope, day)
    with sqlite3.connect(current.store.path) as db:
        assert db.execute("SELECT count(*) FROM days WHERE scope=?", (old_scope,)).fetchone() == (1,)
    # This separate reference was outside the previous session's exposure.
    assert (await hass.async_add_executor_job(current.store.read, separate, day)).view.kwh == 1
    if not interrupted:
        await report_delta(hass, main, "20", "20.0001")
        for _ in range(100):
            proof = await hass.async_add_executor_job(current.store.read, "grid", day)
            if proof.view.kwh == Decimal(".0001"):
                break
            await asyncio.sleep(.025)
        assert proof.view.kwh == Decimal(".0001")
