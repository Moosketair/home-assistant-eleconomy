"""Financial evidence must survive storage-only transitions."""

from datetime import timedelta
from fractions import Fraction

import pytest

from custom_components.eleconomy.engine.finance import Finance
from custom_components.eleconomy.engine.model import HOUR, Reading, Source, Span, bounds
from custom_components.eleconomy.engine.store import Store
from tests.test_beta5_local import D, DAY, hphc, statistics
from tests.test_finance import PARIS, build, contract, point, read


def later(days):
    return point(DAY + timedelta(days=days), "12:00")


def test_recorder_gapped_half_remains_valued_after_purge(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin)
    epoch = ids["energy"]
    store.ingest([(epoch, Reading(point(DAY, "07:00"), D(100))),
                  (epoch, Reading(point(DAY, "07:20"), D(101)))])
    assert store.import_day(epoch, DAY, "recorder", [
        Span(point(DAY, a), point(DAY, b), D(value)) for a, b, value in (
            ("04:45", "05:00", 1), ("05:00", "05:10", 1),
            ("05:20", "05:25", 1), ("07:10", "07:30", 5),
        )
    ])
    assert store.recalculate(str(DAY))
    store.purge(later(5))
    contract(fin, "2026-12-05T05:00", prices={"base": ".30"})
    before = read(fin, DAY)
    assert before["kwh"] == 4 and before["energy"] == Fraction("1.10")
    store.purge(later(91))
    assert not store.detail(DAY, "grid")["half"]
    after = read(fin, DAY)
    assert after == before


def test_corrected_statistical_price_remains_visible_during_compaction(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin)
    assert statistics(store, ids["energy"], DAY, ["1", "1"])
    assert store.recalculate(str(DAY))
    contract(fin, prices={"base": ".30"}, correct=True)
    before = read(fin, DAY)
    assert before["energy"] == Fraction(".60")
    store.purge(later(91))
    assert read(fin, DAY) == {**before, "pending": True}
    assert store.recalculate(str(DAY))
    assert read(fin, DAY) == before


@pytest.mark.parametrize("recorded_first", [False, True])
@pytest.mark.parametrize("gap", [False, True])
@pytest.mark.parametrize("late_correction", [False, True])
def test_recorder_statistics_lifecycle(tmp_path, recorded_first, gap, late_correction):
    store, fin, ids = build(tmp_path)
    contract(fin)
    epoch = ids["energy"]
    prefix = [
        ("04:45", "05:00", 1), ("05:00", "05:10", 1),
        ("05:20" if gap else "05:10", "05:25", 1), ("07:10", "07:30", 5),
    ]

    def recorder():
        return store.import_day(epoch, DAY, "recorder",
                                [Span(point(DAY, a), point(DAY, b), D(k)) for a, b, k in prefix])

    if recorded_first:
        assert recorder()
    store.ingest([(epoch, Reading(point(DAY, "07:00"), D(100))),
                  (epoch, Reading(point(DAY, "07:20"), D(101)))])
    if not recorded_first:
        assert recorder()
    assert statistics(store, epoch, DAY, ["1"]*8)
    assert store.recalculate(str(DAY))
    coverage = (50 if gap else 60)*HOUR//60
    before = read(fin, DAY)
    assert (before["kwh"], before["energy"], before["coverage_us"], before["statistical_coverage_us"]) == (
        9, Fraction("1.80"), coverage, 5*HOUR,
    )
    store.purge(later(5))
    assert read(fin, DAY) == before
    contract(fin, "2026-12-05T05:00", prices={"base": ".30"})
    assert read(fin, DAY)["energy"] == Fraction("2.20")
    if not late_correction:
        contract(fin, "2026-12-05T05:00", prices={"base": ".40"}, correct=True)
    expected = Fraction("2.20" if late_correction else "2.60")
    before = read(fin, DAY)
    assert before["energy"] == expected

    # Fail after the local archive and compaction writes, before acknowledgement.
    from custom_components.eleconomy.engine import store as backend

    with pytest.MonkeyPatch.context() as tx:
        def interrupted(*_):
            raise RuntimeError("interrupted retention")
        tx.setattr(backend, "archive_and_purge", interrupted)
        with pytest.raises(RuntimeError, match="interrupted retention"):
            store.purge(later(91))
    assert read(fin, DAY) == before
    assert store.detail(DAY, "grid")["half"]
    store.purge(later(91))
    assert read(fin, DAY) == {**before, "pending": True}
    assert not store.detail(DAY, "grid")["half"]
    store = Store(store.path, store.zone.key)
    store.initialize()
    fin = Finance(store)
    if late_correction:
        contract(fin, "2026-12-05T05:00", prices={"base": ".40"}, correct=True)
    pending = read(fin, DAY)
    assert pending["pending"] and pending["energy"] == Fraction("2.60")
    assert pending["priced_kwh"] == 9 and pending["unpriced_kwh"] == 0
    assert pending["categories_kwh"] == {"base": D(9)}
    assert pending["coverage_us"] == coverage and pending["total"] is None
    assert pending["subscription"] == Fraction("19.50")/31
    assert store.recalculate(str(DAY))
    assert read(fin, DAY) == {**pending, "pending": False}


def test_new_tariff_edge_cannot_split_a_compacted_publication(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin)
    epoch = ids["energy"]
    assert statistics(store, epoch, DAY, ["1", "1"])
    store.ingest([(epoch, Reading(point(DAY, "03:00"), D(100))),
                  (epoch, Reading(point(DAY, "03:20"), D(101)))])
    assert store.recalculate(str(DAY))
    store.purge(later(91))
    assert read(fin, DAY)["energy"] == Fraction(".60")
    contract(fin, "2026-12-05T01:00", prices={"base": ".30"})
    during = read(fin, DAY)
    assert during["pending"] and during["kwh"] == 3 and during["priced_kwh"] == 1
    assert during["unpriced_kwh"] == 2 and during["energy"] == Fraction(".30")
    # Scheduling an ordinary rebuild of work that is already queued must
    # neither stale the representation nor permit reuse of the old rate.
    job = store.queue_recalculation(str(DAY), str(DAY+timedelta(days=1)), later(91)+1)
    assert job["scheduled_days"] == job["remaining_days"] == 1
    assert read(fin, DAY) == during
    assert store.recalculate(str(DAY))
    assert read(fin, DAY) == {**during, "pending": False}


def test_financial_reference_values_across_retention(tmp_path):
    device = "equipment:heater"
    extra = [Source(device, "sensor.heater_energy", "synthetic-device", "energy", device)]
    extra += [Source(f"tariff:{cat}", f"sensor.index_{cat}", f"idx-{cat}", "energy", "grid", "hphc")
              for cat in ("hp", "hc")]
    store, fin, ids = build(tmp_path, extra=extra)
    hphc(fin)
    today = DAY+timedelta(days=1)
    for role, quantity in (("energy", "25.612"), ("tariff:hp", "14.976"), ("tariff:hc", "10.357")):
        assert statistics(store, ids[role], DAY, ["0"]*23 + [quantity])
    assert store.import_day(ids[device], DAY, "statistics", [
        Span(*bounds(DAY, PARIS), D("20.35"), "recorder_unverified"),
    ])
    assert statistics(store, ids[device], today, [None, "2"])
    assert statistics(store, ids["energy"], today, ["1.446"]*10)
    assert store.import_day(ids["energy"], today, "recorder", [
        Span(point(today, "10:00"), point(today, "10:20"), D("5.03")),
    ])
    assert store.recalculate(str(DAY)) and store.recalculate(str(today))
    closed, opened = read(fin, DAY), read(fin, today)
    equipment = fin.history(device, DAY, today+timedelta(days=1))["summary"]
    assert (closed["kwh"], closed["priced_kwh"], closed["unpriced_kwh"], closed["energy"], closed["total"]) == (
        D("25.612"), D("25.333"), D(".279"), Fraction("4.037754276"), None)
    assert (opened["kwh"], opened["statistical_coverage_us"], opened["energy"], opened["total"]) == (
        D("19.49"), 10*HOUR, Fraction("3.078247248"), None)
    assert (equipment["kwh"], equipment["priced_kwh"], equipment["unpriced_kwh"], equipment["energy"],
            equipment["subscription"]) == (D("22.35"), 2, D("20.35"), Fraction(".271656"), None)
    for days in (5, 92):
        store.purge(later(days))
        for day in (DAY, today):
            store.recalculate(str(day))
        assert read(fin, DAY) == closed and read(fin, today) == opened
        assert fin.history(device, DAY, today+timedelta(days=1))["summary"] == equipment
