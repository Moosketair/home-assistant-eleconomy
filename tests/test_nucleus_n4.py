"""Transition integrity and gateway replay on disposable SQLite files."""

import asyncio
from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal
import json
from os import link
import sqlite3
from unittest.mock import patch

import pytest

from custom_components.eleconomy.engine.gateways import Credentials, MyElectricalData
from custom_components.eleconomy.engine.model import HOUR, Source, Span, bounds
from custom_components.eleconomy.engine.schema import CATALOG_DDL
from custom_components.eleconomy.nucleus.imports import Imports
from custom_components.eleconomy.nucleus_ha import HAFinance, TransitionRequired
from custom_components.eleconomy.nucleus_remote import NucleusLedger
from custom_components.eleconomy.transition import V10, initialize, legacy_kind
from tests.nucleus_fixture import configure, publish_day, store_at
from tests.test_completion import FixtureTransport, METER, TOKEN, fixture_measure

DAY = date(2026, 12, 1)
SOURCE = Source("energy", "sensor.meter", "registered-meter", "energy", "grid_import")
REQUEST = {"id": "confirmed-rebuild", "end": str(DAY)}


def old_db(path, zone, *, invalid=False):
    a = bounds(DAY-timedelta(days=70), zone)[0]
    with sqlite3.connect(path) as old:
        old.executescript(f"PRAGMA application_id={V10}; PRAGMA user_version=10; "
                          "CREATE TABLE settings(key,value); CREATE TABLE epochs(role,id,source,suspended,opened,closed); "
                          "CREATE TABLE profiles(payload); INSERT INTO profiles VALUES('not a source');")
        for ddl in CATALOG_DDL:
            old.execute(ddl)
        old.execute("INSERT INTO contracts VALUES(1,?)", (a,))
        old.execute("INSERT INTO contract_revisions VALUES (?,1,1,?,'contract',NULL,'base',NULL,NULL,?)",
                    (a, a, json.dumps({"supplier": "Fixture", "monthly": "31",
                                      "prices": {"base": "invalid" if invalid else ".25"}})))


def test_v10_only_publishes_verified_catalogue_and_recovers_after_interruption(tmp_path):
    old, new = (tmp_path/f"entry{suffix}.sqlite" for suffix in ("", ".nucleus"))
    store = store_at(new)
    store.transitioned = True
    config = {"mode": "local", "sources": [asdict(SOURCE)]}
    old_db(old, store.zone)
    before = old.read_bytes()
    with patch.object(store, "_catalog", side_effect=ValueError("injected abort before commit")):
        with pytest.raises(ValueError):
            initialize(store, old, config, None, REQUEST)
    assert not new.exists() and old.read_bytes() == before
    request, *_ = initialize(store, old, config, None, REQUEST)
    assert request == REQUEST
    stage_alias = new.with_name(".nucleus-init-interrupted")
    link(new, stage_alias)
    clone = store_at(new)
    clone.transitioned = True
    assert initialize(clone, old, config, None, {"id": "retry", "end": "2027-01-01"})[0] == REQUEST
    assert not stage_alias.exists() and new.stat().st_nlink == 1
    with clone.transaction(write=False) as db:
        assert not db.execute("SELECT * FROM days").fetchall() and not db.execute("SELECT * FROM jobs").fetchall()
        assert db.execute("SELECT count(*) FROM finance_commands").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM contracts").fetchone() == (1,)
    clone.entry_id = "another-entry"
    with pytest.raises(TransitionRequired, match="another entry"):
        clone.initialize()
    assert old.read_bytes() == before


def test_incompatible_and_invalid_catalogue_do_not_initialize(tmp_path):
    old = tmp_path/"entry.sqlite"
    store = store_at(tmp_path/"entry.nucleus.sqlite")
    store.transitioned = True
    old_db(old, store.zone, invalid=True)
    before = old.read_bytes()
    assert legacy_kind(old) == "v10"
    with pytest.raises(ValueError):
        initialize(store, old, {"mode": "local", "sources": [asdict(SOURCE)]}, None, REQUEST)
    assert not store.pending_path.exists() and old.read_bytes() == before
    old.rename(tmp_path/"incompatible-backup")
    old.write_bytes(b"Unknown format")
    assert legacy_kind(old) == "incompatible"
    with pytest.raises(ValueError):
        initialize(store, old, {"mode": "local", "sources": [asdict(SOURCE)]}, None, REQUEST)
    assert old.read_bytes() == b"Unknown format" and not store.pending_path.exists()


@pytest.mark.parametrize("mode", ["enedis", "hybrid"])
def test_reconstruction_uses_only_synthetic_gateway_and_keeps_quota_and_progress(tmp_path, mode):
    old, new = (tmp_path/f"entry{suffix}.sqlite" for suffix in ("", ".nucleus"))
    store = store_at(new, mode=mode)
    store.transitioned = True
    old_db(old, store.zone)
    now = bounds(DAY, store.zone)[0]
    old_ledger = NucleusLedger(store, MyElectricalData.name, 35)
    digest = old_ledger._digest("ab"*32, METER)
    with sqlite3.connect(old) as db:
        db.executemany("INSERT INTO settings VALUES(?,?)", [
            ("remote_salt", "ab"*32), ("remote_meter", digest),
            ("remote_state:myelectricaldata", json.dumps({
                "next": now+HOUR, "job": "must-not-replay", "serial": 51, "cursor": "2026-09-01",
            })),
        ])
    before = old.read_bytes()
    config = {"mode": mode, "sources": [asdict(SOURCE)] if mode == "hybrid" else [],
              "remote": {"gateway": MyElectricalData.name, "history": 35, "credential_id": "ref"}}
    initialize(store, old, config, METER, REQUEST)
    ledger = NucleusLedger(store, MyElectricalData.name, 35)
    ledger.activate(METER, "ref")
    assert ledger.reserve(now) is None and not ledger.check_meter("00000000000002")
    day = DAY-timedelta(days=1)
    if config["sources"]:
        epoch = configure(store, (SOURCE,), now)["energy"]
        ledger.attest_epochs(METER, [epoch])
        a, b = bounds(day, store.zone)
        publish_day(store, epoch, day, "recorder", [Span(a,b,Decimal(9))])
    else:
        store.close(now, era=store.era())
    request = ledger.reserve(now+HOUR)
    assert request.serial == 1 and (request.end-request.start).days == 31
    transport = FixtureTransport((200, None, {"success": True, "data": fixture_measure(day, "10000")}))
    gateway = MyElectricalData(transport, Credentials(METER, TOKEN))
    rows = asyncio.run(gateway.read(request.kind, request.start, request.end, historical=True))
    assert ledger.complete(request, rows, now+HOUR, METER)
    assert not ledger.complete(request, rows, now+HOUR, METER)
    job = REQUEST["id"]+":enedis"
    progress = Imports(store).status(job)
    assert progress["cursor"] == 31 and progress["percent"] < 100 and progress["published"] == 1
    reopened = store_at(new, mode=mode)
    reopened.transitioned = True
    reopened.initialize()
    ledger = NucleusLedger(reopened, MyElectricalData.name, 35)
    assert ledger.reserve(now+12*HOUR) is None
    last = ledger.reserve(now+13*HOUR)
    assert last.end == request.start and (last.end-last.start).days == 4
    ledger.fail(last, "unavailable", now+13*HOUR)
    assert Imports(reopened).status(job)["percent"] == 99
    reopened.verify_imports()
    result = Imports(reopened).status(job)
    assert (result["status"], result["percent"], result["missing_days"], result["days_with_cost"]) == ("partial", 100, 34, 1)
    row, = HAFinance(reopened).history("grid_import", day, DAY)["days"]
    assert row["kwh"] == 10 and row["justified_energy"] == Decimal("2.50")
    if mode == "hybrid":
        assert row["local_reference"]["kwh"] == 9 and row["local_reference"]["difference_kwh"] == 1
    assert old.read_bytes() == before
