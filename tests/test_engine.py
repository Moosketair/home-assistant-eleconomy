from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
import sqlite3
from threading import Event
from zoneinfo import ZoneInfo

import pytest

from custom_components.eleconomy.engine.model import (
    HALF, HOUR, REGIMES, Reading, Source, Span, Thresholds, bounds, compare,
    day_at, kind, measure, stamp,
)
from custom_components.eleconomy.engine.provider import OfficialDay, SimulatedEnedis
from custom_components.eleconomy.engine.store import IncompatibleSchema, Policy, Store

PARIS = ZoneInfo("Europe/Paris")
DAY = date(2026, 11, 1)


def src(role="energy", of_kind="energy", entity=None, scope="grid", regime="base"):
    return Source(role, entity or role, entity or role, of_kind, scope, regime)


@pytest.fixture
def make(tmp_path):
    def factory(*sources, mode="local", policy=Policy(), thresholds=Thresholds()):
        db = Store(tmp_path / "engine.sqlite", PARIS.key, mode, policy, thresholds)
        db.initialize()
        start, _ = bounds(DAY, PARIS)
        return db, db.configure(sources, start - 1, start - 180 * 24 * HOUR)
    return factory


def flat(day, kwh):
    start, end = bounds(day, PARIS)
    n = (end - start) // HALF
    step = Decimal(kwh) / n
    return [Span(t, t + HALF, step if t + HALF != end else Decimal(kwh) - step * (n - 1))
            for t in range(start, end, HALF)]


def exact(day, kwh):
    start, end = bounds(day, PARIS)
    return [Span(start, end, Decimal(kwh))]


def official(kwh, revision=1, day=DAY, *, complete=True, withdrawn=False, scope="grid"):
    return OfficialDay(day, scope, revision, *bounds(day, PARIS),
                       None if kwh is None else Decimal(kwh), complete, withdrawn)


@pytest.mark.parametrize("unit,value,cls,state,expected", [
    ("Wh", 1200, "energy", "total_increasing", "1.2"),
    ("kWh", 1.2, "energy", "total", "1.2"),
    ("W", 1200, "power", "measurement", "1.2"),
    ("kW", 1.2, "power", "measurement", "1.2"),
    ("°F", 68, "temperature", "measurement", "20"),
])
def test_units(unit, value, cls, state, expected):
    assert kind(unit, cls, state) == cls
    assert measure(value, unit, cls) == Decimal(expected)


@pytest.mark.parametrize("unit,cls,state", [
    ("VA", "power", "measurement"), ("W", "apparent_power", "measurement"),
    ("kWh", "energy", "measurement"), ("kWh", None, "total_increasing"),
])
def test_incompatible(unit, cls, state):
    assert kind(unit, cls, state) is None


@pytest.mark.parametrize("day,half", [(date(2026, 3, 29), 46), (date(2026, 10, 25), 50)])
def test_dst(make, day, half):
    db, ids = make(src())
    # Configure the historical epochs early enough for both synthetic dates.
    with db.transaction() as cx:
        cx.execute("UPDATE epochs SET opened=0")
    assert db.import_day(ids["energy"], day, "recorder", flat(day, half))
    assert db.recalculate(day.isoformat())
    view = db.day(day, "grid")
    assert int(view["total"]["value"]) == half
    assert view["total"]["coverage"] == half * HALF
    detail = db.detail(day, "grid")["half"]
    assert len({row["start"] for row in detail}) == half


@pytest.mark.parametrize("regime,count", [("base", 1), ("hphc", 2), ("tempo", 6)])
def test_tariff_model(make, regime, count):
    cats = REGIMES[regime].categories
    assert len(cats) == count
    db, ids = make(*(src(f"tariff:{cat}", regime=regime) for cat in cats))
    start, _ = bounds(DAY, PARIS)
    at = start + (6 * HOUR if regime == "tempo" else 0)
    db.ingest([(idx, Reading(at, Decimal(100))) for idx in ids.values()])
    db.ingest([(idx, Reading(at + HALF, Decimal(101))) for idx in ids.values()])
    assert db.recalculate(DAY.isoformat())
    assert set(db.day(DAY, "grid")["tariff_local"]) == set(cats)
    if regime == "tempo":
        assert day_at(at - 1, PARIS, 6) == DAY - timedelta(days=1)
        assert day_at(at, PARIS, 6) == DAY
        assert len(db.detail(DAY, "grid")["tariff_day"]) == 6


def test_reset_jitter_gaps_and_restart(make):
    db, ids = make(src())
    start, _ = bounds(DAY, PARIS)
    e = ids["energy"]
    values = ("100", "102", "0", "1", "0.9995", "1", "2", "10000", "10001", "10002")
    db.ingest([(e, Reading(start + i * HALF, Decimal(v))) for i, v in enumerate(values)])
    db.ingest([(e, Reading(start + 10 * HALF, None)),
               (e, Reading(start + 11 * HALF, Decimal("10010")))])
    db.configure([src()], start + 12 * HALF, 0)
    db.ingest([(e, Reading(start + 13 * HALF, Decimal("10050"))),
               (e, Reading(start + 14 * HALF, Decimal("10051")))])
    assert db.recalculate(DAY.isoformat())
    view = db.day(DAY, "grid")
    assert Decimal(view["total"]["value"]) == 6
    assert view["total"]["coverage"] == 6 * HALF
    assert {row[1] for row in db.detail(DAY, "grid")["quality"]} >= {"reset", "jitter", "outlier", "unavailable"}


def test_nonuniform_power_no_extrapolation(make):
    db, ids = make(src("power", "power"))
    start, _ = bounds(DAY, PARIS)
    minute = HOUR // 60
    e = ids["power"]
    db.ingest([(e, Reading(start + i * minute, None if v is None else Decimal(v)))
               for i, v in [(0, 1), (2, 2), (5, 0), (6, None), (7, 9), (50, 0)]])
    assert db.recalculate(DAY.isoformat())
    total = db.day(DAY, "grid")["total"]
    assert abs(Decimal(total["value"]) - Decimal(8) / 60) < Decimal("1e-25")
    assert total["quality"] == "estimated_power" and total["coverage"] == 5 * minute


def test_never_split_counter_delta_across_unobserved_boundary(make):
    db, ids = make(src())
    start, end = bounds(DAY, PARIS)
    e = ids["energy"]
    db.ingest([(e, Reading(start + HALF - 60_000_000, Decimal(1))),
               (e, Reading(start + HALF + 60_000_000, Decimal(2))),
               (e, Reading(end - 60_000_000, Decimal(3))),
               (e, Reading(end + 60_000_000, Decimal(4)))])
    db.recalculate(DAY.isoformat())
    assert db.day(DAY, "grid")["total"]["value"] == "1"
    assert not db.detail(DAY, "grid")["half"]
    assert db.day(DAY + timedelta(days=1), "grid") is None
    assert db.detail(DAY, "grid")["unallocated_civil_boundaries"][0]["value"] == "1"


def test_change_sources_has_no_delta_across_epochs(make):
    db, ids = make(src())
    start, _ = bounds(DAY, PARIS)
    new = src(entity="replacement")
    old = ids["energy"]
    db.ingest([(old, Reading(start, Decimal(100))), (old, Reading(start + HALF, Decimal(101)))])
    new_id = db.configure([new], start + HOUR, 0)["energy"]
    assert not db.import_day(new_id, DAY, "recorder", flat(DAY, 48)[:2])
    db.ingest([(old, Reading(start + 2 * HOUR, Decimal(2000))),
               (new_id, Reading(start + 2 * HOUR, Decimal(900))),
               (new_id, Reading(start + 2 * HOUR + HALF, Decimal(901)))])
    assert db.recalculate(DAY.isoformat())
    assert [r["value"] for r in db.day(DAY, "grid")["local"]] == ["1", "1"]
    assert db.assets()[old]["closed"] == start + HOUR


def test_redundant_sources_and_equipment(make):
    db, ids = make(src(), src("comparison:meter"), src("equipment:kettle", scope="equipment:kettle"))
    for role, value in [("energy", 10), ("comparison:meter", 9), ("equipment:kettle", 3)]:
        assert db.import_day(ids[role], DAY, "recorder", exact(DAY, value))
        assert not db.import_day(ids[role], DAY, "recorder", exact(DAY, value))
    assert db.recalculate(DAY.isoformat())
    assert db.day(DAY, "grid")["total"]["value"] == "10"
    assert db.day(DAY, "equipment:kettle")["total"]["value"] == "3"
    pair, = db.differences("grid", DAY).values()
    assert pair["absolute_kwh"] == "1" and pair["relative_percent"] == "-10"


def test_recorder_statistics_not_added_or_assumed_covered(make):
    db, ids = make(src(), src("comparison:check"))
    start, _ = bounds(DAY, PARIS)
    e = ids["energy"]
    coarse = [Span(start, start + HOUR, Decimal(9), "recorder_unverified")]
    assert db.import_day(e, DAY, "statistics", coarse)
    assert not db.import_day(e, DAY, "statistics", coarse)
    db.import_day(ids["comparison:check"], DAY, "recorder", exact(DAY, 8))
    db.recalculate(DAY.isoformat())
    assert db.day(DAY, "grid")["total"]["coverage"] == 0
    assert not db.differences("grid", DAY)
    db.import_day(e, DAY, "recorder", exact(DAY, 10))
    db.recalculate(DAY.isoformat())
    assert db.day(DAY, "grid")["total"]["value"] == "10"
    assert db.differences("grid", DAY)


def test_local_history_correction_and_truncated_snapshot(make):
    db, ids = make(src())
    e = ids["energy"]
    assert db.import_day(e, DAY, "recorder", exact(DAY, 5))
    assert db.recalculate(DAY.isoformat())
    assert not db.import_day(e, DAY, "recorder", flat(DAY, 48)[:8])
    assert db.day(DAY, "grid")["total"]["value"] == "5"
    assert db.import_day(e, DAY, "recorder", exact(DAY, 7))
    assert db.day(DAY, "grid")["pending"]
    assert db.recalculate(DAY.isoformat())
    assert db.day(DAY, "grid")["total"]["value"] == "7"
    assert db.detail(DAY, "grid")["historical_corrections"] == [
        {"epoch": e, "origin": "recorder", "grain": "day", "previous": "5", "updated": "7"},
    ]


@pytest.mark.parametrize("mode", ["enedis", "hybrid"])
def test_simulated_late_official_withdrawal_and_tariffs(make, mode):
    db, ids = make(src(), src("tariff:hp", regime="hphc"), src("tariff:hc", regime="hphc"), mode=mode)
    start, end = bounds(DAY, PARIS)
    for role, value in [("energy", 9), ("tariff:hp", 6), ("tariff:hc", 3)]:
        db.import_day(ids[role], DAY, "recorder", exact(DAY, value))
    provider = SimulatedEnedis([
        (end + 1, official(10)), (end + 2, official(12, 2, complete=False)),
        (end + 3, official(10, 3)), (end + 4, official(None, 4, complete=False, withdrawn=True)),
    ])
    window = ("synthetic", "grid", DAY, DAY + timedelta(days=1))
    assert db.import_official(provider, *window, end) == 0
    db.recalculate(DAY.isoformat())
    assert db.import_official(provider, *window, end + 1) == 1
    assert db.import_official(provider, *window, end + 1) == 0
    assert db.recalculate(DAY.isoformat())
    row = db.day(DAY, "grid")
    assert row["total"]["value"] == "10" and row["tariff_difference_kwh"] == "1"
    assert row["tariff_local"]["hp"]["value"] == "6"
    assert row["tariff_local"]["hc"]["value"] == "3"
    assert db.import_official(provider, *window, end + 2) == 1
    db.recalculate(DAY.isoformat())
    partial = db.day(DAY, "grid")
    assert partial["total"] == row["total"]
    assert partial["official"]["revision"] == 2 and not partial["official"]["complete"]
    assert partial["official"]["accepted_revision"] == 1
    assert db.import_official(provider, *window, end + 3) == 1
    assert db.import_official(provider, *window, end + 4) == 1
    db.recalculate(DAY.isoformat())
    removed = db.day(DAY, "grid")
    assert removed["official"]["withdrawn"]
    assert removed["total"] == (next(r for r in row["local"] if r["role"] == "energy")
                                if mode == "hybrid" else None)


def test_official_out_of_order_decisive_revision_is_not_lost(make):
    db, _ = make(mode="hybrid")
    db.apply_official([official(9, 3, complete=False)])
    db.recalculate(DAY.isoformat())
    assert db.day(DAY, "grid")["total"] is None
    assert db.apply_official([official(10, 2)]) == 1
    db.recalculate(DAY.isoformat())
    assert db.day(DAY, "grid")["total"]["value"] == "10"
    assert db.apply_official([official(None, 1, complete=False, withdrawn=True)]) == 0
    assert not db.pending()


def test_official_conflict_rolls_back_page_and_cursor(make):
    db, _ = make(mode="hybrid")
    assert db.apply_official([official(10)], cursor_key="a", after=0, cursor=1) == 1
    with pytest.raises(ValueError):
        db.apply_official([official(12, 2), official(99)], cursor_key="a", after=1, cursor=2)
    assert db.apply_official([official(13, 2)], cursor_key="a", after=1, cursor=2) == 1
    assert db.apply_official([official(14, 3)], cursor_key="a", after=1, cursor=2) == 0
    assert db.recalculate(DAY.isoformat())
    assert db.day(DAY, "grid")["total"]["value"] == "13"


def test_concurrent_revision_cannot_be_acquitted_or_published_by_stale_calculation(make):
    db, ids = make(src(), mode="hybrid")
    db.import_day(ids["energy"], DAY, "recorder", exact(DAY, 8))
    db.recalculate(DAY.isoformat())
    db.apply_official([official(10)])
    reading, resume = Event(), Event()

    def pause():
        reading.set()
        assert resume.wait(5)

    with ThreadPoolExecutor(max_workers=2) as pool:
        calculation = pool.submit(db.recalculate, DAY.isoformat(), pause)
        assert reading.wait(5)
        try:
            assert pool.submit(db.apply_official, [official(11, 2)]).result(5) == 1
            assert db.day(DAY, "grid")["total"]["value"] == "8"
        finally:
            resume.set()
        assert not calculation.result(5)
    assert db.pending() == [DAY.isoformat()]
    assert db.recalculate(DAY.isoformat())
    assert db.day(DAY, "grid")["total"]["value"] == "11"


def test_purge_backup_restart_and_late_correction(make, tmp_path):
    db, ids = make(src(), mode="hybrid", policy=Policy(half_days=1))
    day = DAY - timedelta(days=2)
    now, _ = bounds(DAY, PARIS)
    db.import_day(ids["energy"], day, "recorder", flat(day, 48))
    assert db.purge(now) == 0  # unsettled work protects detailed buckets
    with pytest.raises(RuntimeError):
        db.recalculate(day.isoformat(), lambda: (_ for _ in ()).throw(RuntimeError("interruption")))
    reopened = Store(db.path, PARIS.key, "hybrid", db.policy)
    reopened.initialize()
    assert reopened.maintain(now) == (1, 48)
    assert sum(Decimal(r["value"]) for r in reopened.detail(day, "grid")["half"]) == 0  # all gone
    assert reopened.day(day, "grid")["total"]["value"] == "48"
    reopened.apply_official([official(50, day=day)])
    reopened.maintain(now)
    assert reopened.day(day, "grid")["total"]["value"] == "50"
    assert not reopened.import_day(ids["energy"], day, "recorder", flat(day, 48))
    assert not reopened.detail(day, "grid")["half"]
    assert reopened.import_day(ids["energy"], day, "recorder", flat(day, 96))
    assert reopened.recalculate(day.isoformat())
    corrected = reopened.day_report(day, "grid")
    assert corrected["day"]["total"]["value"] == "50"
    assert corrected["day"]["local"][0]["value"] == "96"
    assert corrected["detail"]["historical_corrections"][0]["previous"] == "48"
    assert corrected["detail"]["historical_corrections"][0]["updated"] == "96"
    assert not corrected["detail"]["half"]
    snapshot, restored = tmp_path / "backup", tmp_path / "restored"
    reopened.backup(snapshot)
    Store.restore(snapshot, restored)
    assert Store(restored, PARIS.key, "hybrid").day(day, "grid") == reopened.day(day, "grid")
    with pytest.raises(FileExistsError):
        Store.restore(snapshot, restored)
    snapshot.write_bytes(b"corrupt")
    with pytest.raises(sqlite3.DatabaseError):
        Store.restore(snapshot, tmp_path / "refused")
    assert not (tmp_path / "refused").exists()


def test_missing_zero_low_and_persistence(make):
    assert compare(Decimal(0), Decimal(0), Thresholds())["relative_percent"] is None
    assert compare(Decimal("0.1"), Decimal(1), Thresholds())["relative_percent"] is None
    db, ids = make(src(), src("comparison:check"))
    for offset in range(4):
        d = DAY + timedelta(days=offset)
        db.import_day(ids["energy"], d, "recorder", exact(d, 1))
        if offset != 2:
            db.import_day(ids["comparison:check"], d, "recorder", exact(d, 2))
        db.recalculate(d.isoformat())
    latest = DAY + timedelta(days=3)
    assert not next(iter(db.differences("grid", latest).values()))["persistent"]
    d = DAY + timedelta(days=2)
    db.import_day(ids["comparison:check"], d, "recorder", exact(d, 2))
    db.recalculate(d.isoformat())
    assert next(iter(db.differences("grid", latest).values()))["persistent"]
    assert db.totals("grid", DAY, latest + timedelta(days=2))["2026-11"]["covered_kwh"] == 4
    assert not db.totals("grid", DAY, latest + timedelta(days=2))["2026-11"]["complete"]


def test_sqlite_write_rolls_back(tmp_path):
    path = tmp_path / "rollback"
    store = Store(path, PARIS.key)
    store.initialize()
    Store.verify(path)
    with pytest.raises(RuntimeError):
        with store.transaction() as db:
            db.execute("INSERT INTO health VALUES ('interruption',1)")
            raise RuntimeError
    with store.transaction() as db:
        assert not db.execute("SELECT * FROM health").fetchall()


def test_timestamp_requires_offset():
    with pytest.raises(ValueError):
        stamp(datetime(2026, 1, 1))
    assert stamp(datetime(1970, 1, 1, tzinfo=UTC)) == 0


def test_recorder_does_not_override_observed_disconnect(make):
    db, ids = make(src())
    e = ids["energy"]
    start, _ = bounds(DAY, PARIS)
    db.ingest([(e, Reading(start, Decimal(1))), (e, Reading(start + HALF, Decimal(2))),
               (e, Reading(start + 2 * HALF, None))])
    assert db.import_day(e, DAY, "recorder", exact(DAY, 20))
    assert db.recalculate(DAY.isoformat())
    row = db.day(DAY, "grid")["total"]
    assert row["origin"] == "live" and row["coverage"] == HALF and row["value"] == "1"


def test_ongoing_civil_tariff_and_temperature_support(make):
    db, ids = make(src("period", "period", regime="tempo"), src("temperature", "temperature"))
    start, _ = bounds(DAY, PARIS, 6)
    minute = HOUR // 60
    data = [(ids["period"], Reading(start - minute, "white_hc")),
            (ids["period"], Reading(start, "red_hp")),
            (ids["period"], Reading(start + minute, "red_hp")),
            (ids["temperature"], Reading(start, Decimal(10))),
            (ids["temperature"], Reading(start + 2 * minute, Decimal(16))),
            (ids["temperature"], Reading(start + 3 * minute, Decimal(12)))]
    db.ingest(data)
    assert db.detail(DAY - timedelta(days=1), "grid")["tariff_periods"] == [
        (ids["period"], "white_hc", minute)]
    assert db.detail(DAY, "grid")["tariff_periods"] == [(ids["period"], "red_hp", minute)]
    assert db.recalculate(DAY.isoformat())
    assert db.day(DAY, "grid")["local"][0]["value"] == "12"


def test_tempo_window_independent_of_civil_zone_and_snapshot_replay(tmp_path):
    db = Store(tmp_path / "tempo.sqlite", "America/New_York")
    db.initialize()
    start, end = bounds(DAY, PARIS, 6)
    source = src("tariff:blue_hp", regime="tempo")
    index = db.configure([source], start - 1, start - 24 * HOUR)[source.role]
    db.ingest([(index, Reading(start, Decimal(14))), (index, Reading(start + HALF, Decimal(16)))])
    assert db.import_day(index, DAY, "recorder", [Span(start, end, Decimal(5))], True)
    assert not db.import_day(index, DAY, "recorder", [Span(start, end, Decimal(5))], True)
    civil_start, civil_end = bounds(DAY, ZoneInfo("America/New_York"))
    assert db.import_day(index, DAY, "recorder", [Span(civil_start, civil_end, Decimal(7))])
    details = db.detail(DAY, "grid")["tariff_day"]
    assert {row["start"] for row in details} == {start} and civil_start != start
    assert {row["origin"]: row["value"] for row in details} == {"live": "2", "recorder": "5"}


def test_suspension_requires_explicit_confirmation(make):
    meter = src()
    db, ids = make(meter)
    e = ids["energy"]
    at, _ = bounds(DAY, PARIS)
    db.ingest([(e, Reading(at, Decimal(1))), (e, Reading(at + HALF, Decimal(2))),
               (e, Reading(at + HOUR, None, invalidate=True)), (e, Reading(at + 2 * HOUR, Decimal(500))),
               (e, Reading(at + 2 * HOUR + HALF, Decimal(501)))])
    assert db.suspended_roles() == {"energy"}
    assert db.configure([meter], at + 3 * HOUR, at) == ids
    assert not db.import_day(e, DAY, "recorder", exact(DAY, 4))
    # A freshly minted token from a stale UI cannot supersede the durable barrier.
    assert db.configure([meter], at + 3 * HOUR, at, "stale", {"energy": at + HALF}) == ids
    assert db.suspended_roles() == {"energy"}
    new = db.configure([meter], at + 4 * HOUR, at, "manual", {"energy": at + 4 * HOUR - 1})["energy"]
    assert new != e and not db.suspended_roles()
    db.ingest([(new, Reading(at + 5 * HOUR, Decimal(501))),
               (new, Reading(at + 5 * HOUR + HALF, Decimal(502)))])
    db.recalculate(DAY.isoformat())
    assert [row["value"] for row in db.day(DAY, "grid")["local"]] == ["1", "1"]


def test_suspension_barrier_advances_while_already_suspended_and_cannot_regress(make):
    meter = src()
    db, ids = make(meter)
    epoch = ids["energy"]
    start, _ = bounds(DAY, PARIS)
    first, second = start + HOUR, start + 2 * HOUR
    db.ingest([(epoch, Reading(first, None, invalidate=True))])
    db.ingest([(epoch, Reading(second, None, invalidate=True)),
               (epoch, Reading(first, None, invalidate=True)),
               (epoch, Reading(second + 1, Decimal(500))),
               (epoch, Reading(second + HALF, Decimal(501)))])
    assert db.suspensions() == {"energy": second}
    reopen = Store(db.path, PARIS.key)
    reopen.initialize()
    now = second + HOUR
    assert reopen.configure([meter], now, start, "older", {"energy": first + 1}) == ids
    assert reopen.configure([meter], now, start, "superseded", {"energy": second + 1},
                            {"energy": second + HALF}) == ids
    assert reopen.suspensions() == {"energy": second + HALF}
    assert reopen.day(DAY, "grid") is None
    assert reopen.configure([meter], now, start, "current", {"energy": now - 1}) != ids
    assert not reopen.suspensions()


def test_committed_incarnation_proof_rotates_epoch_without_a_prior_suspension(tmp_path):
    db = Store(tmp_path / "engine.sqlite", PARIS.key)
    db.initialize()
    start, _ = bounds(DAY, PARIS)
    meter = src()
    a = db.configure([meter], start - 1, start - HOUR, "first", incarnations={"energy": "proof-a"})
    assert db.configure([meter], start, start, "new-settings", incarnations={"energy": "proof-a"}) == a
    db.ingest([(a["energy"], Reading(start + HALF, Decimal(10))),
               (a["energy"], Reading(start + HOUR, Decimal(11)))])
    assert not db.suspensions()
    reopened = Store(db.path, PARIS.key)
    reopened.initialize()
    b = reopened.configure([meter], start + 2 * HOUR, start, "fresh", incarnations={"energy": "proof-b"})
    assert b != a and not reopened.suspensions()
    reopened.ingest([(b["energy"], Reading(start + 3 * HOUR, Decimal(500))),
                     (b["energy"], Reading(start + 3 * HOUR + HALF, Decimal(502)))])
    assert reopened.recalculate(DAY.isoformat())
    view = reopened.day(DAY, "grid")
    assert {row["epoch"]: row["value"] for row in view["local"]} == {a["energy"]: "1", b["energy"]: "2"}
    assert view["total"]["value"] in ("1", "2")


@pytest.mark.parametrize("version", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 42])
def test_sqlite_rejects_populated_incompatible_file_without_mutation(tmp_path, version):
    path = tmp_path / "foreign.sqlite"
    with sqlite3.connect(path) as old:
        old.execute(f"PRAGMA user_version={version}")
        old.execute("CREATE TABLE measurements (kwh TEXT, provenance TEXT)")
        old.execute("INSERT INTO measurements VALUES ('15', 'synthetic')")
    before = path.read_bytes()
    expected = "development database" if 1 <= version <= 9 else "newer" if version == 42 else "Unrecognized"
    with pytest.raises(IncompatibleSchema, match=expected):
        Store(path, PARIS.key).initialize()
    assert path.read_bytes() == before and list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("suffix", ["", "-journal", "-wal"])
def test_v8_initialize_preserves_unidentified_empty_file_or_orphan_sidecar(tmp_path, suffix):
    path = tmp_path / "store.sqlite"
    existing = tmp_path / (path.name + suffix)
    content = b"synthetic orphan" if suffix else b""
    existing.write_bytes(content)
    with pytest.raises(IncompatibleSchema, match="preserved"):
        Store(path, PARIS.key).initialize()
    assert existing.read_bytes() == content and list(tmp_path.iterdir()) == [existing]
