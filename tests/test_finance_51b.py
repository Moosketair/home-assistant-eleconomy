"""Financial expenses and scenarios on disposable Nucleus histories."""

from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction as F
import os

import pytest

from custom_components.eleconomy.engine.finance import days
from custom_components.eleconomy.engine.forecast import overview, plan_settings, predict, settlement, update_payment_plan
from custom_components.eleconomy.engine.model import HOUR, Span, bounds
from custom_components.eleconomy.nucleus.proofs import cell
from custom_components.eleconomy.nucleus.store import Change
from custom_components.eleconomy.ui_analysis import comparison
from custom_components.eleconomy.ui_data import dashboard, timeline
from tests.nucleus_fixture import publish_day
from tests.test_finance import build, contract, import_day, point

ONE = timedelta(days=1)


@pytest.mark.parametrize("severe", [False, True])
@pytest.mark.parametrize("origin", ["statistics", "direct"])
def test_real_shape_of_blocked_cycle_on_synthetic_evidence(tmp_path, severe, origin):
    store, fin, epoch = build(tmp_path)
    year_start, today, end = date(2026, 2, 7), date(2026, 12, 11), date(2027, 2, 7)
    hp, hc, monthly = F(".175680"), F(".135828"), F("23.39")
    contract(fin, label=str(year_start), regime="hphc", monthly="23.39",
             prices={"hp": ".175680", "hc": ".135828"}, hc="22:00-06:00")
    gaps = 0
    expected_estimate = F(0)
    absent = next(days(year_start+3*ONE, today))
    for i, day in enumerate(days(year_start, today)):
        thin = (day.month == 6 and gaps < 24) if severe else i % 7 == 3 and gaps < 40
        if thin:
            gaps += 1
            if gaps % 5 == 1:
                continue
        a, b = bounds(day, store.zone)
        morning, evening = point(day, "06:00"), point(day, "22:00")
        thirds = [Span(a, morning, Decimal(7)), Span(morning, evening, Decimal(24)),
                  Span(evening, b, Decimal(3))]
        publish_day(store, epoch["energy"], day, origin, thirds[1:2] if thin else thirds)
        expected_estimate += 24*hp + (0 if thin else 10*hc)
    publish_day(store, epoch["energy"], today, "direct", [
        Span(bounds(today, store.zone)[0], point(today, "06:00"), Decimal(1)),
    ])
    raw = {"start": str(year_start), "end": str(end), "schedule": {
        "amount": "150", "first": "2026-03-07", "day": 7, "count": 11, "balance_date": "2027-02-05",
    }}
    plan = plan_settings(update_payment_plan({}, raw, confirm=True))
    out = dashboard(fin, "grid", today, plan, point(today, "08:00"))
    bill = out["billing"]
    assert bill["future_subscription"] == sum(monthly / monthrange(d.year, d.month)[1] for d in days(today, end))
    if origin == "statistics":
        assert bill["future_days"] == 58 and bill["modeled_energy_days"] == 0
        assert bill["future_energy"] is None and bill["total"] is None
        assert out["settlement"]["settlement"] is None and out["settlement"]["replacement"] is None
        report = fin.history("grid", year_start, today)
        assert report["summary"]["kwh"] is None and report["summary"]["energy"] is None
        reference = report["statistical_reference"]
        assert (reference["nature"], reference["coverage"], reference["energy"]) == (
            "estimated", "partial", expected_estimate)
        return
    assert bill["future_days"] == bill["modeled_energy_days"] == 58
    assert bill["historical_missing_days"] == gaps
    assert bill["future_energy"] == 58*(24*hp + 10*hc)
    if severe or os.getenv("ELECONOMY_51B_PARENT"):
        assert bill["total"] is None and out["settlement"]["settlement"] is None
        assert out["settlement"]["replacement"] is None
        return
    assert gaps == bill["historical_modeled_days"] == 40
    assert bill["historical_estimated_energy"] == (40*10*hc + 8*24*hp)
    oracle = (end-year_start).days*(24*hp + 10*hc) + sum(
        monthly/monthrange(d.year, d.month)[1] for d in days(year_start, end))
    assert bill["total"] == oracle
    balance = out["settlement"]
    assert balance["presumed_paid"] == balance["paid"] == 1500
    assert balance["planned"] == 150 and balance["remaining_installments"] == 1
    assert balance["settlement"] == oracle - 1650 and balance["replacement"] == oracle - 1500
    assert balance["balance_to_date"] == bill["observed"]["total"] - 1500
    assert bill["observed"]["total"] - bill["actual"]["total"] == hc + monthly/31
    assert balance["balance_to_date_status"] == "partial"
    row = fin.history("grid", absent, absent+ONE)["days"][0]
    assert row["energy"] is None and row["kwh"] is None and row["total"] == monthly/28
    assert row["status"] == "partial"


def test_cycle_proposal_does_not_bind_payments_and_rejects_conflicts(tmp_path):
    _, fin, _ = build(tmp_path)
    start, end, today = "2024-02-29", "2025-02-28", date(2024, 12, 11)
    contract(fin, label=start)
    raw = {"schedule": {"first": "2024-03-07", "day": 7, "count": 12, "amount": "150",
                        "balance_date": "2025-02-28"}}
    none = overview(fin, "grid", today, plan_settings(raw))
    assert none["cycle"] == {"mode": "none", "confirmed": False} and none["billing"] is None
    auto = overview(fin, "grid", today, plan_settings({**raw, "cycle_mode": "automatic"}))
    assert auto["cycle"] == {"mode": "automatic", "start": start, "end": end,
                             "confirmed": False, "basis": "contract_anniversary"}
    assert auto["settlement"]["cycle_not_linked"] and auto["settlement"]["settlement"] is None
    manual = plan_settings(update_payment_plan({}, {**raw, "start": "2024-03-02", "end": "2025-03-02"},
                                               confirm=True))
    assert overview(fin, "grid", today, manual)["cycle"] == {
        "mode": "manual", "start": "2024-03-02", "end": "2025-03-02", "confirmed": True,
    }
    contract(fin, label="2025-02-04", supplier="Different")
    conflict = overview(fin, "grid", today, plan_settings({**raw, "cycle_mode": "automatic"}))
    assert conflict["cycle"]["reason"] == "conflicting_cycle_dates" and conflict["billing"] is None


def test_financial_half_hours_and_days_agree_through_spring_dst(tmp_path):
    store, fin, epoch = build(tmp_path)
    day = date(2026, 3, 29)
    contract(fin, monthly="31")
    a, b = bounds(day, store.zone)
    publish_day(store, epoch["energy"], day, "direct", [Span(a, a+HOUR//2, Decimal(2))])
    data = timeline(fin, "grid", day, day+ONE, "half", now=a+HOUR)
    assert len(data["bars"]) == 46 and data["summary"]["total"] == F("1.40")
    assert sum(r["subscription"] for r in data["bars"]) == 1
    assert sum(r["total"] for r in data["bars"]) == data["summary"]["total"]
    assert all(r["kwh"] is None for r in data["bars"][1:])
    assert b-a == 23*HOUR


def test_equal_periods_compare_subscription_even_without_energy_price(tmp_path):
    store, fin, epoch = build(tmp_path)
    day = date(2026, 11, 12)
    contract(fin, monthly="30", prices={})
    for label in (day-ONE, day):
        import_day(store, epoch["energy"], label, [(None, None, "8")])
    result = comparison(fin, "grid", day, day+ONE, bounds(day+ONE, store.zone)[0], "day")
    assert result["eur"]["difference"] == 0 and result["eur_status"] == "partial"


@pytest.mark.parametrize("total,settled,adjusted", [("1800", 150, 300), ("1400", -250, 0)])
def test_settlement_uses_planned_and_paid_once_and_replacement_handles_credit(total, settled, adjusted):
    raw = {"start": "2026-01-01", "end": "2027-01-01", "schedule": {
        "first": "2026-01-07", "day": 7, "count": 11, "amount": "150", "balance_date": "2026-12-07",
    }}
    plan = plan_settings(update_payment_plan({}, raw, confirm=True))
    result = settlement(F(total), plan, date(2026, 10, 8))
    assert result["settlement"] == settled and result["replacement"] == adjusted
    assert result["remaining_installments"] == 1
    final = settlement(F(total), plan, date(2026, 11, 9))
    assert final["settlement"] == settled and final["replacement"] is None and final["remaining_installments"] == 0


@pytest.mark.parametrize("quantity,expected", [(".20", F(".04")), ("4", None)])
def test_small_unpriced_quantity_is_valued_as_a_scenario_not_redistributed(tmp_path, quantity, expected):
    store, fin, epoch = build(tmp_path)
    day = date(2026, 11, 12)
    contract(fin, regime="hphc", prices={"hc":".10","hp":".30"}, monthly="30", hc="22:00-06:00")
    import_day(store, epoch["energy"], day, [
        (None, "05:45", "2"), ("05:45", "06:15", quantity), ("06:15", "22:00", "6"), ("22:00", None, "2"),
    ])
    with store.transaction(write=False) as db:
        catalog = store._catalog(db)
        result = predict(db, fin, catalog, "grid", day, day+ONE, day+ONE, seasonal=False)
    assert result["actual"]["total"] == F("3.20")
    assert result["historical_estimated_energy"] == expected
    assert result["total"] == (F("3.20")+expected if expected is not None else None)
    row = fin.history("grid", day, day+ONE)["days"][0]
    assert row["categories_kwh"] == {"hp": F(6), "hc": F(4)} and row["unpriced_kwh"] == F(quantity)


def test_next_cycle_uses_seasonal_projection_and_explicit_instalment_count(tmp_path):
    store, fin, epoch = build(tmp_path)
    a, b = date(2025, 1, 1), date(2026, 1, 1)
    contract(fin, label=str(a), prices={"base": ".20"}, monthly="10")
    for day in days(a, b):
        import_day(store, epoch["energy"], day, [(None, None, "5")])
    raw = update_payment_plan({}, {"start": str(a), "end": str(b), "payments": []}, confirm=True)
    assert overview(fin, "grid", b, plan_settings(raw))["next_cycle"] is None
    for count in (11, 12):
        for today in (b-ONE, b):
            suggested = overview(fin, "grid", today, plan_settings({**raw, "next_count": count}))["next_cycle"]
            assert suggested["total"] == 365 + 120 and suggested["monthly"] == F(485, count)
            assert suggested["basis"] == "prior_year"
        # A day of the new cycle has elapsed without evidence or a comparable
        # closed cohort in that cycle. It no longer counts as future energy.
        assert overview(fin, "grid", b+ONE, plan_settings({**raw, "next_count": count}))["next_cycle"]["monthly"] is None
    contract(fin, label="2026-03-01", supplier="Different")
    assert overview(fin, "grid", b, plan_settings({**raw, "next_count": 11}))["next_cycle"]["monthly"] is None


@pytest.mark.parametrize(("gap_count", "last_kwh"), [(0, "5"), (0, "50"), (2, "5")])
def test_next_cycle_qualifies_the_confirmed_slice_of_each_month(tmp_path, gap_count, last_kwh):
    store, fin, epoch = build(tmp_path)
    a, b, c = date(2025, 2, 7), date(2026, 2, 7), date(2027, 2, 7)
    contract(fin, label=str(a), prices={"base": ".20"}, monthly="10")
    for day in days(a, b):
        if gap_count and day in (b-4*ONE, b-3*ONE):
            continue
        import_day(store, epoch["energy"], day, [(None, None, last_kwh if day == b-ONE else "5")])
    raw = update_payment_plan({}, {"start": str(a), "end": str(b), "payments": [], "next_count": 12}, confirm=True)
    for today in (b-ONE, b, b+ONE):
        suggested = overview(fin, "grid", today, plan_settings(raw))["next_cycle"]
        with store.transaction(write=False) as db:
            sample = predict(db, fin, store._catalog(db), "grid", b, c, b, seasonal=True,
                             reference_cycle=(a, b), sample_before=today)
        assert sample["future_days"] == 365
        if gap_count:
            assert sample["modeled_energy_days"] == 359 and sample["total"] is None
            assert suggested["monthly"] is None
        elif today < b:
            # The last homologous day has not closed, and the six-day
            # boundary has too few comparable weekend days for a fallback.
            assert sample["modeled_energy_days"] == 364 and sample["total"] is None
            assert suggested["monthly"] is None
        elif today == b:
            expected = 485 + (9 if last_kwh == "50" else 0)
            assert sample["modeled_energy_days"] == 365 and sample["total"] == expected
            assert suggested["total"] == expected and suggested["monthly"] == F(expected, 12)
        else:
            assert suggested["monthly"] is None


def test_partial_prefix_does_not_appear_to_save_money(tmp_path):
    store, fin, epoch = build(tmp_path)
    today = date(2026, 11, 12)
    yesterday = today-ONE
    contract(fin, monthly="30", regime="hphc", prices={"hc":".10","hp":".30"}, hc="00:00-00:15")
    import_day(store, epoch["energy"], yesterday, [(None,"00:15","1"), ("00:15","00:30","9")])
    import_day(store, epoch["energy"], today, [(None,"00:10","1"), ("00:10","00:30","9")])
    outcome = comparison(fin, "grid", today, today+ONE, bounds(today, store.zone)[0]+HOUR, "day")
    assert outcome["method"] == "energy_prefix" and outcome["kwh"]["difference"] == 0
    assert outcome["eur"]["difference"] == F("-2.70") and outcome["eur_status"] == "partial"


def test_exact_crossing_disjoint_from_a_missing_day(tmp_path):
    store, fin, epoch = build(tmp_path)
    start, boundary, gap, end = [date(2026, 11, n) for n in (1, 11, 16, 21)]
    contract(fin, label=str(start), monthly="30")
    midnight = bounds(boundary, store.zone)[0]
    left, right = midnight-HOUR//12, midnight+HOUR//12
    _, series = store.series(epoch["energy"])
    changes = [Change("grid", boundary-ONE, series, (cell(left, right, 2),), bridge=True)]
    for day in days(start, end):
        if day == gap:
            continue
        x, y = bounds(day, store.zone)
        if day == boundary-ONE:
            y, quantity = left, 9
        elif day == boundary:
            x, quantity = right, 9
        else:
            quantity = 10
        changes.append(Change("grid", day, series, (cell(x, y, quantity),)))
    store.apply(changes, store.ticket(changes))
    store.close(bounds(end, store.zone)[0], era=0)
    with store.transaction(write=False) as db:
        result = predict(db, fin, store._catalog(db), "grid", start, end, end, seasonal=False)
    assert result["actual"]["total"] == 58 and result["actual"]["trans_civil"]
    assert result["historical_missing_days"] == result["historical_modeled_days"] == 1
    assert result["historical_estimated_energy"] == F(2) and result["total"] == 60
