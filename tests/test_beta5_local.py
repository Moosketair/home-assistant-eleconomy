"""Reproduce the Local beta.4 failures using only synthetic observations."""

from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from custom_components.eleconomy.engine.model import HOUR, Reading, Source, Span, bounds

from tests.test_finance import PARIS, build, contract, point, read

DAY = date(2026, 12, 5)
D = Decimal


def statistics(store, epoch, day, amounts):
    start, _ = bounds(day, PARIS)
    return store.import_day(
        epoch, day, "statistics",
        [Span(start+i*HOUR, start+(i+1)*HOUR, D(value), "recorder_unverified")
         for i, value in enumerate(amounts) if value is not None],
    )


def hphc(finance, **kwargs):
    return contract(finance, "2026-02-07", regime="hphc", monthly="23.39",
                    prices={"hp": ".17568", "hc": ".135828"}, hc="22:00-06:00", **kwargs)


@pytest.mark.parametrize(("total", "expected", "residual"), [
    ("25.612", "4.037754276", "0.279"),
    ("25.333", "4.037754276", "0"),
    ("25.300", None, "-0.033"),
    ("40", None, "14.667"),
])
def test_closed_statistics_indexes(tmp_path, total, expected, residual):
    indexes = tuple(Source(f"tariff:{cat}", f"sensor.index_{cat}", f"idx-{cat}", "energy", "grid", "hphc")
                    for cat in ("hp", "hc"))
    store, fin, ids = build(tmp_path, extra=indexes)
    hphc(fin)
    for role, quantity in (("energy", total), ("tariff:hp", "14.976"), ("tariff:hc", "10.357")):
        assert statistics(store, ids[role], DAY, ["0"]*23 + [quantity])
    assert store.recalculate(str(DAY))
    result = read(fin, DAY)
    assert result["kwh"] == D(total)
    assert result["coverage_us"] == 0
    assert result["statistical_coverage_us"] == 24*HOUR
    assert result["index_difference_kwh"] == D(residual)
    assert result["energy"] == (Fraction(expected) if expected is not None else None)
    if expected is not None:
        assert result["priced_kwh"] == D("25.333")
        assert result["categories_kwh"] == {"hp": D("14.976"), "hc": D("10.357")}
    if residual != "0":
        assert result["total"] is None


def test_index_category_with_intra_day_price_change_is_not_divided(tmp_path):
    indexes = tuple(Source(f"tariff:{cat}", f"sensor.index_{cat}", f"idx-{cat}", "energy", "grid", "hphc")
                    for cat in ("hp", "hc"))
    store, fin, ids = build(tmp_path, extra=indexes)
    hphc(fin)
    contract(fin, "2026-12-05T12:30", regime="hphc", prices={"hp": ".2", "hc": ".135828"}, hc="22:00-06:00")
    assert statistics(store, ids["energy"], DAY, ["1"]*24)
    assert statistics(store, ids["tariff:hp"], DAY, ["0"]*23+["16"])
    assert statistics(store, ids["tariff:hc"], DAY, ["0"]*23+["8"])
    store.recalculate(str(DAY))
    result = read(fin, DAY)
    assert result["energy"] == Fraction("1.086624") and result["priced_kwh"] == 8
    assert result["unpriced_kwh"] == 16 and result["total"] is None


def test_current_statistics_fill_only_disjoint_intervals(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin)
    epoch = ids["energy"]
    assert statistics(store, epoch, DAY, ["1"]*8)
    # 06:45–07:15 overlaps *both* the 06:00 and 07:00 statistics.
    store.ingest([(epoch, Reading(point(DAY, "06:45"), D(100))),
                  (epoch, Reading(point(DAY, "07:15"), D(102)))])
    assert store.recalculate(str(DAY))
    result = read(fin, DAY)
    assert result["kwh"] == 8  # 6 accepted statistical hours + 2 kWh directly observed
    assert result["coverage_us"] == HOUR//2
    assert result["statistical_coverage_us"] == 6*HOUR
    assert result["energy"] == Fraction("1.60")
    assert result["total"] is None


@pytest.mark.parametrize("recorded_first", [False, True])
def test_recorder_prefix_and_statistics_complement_live_without_counting_twice(tmp_path, recorded_first):
    store, fin, ids = build(tmp_path)
    contract(fin)
    epoch = ids["energy"]
    def recorder():
        assert store.import_day(epoch, DAY, "recorder", [
            Span(point(DAY, "05:01"), point(DAY, "05:12"), D(2)),
            Span(point(DAY, "07:10"), point(DAY, "07:30"), D(5)),
        ])
    if recorded_first:
        recorder()
    store.ingest([(epoch, Reading(point(DAY, "07:00"), D(100))),
                  (epoch, Reading(point(DAY, "07:20"), D(101)))])
    if not recorded_first:
        recorder()
    assert statistics(store, epoch, DAY, ["1"]*8)
    assert store.recalculate(str(DAY))
    result = read(fin, DAY)
    assert result["kwh"] == 9  # 6 disjoint statistical hours + 2 Recorder + 1 live
    assert result["energy"] == Fraction("1.80")
    assert result["coverage_us"] == 31*HOUR//60
    assert result["statistical_coverage_us"] == 6*HOUR


@pytest.mark.parametrize("raw_expired", [False, True])
def test_recorder_prefix_reprices_real_halves_when_its_block_is_too_coarse(tmp_path, raw_expired):
    store, fin, ids = build(tmp_path)
    contract(fin)
    epoch = ids["energy"]
    store.ingest([(epoch, Reading(point(DAY, "07:00"), D(100))),
                  (epoch, Reading(point(DAY, "07:20"), D(101)))])
    assert store.import_day(epoch, DAY, "recorder", [
        Span(point(DAY, "05:00"), point(DAY, "05:30"), D(1)),
        Span(point(DAY, "05:30"), point(DAY, "06:00"), D(1)),
        Span(point(DAY, "07:10"), point(DAY, "07:30"), D(5)),
    ])
    store.recalculate(str(DAY))
    assert read(fin, DAY)["energy"] == Fraction(".60")
    if raw_expired:
        store.purge(point(DAY+timedelta(days=5), "12:00"))
        with store.transaction(write=False) as db:
            row, = db.execute("SELECT payload FROM profiles WHERE origin='recorder' AND grain='day'").fetchone()
            assert "recorder_cells" not in row and "prefix_cells" in row
    contract(fin, "2026-12-05T05:30", prices={"base": ".30"})
    assert read(fin, DAY)["energy"] == Fraction(".80")
    store.purge(point(DAY+timedelta(days=91), "12:00"))
    assert not store.detail(DAY, "grid")["half"]
    assert read(fin, DAY)["energy"] == Fraction(".80")


@pytest.mark.parametrize("day", [date(2026, 3, 29), date(2026, 10, 25)])
def test_finance_dst_does_not_invent_slots(tmp_path, day):
    store, fin, ids = build(tmp_path)
    hphc(fin)
    start, end = bounds(day, PARIS)
    hours = (end-start)//HOUR
    assert statistics(store, ids["energy"], day, ["1"]*hours)
    assert store.recalculate(str(day))
    result = read(fin, day)
    assert result["kwh"] == hours and result["statistical_coverage_us"] == end-start
    assert result["priced_kwh"] == hours
    assert not store.detail(day, "grid")["half"]


def test_live_append_keeps_published_projection_but_correction_invalidates(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin)
    epoch = ids["energy"]
    assert statistics(store, epoch, DAY, ["1"])
    store.ingest([(epoch, Reading(point(DAY, "01:00"), D(100))),
                  (epoch, Reading(point(DAY, "01:10"), D(101)))])
    store.recalculate(str(DAY))
    previous = read(fin, DAY)
    store.ingest([(epoch, Reading(point(DAY, "01:20"), D(102)))])
    pending = read(fin, DAY)
    assert pending["pending"] and pending["kwh"] == previous["kwh"] == 2
    assert pending["energy"] == previous["energy"] == Fraction(".40")
    assert statistics(store, epoch, DAY, ["2"])
    invalid = read(fin, DAY)
    assert invalid["pending"] and invalid["kwh"] is None and invalid["energy"] is None


def test_equipment_hour_crossing_rate_is_not_split_and_archived_price_survives(tmp_path):
    scope = "equipment:heater"
    device = Source(scope, "sensor.heater_energy", "synthetic-device", "energy", scope)
    store, fin, ids = build(tmp_path, extra=(device,))
    contract(fin, "2026-02-07", regime="hphc", prices={"hp": ".20", "hc": ".10"}, hc="22:30-06:00")
    assert statistics(store, ids[scope], DAY, [None]*21 + ["2", "3", "4"])
    store.recalculate(str(DAY))
    for _ in range(2):
        result = read(fin, DAY, scope)
        assert result["kwh"] == 9 and result["priced_kwh"] == 6 and result["unpriced_kwh"] == 3
        assert result["energy"] == Fraction(".80")
        assert result["total"] is None and result["subscription"] is None
        store.purge(bounds(DAY+timedelta(days=91), PARIS)[0])


def test_presumption_does_not_confirm_a_new_billing_date():
    from custom_components.eleconomy.engine.forecast import plan_settings, settlement, update_payment_plan

    raw = {"start": "2026-03-01", "end": "2027-03-01", "schedule": {
        "first": "2026-03-05", "day": 5, "count": 11, "amount": "150", "balance_date": "2027-02-05",
    }}
    today = date(2026, 12, 6)
    plan = update_payment_plan({}, raw, confirm=True)
    result = settlement(Fraction(1800), plan_settings(plan), today)
    assert result["presumed_paid"] == 1500 and result["confirmed_paid"] is None
    assert result["future_planned"] == result["settlement"] == 150
    on_debit = settlement(Fraction(1800), plan_settings(plan), DAY)
    assert on_debit["presumed_paid"] == 1350 and on_debit["future_planned"] == 300
    assert on_debit["payment_states"][str(DAY)] == "today"
    edited = {**raw, "payments": [
        {"date": "2026-04-05", "status": "paid", "amount": "155"},
        {"date": "2026-12-05", "status": "refused"},
    ]}
    linked = update_payment_plan(plan, edited)
    after = settlement(Fraction(1800), plan_settings(linked), today)
    assert (after["presumed_paid"], after["confirmed_paid"], after["settlement"]) == (1200, 155, 295)
    edited["payments"].append({"date": "2026-12-08", "status": "planned", "amount": "150"})
    displaced = settlement(Fraction(1800), plan_settings(update_payment_plan(linked, edited)), today)
    assert displaced["cycle_not_linked"] and displaced["settlement"] is None
    assert all(row["status"] != "presumed" for row in plan_settings(plan)["payments"])


def test_reset_fences_old_calculation_even_when_generation_restarts(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin)
    epoch = ids["energy"]
    assert statistics(store, epoch, DAY, ["2"])
    cutoff = point(DAY, "01:00")

    def reset_and_collect():
        store.erase_energy(cutoff, "erase_now", "old-plan")
        # A stale Recorder read cannot restore pre-cut evidence.
        assert not statistics(store, epoch, DAY, ["2"])
        start, _ = bounds(DAY, PARIS)
        with pytest.raises(ValueError, match="Retired"):
            store.import_history_batch(epoch, {DAY: [Span(start, cutoff, D(2), "recorder_unverified")]},
                                       False, start, {"id": "old-plan"})
        store.ingest([(epoch, Reading(cutoff+1, D(10))),
                      (epoch, Reading(point(DAY, "01:20"), D(11)))])

    assert not store.recalculate(str(DAY), reset_and_collect)
    assert store.day_report(DAY, "grid")["day"] == {"pending": True}
    assert store.recalculate(str(DAY))
    assert read(fin, DAY)["kwh"] == 1
    assert read(fin, DAY)["energy"] == Fraction(".20")
    assert store.reset_state()["at"] == cutoff


def test_manual_recalculation_reads_only_stored_period(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin)
    assert statistics(store, ids["energy"], DAY, ["2"])
    previous = DAY-timedelta(days=1)
    assert statistics(store, ids["energy"], previous, ["5"])
    store.maintain(point(DAY, "19:00"))
    job = store.queue_recalculation(str(DAY), str(DAY+timedelta(days=1)), point(DAY,"20:00"))
    assert job["scheduled_days"] == job["remaining_days"] == 1
    assert store.queue_recalculation(None, None, point(DAY,"20:01")) == job
    assert read(fin, DAY)["kwh"] == 2 and read(fin, DAY)["pending"]
    assert not read(fin, previous)["pending"]
    store.maintain(point(DAY,"20:01"))
    assert store.maintenance_status()["status"] == "complete"


def test_ordinary_manual_recalculation_keeps_complete_published_cost(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin, monthly="31")
    assert store.import_day(ids["energy"], DAY, "recorder", [
        Span(*bounds(DAY, PARIS), D("8.25")),
    ])
    store.recalculate(str(DAY))
    store.queue_recalculation(str(DAY),str(DAY+timedelta(days=1)),point(DAY,"22:30"))
    result = read(fin,DAY)
    assert result["pending"] and result["total"] == Fraction("2.65")
    assert fin.history("grid",DAY,DAY+timedelta(days=1))["summary"]["total"] == Fraction("2.65")


def test_price_correction_then_recalculation_keeps_the_new_cost(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin, monthly="31")
    epoch = ids["energy"]
    assert store.import_day(epoch, DAY, "recorder", [Span(*bounds(DAY, PARIS), D("8.25"))])
    store.recalculate(str(DAY))
    assert read(fin, DAY)["total"] == Fraction("2.65")
    contract(fin, prices={"base": ".30"}, monthly="31", correct=True)
    assert read(fin, DAY)["total"] == Fraction("3.475")
    store.queue_recalculation(str(DAY),str(DAY+timedelta(days=1)),point(DAY,"22:30"))
    result = read(fin, DAY)
    assert result["pending"] and result["total"] == Fraction("3.475")
    assert store.recalculate(str(DAY))
    result = read(fin, DAY)
    assert not result["pending"] and result["total"] == Fraction("3.475")


def test_recorder_append_after_live_keeps_snapshot_at_corrected_rate(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin)
    epoch = ids["energy"]
    previous = [
        Span(point(DAY, "05:01"), point(DAY, "05:12"), D(2)),
        Span(point(DAY, "07:10"), point(DAY, "07:30"), D(5)),
    ]
    assert store.import_day(epoch, DAY, "recorder", previous)
    store.ingest([(epoch, Reading(point(DAY, "07:00"), D(100))),
                  (epoch, Reading(point(DAY, "07:20"), D(101)))])
    store.recalculate(str(DAY))
    assert read(fin,DAY)["energy"] == Fraction(".60")
    contract(fin, prices={"base": ".30"}, correct=True)
    assert read(fin,DAY)["energy"] == Fraction(".90")
    assert store.import_day(epoch, DAY, "recorder", [
        *previous, Span(point(DAY, "07:30"), point(DAY, "07:50"), D(3)),
    ])
    pending = read(fin, DAY)
    assert pending["pending"] and pending["kwh"] == 3 and pending["energy"] == Fraction(".90")
    assert store.recalculate(str(DAY))
    assert read(fin, DAY)["energy"] == Fraction(".90")


def test_today_and_history_make_progress_together(tmp_path):
    store, fin, ids = build(tmp_path)
    contract(fin)
    epoch = ids["energy"]
    for offset in range(1, 21):
        assert statistics(store, epoch, DAY-timedelta(days=offset), ["1"])
    at = point(DAY, "10:00")
    for i in range(1, 21):
        store.ingest([(epoch, Reading(at+(i-1)*HOUR//60, D(i/10))),
                      (epoch, Reading(at+i*HOUR//60, D((i+1)/10)))])
        published = []
        assert store.maintain(at+i*HOUR//60, 2, published=published)[0] == 2
        assert published[0] == str(DAY)
        assert len(store.pending()) == 20-i
