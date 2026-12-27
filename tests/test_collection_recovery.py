"""Power cuts in disposable processes. Never inject an exception in lieu of a lost signal."""

from datetime import date
from decimal import Decimal
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from custom_components.eleconomy.engine.model import HOUR, Policy, Reading, Source, Thresholds, advance
from custom_components.eleconomy.nucleus.store import Stale
from custom_components.eleconomy.nucleus_ha import HAStore, TransitionRequired

DAY = date(1970, 1, 1)
METER = Source("energy", "sensor.meter", "registered-meter", "energy", "grid_import",
               semantics="total_increasing")
OTHER = Source("equipment:1", "sensor.other", "registered-other", "energy", "equipment:1",
               semantics="total_increasing")


def open_store(path):
    store = HAStore(path, entry_id="test", zone="UTC", mode="local",
                    policy=Policy(energy_gap=HOUR), thresholds=Thresholds())
    store.initialize()
    return store


def configured(path, *sources):
    store = open_store(path)
    store.begin_collection(sources)
    return store, store.configure(sources, 0, {}, None, {}, {}, {})


def samples(epoch, *values):
    return [(epoch, Reading(i*HOUR, Decimal(q))) for i, q in enumerate(values)]


def cut(path, phase):
    store = open_store(path)
    store.begin_collection((METER,))
    epoch = store.configure((METER,), 0, {}, None, {}, {}, {})["energy"]
    store.ingest(samples(epoch, 10, 11))
    # A local contradiction could be received and disappear before ANY SQLite
    # write, leaving exactly the same bytes as if no signal had arrived.
    if phase == "before-write":
        store.barrier.signal("grid")
        os._exit(71)
    store.ingest(samples(epoch, 10, 11, 12)[-1:],
                 before_commit=(lambda: os._exit(71)) if phase == "before-commit" else None)
    os._exit(71)


@pytest.mark.parametrize(("phase", "expected"), [
    ("before-write", 1), ("before-commit", 1), ("after-commit", 2),
])
def test_abrupt_loss_is_not_a_clean_stop(tmp_path, phase, expected):
    path = tmp_path / "entry.nucleus.sqlite"
    result = subprocess.run([sys.executable, "-B", "-m", "tests.test_collection_recovery", str(path), phase],
                            timeout=20, check=False)
    assert result.returncode == 71
    for _ in range(2):
        store = open_store(path)
        store.begin_collection((METER, OTHER))
        epochs = store.configure((METER, OTHER), 3*HOUR, {}, None, {}, {}, {})
        with pytest.raises(Stale):
            store.read("grid", DAY)
        # Inspect the retained historical record, not a current-service response.
        with store._tx() as db:
            row = db.execute("SELECT revision,payload FROM days WHERE scope='grid'").fetchone()
            assert store._decode(row, 0)[1].kwh == expected
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert db.execute("SELECT count(*) FROM sqlite_schema WHERE type='table'").fetchone() == (9,)
        store.ingest(samples(epochs["equipment:1"], 4, 6))
        assert store.read("equipment:1", DAY).view.kwh == 2
        store.finish_collection()


def test_failed_persistence_never_acknowledges_or_promotes(tmp_path):
    store = open_store(tmp_path / "entry.nucleus.sqlite")
    store.begin_collection((METER,))
    epoch = store.configure((METER,), 0, {}, None, {}, {}, {})["energy"]
    store.ingest(samples(epoch, 10, 11))
    prepared = store.prepared_read("grid", DAY)

    def full():
        raise sqlite3.OperationalError("database or disk is full")

    with pytest.raises(sqlite3.OperationalError):
        store.ingest(samples(epoch, *range(10, 31))[2:], before_commit=full)
    with pytest.raises(Stale):
        store.ingest(samples(epoch, 10, 11, 12)[-1:])
    with pytest.raises(Stale):
        store.deliver(prepared, pytest.fail)
    with pytest.raises(Stale):
        store.finish_collection()
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT count(*) FROM detail").fetchone() == (2,)


@pytest.mark.parametrize("failure", ["missing_jobs", "ioerr", "rollback_refused"])
def test_uncertain_repair_admission_keeps_the_entry_closed(tmp_path, failure):
    store, epochs = configured(tmp_path / "entry.nucleus.sqlite", METER, OTHER)
    store.ingest(samples(epochs["equipment:1"], 7, 9))
    prepared = store.prepared_read("equipment:1", DAY)
    store.barrier.signal("grid")

    if failure == "missing_jobs":
        # Structural fault in disposable storage, after a result was prepared.
        with sqlite3.connect(store.path) as db:
            db.execute("DROP TABLE jobs")

    with pytest.raises(sqlite3.Error):
        with store._tx(True, wait=False, repair_admission=True) as db:
            if failure == "missing_jobs":
                db.execute("SELECT * FROM jobs")
            elif failure == "ioerr":
                error = sqlite3.OperationalError("Synthetic SQLite I/O failure")
                error.sqlite_errorcode = sqlite3.SQLITE_IOERR
                raise error
            else:
                def deny(action, operation, *_):
                    if action == sqlite3.SQLITE_TRANSACTION and operation in ("COMMIT", "ROLLBACK"):
                        return sqlite3.SQLITE_DENY
                    return sqlite3.SQLITE_OK

                db.set_authorizer(deny)

    assert store.barrier.failed
    assert store.barrier.pending["grid"] == 1
    with pytest.raises(Stale):
        store.deliver(prepared, pytest.fail)
    with store._tx() as db:
        assert store._session_state(db)["active"] == store.session


def test_clean_drain_and_late_conflict(tmp_path):
    path = tmp_path / "entry.nucleus.sqlite"
    first = open_store(path)
    first.begin_collection((METER, OTHER))
    epochs = first.configure((METER, OTHER), 0, {}, None, {}, {}, {})
    first.ingest(samples(epochs["energy"], 10, 11) + samples(epochs["equipment:1"], 7, 9))
    first.finish_collection()
    store = open_store(path)
    store.begin_collection((METER, OTHER))
    store.configure((METER, OTHER), 2*HOUR, {}, None, {}, {}, {})
    assert store.read("grid", DAY).view.kwh == 1
    with pytest.raises(Stale):
        first.ingest(samples(epochs["energy"], 10, 11, 13)[-1:])
    prepared = store.prepared_read("grid", DAY)
    store.barrier.signal("grid")
    with pytest.raises(Stale):
        store.deliver(prepared, pytest.fail)
    assert store.read("equipment:1", DAY).view.kwh == 2
    store.ingest(samples(epochs["energy"], 9))
    with pytest.raises(Stale):
        store.read("grid", DAY)
    store.finish_collection()
    again = open_store(path)
    again.begin_collection((METER, OTHER))
    with pytest.raises(Stale):
        again.read("grid", DAY)
    assert again.read("equipment:1", DAY).view.kwh == 2
    again.finish_collection()


def test_exclusive_owner_and_pending_commit(tmp_path):
    path = tmp_path / "entry.nucleus.sqlite"
    first = open_store(path)
    first.begin_collection((METER,))
    second = open_store(path)
    with pytest.raises(BlockingIOError):
        second.begin_collection((METER,))
    with pytest.raises(Stale):
        second.read("grid", DAY)
    prepared = first.prepared_read("grid", DAY)
    first.barrier.signal("grid")
    with pytest.raises(Stale):
        first.finish_collection()
    first.barrier.committed(["grid"])
    with pytest.raises(Stale):
        first.deliver(prepared, pytest.fail)
    first.finish_collection()


@pytest.mark.parametrize("cut_at", range(1, 6))
def test_quarantine_survives_all_clean_cut_positions_and_raw_expiry(tmp_path, cut_at):
    path = tmp_path / "entry.nucleus.sqlite"
    store = open_store(path)
    store.begin_collection((METER,))
    epoch = store.configure((METER,), 0, {}, None, {}, {}, {})["energy"]
    events = samples(epoch, 1001, 970, 971, 972, 1002, 1003)
    events[2] = epoch, Reading(2*HOUR, None)
    store.ingest(events[:cut_at])
    store.purge(200*HOUR, era=0)
    store.finish_collection()
    store = open_store(path)
    store.begin_collection((METER,))
    store.configure((METER,), cut_at*HOUR, {}, None, {}, {}, {})
    store.ingest(events[cut_at:])
    # A cut immediately before the final point leaves no admissible pair.
    assert store.read("grid", DAY).view.kwh == (1 if cut_at < 5 else None)
    store.finish_collection()


@pytest.mark.parametrize("marker", [
    "1970-01-01T04:00:00Z", "1970-01-01T01:00:00", "1970-01-01T00:00:00Z", "invalid",
])
def test_bad_origin_never_releases_the_low_level(marker):
    previous = None
    amounts = []
    for i, index in enumerate((1001, 970, 971, 1002, 1003)):
        point = Reading(i*HOUR, Decimal(index), marker if i else None)
        previous, span, _ = advance(METER, previous, point, HOUR, Decimal(36))
        if span:
            amounts.append(span.value)
    assert amounts == [1]


def test_conditional_zero_never_reaches_a_measured_proof(tmp_path):
    store = open_store(tmp_path / "entry.nucleus.sqlite")
    store.begin_collection((METER,))
    epoch = store.configure((METER,), 0, {}, None, {}, {}, {})["energy"]
    store.ingest(samples(epoch, 20, 0, 1, 2, 20, 21))
    view = store.read("grid", DAY).view
    assert (view.kwh, view.support) == (1, ((4*HOUR, 5*HOUR),))
    store.finish_collection()


def test_conflicting_points_and_other_scope_in_one_commit(tmp_path):
    store = open_store(tmp_path / "entry.nucleus.sqlite")
    store.begin_collection((METER, OTHER))
    epochs = store.configure((METER, OTHER), 0, {}, None, {}, {}, {})
    events = samples(epochs["energy"], 100, 101)
    store.ingest(events + [(epochs["energy"], Reading(HOUR, Decimal("101.0005")))]
                 + samples(epochs["equipment:1"], 1, 2))
    with pytest.raises(Stale):
        store.read("grid", DAY)
    assert store.read("equipment:1", DAY).view.kwh == 1
    store.finish_collection()


@pytest.mark.parametrize("unknown", ["PRAGMA application_id=0x454c4e33", "PRAGMA user_version=1", "PRAGMA user_version=2",
                                     "PRAGMA user_version=3", "PRAGMA user_version=4", "PRAGMA user_version=9",
                                     "DELETE FROM state WHERE key='collection:v1'"])
def test_refuse_before_mutating_storage(tmp_path, unknown):
    namespace = tmp_path / "entry.nucleus.sqlite"
    path = open_store(namespace).path
    db = sqlite3.connect(path)
    db.execute(unknown)
    db.commit()
    db.close()
    before = path.read_bytes(), path.stat().st_mtime_ns
    with pytest.raises(TransitionRequired):
        open_store(namespace)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert list(namespace.iterdir()) == [path]


def test_unknown_version_only_in_wal_is_refused_without_checkpoint(tmp_path):
    namespace = tmp_path / "entry.nucleus.sqlite"
    path = open_store(namespace).path
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA user_version=9")
        db.commit()
        assert int.from_bytes(path.read_bytes()[60:64]) == HAStore.storage_version
        before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in namespace.iterdir()}
        with pytest.raises(TransitionRequired):
            open_store(namespace)
        assert before == {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in namespace.iterdir()}
    finally:
        db.close()


if __name__ == "__main__":
    cut(Path(sys.argv[1]), sys.argv[2])
