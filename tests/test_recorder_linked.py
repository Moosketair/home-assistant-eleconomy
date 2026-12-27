"""Recorder read cuts over linked inputs, and reset context before the window."""

import asyncio
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from functools import partial
from threading import Event
from types import SimpleNamespace

import pytest
from homeassistant.helpers.recorder import DATA_INSTANCE

from custom_components.eleconomy import nucleus_recorder, runtime as runtime_module
from custom_components.eleconomy import recorder_port as port
from custom_components.eleconomy.engine.model import Counter, CounterBoundary, CounterWindow, HOUR, Policy, Reading, bounds
from custom_components.eleconomy.nucleus.imports import Imports
from tests.test_collection_p1 import DAY, METER, UTC, recorder_cut  # noqa: F401
from tests.test_collection_recovery import configured, open_store

pytestmark = pytest.mark.ha
TOMORROW = DAY + timedelta(days=1)
HP = replace(METER, role="tariff:hp", entity="sensor.hp", identity="registered-hp")
HC = replace(METER, role="tariff:hc", entity="sensor.hc", identity="registered-hc")
LANES = (METER, HC, HP)


def linked(recorder_cut):
    hass = recorder_cut(hourly=[(h, 100 + 10*(h == 47), 10*(h == 47), None) for h in range(23, 48)])
    engine = hass.data[DATA_INSTANCE].engine
    with engine.begin() as writer:
        for ident, source, quantity in ((2, HP, 6), (3, HC, 4)):
            writer.exec_driver_sql("INSERT INTO statistics_meta VALUES(?,?, 'recorder',1,'energy','kWh')",
                                   (ident, source.entity))
            writer.exec_driver_sql("INSERT INTO statistics VALUES(?,?,?,?,NULL)", [
                (ident, h*3600, quantity*(h == 47), 100+quantity*(h == 47)) for h in range(23, 48)
            ])
    return hass, engine


def correct(writer):
    for ident, quantity in ((2, 5.8), (3, 4.2)):
        writer.exec_driver_sql("UPDATE statistics SET sum=?,state=? WHERE metadata_id=? AND start_ts=47*3600",
                               (quantity, 100+quantity, ident))


def recover(hass, sources=LANES):
    return port.fetch_batch(hass, [(port.fetch, (hass, s, Policy(), TOMORROW, UTC, False, 0), {})
                                   for s in sources])


def test_snapshot_deadline_aborts_raw_pages_without_a_window(recorder_cut, monkeypatch):
    hass = recorder_cut(raw=[(0, 100), (HOUR, 101), (2*HOUR, 102)])
    monkeypatch.setattr(port, "RAW_PAGE_SIZE", 1)
    clock = iter((0., .1, .6))
    monkeypatch.setattr(port, "monotonic", lambda: next(clock))
    with pytest.raises(port.SnapshotBudgetExceeded, match="snapshot budget"):
        port.fetch(hass, METER, Policy(energy_gap=HOUR), DAY, UTC, True, 0)


def test_statistics_retry_cannot_use_either_side_of_a_pending_index(recorder_cut, tmp_path):
    hass = recorder_cut(hourly=[(23, 1000, 0, None), (24, 1020, 20, None), (25, 1021, 21, None),
                                (26, 1022, 22, None)])
    point = Reading(24*HOUR, Decimal(1020), counter=Counter(Decimal(1000), 24*HOUR-1, broken="outlier"))
    boundary = CounterBoundary(TOMORROW, point, ((24, Decimal(1020)),))
    store, epochs = configured(tmp_path/"pending", METER)
    window = port.RecorderWindow()
    window.physical_cut = CounterWindow(None, boundary)
    epoch = epochs[METER.role]
    store.import_window(epoch, TOMORROW, window, commit_guard=nullcontext)
    statistics = port.fetch(hass, METER, Policy(max_kw=Decimal(36)), TOMORROW, UTC, False, 0)
    assert sum(s.value for s in statistics["statistics"]) == 22
    store.import_window(epoch, TOMORROW, statistics, commit_guard=nullcontext)
    assert store.read("grid", TOMORROW).view.kwh == 1
    assert store.recorder_boundary(epoch) == boundary
    store.finish_collection()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["statistics", "timeout", "pending"])
async def test_history_budget_recovers_from_saved_cursor_without_splitting_linked_day(
        recorder_cut, tmp_path, monkeypatch, case):
    hass, _ = linked(recorder_cut)
    instance = hass.data[DATA_INSTANCE]
    path = tmp_path/"resumed"
    store, epochs = configured(path, *LANES)
    now = bounds(TOMORROW, UTC)[1] + HOUR
    request = {"id": "resume", "first": str(DAY-timedelta(days=43)), "end": str(TOMORROW+timedelta(days=1)),
               "range": "custom", "correct": True}
    params = nucleus_recorder._parameters(SimpleNamespace(epochs=epochs), request, LANES)
    jobs = Imports(store)
    jobs.start("resume", params, era=0)
    days = [DAY+timedelta(days=i) for i in range(-43, 2 if case == "pending" else 3)]
    jobs.plan("resume", [(day, "grid", lane.role) for day in days for lane in LANES], era=0)
    jobs.publish("resume", 0, [([], "missing")]*3, store.ticket([]))
    jobs.stop("resume", "interrupted", era=0)
    boundary = None
    if case == "pending":
        point = Reading(47*HOUR, Decimal(110), counter=Counter(Decimal(100), 47*HOUR-1, broken="outlier"))
        boundary = CounterBoundary(TOMORROW, point, ((47, Decimal(110)),))
        window = port.RecorderWindow()
        window.physical_cut = CounterWindow(None, boundary)
        store.import_window(epochs[METER.role], TOMORROW, window, commit_guard=nullcontext)
    store.finish_collection()
    store, epochs = configured(path, *LANES)
    jobs = Imports(store)

    async def execute(operation, *args):
        return operation(*args)

    async def accept(*args):
        return True

    async def persist():
        pass

    hass.async_add_executor_job = instance.async_add_executor_job = execute
    instance.auto_purge, instance.keep_days = True, 2
    flags = SimpleNamespace(
        hass=hass, store=store, sources={s.entity: s for s in LANES}, epochs=epochs, stopping=Event(), invalid=set(),
        configured_history_request=request, recorder_history={}, recorder_replay_lock=asyncio.Lock(),
        now=lambda: now, replay_ready=lambda: True, commit_history=execute, notify=lambda *a, **k: None,
        recorder_generation=lambda _: 0, replacement_since=lambda _: 0, remember_recorder=lambda *args: None,
        persist_recorder_history=persist, pin_recorder_window=accept, recorder_commit_guard=lambda _: nullcontext(),
    )
    readings = []
    fetch_batch = port.fetch_batch
    raw_states = port._raw_states
    hourly = port.hourly_statistics
    target_start, target_end = bounds(TOMORROW, UTC)

    def batch(core, requests):
        readings.append([(args[3], args[1].role, args[5]) for _, args, _ in requests])
        if len(requests) > len(LANES):
            raise port.SnapshotBudgetExceeded("fixture large batch")
        return fetch_batch(core, requests)

    def raw(core, entity, start, end, **kwargs):
        if kwargs["window_start"] == target_start:
            raise port.SnapshotBudgetExceeded("fixture dense prefix")
        return raw_states(core, entity, start, end, **kwargs)

    def statistics(core, entity, start, end, **kwargs):
        if case == "timeout" and end == target_end:
            raise port.SnapshotBudgetExceeded("fixture slow statistics")
        return hourly(core, entity, start, end, **kwargs)

    monkeypatch.setattr(nucleus_recorder, "recorder_identity_binding", lambda _, source: (source.identity, 0, 0))
    monkeypatch.setattr(nucleus_recorder, "fetch_batch", batch)
    monkeypatch.setattr(port, "_raw_states", raw)
    monkeypatch.setattr(port, "hourly_statistics", statistics)
    await nucleus_recorder.replay(flags, request)
    progress = jobs.status("resume")
    assert progress["cursor"] == progress["total"] == len(days)*len(LANES)
    assert progress["status"] == "partial"
    assert readings[0][0][0] == days[1] and any(len(batch) > len(LANES) for batch in readings)
    target = [batch for batch in readings if batch[0][0] == TOMORROW]
    assert target == [[(TOMORROW, source.role, raw) for source in LANES] for raw in (True, False)]
    assert [store.recorder_boundary(epochs[s.role]) for s in LANES] == [boundary, None, None]
    view = store.read("grid", TOMORROW).view
    if case == "timeout":
        assert view.kwh is None
        assert progress["outcome_counts"]["snapshot_timeout"] == len(LANES)
        assert all(row["snapshot_timeout_days"] == [str(TOMORROW)] for row in progress["report_by_source"].values())
    elif case == "pending":
        assert view.kwh == 0
        assert not view.alternative
        flags.history_reset, flags._closed_request, flags._closed_stamps = {}, None, {}
        flags._closed_batches = runtime_module.Runtime._closed_batches
        flags._recover_window = partial(runtime_module.Runtime._recover_window, flags)
        flags.recorder_history = {str(epochs[s.role]): {
            "entity": s.entity, "epoch": epochs[s.role], "binding": [s.identity, 0, 0],
            "series": [i, "kWh"], "since": 0,
        } for i, s in enumerate((METER, HP, HC), 1)}
        monkeypatch.setattr(runtime_module, "recorder_identity_binding",
                            lambda _, source: (source.identity, 0, 0))
        await runtime_module.Runtime._recheck_closed(flags, instance, {"grid": LANES}, TOMORROW+timedelta(days=1))
        assert (METER.role, TOMORROW) in flags._closed_stamps
        assert store.read("grid", TOMORROW).view.kwh == 0
        assert jobs.status("resume") == progress
    else:
        assert view.kwh == 10
        assert {g.series.category for g in view.alternative} == {"hp", "hc"}
        assert progress["published"] == len(LANES)
    count = len(readings)
    store.finish_collection()
    store, epochs = configured(path, *LANES)
    flags.store, flags.epochs = store, epochs
    await nucleus_recorder.replay(flags, request)
    assert len(readings) == count and Imports(store).status("resume") == progress
    store.finish_collection()


def test_independent_windows_cannot_attest_a_partition(recorder_cut, tmp_path):
    hass, engine = linked(recorder_cut)
    path = tmp_path/"linked.nucleus.sqlite"
    store, epochs = configured(path, *LANES)
    for source in LANES:
        if source == HP:
            with engine.begin() as writer:
                correct(writer)
        result = port.fetch(hass, source, Policy(), TOMORROW, UTC, False, 0)
        store.import_window(epochs[source.role], TOMORROW, result, commit_guard=nullcontext)
    store.finish_collection()
    view = open_store(path).read("grid", TOMORROW).view
    assert view.kwh == 10 and not view.alternative


@pytest.mark.parametrize("scope", ["grid", "site_load"])
@pytest.mark.parametrize("correction", [False, True])
def test_first_common_snapshot_after_independent_imports(recorder_cut, tmp_path, scope, correction):
    hass, engine = linked(recorder_cut)
    sources = tuple(replace(s, scope=scope, regime="hphc") for s in LANES)
    store, epochs = configured(tmp_path/"linked.nucleus.sqlite", *sources)
    for source in sources:
        window = port.fetch(hass, source, Policy(), TOMORROW, UTC, False, 0)
        store.import_window(epochs[source.role], TOMORROW, window, commit_guard=nullcontext)
    before = store.read(scope, TOMORROW)
    assert before.view.kwh == 10 and not before.view.alternative
    if correction:
        with engine.begin() as writer:
            correct(writer)
    windows = [(epochs[s.role], w) for s, w in zip(sources, recover(hass, sources), strict=True)]
    store.import_windows(TOMORROW, windows, commit_guard=nullcontext)
    after = store.read(scope, TOMORROW)
    assert after.view.kwh == 10
    if not correction:
        assert {g.series.category: sum(c.kwh for c in g.cells) for g in after.view.alternative} == {"hp": 6, "hc": 4}
        assert store.statistical_reviews(scope) is None
        return
    assert not after.view.alternative
    reviews = store.statistical_reviews(scope)["reviews"]
    assert {r["published"][0][0][4] for r in reviews} == {"hp", "hc"}
    for review in reviews:
        assert store.withdraw_statistics(scope, review["id"])["status"] == "withdrawn"
        assert review["revision"] == after.revision


@pytest.mark.parametrize("commit", [False, True])
def test_linked_reader_survives_native_write(recorder_cut, tmp_path, monkeypatch, commit):
    hass, engine = linked(recorder_cut)
    original = port.hourly_statistics
    connections = []
    writer = engine.connect()
    correct(writer)

    def read(core, entity, *args, **kwargs):
        connections.append(kwargs["session"].connection().connection.driver_connection)
        result = original(core, entity, *args, **kwargs)
        if entity == HC.entity:
            writer.commit() if commit else writer.rollback()
        return result

    with writer, monkeypatch.context() as gate:
        gate.setattr(port, "hourly_statistics", read)
        first = recover(hass)
    assert len(connections) == 3 and all(c is connections[0] for c in connections)
    second = recover(hass)
    for i, batch in enumerate((first, second)):
        path = tmp_path/f"linked-{i}.nucleus.sqlite"
        store, epochs = configured(path, *LANES)
        windows = [(epochs[s.role], window) for s, window in zip(LANES, batch, strict=True)]
        store.import_windows(TOMORROW, windows, commit_guard=nullcontext)
        store.finish_collection()
        view = open_store(path).read("grid", TOMORROW).view
        amounts = {g.series.category: sum(c.kwh for c in g.cells) for g in view.alternative}
        assert view.kwh == 10
        assert amounts == ({"hp": Fraction("5.8"), "hc": Fraction("4.2")} if commit and i else {"hp": 6, "hc": 4})


def test_recertify_only_matching_evidence_and_keep_links_on_absence(recorder_cut, tmp_path):
    hass, engine = linked(recorder_cut)
    store, epochs = configured(tmp_path/"linked.nucleus.sqlite", *LANES)

    def publish(sources=LANES, guard=nullcontext):
        windows = [(epochs[s.role], w) for s, w in zip(sources, recover(hass, sources), strict=True)]
        return store.import_windows(TOMORROW, windows, commit_guard=guard)

    @contextmanager
    def reject():
        raise RuntimeError("abort")
        yield

    for source in LANES:
        publish([source])
    assert not store.read("grid", TOMORROW).view.alternative
    with pytest.raises(RuntimeError, match="abort"):
        publish(guard=reject)
    assert not store.read("grid", TOMORROW).view.alternative
    assert publish() == 1
    before = store.read("grid", TOMORROW)
    assert len(before.view.alternative) == 2
    assert publish() == publish([METER, HP]) == 0
    assert store.read("grid", TOMORROW) == before
    with engine.begin() as writer:
        correct(writer)
    publish()
    assert not store.read("grid", TOMORROW).view.alternative
    reviews = store.statistical_reviews("grid")["reviews"]
    assert {r["published"][0][0][4] for r in reviews} == {"hp", "hc"}
    for review in reviews:
        assert review["published"][0][0][-1] == before.view.native[0].series.recorder_cut
        assert review["published"][0][0][-1] != review["observed"][0][0][-1]
        assert store.withdraw_statistics("grid", review["id"])["status"] == "withdrawn"


@pytest.mark.parametrize("reset_hour", [5, 22, 23, 24])
def test_valid_reset_rebases_the_prefix_without_counting_transition(recorder_cut, reset_hour):
    marker = reset_hour*3600
    values = [(h, 100+h, h, None) for h in range(reset_hour)]
    values += [(h, h-reset_hour, h, marker) for h in range(reset_hour, 48)]
    hass = recorder_cut(hourly=values)
    window = port.fetch(hass, METER, Policy(), TOMORROW, UTC, False, 0)
    assert [(s.start, s.value) for s in window.get("statistics", ())] == [
        (h*HOUR, 1) for h in range(max(24, reset_hour+1), 48)]


@pytest.mark.parametrize("valid", [False, True])
def test_prefix_is_scoped_to_the_reader_and_forgets_no_veto(recorder_cut, valid):
    marker = 46*3600
    values = [(h, 100+h, h, marker if h == 24 and not valid else None) for h in range(46)]
    values += [(h, h-46, h, marker) for h in range(46, 72)]
    hass = recorder_cut(hourly=values)
    requests = [(port.fetch, (hass, METER, Policy(), DAY+timedelta(days=i), UTC, False, 0), {})
                for i in range(3)]
    cold = [reader(*args, **kwargs) for reader, args, kwargs in requests]
    assert port.fetch_batch(hass, requests) == cold
    assert len(cold[-1].get("statistics", ())) == (24 if valid else 0)
    with hass.data[DATA_INSTANCE].engine.begin() as writer:
        writer.exec_driver_sql("UPDATE statistics SET last_reset_ts=NULL")
    assert not port.fetch_batch(hass, requests)[-1].get("statistics")
