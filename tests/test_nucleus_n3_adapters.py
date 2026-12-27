"""N3 adapter regressions on synthetic, isolated SQLite files."""

import base64
from datetime import date, timedelta
from decimal import Decimal
import shutil

import pytest

from custom_components.eleconomy.engine.curves import Interval, normalize
from custom_components.eleconomy.engine.model import HOUR, MAX_RECORDER_DAY_SCOPES, TEMPO_ZONE, Policy, Thresholds, bounds
from custom_components.eleconomy.nucleus.imports import Imports
from custom_components.eleconomy.nucleus.proofs import Series, cell
from custom_components.eleconomy.nucleus.store import Change
from custom_components.eleconomy.nucleus_file import NucleusFile
from custom_components.eleconomy.nucleus_ha import HAFinance, HAStore, TransitionRequired
from custom_components.eleconomy.nucleus_remote import NucleusLedger

DAY = date(2026, 11, 12)
END = DAY + timedelta(days=1)
A, B = bounds(DAY, TEMPO_ZONE)
METER = "00000000000001"


def new_store(path, owner="test-entry", mode="local"):
    store = HAStore(path, entry_id=owner, mode=mode, zone=TEMPO_ZONE.key,
                    policy=Policy(), thresholds=Thresholds())
    store.initialize()
    return store


def apply(store, *changes):
    return store.apply(changes, store.ticket(changes))


def test_foreign_nucleus_and_alias_are_preserved(tmp_path):
    original = tmp_path / "source.nucleus.sqlite"
    database = new_store(original).path
    target = tmp_path / "target.nucleus.sqlite"
    target.mkdir()
    copy = target/database.name
    shutil.copyfile(database, copy)
    before = copy.read_bytes()
    with pytest.raises(TransitionRequired, match="another entry"):
        new_store(target, "other")
    assert copy.read_bytes() == before and not copy.with_name(copy.name+"-wal").exists()
    alias = tmp_path / "alias.nucleus.sqlite"
    alias.symlink_to(original)
    with pytest.raises(TransitionRequired, match="Aliased"):
        new_store(alias)
    assert database.read_bytes() == before


def test_unrelated_equal_curve_does_not_price_official_day(tmp_path):
    store = new_store(tmp_path / "proof.nucleus.sqlite", mode="hybrid")
    fin = HAFinance(store)
    fin.apply({"id": "test", "contract": {"effective": A, "regime": "hphc", "payload": {
        "supplier": "Synthétique", "monthly": "0", "prices": {"hp": ".20", "hc": ".10"}, "hc": "22:00-06:00",
    }}})
    a = Series("myelectricaldata", 0, "official", meter="lab")
    b = Series("conso_api", 0, "curve", meter="lab")
    apply(store, Change("grid", DAY, a, (cell(A, B, 24),)),
          Change("grid", DAY, b, tuple(cell(at, at+HOUR, 1) for at in range(A, B, HOUR))))
    report = store.read("grid", DAY)
    assert report.view.kwh == 24 and not report.view.alternative and report.cost.justified is None
    with store.transaction(write=False) as db:
        curve = store.curve_view(db, store._catalog(db), DAY, "grid_import")
    assert curve["difference_kwh"] == 0 and not curve["used_for_tariff"]


def test_linked_material_overclaim_survives_purge_and_blocks_ttc(tmp_path):
    store = new_store(tmp_path / "claim.nucleus.sqlite")
    finance = HAFinance(store)
    finance.apply({"id": "test", "contract": {"effective": A, "regime": "hphc", "payload": {
        "supplier": "Synthétique", "monthly": "0", "prices": {"hp": ".20", "hc": ".20"}, "hc": "22:00-06:00",
    }}})
    main = Series("energy", 1, meter="lab")
    hp = Series("tariff:hp", 2, role="register", category="hp", meter="lab", calendar=False)
    hc = Series("tariff:hc", 3, role="register", category="hc", meter="lab", calendar=False)
    apply(store, *(Change("grid", DAY, s, (cell(A, B, amount),))
                   for s, amount in ((main, 10), (hp, 8), (hc, 5))))
    store.close(B, era=0)
    before, = finance.history("grid_import", DAY, END)["days"]
    assert before["kwh"] == 10 and before["justified_energy"] == 2
    assert before["total"] == 2 and before["status"] == "partial" and before["partition_excess_kwh"] == 3
    store.purge(B+100*24*HOUR, era=0)
    assert finance.history("grid_import", DAY, END)["days"] == [before]


def test_csv_preview_and_durable_outcome_include_hidden_remote_candidate(tmp_path):
    store = new_store(tmp_path / "file.nucleus.sqlite")
    main = Series("energy", 1)
    curve = Series("conso_api", 0, "curve", meter="lab")
    apply(store, Change("grid", DAY, main, (cell(A, B, 24),)),
          Change("grid", DAY, curve, (cell(A, A+HOUR, 1),)))
    assert store.read("grid", DAY).view.native[0].series == main
    encoded = base64.b64encode(b"Date;Valeur (en kWh)\n12/11/2026;99\n13/11/2026;8\n").decode()
    importer = NucleusFile()
    args = (store, encoded, METER, None, B+48*HOUR, "synthetic")
    preview = importer.run(*args)
    assert preview["conflict"] == preview["new"] == 1
    result = importer.run(*args, receipt=preview["receipt"])
    assert result["imported"] == 1
    store.verify_imports()
    job, = store.import_statuses()
    assert job["cursor"] == 2 and job["published"] == 1 and job["status"] == "partial"
    assert job["outcome_counts"] == {"excluded": 1, "ok": 1}
    assert store.read("grid", DAY).view.kwh == 24 and store.read("grid", END).view.kwh == 8


def test_csv_missing_day_remains_missing_in_confirmed_request_after_restart(tmp_path):
    path = tmp_path / "csv-gap.nucleus.sqlite"
    store = new_store(path)
    importer = NucleusFile()
    encoded = base64.b64encode(b"Date;Valeur (en kWh)\n12/11/2026;9\n14/11/2026;8\n").decode()
    args = (store, encoded, METER, None, B+72*HOUR, "synthetic")
    preview = importer.run(*args)
    assert preview["gaps"] == 1 and preview["days"] == 2
    assert importer.run(*args, receipt=preview["receipt"])["imported"] == 2
    cold = new_store(path)
    cold.verify_imports()
    job, = cold.import_statuses()
    assert job["cursor"] == 3 and job["published"] == job["complete_days"] == 2
    assert job["percent"] == 100 and job["missing_days"] == 1 and job["status"] == "partial"
    assert job["outcome_counts"] == {"missing": 1, "ok": 2}
    assert cold.read("grid", END).view.kwh is None


def test_gateway_reservation_crash_retries_same_window_after_cooldown(tmp_path, monkeypatch):
    path = tmp_path / "remote.nucleus.sqlite"
    store = new_store(path, mode="hybrid")
    ledger = NucleusLedger(store, "conso_api", 7)
    ledger.activate(METER, "synthetic-reference")
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise OSError("Synthetic loss before job creation")
        patch.setattr(Imports, "start", fail)
        with pytest.raises(OSError):
            ledger.reserve(B, "curve")
    assert store.import_statuses() == []
    first = ledger.reserve(B, "curve")
    job, = store.import_statuses()
    assert job["status"] == "active" and job["cursor"] == 0
    cold = new_store(path, mode="hybrid")
    ledger = NucleusLedger(cold, "conso_api", 7)
    ledger.activate(METER, "synthetic-reference")
    assert ledger.reserve(B+HOUR) is None
    retry = ledger.reserve(B+24*HOUR)
    assert (retry.start, retry.end, retry.kind) == (first.start, first.end, first.kind)
    assert retry.serial > first.serial and cold.import_statuses() == [job]
    samples = normalize(tuple(Interval.average_power(at, at+HOUR, Decimal(1), "kW", "measured")
                              for at in range(A, B, HOUR)))
    assert not ledger.complete(first, samples, B+24*HOUR, METER)
    assert ledger.complete(retry, samples, B+24*HOUR, METER)
    cold.verify_imports()
    report = cold.read("grid", DAY)
    later = ledger.reserve(B+48*HOUR, "curve")
    partial = normalize((Interval.average_power(A, A+HOUR, Decimal(2), "kW", "estimated"),))
    assert ledger.complete(later, partial, B+48*HOUR, METER)
    after = new_store(path, mode="hybrid").read("grid", DAY)
    assert (after.revision, after.view, after.cost) == (report.revision, report.view, report.cost)


@pytest.mark.parametrize("perimeters", (1, 65, MAX_RECORDER_DAY_SCOPES))
def test_verify_rechecks_changed_open_day_without_replaying(tmp_path, monkeypatch, perimeters):
    store = new_store(tmp_path / "verify.nucleus.sqlite")
    jobs = Imports(store)
    source = Series("energy", 1)
    scopes = [f"equipment:{i:03d}" for i in range(perimeters-1)] + ["grid"]
    jobs.start("request", {"kind": "recorder"}, era=0)
    jobs.plan("request", [(DAY, scope, source.source) for scope in scopes], today=DAY, era=0)
    for offset in range(0, len(scopes), 32):
        first = [Change(scope, DAY, source, (cell(A, A+HOUR, 1),)) for scope in scopes[offset:offset+32]]
        jobs.publish("request", offset, [([change], "ok") for change in first], store.ticket(first))
    jobs.stop("request", "interrupted", era=0)
    # Cold resume at costs. An additional live proof commits after the
    # verification snapshot acquired its old revision.
    store = new_store(store.path)
    jobs = Imports(store)
    assert jobs.status("request")["phase"] == "costs"
    jobs.stop("request", "active", era=0)
    original = store._report
    seen = []

    def report(db, scope, day, tariffs, **kwargs):
        answer = original(db, scope, day, tariffs, **kwargs)
        seen.append(answer.revision)
        if len(seen) == 1:
            for offset in range(0, len(scopes), 32):
                apply(store, *(Change(key, DAY, source, (cell(A+HOUR, A+2*HOUR, 1),))
                               for key in scopes[offset:offset+32]))
        return answer

    monkeypatch.setattr(store, "_report", report)
    jobs.verify("request", era=0)
    assert seen == [1]*perimeters + [2]*perimeters
    status = jobs.status("request")
    assert status["cursor"] == status["still_published"] == perimeters
    assert status["percent"] == 100 and status["status"] == "partial"
