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
from custom_components.eleconomy.transition import V10, initialize, legacy_kind, recover
from tests.nucleus_fixture import configure, publish_day, store_at
from tests.test_completion import FixtureTransport, METER, TOKEN, fixture_measure

DAY = date(2026, 12, 1)
SOURCE = Source("energy", "sensor.meter", "registered-meter", "energy", "grid_import")
REQUEST = {"id": "confirmed-rebuild", "end": str(DAY)}
APPROVAL = "a1"*16
REFERENCE = "b2"*16


def local_config():
    return {"mode": "local", "sources": [asdict(SOURCE)], "confirmation": APPROVAL}


def old_db(path, zone, *, invalid=False, approval=APPROVAL, gateway=False):
    a = bounds(DAY-timedelta(days=70), zone)[0]
    with sqlite3.connect(path) as old:
        old.executescript(f"PRAGMA application_id={V10}; PRAGMA user_version=10; "
                          "CREATE TABLE settings(key,value); "
                          "CREATE TABLE epochs(role,id,source,suspended,opened,closed,confirmation); "
                          "CREATE TABLE profiles(payload); INSERT INTO profiles VALUES('not a source');")
        if not gateway:
            old.execute("INSERT INTO epochs VALUES('energy',7,?,NULL,?,NULL,?)",
                        (json.dumps(asdict(SOURCE)), a, approval))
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
    config = local_config()
    old_db(old, store.zone)
    before = old.read_bytes()
    with patch.object(store, "_catalog", side_effect=ValueError("injected abort before commit")):
        with pytest.raises(ValueError):
            initialize(store, old, config, None, REQUEST)
    assert not new.exists() and old.read_bytes() == before
    request, *_ = initialize(store, old, config, None, REQUEST)
    assert request == REQUEST
    database = store.path
    stage_alias = database.with_name(".nucleus-init-interrupted")
    link(database, stage_alias)
    clone = store_at(new)
    clone.transitioned = True
    with pytest.raises(TransitionRequired, match="Aliased"):
        initialize(clone, old, config, None, REQUEST)
    assert stage_alias.exists()
    stage_alias.unlink()
    assert initialize(clone, old, config, None, {"id": "retry", "end": "2027-01-01"})[0] == REQUEST
    assert database.stat().st_nlink == 1
    with clone.transaction(write=False) as db:
        assert not db.execute("SELECT * FROM days").fetchall() and not db.execute("SELECT * FROM jobs").fetchall()
        assert db.execute("SELECT count(*) FROM finance_commands").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM contracts").fetchone() == (1,)
    clone.entry_id = "another-entry"
    with pytest.raises(TransitionRequired, match="another entry"):
        clone.initialize()
    assert old.read_bytes() == before


def test_v10_committed_attestation_is_not_tied_to_the_latest_request(tmp_path):
    old = tmp_path/"entry.sqlite"
    store = store_at(tmp_path/"entry.nucleus.sqlite")
    old_db(old, store.zone)
    midnight = bounds(DAY, store.zone)[0]
    proof = {"entity": SOURCE.entity, "epoch": 7, "binding": [SOURCE.identity, midnight-48*HOUR, midnight],
             "series": [24, "kWh"], "since": midnight-24*HOUR}
    with sqlite3.connect(old) as db:
        db.execute("INSERT INTO settings VALUES(?,?)", ("history_continuity:7:first-repair", json.dumps(proof)))
        db.execute("INSERT INTO settings VALUES(?,?)", ("history_continuity:6:closed-epoch",
                   json.dumps({**proof, "epoch": 6, "since": midnight-48*HOUR})))
    before = old.read_bytes()
    result = recover(old, {**local_config(), "history_request": {"id": "other-source"}}, None, store.zone.key)
    assert result[4] == {"energy": {k: v for k, v in proof.items() if k != "epoch"}}
    assert old.read_bytes() == before


def test_incompatible_and_invalid_catalogue_do_not_initialize(tmp_path):
    old = tmp_path/"entry.sqlite"
    store = store_at(tmp_path/"entry.nucleus.sqlite")
    store.transitioned = True
    old_db(old, store.zone, invalid=True)
    before = old.read_bytes()
    assert legacy_kind(old) == "v10"
    with pytest.raises(ValueError):
        initialize(store, old, local_config(), None, REQUEST)
    assert not store.pending_path.exists() and old.read_bytes() == before
    old.rename(tmp_path/"incompatible-backup")
    old.write_bytes(b"Unknown format")
    assert legacy_kind(old) == "incompatible"
    with pytest.raises(ValueError):
        initialize(store, old, local_config(), None, REQUEST)
    assert old.read_bytes() == b"Unknown format" and not store.pending_path.exists()


@pytest.mark.parametrize("mode", ["enedis", "hybrid"])
def test_reconstruction_uses_only_synthetic_gateway_and_keeps_quota_and_progress(tmp_path, mode):
    old, new = (tmp_path/f"entry{suffix}.sqlite" for suffix in ("", ".nucleus"))
    store = store_at(new, mode=mode)
    store.transitioned = True
    old_db(old, store.zone, gateway=mode == "enedis")
    now = bounds(DAY, store.zone)[0]
    old_ledger = NucleusLedger(store, MyElectricalData.name, 35)
    digest = old_ledger._digest("ab"*32, METER)
    with sqlite3.connect(old) as db:
        db.executemany("INSERT INTO settings VALUES(?,?)", [
            ("remote_salt", "ab"*32), ("remote_meter", digest),
            ("remote_state:myelectricaldata", json.dumps({
                "next": now+HOUR, "job": "must-not-replay", "serial": 51, "cursor": "2026-09-01",
                "credential_id": REFERENCE, "identity": digest,
            })),
        ])
    before = old.read_bytes()
    config = {**local_config(), "mode": mode, "sources": [asdict(SOURCE)] if mode == "hybrid" else [],
              "remote": {"gateway": MyElectricalData.name, "history": 35, "credential_id": REFERENCE}}
    initialize(store, old, config, METER, REQUEST)
    ledger = NucleusLedger(store, MyElectricalData.name, 35)
    ledger.activate(METER, REFERENCE)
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


def test_v10_foreign_catalogue_under_the_expected_name_is_not_adopted(tmp_path):
    old = tmp_path/"entry.sqlite"
    store = store_at(tmp_path/"entry.nucleus.sqlite")
    store.transitioned = True
    old_db(old, store.zone, approval="c3"*16)  # same synthetic source names and civil zone, another confirmation
    original = old.read_bytes()
    with pytest.raises(ValueError, match="belongs to this entry"):
        initialize(store, old, local_config(), None, REQUEST)
    assert old.read_bytes() == original and not store.pending_path.exists()


def test_v10_wal_catalogue_is_recovered_without_modifying_any_original(tmp_path):
    old = tmp_path/"entry.sqlite"
    store = store_at(tmp_path/"entry.nucleus.sqlite")
    store.transitioned = True
    old_db(old, store.zone)
    writer = sqlite3.connect(old)
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("""UPDATE contract_revisions
                       SET payload=json_set(payload,'$.prices.base','.45')""")
        writer.commit()
        files = [old, old.with_name(old.name+"-wal"), old.with_name(old.name+"-shm")]
        before = {path: path.read_bytes() for path in files}
        with sqlite3.connect(old.as_uri()+"?mode=ro&immutable=1", uri=True) as stale:
            assert stale.execute("SELECT json_extract(payload,'$.prices.base') FROM contract_revisions").fetchone() == (".25",)
        initialize(store, old, local_config(), None, REQUEST)
        assert {path: path.read_bytes() for path in files} == before
        assert HAFinance(store).revisions()["contracts"][0]["prices"] == {"base": ".45"}
    finally:
        writer.close()


@pytest.mark.parametrize("operation", ["erase_now", "erase_rebuild"])
@pytest.mark.parametrize("code", ["forbidden", "reauth"])
def test_legacy_meter_guard_in_local_mode_and_permission_denial_survive_cut(tmp_path, operation, code):
    old = tmp_path/"entry.sqlite"
    store = store_at(tmp_path/"entry.nucleus.sqlite")
    store.transitioned = True
    old_db(old, store.zone)
    salt = "ab"*32
    meter = NucleusLedger._digest(salt, METER)
    with sqlite3.connect(old) as db:
        db.executemany("INSERT INTO settings VALUES(?,?)", [("remote_salt", salt), ("remote_meter", meter)])
    initialize(store, old, local_config(), None, REQUEST)
    ledger = NucleusLedger(store, MyElectricalData.name, 35)
    assert ledger.check_meter(METER) and not ledger.check_meter("00000000000002")
    ledger.activate(METER, REFERENCE)
    now = bounds(DAY, store.zone)[0]
    request = ledger.reserve(now, "daily")
    ledger.fail(request, code, now)
    store.erase_energy(now, operation)
    ledger.activate(METER, REFERENCE)
    assert ledger.reserve(now+48*HOUR) is None and ledger.status()["error"] == code
    ledger.activate(METER, "b3"*16)
    assert ledger.reserve(now+48*HOUR) is not None


def test_reconstruction_interleaves_older_pages_with_recent_days(tmp_path):
    old = tmp_path/"entry.sqlite"
    store = store_at(tmp_path/"entry.nucleus.sqlite", mode="hybrid")
    store.transitioned = True
    old_db(old, store.zone)
    config = {**local_config(), "mode": "hybrid",
              "remote": {"gateway": MyElectricalData.name, "history": 110, "credential_id": REFERENCE}}
    initialize(store, old, config, METER, REQUEST)
    ledger = NucleusLedger(store, MyElectricalData.name, 110)
    ledger.activate(METER, REFERENCE)
    t = bounds(DAY, store.zone)[0]
    first = ledger.reserve(t)
    assert first.backfill and first.end == DAY
    assert ledger.complete(first, (), t, METER)
    assert ledger.reserve(t+11*HOUR) is None
    t += 24*HOUR
    recent = ledger.reserve(t)
    assert not recent.backfill and recent.kind == "daily" and recent.end == DAY+timedelta(days=1)
    assert ledger.complete(recent, (), t, METER)
    assert Imports(store).status(REQUEST["id"]+":enedis")["cursor"] == 31
    prior = ledger.reserve(t+12*HOUR)
    assert prior.backfill and prior.kind == "daily" and prior.end == first.start
    assert ledger.complete(prior, (), t+12*HOUR, METER)
    assert Imports(store).status(REQUEST["id"]+":enedis")["cursor"] == 62
    curve = ledger.reserve(t+24*HOUR)
    assert not curve.backfill and curve.kind == "curve" and curve.end == DAY+timedelta(days=2)


def test_unavailable_optional_contract_leaves_backfill_cursor_intact(tmp_path):
    old = tmp_path/"entry.sqlite"
    store = store_at(tmp_path/"entry.nucleus.sqlite", mode="hybrid")
    store.transitioned = True
    old_db(old, store.zone)
    config = {**local_config(), "mode": "hybrid",
              "remote": {"gateway": MyElectricalData.name, "history": 110, "credential_id": REFERENCE}}
    initialize(store, old, config, METER, REQUEST)
    ledger = NucleusLedger(store, MyElectricalData.name, 110)
    ledger.activate(METER, REFERENCE)
    t = bounds(DAY, store.zone)[0]
    first = ledger.reserve(t)
    assert first.backfill and ledger.complete(first, (), t, METER)
    ledger.request_optional("contract")
    t += 24*HOUR
    optional = ledger.reserve(t)
    assert not optional.backfill and optional.kind == "contract"
    ledger.fail(optional, "unavailable", t)
    assert ledger.status()["outcomes"]["contract"] == "unavailable"
    job = REQUEST["id"]+":enedis"
    assert Imports(store).status(job)["cursor"] == 31
    assert ledger.reserve(t+11*HOUR) is None
    next_page = ledger.reserve(t+12*HOUR)
    assert next_page.backfill and next_page.kind == "daily" and next_page.end == first.start
    assert ledger.complete(next_page, (), t+12*HOUR, METER)
    assert Imports(store).status(job)["cursor"] == 62


def test_recorder_completion_counts_local_cost_not_the_unpriced_official_reference(tmp_path):
    store = store_at(tmp_path/"meter.sqlite", mode="hybrid")
    store.initialize()
    day = DAY-timedelta(days=1)
    a, b = bounds(day, store.zone)
    store.close(b, era=0)
    epoch = configure(store, (SOURCE,), b)["energy"]
    HAFinance(store).apply({"id": "fixture-tariff", "contract": {"effective": a, "regime": "hphc", "payload": {
        "supplier": "Fixture", "monthly": "0", "prices": {"hp": ".30", "hc": ".20"}, "hc": "22:00-06:00",
    }}})
    ledger = NucleusLedger(store, MyElectricalData.name, 7)
    ledger.activate(METER, REFERENCE)
    ledger.attest_epochs(METER, [epoch])
    window = ledger.reserve(b, "daily")
    from custom_components.eleconomy.engine.gateways import DailyMeasurement

    assert ledger.complete(window, (DailyMeasurement(day, Decimal(10)),), b, METER)
    changes = store.recorder_changes(epoch, day, {"recorder": [
        Span(a,a+6*HOUR,Decimal(2)), Span(a+6*HOUR,a+22*HOUR,Decimal(6)), Span(a+22*HOUR,b,Decimal(1)),
    ]})
    jobs = Imports(store)
    jobs.start("replay", {"kind": "recorder"}, era=0)
    jobs.plan("replay", [(day, "grid", "energy")], era=0)
    jobs.publish("replay", 0, [(changes, "ok")], store.ticket(changes))
    jobs.verify("replay", era=0)
    result = jobs.status("replay")
    assert (result["days_with_cost"], result["days_with_unpriced"], result["status"]) == (1, 0, "success")
    row, = HAFinance(store).history("grid_import", day, DAY)["days"]
    assert row["energy"] is None and row["local_reference"]["energy"] == Decimal("2.40")
