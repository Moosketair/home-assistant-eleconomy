"""Reproductions of the remaining collection P1s, on synthetic data only."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest

from custom_components.eleconomy import recorder_port
from custom_components.eleconomy.engine.model import HOUR, Policy, Reading, instant
from custom_components.eleconomy.nucleus.store import Stale
from tests.test_collection_recovery import DAY, METER, OTHER, configured, open_store, samples
from tests.test_ha import ENERGY

pytestmark = pytest.mark.ha
UTC = ZoneInfo("UTC")
DAY_HOURS = 24 * HOUR


@pytest.fixture
def recorder_cut(monkeypatch, tmp_path):
    """Run the actual Recorder queries against a minimal SQLite schema."""
    from homeassistant.components import recorder
    from homeassistant.components.recorder import history
    from homeassistant.helpers.recorder import DATA_INSTANCE
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(f"sqlite:///{tmp_path/'recorder.sqlite'}")
    with engine.begin() as db:
        assert db.exec_driver_sql("PRAGMA journal_mode=WAL").scalar_one() == "wal"
        for ddl in (
            "CREATE TABLE statistics_meta(id INTEGER,statistic_id,source,has_sum INTEGER,"
            "unit_class,unit_of_measurement)",
            "CREATE TABLE statistics(metadata_id INTEGER,start_ts REAL,sum REAL,state REAL,last_reset_ts REAL)",
            "CREATE TABLE states_meta(metadata_id INTEGER,entity_id)",
            "CREATE TABLE state_attributes(attributes_id INTEGER,shared_attrs)",
            "CREATE TABLE states(metadata_id INTEGER,last_updated_ts REAL,state_id,state,attributes_id)",
        ):
            db.exec_driver_sql(ddl)
        db.exec_driver_sql("INSERT INTO statistics_meta VALUES(1,?,'recorder',1,'energy','kWh')", (METER.entity,))
        db.exec_driver_sql("INSERT INTO states_meta VALUES(1,?)", (METER.entity,))
        db.exec_driver_sql("INSERT INTO state_attributes VALUES(1,?)", (json.dumps(ENERGY),))
    instance = NS(engine=engine, get_session=sessionmaker(engine),
                  recorder_runs_manager=NS(current=NS(start=instant(0)), first=None))
    hass = Mock(data={DATA_INSTANCE: instance})
    monkeypatch.setattr(recorder, "get_instance", lambda _: instance)

    def install(*, hourly=(), raw=(), restarted_at=None):
        if restarted_at is not None:
            run = instance.recorder_runs_manager
            run.current.start = instant(restarted_at)
            run.first = NS(start=instant(0), end=run.current.start, closed_incorrect=True)
        with engine.begin() as db:
            if hourly:
                db.exec_driver_sql("INSERT INTO statistics VALUES(1,?,?,?,?)", [
                    (h*3600, total, index, marker) for h, index, total, marker in hourly])
            states = []
            for ordinal, (at, q, *marker) in enumerate(raw, 2):
                attributes = {**ENERGY, "last_reset": marker[0]} if marker else ENERGY
                db.exec_driver_sql("INSERT INTO state_attributes VALUES(?,?)", (ordinal, json.dumps(attributes)))
                db.exec_driver_sql("INSERT INTO states VALUES(1,?,?,?,?)", (at/1_000_000, ordinal, str(q), ordinal))
                states.append(NS(last_updated=instant(at), state=str(q), attributes=attributes))
        monkeypatch.setattr(history, "get_significant_states", lambda _, lo, hi, *a, **k: {
            METER.entity: [s for s in states if lo < s.last_updated < hi]})
        return hass

    yield install
    engine.dispose()


def test_mixed_recorder_window_keeps_cut_when_native_writer_commits(recorder_cut, monkeypatch):
    from homeassistant.helpers.recorder import DATA_INSTANCE

    hass = recorder_cut(raw=[(0, 100), (HOUR, 101)], hourly=[
        (0, 100, 0, None), (1, 101, 1, None),
    ])
    engine = hass.data[DATA_INSTANCE].engine
    state_spans = recorder_port.state_spans

    def commit_after_raw(*args, **kwargs):
        result = state_spans(*args, **kwargs)
        with engine.begin() as db:
            db.exec_driver_sql("UPDATE states SET state='102' WHERE last_updated_ts=3600")
            db.exec_driver_sql("UPDATE statistics SET state=102, sum=2 WHERE start_ts=3600")
        return result

    policy = Policy(energy_gap=HOUR)
    with monkeypatch.context() as gate:
        gate.setattr(recorder_port, "state_spans", commit_after_raw)
        older = recorder_port.fetch(hass, METER, policy, DAY, UTC, True, 0)
    newer = recorder_port.fetch(hass, METER, policy, DAY, UTC, True, 0)
    for window, delta in ((older, 1), (newer, 2)):
        assert {k: [span.value for span in v] for k, v in window.items()} == {
            "recorder": [delta], "statistics": [delta],
        }


@pytest.mark.parametrize("first_level", [20, 9, None])
def test_future_reset_cannot_become_attested_at_midnight(recorder_cut, first_level):
    marker = 23*3600 - 1800
    hass = recorder_cut(hourly=[
        (21, 20, 100, None), (22, first_level, 100, marker), (23, 0, 100, marker), (24, 1, 101, marker),
        (25, 20, 120, marker), (26, 21, 121, marker),
    ])
    for day in (DAY + timedelta(days=1), DAY, DAY + timedelta(days=1)):
        window = recorder_port.fetch(hass, METER, Policy(), day, UTC, False, 0)
        if day > DAY:
            assert [(s.start, s.value) for s in window.get("statistics", ())] == [(26*HOUR, 1)]


def test_recorder_can_recover_successive_days_after_31_days(recorder_cut, monkeypatch):
    monkeypatch.setattr(recorder_port, "RAW_PAGE_SIZE", 2)
    first = 32 * 24
    hass = recorder_cut(hourly=[
        (h, 100 + h - first, h - first, None) for h in range(first-1, first+48)
    ], raw=[(0, 100), (first*HOUR, 100), ((first+1)*HOUR, 101),
            ((first+24)*HOUR, 101), ((first+25)*HOUR, 102)])
    for offset in (32, 33, 32):
        day = DAY + timedelta(days=offset)
        window = recorder_port.fetch(hass, METER, Policy(energy_gap=HOUR), day, UTC, True, 0)
        assert [(s.start, s.value) for s in window.get("recorder", ())] == [(offset*DAY_HOURS, 1)]
        assert sum(s.value for s in window.get("statistics", ())) == 24


def test_raw_budget_preserves_autonomous_statistics(recorder_cut, monkeypatch):
    first = 32 * 24
    hass = recorder_cut(hourly=[(h, 100 + h - first, h - first, None) for h in range(first-1, first+48)],
                        raw=[(0, 100), (first*HOUR, 100), ((first+1)*HOUR, 101), ((first+2)*HOUR, 102)])
    monkeypatch.setattr(recorder_port, "MAX_STATES", 3)
    monkeypatch.setattr(recorder_port, "RAW_PAGE_SIZE", 2)
    for offset in (32, 33):
        day = DAY + timedelta(days=offset)
        coverage = recorder_port.fetch_current(hass, METER, Policy(energy_gap=HOUR), day, UTC,
                                               True, 0, (offset+1)*DAY_HOURS)
        assert coverage.raw_limited and set(coverage) == {"statistics"}
        assert sum(s.value for s in coverage["statistics"]) == 24


def test_future_reset_cannot_be_reintroduced_after_gap_purge_and_restart(tmp_path):
    path = tmp_path/"entry.nucleus.sqlite"
    store, epochs = configured(path, METER)
    e = epochs["energy"]
    false = instant(2*HOUR).isoformat()
    store.ingest([(e, Reading(0, Decimal(20), false)), (e, Reading(HOUR, None))])
    store.purge(200*HOUR, era=0)
    store.finish_collection()
    store = open_store(path)
    store.begin_collection((METER,))
    store.configure((METER,), HOUR, {}, None, {}, {}, {})
    store.ingest([(e, Reading(h*HOUR, Decimal(q), false)) for h, q in ((2, 0), (3, 1), (4, 20), (5, 21))])
    assert store.read("grid", DAY).view.support == ((4*HOUR, 5*HOUR),)
    # A genuinely later dated origin still admits the next legitimate rise.
    good = instant(6*HOUR).isoformat()
    store.ingest([(e, Reading(6*HOUR, Decimal(0), good)), (e, Reading(7*HOUR, Decimal(2), good))])
    assert store.read("grid", DAY).view.kwh == 3
    store.finish_collection()


def test_role_remapping_keeps_the_review_in_both_scopes(tmp_path):
    path = tmp_path/"entry.nucleus.sqlite"
    first, epochs = configured(path, METER)
    first.ingest(samples(epochs["energy"], 19, 20))
    first.abandon_collection()
    moved = replace(METER, role="equipment:2", scope="equipment:2")
    store = open_store(path)
    store.begin_collection((moved,))
    epoch = store.configure((moved,), DAY_HOURS, {}, None, {}, {}, {})["equipment:2"]
    store.ingest([(epoch, Reading(h*HOUR, Decimal(q))) for h, q in ((24, 1), (25, 20))])
    assert store.barrier.review == {"grid": "lost_signal", "equipment:2": "identity"}
    with pytest.raises(Stale):
        store.read("equipment:2", DAY+timedelta(days=1))
    store.finish_collection()


@pytest.mark.parametrize("interrupted", [True, False])
def test_new_registry_id_does_not_prove_a_different_meter(tmp_path, interrupted):
    path = tmp_path/"entry.nucleus.sqlite"
    first, epochs = configured(path, METER)
    first.ingest(samples(epochs["energy"], 19, 20))
    # On a real restart a competing signal may have been lost before writing.
    if interrupted:
        first.abandon_collection()
    else:
        first.finish_collection()
    alias = replace(METER, entity="sensor.alias_meter", identity="registered-alias")
    store = open_store(path)
    store.begin_collection((alias, OTHER))
    epochs = store.configure((alias, OTHER), DAY_HOURS, {}, "confirmation", {"energy": DAY_HOURS}, {}, {})
    store.ingest([(epochs["energy"], Reading(h*HOUR, Decimal(q))) for h, q in ((24, 1), (25, 20))]
                 + [(epochs["equipment:1"], Reading(h*HOUR, Decimal(q))) for h, q in ((24, 7), (25, 8))])
    assert store.read("equipment:1", DAY+timedelta(days=1)).view.kwh == 1
    with pytest.raises(Stale):
        store.read("grid", DAY+timedelta(days=1))
    with store._tx() as db:
        assert db.execute("SELECT count(*) FROM days WHERE scope='grid'").fetchone() == (1,)
    store.finish_collection()
