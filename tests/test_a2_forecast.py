"""Independent scenario oracle over published SQLite proofs and payment dates."""

from datetime import date, timedelta
from fractions import Fraction as F
from itertools import product

import pytest

from custom_components.eleconomy.api import _wire
from custom_components.eleconomy.engine.forecast import overview, plan_settings, predict, settlement, update_payment_plan
from custom_components.eleconomy.engine.model import HOUR, bounds
from custom_components.eleconomy.nucleus.proofs import Group, View, cell, proof_id, Series
from custom_components.eleconomy.nucleus.store import Change
from custom_components.eleconomy.ui_data import dashboard, home_forecast, simulation
from tests.test_finance import build, contract, import_day, point

DAY = timedelta(days=1)
MONDAY = date(2026, 1, 5)


def payment_plan(start, end, rows, **other):
    return plan_settings(update_payment_plan({}, {
        "start": str(start), "end": str(end), "payments": rows, **other,
    }, confirm=True))


def test_fundamental_audit_minimum_and_sign(tmp_path):
    store, finance, epoch = build(tmp_path)
    contract(finance, label=str(MONDAY), regime="hphc", monthly="0",
             prices={"hc": ".20", "hp": ".30"}, hc="22:00-06:00")
    for i, qty in enumerate((1, 1, 1, 10)):
        import_day(store, epoch["energy"], MONDAY + i*DAY,
                   [(None, "06:00", str(qty)), ("06:00", "22:00", "0"), ("22:00", None, "0")])
    friday = MONDAY + 4*DAY
    import_day(store, epoch["energy"], friday, [("05:00", "07:00", "10")])
    today = friday + DAY
    plan = payment_plan(MONDAY, today, [{"date": str(MONDAY), "status": "paid", "amount": "4"}])
    out = home_forecast(finance, "grid", today, plan, point(today, "08:00"), ["cycle"])
    # Enumerate placements of the observed units; absent hours can only add to these costs.
    cents = [260 + sum(parts) for parts in product((20, 30), repeat=10)]
    floor = F(min(cents), 100)
    assert out["billing"]["actual"]["total"] == F("2.60")
    assert out["billing"]["total"] is None
    assert "observed_exceeds_forecast" == out["billing"]["reason"]
    assert out["billing"]["cost_minimum"] == floor
    assert out["billing"]["cost_maximum"] is None
    assert out["settlement"]["settlement"] is None
    assert out["settlement"]["balance_minimum"] == floor - 4
    assert out["settlement"]["balance_direction"] == "due"
    assert _wire(out["settlement"])["balance_minimum"] == "0.60"


@pytest.mark.parametrize("measured_hc,cohort_hc", product(range(3), range(4)))
def test_open_month_year_and_cycle_share_a_feasible_day(tmp_path, measured_hc, cohort_hc):
    store, finance, epoch = build(tmp_path)
    today = date(2026, 12, 31)
    first = today.replace(month=1, day=1)
    contract(finance, label=str(first), regime="hphc", monthly="0",
             prices={"hc": ".20", "hp": ".30"}, hc="22:00-06:00")
    for i in range((today-first).days):
        import_day(store, epoch["energy"], first+i*DAY,
                   [(None, "06:00", str(cohort_hc)),
                    ("06:00", "22:00", str(4-cohort_hc)), ("22:00", None, "0")])
    # 1 kWh in HP is established over its whole time slot; only future HC
    # can supply any additional kWh.
    import_day(store, epoch["energy"], today,
               [(None, "06:00", str(measured_hc)), ("06:00", "22:00", "1")])
    cutoff = point(today, "22:00")
    plan = payment_plan(first, today+DAY, [], budget="30")
    out = home_forecast(finance, "grid", today, plan, cutoff, ["month", "year", "cycle"])
    # The only candidate vectors preserve 1 HP and place all additional kWh in HC.
    admissible = (cohort_hc, 4-cohort_hc) == (measured_hc + (4-measured_hc-1), 1)
    past_day = F(20*cohort_hc + 30*(4-cohort_hc), 100)
    for key, elapsed in (("month", 30), ("year", 364), ("billing", 364)):
        assert out[key]["total"] == ((elapsed+1)*past_day if admissible else None)
        assert out[key]["cost_minimum"] == elapsed*past_day + F(20*measured_hc+30, 100)
    assert out["budget"]["projected_overrun"] == (max(0, 31*past_day-30) if admissible else None)


def test_conditional_balance_and_real_confirmations_are_distinct(tmp_path):
    store, finance, epoch = build(tmp_path)
    today = date(2026, 1, 10)
    contract(finance, label=str(MONDAY), monthly="0", prices={"base": "1"})
    for i in range(5):
        import_day(store, epoch["energy"], MONDAY+i*DAY, [(None, None, "2")])
    rows = [{"date": "2026-01-05", "status": "paid", "amount": "4"},
            {"date": "2026-01-06", "status": "planned", "amount": "3"},
            {"date": "2026-01-10", "status": "planned", "amount": "5", "keep": True}]
    plan = payment_plan(MONDAY, today, rows)
    balance = overview(finance, "grid", today, plan, periods=["cycle"])["settlement"]
    assert balance["payment_states"] == {
        "2026-01-05": "confirmed", "2026-01-06": "presumed", "2026-01-10": "today",
    }
    assert (balance["confirmed_paid"], balance["presumed_paid"], balance["future_planned"]) == (4, 3, 5)
    assert balance["settlement"] == 10 - (4+3+5)
    assert balance["settlement_nature"] == "estimated"
    assert (balance["balance_minimum"], balance["balance_maximum"]) == (-2, 6)
    assert balance["balance_direction"] is None
    assert simulation(finance, "grid", today, plan, "9", point(today, "08:00"))["trial"] == balance


@pytest.mark.parametrize("first_price,second_price,fixed", [
    (".20", ".30", "0"), ("0", ".30", "31"), (".50", ".20", "31"),
])
def test_price_revision_at_a_cut_cannot_supply_a_missing_price_allocation(tmp_path, first_price, second_price, fixed):
    store, finance, epoch = build(tmp_path)
    target = MONDAY+4*DAY
    contract(finance, label=str(MONDAY), monthly=fixed, prices={"base": first_price})
    contract(finance, label=f"{target}T06:00", monthly=fixed, prices={"base": second_price})
    for i in range(4):
        import_day(store, epoch["energy"], MONDAY+i*DAY, [(None, None, "20")])
    import_day(store, epoch["energy"], target, [("05:00", "07:00", "10")])
    plan = payment_plan(MONDAY, target+DAY, [], budget="20")
    for today in (target, target+DAY):
        out = home_forecast(finance, "grid", today, plan, point(today, "08:00"), ["cycle"])
        bill = out["billing"]
        costs = [80*F(first_price) + F(fixed)*5/31 + n*F(first_price)+(10-n)*F(second_price)
                 for n in range(11)]
        assert bill["cost_minimum"] == min(costs)
        assert bill["cost_maximum"] is None
        assert bill["total"] is None
        assert bill["blockers"]["incompatible_rates"] == str(target)


def test_closed_indivisible_block_uses_its_own_price_range(tmp_path):
    store, finance, epoch = build(tmp_path)
    contract(finance, label=str(MONDAY), monthly="0", prices={"base": ".20"})
    contract(finance, label=f"{MONDAY}T06:00", monthly="0", prices={"base": ".60"})
    import_day(store, epoch["energy"], MONDAY, [
        (None, "05:00", "4"), ("05:00", "07:00", ".20"), ("07:00", None, "6"),
    ])
    end = MONDAY+DAY
    bill = overview(finance, "grid", end, payment_plan(MONDAY, end, []), periods=["cycle"])["billing"]
    costs = [F("4.40") + F(n, 100)*F(".20") + F(20-n, 100)*F(".60") for n in range(21)]
    assert (bill["cost_minimum"], bill["cost_maximum"]) == (min(costs), max(costs))
    assert bill["total"] == (min(costs) + max(costs))/2
    assert bill["status"] == "forecast"


def test_next_cycle_uses_observations_after_its_start_and_reprices_the_season(tmp_path):
    store, finance, epoch = build(tmp_path)
    start, end = date(2025, 1, 1), date(2026, 1, 1)
    contract(finance, label=str(start), monthly="0", prices={"base": ".20"})
    # Keep one technical contract and record a commercial price edit.
    with store.transaction(write=False) as db:
        key = store._catalog(db).contracts[0]
    finance.edit_tariff("prices", point(end, "00:00"), [key.effective, key.revision],
                        {"prices": {"base": ".40"}}, False, point(end-DAY, "12:00"))
    for i in range(365):
        target = start+i*DAY
        import_day(store, epoch["energy"], target, [(None, None, "8" if target.month == 1 else "2")])
    plan = payment_plan(start, end, [], next_count=10)
    before = overview(finance, "grid", end-DAY, plan)["next_cycle"]
    assert before["total"] == F(".40")*(31*8+334*2)
    import_day(store, epoch["energy"], end, [(None, None, "50")])
    now = end+DAY
    after = overview(finance, "grid", now, plan, open_at=point(now, "09:00"))["next_cycle"]
    assert after["total"] == F(".40")*(50+30*8+334*2)
    assert after["monthly"] == after["total"]/10
    # An incompatible open-day seasonal profile withholds next-cycle advice.
    import_day(store, epoch["energy"], now, [(None, "06:00", "60")])
    assert overview(finance, "grid", now, plan, open_at=point(now, "09:00"))["next_cycle"]["monthly"] is None


def test_leap_day_uses_prior_february_quantity_at_target_price(tmp_path):
    store, finance, epoch = build(tmp_path)
    first, target = date(2027, 2, 1), date(2028, 2, 29)
    contract(finance, label=str(first), monthly="0", prices={"base": ".20"})
    contract(finance, label=str(target), monthly="0", prices={"base": ".50"})
    for i in range(28):
        import_day(store, epoch["energy"], first+i*DAY, [(None, None, str(i+1))])
    with store.transaction(write=False) as db:
        out = predict(db, finance, store._catalog(db), "grid", target, target+DAY, target, seasonal=True)
    assert out["total"] == 28*F(".50")
    assert out["methods"] == {"prior_year": 1}


def test_open_boundary_bridge_is_preserved_once_and_never_used_as_a_daily_model(tmp_path):
    store, finance, epoch = build(tmp_path)
    start = date(2026, 11, 1)
    today = start+10*DAY
    contract(finance, label=str(start), monthly="0", prices={"base": ".20"})
    for i in range(9):
        import_day(store, epoch["energy"], start+i*DAY, [(None, None, "5")])
    midnight = bounds(today, store.zone)[0]
    _, series = store.series(epoch["energy"])
    changes = [Change("grid", today-DAY, series, (cell(midnight-HOUR, midnight+HOUR, 6),), bridge=True)]
    store.apply(changes, store.ticket(changes))
    store.close(midnight, era=0)
    home = home_forecast(finance, "grid", today, payment_plan(start, today+DAY, []), midnight+2*HOUR, ["month", "cycle"])
    for bill in (home["month"], home["billing"]):
        assert bill["cost_minimum"] == F(".20")*(9*5+6)
        assert bill["total"] is None
        assert bill["blockers"]["closed_coverage"]


@pytest.mark.parametrize("charge,confirmed,presumed,scheduled", product((0, 4, 9), (0, 4), (0, 3), (0, 5, None)))
def test_payment_range_matches_all_possible_postings(charge, confirmed, presumed, scheduled):
    plan = payment_plan(MONDAY, MONDAY+7*DAY, [
        {"date": "2026-01-05", "status": "paid", "amount": str(confirmed)},
        {"date": "2026-01-06", "status": "planned", "amount": str(presumed)},
        {"date": "2026-01-07", "status": "planned", "amount": None if scheduled is None else str(scheduled)},
        {"date": "2026-01-08", "status": "refused"},
    ])
    out = settlement(F(charge), plan, date(2026, 1, 7), cost_range=(F(charge), F(charge)))
    balances = [charge - confirmed - p - s for p, s in product((0, presumed), (0, scheduled or 0))]
    assert out["balance_minimum"] == (None if scheduled is None else min(balances))
    assert out["balance_maximum"] == max(balances)
    assert out["settlement"] == (None if scheduled is None else charge - confirmed - presumed - scheduled)
    direction = "credit" if max(balances) < 0 else None
    if scheduled is not None:
        if min(balances) > 0:
            direction = "due"
        if not any(balances):
            direction = "balanced"
    assert out["balance_direction"] == direction


def counter_audit_proofs(store, finance, epoch, start, scenario):
    a, b = bounds(start, store.zone)
    if scenario == "linked":
        contract(finance, label=str(start), monthly="0", regime="hphc", hc="22:00-06:00",
                 prices={"hc": ".10", "hp": ".30"})
        _, native = store.series(epoch)
        cells = (cell(a, a+5*HOUR, 1), cell(a+5*HOUR, a+7*HOUR, 10), cell(a+7*HOUR, b, 0))
        target = proof_id(View((Group(native, cells),)))
        hp = Series("attested-hp", 8, role="partition", category="hp", target=target)
        changes = [Change("grid", start, native, cells),
                   Change("grid", start, hp, (cell(a, a+7*HOUR, 10),))]
        end, paid = start+DAY, "3.05"
    else:
        contract(finance, label=str(start), monthly="0", prices={"base": ".20"})
        contract(finance, label=str(start+DAY), monthly="0", regime="hphc", hc="22:00-06:00",
                 prices={"hc": ".20", "hp": ".30"})
        _, csv = store.series(epoch, "file")
        _, direct = store.series(epoch)
        opaque = (cell(b+5*HOUR, b+7*HOUR, 20),)
        if scenario == "covered":
            opaque = (cell(b, b+5*HOUR, 0), *opaque,
                      cell(b+7*HOUR, bounds(start+2*DAY, store.zone)[0], 0))
        changes = [Change("grid", start, csv, (cell(a, b, 50, quality="declared"),)),
                   Change("grid", start+DAY, direct, opaque)]
        end, paid = start+2*DAY, "17" if scenario == "covered" else "12"
    store.apply(changes, store.ticket(changes))
    store.close(bounds(end, store.zone)[0], era=store.era())
    return end, payment_plan(start, end, [{"date": str(start), "status": "paid", "amount": paid}])


@pytest.mark.parametrize("scenario,minimum,total,due", [
    ("linked", "3.10", "3.10", "0.05"), ("mixed", "14.00", None, "2.00"),
])
def test_counter_audit_separate_spending_is_preserved(tmp_path, scenario, minimum, total, due):
    store, finance, epoch = build(tmp_path)
    end, plan = counter_audit_proofs(store, finance, epoch["energy"], MONDAY, scenario)
    data = _wire(home_forecast(finance, "grid", end, plan, point(end, "08:00"), ["cycle"]))
    assert data["billing"]["total"] == total
    assert data["billing"]["cost_minimum"] == minimum
    assert data["settlement"]["balance_minimum"] == due
    assert data["settlement"]["balance_direction"] == "due"


def test_second_audit_closed_csv_and_opaque_cycle_has_a_credit_bound(tmp_path):
    store, finance, epoch = build(tmp_path)
    end, plan = counter_audit_proofs(store, finance, epoch["energy"], MONDAY, "covered")
    data = _wire(home_forecast(finance, "grid", end, plan, point(end, "08:00"), ["cycle"]))
    assert data["billing"]["total"] is None
    amounts = [1000 + n*20 + (20-n)*30 for n in range(21)]
    assert data["billing"]["cost_minimum"] == f"{min(amounts)/100:.2f}"
    assert data["billing"]["cost_maximum"] == f"{max(amounts)/100:.2f}"
    assert data["settlement"]["settlement"] is None
    assert data["settlement"]["balance_minimum"] == "-3.00"
    assert data["settlement"]["balance_maximum"] == "-1.00"
    assert data["settlement"]["balance_direction"] == "credit"


@pytest.mark.parametrize("automatic", [False, True])
def test_counter_audit_civil_scenario_is_not_a_substitute_for_cycle_advice(tmp_path, automatic):
    store, finance, epoch = build(tmp_path)
    start, end = date(2025, 2, 7), date(2026, 2, 7)
    today = end+7*DAY
    contract(finance, label=str(start), monthly="0", prices={"base": ".20"})
    for i in range((today-start).days):
        day = start+i*DAY
        if day not in (end, end+DAY):
            import_day(store, epoch["energy"], day, [(None, None, "5")])
    plan = plan_settings({"cycle_mode": "automatic", "next_count": 12, "payments": [
        {"date": "2026-02-01", "status": "planned", "amount": "30"},
    ]}) if automatic else payment_plan(start, end, [], next_count=12)
    out = dashboard(finance, "grid", today, plan, point(today, "08:00"))
    if automatic:
        assert out["cycle"]["reason"] == "conflicting_cycle_dates"
        assert out["next_cycle"] is None
    else:
        assert out["next_cycle"]["monthly"] is None
    assert out["annual"]["total"] == 365
    assert out["annual"]["recommended"] is None
    assert out["annual"]["recommendation_blocked"] == "next_cycle"
