"""Recorder replay on a fresh installation, including the public response boundary."""

import asyncio
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
import sqlite3
from threading import Event

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import StatisticMeanType, async_import_statistics
from homeassistant.helpers.recorder import DATA_INSTANCE
import pytest

from custom_components.eleconomy import nucleus_ha, recorder_port, runtime, ui_api
from custom_components.eleconomy.api import _wire
from custom_components.eleconomy.engine.gateways import DailyMeasurement
from custom_components.eleconomy.engine.model import Counter, CounterBoundary, CounterWindow, HOUR, Policy, Reading, Source, bounds
from custom_components.eleconomy.nucleus.proofs import unpack
from custom_components.eleconomy.nucleus.imports import Imports
from custom_components.eleconomy.nucleus.store import Change, Stale
from custom_components.eleconomy.nucleus_ha import HAFinance
from custom_components.eleconomy.nucleus_remote import NucleusLedger
from custom_components.eleconomy.ui_data import timeline
from tests.nucleus_fixture import configure
from tests.test_a2_calculation import base_price, commit, recorder, setup as setup_local
from tests.test_beta4_ha import _flush_recorder, _history_done, _install
from tests.test_collection_p1 import DAY as START, METER as SENSOR, UTC as ZONE, recorder_cut  # noqa: F401
from tests.test_collection_recovery import OTHER, configured, open_store
from tests.test_completion import DAY, METER, SCOPE, publish, setup
from tests.test_ha import ENERGY, command, complete, fresh, init, report_delta, setup_ha, token
from homeassistant.helpers import entity_registry as er
from tests.test_history_51a import _source

pytestmark = pytest.mark.ha


@pytest.mark.parametrize("contested", [False, True])
def test_shared_timeline_preserves_both_independent_projections(tmp_path, contested):
    store, finance, epochs = setup_local(tmp_path/"timeline")
    epoch = epochs["energy"]
    first = bounds(DAY, store.zone)[0]
    base_price(finance, first, ".25")
    days = [DAY+timedelta(days=i) for i in range(3)]
    for day in days:
        commit(store, epoch, day, recorder(bounds(day, store.zone)[0], 10, 12))
    if contested:
        commit(store, epoch, DAY, recorder(first, 10, 13))
    now = bounds(days[-1], store.zone)[0]+2*HOUR
    end = days[-1]+timedelta(days=1)
    graph = timeline(finance, "grid", DAY, end, "day", now, include_statistics=True)
    reference = graph.pop("statistical_reference")
    assert _wire(graph) == _wire(timeline(finance, "grid", DAY, end, "day", now))
    reference.pop("shared_with_observed", None)
    with store.transaction(write=False) as db:
        expected = store.statistical_reference(db, store._catalog(db), "grid", DAY, end, open_at=now)
    assert _wire(reference) == _wire(expected)


def test_repeated_dense_days_do_not_starve_following_day(recorder_cut):
    hass = recorder_cut()
    engine = hass.data[DATA_INSTANCE].engine
    with engine.begin() as writer:
        for day in range(4):
            writer.exec_driver_sql("INSERT INTO states VALUES(1,?,?,?,1)", [
                (day*86400+i, day*86400+i+2, "100") for i in range(25_001)
            ])
        writer.exec_driver_sql("INSERT INTO states VALUES(1,?,?,?,1)", [
            (4*86400, 400000, "100"), (4*86400+3600, 400001, "101")])
    window = recorder_port.fetch(hass, SENSOR, Policy(energy_gap=HOUR), START+timedelta(days=4), ZONE, True, 0)
    assert not window.raw_limited
    assert [(s.start, s.end, s.value) for s in window["recorder"]] == [(96*HOUR, 97*HOUR, 1)]


@pytest.mark.parametrize("low", [False, True])
def test_midnight_statistical_base_after_committed_frontier(recorder_cut, tmp_path, low):
    head = [(20*HOUR, 1000), (21*HOUR, 1001), (22*HOUR, "unavailable")] if low else []
    hass = recorder_cut(raw=head + [(23*HOUR, 970), (24*HOUR, 1002), (25*HOUR, 1003)],
                        hourly=[(23, 970, 0, None), (24, 1002, 32, None), (25, 1003, 33, None)])
    store, epochs = configured(tmp_path/"midnight.nucleus.sqlite", SENSOR)
    epoch = epochs["energy"]
    tomorrow = START+timedelta(days=1)
    for day, raw in ((START, True), (tomorrow, True), (tomorrow, False)):
        result = recorder_port.fetch(hass, SENSOR, Policy(energy_gap=HOUR, max_kw=Decimal(36)),
                                     day, ZONE, raw, 0, counter_boundary=store.recorder_boundary(epoch))
        store.import_window(epoch, day, result, commit_guard=nullcontext)
        if day == tomorrow:
            with store.transaction(write=False) as db:
                scope, series = store.series(epoch, "statistics")
                _, cells = store.series_cells(db, Change(scope, day, series, ()))
            assert [(c.start//HOUR, c.kwh) for c in cells] == ([(25, 1)] if low else [(24, 32), (25, 1)])
    store.finish_collection()


@pytest.mark.parametrize(("candidate_only", "native"), (
    (False, "intact"), (True, "intact"), (False, "purged"), (False, "corrected"),
))
def test_positive_raw_refutation_retires_saved_statistics(recorder_cut, tmp_path, candidate_only, native):
    hourly = [(23, 970, 0, None), (24, 1002, 32, None), (25, 1003, 33, None)]
    hass = recorder_cut(hourly=hourly)
    path = tmp_path/"refutation"
    store, epochs = configured(path, SENSOR)
    epoch = epochs["energy"]
    tomorrow = START+timedelta(days=1)
    end = tomorrow+timedelta(days=1)
    policy = Policy(energy_gap=HOUR, max_kw=Decimal(36))
    base_price(HAFinance(store), 0, ".20")
    if candidate_only:
        store.ingest([(epoch, Reading(27*HOUR, Decimal(1003))),
                      (epoch, Reading(28*HOUR, Decimal(1004)))])

    def replay(day, raw):
        answer = recorder_port.fetch(hass, SENSOR, policy, day, ZONE, raw, 0,
                                     counter_boundary=store.recorder_boundary(epoch))
        store.import_window(epoch, day, answer, commit_guard=nullcontext)

    replay(tomorrow, False)
    assert HAFinance(store).history("grid", tomorrow, end)["statistical_reference"]["kwh"] == 33
    prepared = store.prepared_read("grid", tomorrow)
    engine = hass.data[DATA_INSTANCE].engine
    with engine.begin() as writer:
        if native == "purged":
            writer.exec_driver_sql("DELETE FROM statistics WHERE start_ts=23*3600")
        elif native == "corrected":
            writer.exec_driver_sql("UPDATE statistics SET state=1001, sum=31 WHERE start_ts=23*3600")
        writer.exec_driver_sql("INSERT INTO states VALUES(1,?,?,?,1)", [
            (h*3600, h, str(q)) for h, q in
            ((20, 1000), (21, 1001), (22, "unavailable"), (23, 970), (24, 1002), (25, 1003))
        ])
    replay(tomorrow if native == "corrected" else START, True)
    with pytest.raises(Stale):
        store.deliver(prepared, lambda _: pytest.fail("A refuted estimate escaped"))
    replay(tomorrow, True)
    store.purge(200*24*HOUR, era=store.era())
    store.finish_collection()
    store = open_store(path)
    store.begin_collection((SENSOR,))
    assert store.configure((SENSOR,), 26*HOUR, {}, None, {}, {}, {}) == epochs
    replay(tomorrow, False)
    history = HAFinance(store).history("grid", tomorrow, end)
    estimate = history["statistical_reference"]
    estimated = 2 if native == "corrected" else 1
    assert (estimate["kwh"], estimate["total"], estimate["coverage_us"]) == (
        estimated, estimated*Fraction(".20"), estimated*HOUR)
    assert (history["summary"]["kwh"], history["summary"]["energy"]) == (
        (2, Fraction(".40")) if candidate_only else (1, Fraction(".20")))
    with store.transaction(write=False) as db:
        key = f"cut:recorder-refuted:{epoch}:{tomorrow}"
        retired, = unpack(store._get(db, key), 24*HOUR)
        assert [(c.start//HOUR, c.kwh) for c in retired.cells] == [(24, 32)]
    with engine.begin() as writer:
        if native == "purged":
            writer.exec_driver_sql("INSERT INTO statistics VALUES(1,23*3600,31,1001,NULL)")
        else:
            writer.exec_driver_sql("UPDATE statistics SET state=1001, sum=31 WHERE start_ts=23*3600")
    replay(tomorrow, False)
    repaired = HAFinance(store).history("grid", tomorrow, end)["statistical_reference"]
    assert (repaired["kwh"], repaired["total"]) == (2, Fraction(".40"))
    store.finish_collection()


@pytest.mark.parametrize("legacy", (False, True))
def test_opposition_checks_the_retained_premise(recorder_cut, tmp_path, legacy):
    hourly = [(23, 970 if legacy else 1001, 0 if legacy else 31, None),
              (24, 1002, 32, None), (25, 1003, 33, None)]
    hass = recorder_cut(hourly=hourly)
    path = tmp_path/"premise"
    store, epochs = configured(path, SENSOR)
    epoch = epochs["energy"]
    tomorrow = START+timedelta(days=1)
    end = tomorrow+timedelta(days=1)
    policy = Policy(energy_gap=HOUR, max_kw=Decimal(36))
    base_price(HAFinance(store), 0, ".20")
    initial = recorder_port.fetch(hass, SENSOR, policy, tomorrow, ZONE, False, 0)
    store.import_window(epoch, tomorrow, dict(initial) if legacy else initial, commit_guard=nullcontext)

    level = Reading(23*HOUR, Decimal(970), counter=Counter(Decimal(1001), 21*HOUR, broken="reversal"))
    cut = CounterWindow(None, CounterBoundary(START, level), ((23, Decimal(970)),))
    if legacy:
        # Published v7 shape: the front and opposition committed without
        # retiring the corresponding published statistics.
        with store.transaction() as db:
            scope, s = store.series(epoch, "recorder")
            assert store._admit_counter_boundary(db, Change(scope, START, s, (), physical_cut=cut))
            for label in (START, tomorrow):
                store._set(db, store._opposed_key(epoch, label), {"23": "970"})
        store.finish_collection()
        store = open_store(path)
        store.begin_collection((SENSOR,))
        assert store.configure((SENSOR,), 26*HOUR, {}, None, {}, {}, {}) == epochs
    else:
        engine = hass.data[DATA_INSTANCE].engine
        with engine.begin() as writer:
            writer.exec_driver_sql("UPDATE statistics SET state=970, sum=0 WHERE start_ts=23*3600")
        window = recorder_port.RecorderWindow()
        window.physical_cut = cut
        store.import_window(epoch, START, window, commit_guard=nullcontext)
    recovered = recorder_port.fetch(hass, SENSOR, policy, tomorrow, ZONE, False, 0)
    store.import_window(epoch, tomorrow, recovered, commit_guard=nullcontext)
    estimate = HAFinance(store).history("grid", tomorrow, end)["statistical_reference"]
    assert (estimate["kwh"], estimate["total"]) == ((1, Fraction(".20")) if legacy else (2, Fraction(".40")))
    if legacy:
        with store.transaction(write=False) as db:
            pending, = unpack(store._get(db, f"cut:recorder-unqualified:{epoch}:{tomorrow}"), 24*HOUR)
            assert pending.cells[0].kwh == 32
            assert store._get(db, f"cut:recorder-refuted:{epoch}:{tomorrow}") is None
    store.finish_collection()


def test_legacy_same_delta_is_held_without_ascribing_refuted_indexes(recorder_cut, tmp_path):
    hourly = [(23, 1001, 0, None), (24, 1002, 1, None), (25, 1003, 2, None)]
    hass = recorder_cut(hourly=hourly)
    # Use the same old wire shape as the unmarked store, with no endpoint binding.
    store, epochs = configured(tmp_path/"legacy-bound", SENSOR)
    epoch = epochs["energy"]
    tomorrow = START+timedelta(days=1)
    policy = Policy(energy_gap=HOUR, max_kw=Decimal(36))
    initial = recorder_port.fetch(hass, SENSOR, policy, tomorrow, ZONE, False, 0)
    store.import_window(epoch, tomorrow, dict(initial), commit_guard=nullcontext)
    engine = hass.data[DATA_INSTANCE].engine
    with engine.begin() as writer:
        writer.exec_driver_sql("UPDATE statistics SET state=state-31")
    level = Reading(23*HOUR, Decimal(970), counter=Counter(Decimal(1001), 21*HOUR, broken="reversal"))
    cut = CounterWindow(None, CounterBoundary(START, level), ((23, Decimal(970)),))
    window = recorder_port.RecorderWindow()
    window.physical_cut = cut
    store.import_window(epoch, START, window, commit_guard=nullcontext)
    revised = recorder_port.fetch(hass, SENSOR, policy, tomorrow, ZONE, False, 0)
    store.import_window(epoch, tomorrow, revised, commit_guard=nullcontext)
    assert store.read("grid", tomorrow).view.kwh == 1
    with store.transaction(write=False) as db:
        pending, = unpack(store._get(db, f"cut:recorder-unqualified:{epoch}:{tomorrow}"), 24*HOUR)
        assert [(c.start//HOUR, c.kwh) for c in pending.cells] == [(24, 1)]
        assert store._get(db, f"cut:recorder-refuted:{epoch}:{tomorrow}") is None
    with engine.begin() as writer:
        writer.exec_driver_sql("UPDATE statistics SET state=state+31")
    revised = recorder_port.fetch(hass, SENSOR, policy, tomorrow, ZONE, False, 0)
    store.import_window(epoch, tomorrow, revised, commit_guard=nullcontext)
    assert store.read("grid", tomorrow).view.kwh == 2
    store.finish_collection()


@pytest.mark.parametrize("purged", [True, False])
def test_point_rejection_does_not_refute_qualified_hour(recorder_cut, tmp_path, purged):
    minute = HOUR//60
    hass = recorder_cut(hourly=[(0, 1020, 0, None), (1, 1021, 1, None)],
                        raw=[(0, 1000), (minute, 1020), (30*minute, 1010), (50*minute, 1020)])
    path = tmp_path/"confirmed"
    store, epochs = configured(path, SENSOR)
    epoch = epochs["energy"]
    policy = Policy(energy_gap=HOUR, max_kw=Decimal(36))
    base_price(HAFinance(store), 0, ".20")
    end = START+timedelta(days=1)

    def estimate():
        return HAFinance(store).history("grid", START, end)["statistical_reference"]

    initial = recorder_port.fetch(hass, SENSOR, policy, START, ZONE, False, 0)
    store.import_window(epoch, START, initial, commit_guard=nullcontext)
    assert estimate()["kwh"] == 1
    if purged:
        with hass.data[DATA_INSTANCE].engine.begin() as writer:
            writer.exec_driver_sql("DELETE FROM statistics")
    raw = recorder_port.fetch(hass, SENSOR, policy, START, ZONE, True, 0)
    assert [(s.start, s.end, s.value) for s in raw["recorder"]] == [(30*minute, 50*minute, 10)]
    store.import_window(epoch, START, raw, commit_guard=nullcontext)
    assert (estimate()["kwh"], estimate()["total"]) == (1, Fraction(".20"))
    assert not raw.physical_cut.opposed
    store.finish_collection()
    store, _ = configured(path, SENSOR)
    replay = recorder_port.fetch(hass, SENSOR, policy, START, ZONE, True, 0,
                                 counter_boundary=store.recorder_boundary(epoch))
    prepared = store.prepared_read("grid", START)
    store.import_window(epoch, START, replay, commit_guard=nullcontext)
    store.deliver(prepared, lambda _: None)
    assert estimate()["kwh"] == 1
    store.finish_collection()


@pytest.mark.parametrize("restart", ["same", "full", "purged"])
def test_recorder_budget_refuses_one_cut_without_losing_existing_proofs(recorder_cut, tmp_path, monkeypatch, restart):
    hourly = [(23, 970, 0, None), (24, 1002, 32, None), (25, 1003, 33, None)]
    hass = recorder_cut(hourly=hourly)
    path = tmp_path/"budget"
    store, epochs = configured(path, SENSOR, OTHER)
    epoch = epochs["energy"]
    tomorrow = START+timedelta(days=1)
    policy = Policy(energy_gap=HOUR, max_kw=Decimal(36))
    window = recorder_port.fetch(hass, SENSOR, policy, tomorrow, ZONE, False, 0)
    store.import_window(epoch, tomorrow, window, commit_guard=nullcontext)
    with store.transaction(write=False) as db:
        # Also allows the same witness to run on the prior candidate, where
        # the logical budget counter was absent.
        logical_bytes, = db.execute(
            "SELECT sum(length(key)+length(payload)) FROM state WHERE key GLOB 'binding:recorder-statistics:*'"
        ).fetchone()
        seal = store._get(db, "cut:recorder-proof-budget", logical_bytes)
        assert seal > 0
    point = Reading(23*HOUR, Decimal(970), counter=Counter(Decimal(1001), 21*HOUR, broken="reversal"))
    raw = recorder_port.RecorderWindow()
    raw.physical_cut = CounterWindow(None, CounterBoundary(START, point), ((23, Decimal(970)),))
    prepared = store.prepared_read("grid", tomorrow)
    other = store.prepared_read("equipment:1", tomorrow)
    mixed = store.barrier.stamp()
    assert prepared.report.view.kwh == 33
    with monkeypatch.context() as limited:
        limited.setattr(nucleus_ha, "RECORDER_PROOF_BUDGET", seal, raising=False)
        with pytest.raises(Stale, match="budget"):
            store.import_window(epoch, START, raw, commit_guard=nullcontext)
        assert store.recorder_boundary(epoch) is None
        with store.transaction(write=False) as db:
            assert store._get(db, "cut:recorder-proof-budget") == seal
            assert not store._get(db, store._opposed_key(epoch, tomorrow))
        store.deliver(other, lambda _: None)
        with pytest.raises(Stale):
            store.deliver(prepared, lambda _: pytest.fail("33 kWh emitted after refutation"))
        assert store.barrier.stamp() is None
        if restart == "full":
            store.finish_collection()
            store, _ = configured(path, SENSOR, OTHER)
        with pytest.raises(Stale):
            store.read("grid", tomorrow)
        with pytest.raises(Stale):
            HAFinance(store).history("grid", tomorrow, tomorrow+timedelta(days=1))
        store.prepared_read("equipment:1", tomorrow)
    if restart == "purged":
        store.finish_collection()
        with hass.data[DATA_INSTANCE].engine.begin() as writer:
            writer.exec_driver_sql("DELETE FROM statistics")
        store = open_store(path)
        with pytest.raises(Stale):
            store.read("grid", tomorrow)
        store.begin_collection((SENSOR, OTHER))
        store.configure((SENSOR, OTHER), 26*HOUR, {}, None, {}, {}, {})
        assert store.recorder_boundary(epoch) is None
    else:
        store.import_window(epoch, START, raw, commit_guard=nullcontext)
    assert store.read("grid", tomorrow).view.kwh == 1
    assert store.barrier.stamp() is not None
    if restart == "same":
        assert store.barrier.stamp() != mixed
        store.deliver(other, lambda _: None)
        with pytest.raises(Stale):
            store.deliver(prepared, lambda _: pytest.fail("Obsolete response revived"))
    store.finish_collection()


def test_saturation_preserves_contest_without_fabricating_refutation(tmp_path, monkeypatch):
    path = tmp_path/"contest"
    store, _, ids = setup_local(path)
    start = bounds(DAY, store.zone)[0]
    commit(store, ids["energy"], DAY, recorder(start, 10, 12))
    with store.transaction(write=False) as db:
        seal = store._get(db, "cut:recorder-proof-budget")
    other = store.prepared_read("equipment:oven", DAY)
    with monkeypatch.context() as limited:
        limited.setattr(nucleus_ha, "RECORDER_PROOF_BUDGET", seal)
        with pytest.raises(Stale, match="budget"):
            commit(store, ids["energy"], DAY, recorder(start, 10, 13))
        with pytest.raises(Stale):
            store.read("grid", DAY)
        store.deliver(other, lambda _: None)
    store, _, _ = setup_local(path)
    assert store.statistical_reviews("grid")["status"] == "contested"
    assert store.read("grid", DAY).view.kwh is None
    with store.transaction(write=False) as db:
        assert not db.execute("SELECT 1 FROM state WHERE key GLOB 'cut:recorder-refuted:*'").fetchone()


def test_only_the_confirmed_level_and_hour_clear_a_rejection(recorder_cut):
    minute = HOUR//60
    hass = recorder_cut(raw=[(0, 1000), (minute, 1020), (2*minute, 1021), (30*minute, 1010),
                             (50*minute, 1020), (51*minute, 1020), (80*minute, 1021)])
    result = recorder_port.fetch(hass, SENSOR, Policy(energy_gap=HOUR, max_kw=Decimal(36)),
                                 START, ZONE, True, 0)
    assert result.physical_cut.opposed == ((0, Decimal(1021)),)


@pytest.mark.parametrize("full", [False, True, "no_reserve", "reserve_exhausted"])
def test_joint_window_does_not_invalidate_unrelated_premise(recorder_cut, tmp_path, monkeypatch, full):
    hass = recorder_cut(hourly=[(23, 970, 0, None), (24, 1002, 32, None)])
    store, epochs = configured(tmp_path/"joint", SENSOR, OTHER)
    tomorrow = START+timedelta(days=1)
    policy = Policy(energy_gap=HOUR, max_kw=Decimal(36))
    for epoch in epochs.values():
        window = recorder_port.fetch(hass, SENSOR, policy, tomorrow, ZONE, False, 0)
        store.import_window(epoch, tomorrow, window, commit_guard=nullcontext)
    other = store.prepared_read("equipment:1", tomorrow)
    assert other.report.view.kwh == 32
    if full == "no_reserve":
        with store.transaction() as db:
            db.execute("DELETE FROM state WHERE key IN ('cut:recorder-pending','cut:recorder-proof-budget')")
    windows = []
    for role, q in (("energy", 970), ("equipment:1", 969)):
        point = Reading(23*HOUR, Decimal(q), counter=Counter(Decimal(1001), 21*HOUR, broken="reversal"))
        raw = recorder_port.RecorderWindow()
        raw.physical_cut = CounterWindow(None, CounterBoundary(START, point), ((23, Decimal(q)),))
        windows.append((epochs[role], raw))
    with monkeypatch.context() as limited:
        if full:
            limited.setattr(nucleus_ha, "RECORDER_PROOF_BUDGET", 1)
        if full == "reserve_exhausted":
            limited.setattr(nucleus_ha, "_PENDING_BYTES", 2)
        with pytest.raises(Stale, match="budget") if full else nullcontext():
            store.import_windows(START, windows, commit_guard=nullcontext)
        store.deliver(other, lambda _: None)
        if full in ("no_reserve", "reserve_exhausted"):
            store.finish_collection()
            store, _ = configured(tmp_path/"joint", SENSOR, OTHER)
            assert store.read("equipment:1", tomorrow).view.kwh == 32
            with pytest.raises(Stale):
                store.read("grid", tomorrow)
            store.finish_collection()
            return
    store.retry_recorder_decisions()
    store.deliver(other, lambda _: None)
    assert store.read("grid", tomorrow).view.kwh is None
    store.finish_collection()


async def revise(hass, entity, day, *, hour=23, total=48, level=1048):
    async_import_statistics(hass, {
        "statistic_id": entity, "source": "recorder", "name": None, "mean_type": StatisticMeanType.NONE,
        "has_sum": True, "unit_class": "energy", "unit_of_measurement": "kWh",
    }, [{"start": datetime.combine(day, time(hour), UTC), "sum": total, "state": level}])
    await _flush_recorder(hass)


@pytest.mark.parametrize("confirmed", [True, False])
@pytest.mark.parametrize("partial", [True, False, "current"])
def test_rejection_at_boundary_belongs_to_the_following_hour(recorder_cut, tmp_path, confirmed, partial):
    minute = HOUR//60
    midnight = 24*HOUR
    tomorrow = START+timedelta(days=1)
    hass = recorder_cut(hourly=[(23, 1000, 0, None), (24, 1020, 20, None), (25, 1021, 21, None)],
                        raw=[(midnight-minute, 1000), (midnight, 1020), (midnight+30*minute, 1010),
                             (midnight+50*minute, 1020 if confirmed else 1011)])
    path = tmp_path/"boundary"
    store, epochs = configured(path, SENSOR)
    epoch = epochs["energy"]
    policy = Policy(energy_gap=HOUR, max_kw=Decimal(36))

    def replay(day, raw):
        answer = recorder_port.fetch(hass, SENSOR, policy, day, ZONE, raw, 0,
                                     counter_boundary=store.recorder_boundary(epoch))
        store.import_window(epoch, day, answer, commit_guard=nullcontext)

    replay(tomorrow, False)
    assert store.read("grid", tomorrow).view.kwh == 21
    replay(START, True)
    if partial:
        early = recorder_port.fetch_current(hass, SENSOR, policy, tomorrow, ZONE, True, 0,
                                            midnight+10*minute, counter_boundary=store.recorder_boundary(epoch))
        store.import_window(epoch, tomorrow, early, commit_guard=nullcontext)
        assert not early.physical_cut.opposed
        assert store.recorder_boundary(epoch).pending == ((24, Decimal(1020)),)
    store.finish_collection()
    with hass.data[DATA_INSTANCE].engine.begin() as writer:
        writer.exec_driver_sql("DELETE FROM statistics")
        writer.exec_driver_sql("DELETE FROM states WHERE last_updated_ts<=86400")
    store, _ = configured(path, SENSOR)
    if partial == "current":
        def current(until):
            return recorder_port.fetch_current(hass, SENSOR, policy, tomorrow, ZONE, False, 0, until,
                                               load_counter_boundary=lambda: store.recorder_boundary(epoch))

        assert not current(midnight+40*minute).physical_cut
        completed = current(midnight+HOUR)
        assert completed.physical_cut and not completed.get("recorder")
        store.import_window(epoch, tomorrow, completed, commit_guard=nullcontext)
        assert not store.recorder_boundary(epoch).pending
        assert not current(midnight+2*HOUR).physical_cut
    else:
        replay(tomorrow, True)
    replay(tomorrow, False)
    result = HAFinance(store).history("grid", tomorrow, tomorrow+timedelta(days=1))["statistical_reference"]
    assert (result["kwh"] if result else None) == (21 if confirmed else None)
    store.finish_collection()


@pytest.mark.parametrize("split", [False, True])
def test_qualified_level_survives_later_reversal_in_same_hour(recorder_cut, tmp_path, split):
    minute = HOUR//60
    midnight = 24*HOUR
    tomorrow = START+timedelta(days=1)
    hass = recorder_cut(hourly=[(23, 1000, 0, None), (24, 1010, 10, None), (25, 1012, 12, None)],
                        raw=[(midnight-minute, 1000), (midnight, 1020), (midnight+20*minute, 1010),
                             (midnight+25*minute, 1011), (midnight+50*minute, 1010)])
    path = tmp_path/"qualified"
    store, epochs = configured(path, SENSOR)
    epoch = epochs["energy"]
    policy = Policy(energy_gap=HOUR, max_kw=Decimal(36))

    def replay(day, raw):
        result = recorder_port.fetch(hass, SENSOR, policy, day, ZONE, raw, 0,
                                     counter_boundary=store.recorder_boundary(epoch))
        store.import_window(epoch, day, result, commit_guard=nullcontext)

    replay(tomorrow, False)
    replay(START, True)
    if split:
        early = recorder_port.fetch_current(hass, SENSOR, policy, tomorrow, ZONE, True, 0,
                                            midnight+26*minute, counter_boundary=store.recorder_boundary(epoch))
        store.import_window(epoch, tomorrow, early, commit_guard=nullcontext)
        assert store.recorder_boundary(epoch).pending == ((24, Decimal(1020)),)
        store.finish_collection()
        store, _ = configured(path, SENSOR)
    replay(tomorrow, True)
    reference = HAFinance(store).history("grid", tomorrow, tomorrow+timedelta(days=1))["statistical_reference"]
    assert reference and reference["kwh"] == 12
    store.finish_collection()


@pytest.mark.parametrize("confirmed", [False, True])
def test_rejection_at_exact_current_cut_is_settled_in_next_hour(recorder_cut, tmp_path, confirmed):
    minute = HOUR//60
    hass = recorder_cut(hourly=[(0, 1000, 0, None), (1, 1020, 20, None), (2, 1021, 21, None),
                                (3, 1022, 22, None)],
                        raw=[(59*minute, 1000), (HOUR, 1020), (90*minute, 1010),
                             (110*minute, 1020 if confirmed else 1011)])
    path = tmp_path/"exact-hour"
    store, epochs = configured(path, SENSOR)
    epoch = epochs["energy"]
    policy = Policy(energy_gap=HOUR, max_kw=Decimal(36))

    def current(raw, until):
        result = recorder_port.fetch_current(hass, SENSOR, policy, START, ZONE, raw, 0, until,
                                             load_counter_boundary=lambda: store.recorder_boundary(epoch))
        store.import_window(epoch, START, result, commit_guard=nullcontext)
        return result

    def reference():
        return HAFinance(store).history("grid", START, START+timedelta(days=1))["statistical_reference"]["kwh"]

    current(False, 4*HOUR)
    assert reference() == 22
    early = current(True, HOUR)
    assert not early.physical_cut.opposed
    store.finish_collection()
    store, _ = configured(path, SENSOR)
    completed = current(False, 2*HOUR)
    assert reference() == (22 if confirmed else 1)
    assert completed.physical_cut and not completed.get("recorder")
    assert not store.recorder_boundary(epoch).pending
    store.finish_collection()


@pytest.mark.parametrize("corrected", [True, False])
def test_refused_authority_cannot_reopen_after_rollback(recorder_cut, tmp_path, monkeypatch, corrected):
    hass = recorder_cut(hourly=[(23, 970, 0, None), (24, 1002, 32, None), (25, 1003, 33, None)])
    path = tmp_path/"authority"
    store, epochs = configured(path, SENSOR, OTHER)
    epoch = epochs["energy"]
    tomorrow = START+timedelta(days=1)
    answer = recorder_port.fetch(hass, SENSOR, Policy(energy_gap=HOUR, max_kw=Decimal(36)),
                                 tomorrow, ZONE, False, 0)
    store.import_window(epoch, tomorrow, answer, commit_guard=nullcontext)
    assert store.read("grid", tomorrow).view.kwh == 33
    point = Reading(23*HOUR, Decimal(970), counter=Counter(Decimal(1001), 21*HOUR, broken="reversal"))
    raw = recorder_port.RecorderWindow()
    raw.physical_cut = CounterWindow(None, CounterBoundary(START, point), ((23, Decimal(970)),))
    target = START
    if corrected:
        target = tomorrow
        with hass.data[DATA_INSTANCE].engine.begin() as writer:
            writer.exec_driver_sql("UPDATE statistics SET state=1001, sum=31 WHERE start_ts=23*3600")
            writer.exec_driver_sql("INSERT INTO states VALUES(1,?,?,?,1)", [
                (h*3600, h, str(q)) for h, q in ((20, 1000), (21, 1001), (22, "unavailable"), (23, 970))])
        raw = recorder_port.fetch(hass, SENSOR, Policy(energy_gap=HOUR, max_kw=Decimal(36)),
                                  tomorrow, ZONE, True, 0)
        assert raw.physical_cut.opposed == ((23, Decimal(970)),)

    @contextmanager
    def obsolete():
        raise Stale("revoked")
        yield

    with monkeypatch.context() as limited:
        limited.setattr(nucleus_ha, "RECORDER_PROOF_BUDGET", 1)
        with pytest.raises(Stale, match="revoked"):
            store.import_window(epoch, target, raw, commit_guard=obsolete)
    for _ in range(2):
        with pytest.raises(Stale):
            store.read("grid", tomorrow)
        store.prepared_read("equipment:1", tomorrow)
        with store.transaction(write=False) as db:
            assert not store._get(db, store._opposed_key(epoch, tomorrow))
        store.finish_collection()
        store, _ = configured(path, SENSOR, OTHER)
    assert not store.import_window(epoch, tomorrow, answer, commit_guard=nullcontext)
    with pytest.raises(Stale):
        store.read("grid", tomorrow)
    store.import_window(epoch, target, raw, commit_guard=nullcontext)
    assert store.read("grid", tomorrow).view.kwh == (2 if corrected else 1)
    store.finish_collection()


def test_grouped_import_continues_after_capacity_exclusion(recorder_cut, tmp_path, monkeypatch):
    hass = recorder_cut(hourly=[(23, 970, 0, None), (24, 1002, 32, None)])
    tomorrow = START+timedelta(days=1)
    path = tmp_path/"grouped"
    store, epochs = configured(path, SENSOR, OTHER)
    policy = Policy(energy_gap=HOUR, max_kw=Decimal(36))
    other, grid = epochs[OTHER.role], epochs[SENSOR.role]
    with store.transaction() as db:
        db.execute("DELETE FROM state WHERE key IN ('cut:recorder-pending','cut:recorder-proof-budget')")
    raw = recorder_port.RecorderWindow()
    point = Reading(23*HOUR, Decimal(969), counter=Counter(Decimal(1001), 21*HOUR, broken="reversal"))
    raw.physical_cut = CounterWindow(None, CounterBoundary(START, point), ((23, Decimal(969)),))
    with monkeypatch.context() as limited:
        limited.setattr(nucleus_ha, "RECORDER_PROOF_BUDGET", 1)
        with pytest.raises(Stale, match="budget"):
            store.import_window(other, START, raw, commit_guard=nullcontext)
    store.finish_collection()
    store, _ = configured(path, SENSOR, OTHER)
    jobs = Imports(store)
    jobs.start("batch", {"kind": "recorder"}, era=0)
    jobs.plan("batch", [(tomorrow, "equipment:1", OTHER.role), (tomorrow, "grid", SENSOR.role)], era=0)
    window = recorder_port.fetch(hass, SENSOR, policy, tomorrow, ZONE, False, 0)
    units = [(store.recorder_changes(epoch, tomorrow, window), "ok") for epoch in (other, grid)]
    ticket = store.ticket([c for changes, _ in units for c in changes])
    assert jobs.publish("batch", 0, units, ticket)
    assert jobs.status("batch")["cursor"] == 2
    assert store.read("grid", tomorrow).view.kwh == 32
    assert store.read("equipment:1", tomorrow).view.kwh is None
    store.finish_collection()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["unchanged", "corrected", "full", "other_full", "other", "other_home_full"])
async def test_response_across_commit_without_notification(setup_ha, monkeypatch, case):
    hass, url = await setup_ha(recorder=True)
    entity, day = await _source(hass, monkeypatch, "commit_fence")
    settings = {"energy": entity}
    if case.startswith("other"):
        entity, _ = await _source(hass, monkeypatch, "independent")
        settings["equipment"] = [entity]
    entry = await _install(hass, settings, history={"history_range": "custom", "history_start": str(day)})
    rt = entry.runtime_data
    await _history_done(hass, rt)
    admin = await token(hass, "Commit fence", GROUP_ID_ADMIN)
    request = {"type": "eleconomy/ui", "entry_id": entry.entry_id, "view": "timeline", "resolution": "day",
               "start": str(day), "end": str(day+timedelta(days=1))}
    reached, release = asyncio.Event(), Event()
    if case == "other_home_full":
        request = {"type": "eleconomy/ui", "entry_id": entry.entry_id, "view": "home_observed",
                   "periods": ["yesterday"]}
    timeline = getattr(ui_api, request["view"])

    def held(*args, **kwargs):
        response = timeline(*args, **kwargs)
        hass.loop.call_soon_threadsafe(reached.set)
        assert release.wait(5)
        return response

    async with ClientSession() as session, asyncio.timeout(10):
        with monkeypatch.context() as span:
            span.setattr(ui_api, request["view"], held)
            if case in ("unchanged", "corrected"):
                span.setattr(rt, "notify", lambda *args, **kwargs: None)
            pending = asyncio.create_task(command(session, url, admin, request))
            try:
                await reached.wait()
                if case != "unchanged":
                    await revise(hass, entity, day)
                attempt = rt._recover_window(get_instance(hass), rt.sources[entity], day, rt.store.zone, False, False)
                if case.endswith("full"):
                    span.setattr(nucleus_ha, "RECORDER_PROOF_BUDGET", 1)
                    with pytest.raises(Stale, match="budget"):
                        await attempt
                    assert rt.admission(rt.store.signal_scope(rt.sources[entity])) is None
                else:
                    await attempt
            finally:
                release.set()
                reply = await pending
        if case in ("corrected", "full"):
            assert not reply["success"] and reply["error"]["code"] == "eleconomy_changed"
        elif case == "other_home_full":
            assert reply["success"] and "yesterday" in reply["result"]
            assert (await command(session, url, admin, request))["success"]
        else:
            assert reply["success"] and reply["result"]["summary"]["kwh"] == "24"


@pytest.mark.asyncio
async def test_restart_contests_corrected_hour_without_manual_read(setup_ha, monkeypatch):
    hass, _ = await setup_ha(recorder=True)
    entity, day = await _source(hass, monkeypatch, "restart_recheck")
    entry = await _install(hass, {"energy": entity}, history={"history_range": "custom", "history_start": str(day)})
    await _history_done(hass, entry.runtime_data)
    cursor = entry.runtime_data.history_status["cursor"]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await revise(hass, entity, day)
    examined = asyncio.Queue()
    recover = runtime.Runtime._recover_window

    async def window(self, instance, source, requested, *args, **kwargs):
        await recover(self, instance, source, requested, *args, **kwargs)
        if requested == day and kwargs.get("recheck") is not None:
            review = await self.hass.async_add_executor_job(self.store.statistical_reviews, "grid")
            examined.put_nowait(review)

    monkeypatch.setattr(runtime.Runtime, "_recover_window", window)
    cold, _ = await setup_ha(restart_from=hass, recorder=True)
    rt = cold.config_entries.async_get_entry(entry.entry_id).runtime_data
    await _history_done(cold, rt)
    review = await asyncio.wait_for(examined.get(), 5)
    assert review["status"] == "contested" and review["day"] == str(day)
    observed, = unpack(review["observed"], 0)
    assert observed.cells[0].kwh == 2
    assert (await cold.async_add_executor_job(rt.store.read, "grid", day)).view.kwh is None
    assert rt.history_status["cursor"] == cursor


@pytest.mark.asyncio
async def test_correction_after_closed_recheck_is_detected_without_a_signal(setup_ha, monkeypatch):
    hass, _ = await setup_ha(recorder=True)
    entity, day = await _source(hass, monkeypatch, "late_closed")
    entry = await _install(hass, {"energy": entity}, history={"history_range": "custom", "history_start": str(day)})
    await _history_done(hass, entry.runtime_data)
    assert await hass.config_entries.async_unload(entry.entry_id)
    scanned = asyncio.Queue()
    sweep = runtime.Runtime._recheck_closed
    recover = runtime.Runtime._recover_window
    observed = {}
    examined = []
    after_startup = False

    async def watched(self, *args, **kwargs):
        await sweep(self, *args, **kwargs)
        scanned.put_nowait(kwargs["changed_only"])

    async def window(self, instance, source, requested, *args, **kwargs):
        await recover(self, instance, source, requested, *args, **kwargs)
        if after_startup and kwargs.get("recheck") is not None:
            examined.append(requested)
            review = await self.hass.async_add_executor_job(self.store.statistical_reviews, "grid")
            if review and review["status"] == "contested" and review["day"] == str(requested):
                group, = unpack(review["observed"], 0)
                observed[requested] = group.cells[0].kwh

    monkeypatch.setattr(runtime, "CURRENT_RECOVERY_INTERVAL", .10)
    monkeypatch.setattr(runtime.Runtime, "_recheck_closed", watched)
    monkeypatch.setattr(runtime.Runtime, "_recover_window", window)
    cold, _ = await setup_ha(restart_from=hass, recorder=True)
    rt = cold.config_entries.async_get_entry(entry.entry_id).runtime_data
    assert await asyncio.wait_for(scanned.get(), 10) is False
    assert not await cold.async_add_executor_job(rt.store.statistical_reviews, "grid")
    after_startup = True
    await revise(cold, entity, day)
    # A corrected cumulative point at 23:00 also changes the following
    # window's 00:00 delta. Check both commits before the latest receipt moves.
    expected = {day: 2, day+timedelta(days=1): 0}
    async with asyncio.timeout(5):
        while observed.keys() != expected.keys():
            assert await scanned.get() is True
    assert observed == expected
    assert examined == list(expected)


@pytest.mark.asyncio
async def test_corrected_older_index_rechecks_unchanged_hourly_rows(setup_ha, monkeypatch):
    hass, _ = await setup_ha(recorder=True)
    entity, day = await _source(hass, monkeypatch, "corrected_prefix")
    earlier = day-timedelta(days=1)
    await revise(hass, entity, earlier, hour=21, total=21, level=1030)
    entry = await _install(hass, {"energy": entity}, history={"history_range": "custom", "history_start": str(earlier)})
    await _history_done(hass, entry.runtime_data)
    assert await hass.config_entries.async_unload(entry.entry_id)
    swept = asyncio.Event()
    sweep = runtime.Runtime._recheck_closed

    async def watched(self, *args, **kwargs):
        await sweep(self, *args, **kwargs)
        swept.set()

    monkeypatch.setattr(runtime, "CURRENT_RECOVERY_INTERVAL", .10)
    monkeypatch.setattr(runtime.Runtime, "_recheck_closed", watched)
    cold, _ = await setup_ha(restart_from=hass, recorder=True)
    rt = cold.config_entries.async_get_entry(entry.entry_id).runtime_data
    await asyncio.wait_for(swept.wait(), 10)
    read = cold.async_add_executor_job
    before = (await read(rt.store.read, "grid", day)).view
    assert 0 < before.kwh < 24
    await revise(cold, entity, earlier, hour=21, total=21, level=1021)
    async with asyncio.timeout(5):
        while (await read(rt.store.read, "grid", day)).view.kwh != 24:
            await asyncio.sleep(.025)


@pytest.mark.asyncio
async def test_entry_reload_is_not_a_counter_origin(setup_ha):
    hass, _ = await setup_ha()
    entity = er.async_get(hass).async_get_or_create("sensor", "test", "reload_guard").entity_id
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    await report_delta(hass, entity, "100", "100.0001")
    await fresh(entry.runtime_data, Decimal("0.0001"))
    assert await hass.config_entries.async_reload(entry.entry_id)
    rt = entry.runtime_data
    await report_delta(hass, entity, "999", "999.0002")
    scope, series = rt.store.series(rt.epochs["energy"])
    async with asyncio.timeout(5):
        while (await hass.async_add_executor_job(rt.store.checkpoint, scope, series))[2] != "999.0002":
            await asyncio.sleep(.025)
    assert (await hass.async_add_executor_job(rt.store.read, scope, runtime.day_at(rt.now(), rt.store.zone))).view.kwh == (
        Fraction("0.0001"))


@pytest.mark.asyncio
async def test_core_boot_reopens_clean_unmarked_v7_counter(setup_ha):
    hass, _ = await setup_ha()
    entity = er.async_get(hass).async_get_or_create("sensor", "test", "unmarked_v7").entity_id
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    await report_delta(hass, entity, "100", "100.0001")
    rt = entry.runtime_data
    await fresh(rt, Decimal("0.0001"))
    path = rt.store.path

    async def write_unmarked_point():
        def fixture():
            with sqlite3.connect(path) as db:
                updated = db.execute(
                    "UPDATE state SET payload=json_set(payload,'$[0]',?) WHERE key GLOB 'point:*'",
                    ("0"*32,),
                )
                assert updated.rowcount == 1
        await asyncio.to_thread(fixture)

    cold, _ = await setup_ha(restart_from=hass, after_stop=write_unmarked_point)
    rt = cold.config_entries.async_get_entry(entry.entry_id).runtime_data
    await report_delta(cold, entity, "999", "999.0002")
    assert await fresh(rt, Decimal("0.0003"))


@pytest.mark.parametrize("case", ["same", "lost_signal", "unattested", "replacement"])
def test_hybrid_requalification_is_specific_to_a_new_attested_meter(tmp_path, case):
    store, _, old = setup(tmp_path, mode="hybrid")
    day = DAY-timedelta(days=1)
    previous = day-timedelta(days=1)
    ledger = NucleusLedger(store, "conso_api", 7)
    ledger.activate(METER, "first")
    ledger.attest_epochs(METER, [old])
    publish(store, old, previous, "9")
    before = store.read("grid", previous)
    if case == "lost_signal":
        store.barrier.contest("grid", "lost_signal")
    meter = METER if case == "same" else "00000000000002"
    ledger.activate(meter, "second")
    new = configure(store, [Source("energy", "second", "second", "energy", SCOPE)], bounds(day, store.zone)[0])["energy"]
    if case != "unattested":
        ledger.attest_epochs(meter, [new])
    now = bounds(DAY, store.zone)[0]
    window = ledger.reserve(now, "daily")
    rows = (DailyMeasurement(day, Decimal(10)),)
    if case != "replacement":
        with pytest.raises(Stale):
            ledger.complete(window, rows, now, meter)
        with store.transaction(write=False) as db:
            assert not store._remote_epochs(db)
        assert "grid" in store.barrier.review
        return
    assert ledger.complete(window, rows, now, meter)
    assert not ledger.complete(window, rows, now, meter)
    assert store.read("grid", previous) == before
    assert before.view.kwh == 9 and before.view.meter != store.read("grid", day).view.meter
    assert store.read("grid", day).view.kwh == 10
    with store.transaction(write=False) as db:
        assert store._remote_epochs(db) == (new,)
        assert "grid" not in store._session_state(db)["review"]
