"""Recorder read cuts over linked inputs, and reset context before the window."""

from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

import pytest
from homeassistant.helpers.recorder import DATA_INSTANCE

from custom_components.eleconomy import recorder_port as port
from custom_components.eleconomy.engine.model import HOUR, Policy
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
