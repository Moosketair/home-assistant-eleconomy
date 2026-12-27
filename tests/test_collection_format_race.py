"""The database opened is the one admitted, even after a competing publish."""

import sqlite3

import pytest

from custom_components.eleconomy.engine.model import Policy, Thresholds
from custom_components.eleconomy.nucleus.store import Store
from custom_components.eleconomy.nucleus_ha import HAStore, TransitionRequired


@pytest.mark.parametrize("namespace", [False, True])
@pytest.mark.parametrize("existing_id", [0x454C4E34, HAStore.application_id])
@pytest.mark.parametrize("wal", [False, True])
def test_older_format_winning_publication_is_refused(tmp_path, monkeypatch, namespace, existing_id, wal):
    class Older(HAStore):
        application_id = existing_id
        storage_version = 4

    path = tmp_path/"entry.nucleus.sqlite"
    options = dict(entry_id="test", zone="UTC", mode="local", policy=Policy(), thresholds=Thresholds())
    candidate = HAStore(path, **options)
    publish = HAStore._publish_namespace
    connect = Store._connection
    snapshot = {}
    writers = []

    def files():
        return {p.relative_to(tmp_path): (p.stat().st_mtime_ns, p.read_bytes())
                for p in (path.rglob("*") if path.is_dir() else tmp_path.glob(path.name+"*"))
                if p.is_file()}

    def publish_first(store, staged, target):
        if store is candidate:
            assert not path.exists()
            older = Older(path, **options)
            if namespace:
                older.initialize()
                database = older.path
            else:
                database = path
                older._create(database, "UTC", "local", "test")
            if wal:
                writer = sqlite3.connect(database)
                writers.append(writer)
                writer.execute("PRAGMA journal_mode=WAL")
                writer.execute("INSERT INTO state VALUES ('witness','true')")
                writer.commit()
                assert database.with_name(database.name+"-wal").exists()
            snapshot.update(files())
        return publish(store, staged, target)

    def forbid_write_open(store):
        assert store is not candidate, "Preflight must precede the live SQLite connection"
        return connect(store)

    monkeypatch.setattr(HAStore, "_publish_namespace", publish_first)
    monkeypatch.setattr(Store, "_connection", forbid_write_open)
    try:
        with pytest.raises(TransitionRequired):
            candidate.initialize()
        assert snapshot and snapshot == files()
    finally:
        for writer in writers:
            writer.close()


def test_empty_namespace_appearing_during_publication_is_preserved(tmp_path, monkeypatch):
    path = tmp_path/"entry.nucleus.sqlite"
    candidate = HAStore(path, entry_id="test", zone="UTC", mode="local",
                        policy=Policy(), thresholds=Thresholds())
    publish = HAStore._publish_namespace

    def preserve_winner(store, staged, target):
        target.mkdir()
        publish(store, staged, target)

    monkeypatch.setattr(HAStore, "_publish_namespace", preserve_winner)
    with pytest.raises(TransitionRequired, match="missing from its namespace"):
        candidate.initialize()
    assert list(tmp_path.iterdir()) == [path]
    assert not list(path.iterdir())
