"""Independent civil ledgers, from submitted SQLite evidence to public money."""

from fractions import Fraction as F
from itertools import product

import pytest

from custom_components.eleconomy.api import _wire
from custom_components.eleconomy.engine.finance import combine_periods
from custom_components.eleconomy.engine.model import HOUR, bounds
from custom_components.eleconomy.nucleus.proofs import Cell, Group, Series, View, cell, proof_id
from custom_components.eleconomy.nucleus.store import Change
from custom_components.eleconomy.nucleus_ha import HAFinance
from tests.nucleus_fixture import store_at
from tests.test_a2_calculation import DAY, ONE, base_price, setup


def publish(store, *changes, end):
    store.apply(changes, store.ticket(changes))
    store.close(end, era=store.era())


def terms(finance, regime, at, price, fee):
    # 00–06 is cheap time, both days are red. The revision at 06 makes
    # every subsequent rate 0.30; earlier HP is never occupied.
    payload = {"supplier": "Fixture", "monthly": fee}
    if regime == "base":
        payload["prices"] = {"base": price}
    elif regime == "hphc":
        payload.update(hc="22:00-06:00", prices={"hc": price, "hp": ".30"})
    else:
        payload["prices"] = {f"{color}_{slot}": price if slot == "hc" else ".30"
                             for color, slot in product(("blue", "white", "red"), ("hc", "hp"))}
    command = {"id": str(at), "contract": {"effective": at, "regime": regime, "payload": payload}}
    if regime == "tempo":
        command["colors"] = {str(DAY+i*ONE): "red" for i in (-1, 0, 1)}
    finance.apply(command)


def optional_sum(*items):
    present = [v for v in items if v is not None]
    return sum(present) if present else None


def check_money(row, justified, estimated, fixed, status):
    subtotal = optional_sum(justified, estimated)
    spending = optional_sum(subtotal, fixed)
    assert (row["status"], row["energy"], row["subscription"], row["total"]) == (
        status, subtotal, fixed, spending)
    assert (row["justified_energy"], row["estimated_energy"]) == (justified, estimated)
    public = _wire(row)
    assert public["status"] == status and not any(k.startswith("_") for k in public)
    for key, amount in (("estimated_energy", estimated), ("justified_energy", justified), ("total", spending)):
        # All amounts in this ledger are whole cents.
        if amount is None:
            assert public[key] is None
        else:
            cents = 100 * amount
            assert cents == int(cents)
            assert public[key] == f"{int(cents)//100}.{int(cents)%100:02d}"


# Manual, per-day standing charges in December, including a cut at 06:00.
FEES = (("0", "0", 0, 0), ("31", "31", 1, 1), (None, "31", F(".75"), 1), (None, None, None, None))
FIRST = (("measured", 0), ("corrected", 2), ("estimated", 0), ("estimated", 2),
         ("statistical", 0), ("unqualified", 0), (None, None))


@pytest.mark.parametrize("regime", ("base", "hphc", "tempo"))
@pytest.mark.parametrize("rate", ("0", ".10", None))
@pytest.mark.parametrize("fees", FEES)
def test_independent_closed_ledger(tmp_path, regime, rate, fees):
    """252 distinct two-day ledgers; no expected value comes from the tariff engine."""
    first_fee, second_fee, fixed, tomorrow = fees
    for i, (quality, kwh) in enumerate(FIRST):
        store, finance, ids = setup(tmp_path / str(i), zone="Europe/Paris")
        _, meter = store.series(ids["energy"])
        start, midnight = bounds(DAY, store.zone)
        change = start + 6*HOUR
        end = midnight + 24*HOUR
        terms(finance, regime, start, rate, first_fee)
        terms(finance, regime, change, ".30", second_fee)
        cells = [] if quality is None else [cell(start, change, kwh, quality=quality)]
        cells.append(cell(change, midnight, 1))
        publish(store, Change("grid", DAY, meter, tuple(cells)),
                Change("grid", DAY+ONE, meter, (cell(midnight, end, 2),)), end=end)
        priced = quality is not None and rate is not None
        model = quality in ("estimated", "unqualified", "statistical")
        first = F(rate)*kwh if priced else None
        justified = F(".30") + (first if priced and not model else 0)
        estimated = first if model else None
        state = "partial" if not priced else "estimated" if model else "complete"
        status = state if first_fee is not None else "partial"
        cost = store.read("grid", DAY).cost
        assert (cost.justified, cost.estimated, cost.subscription) == (justified, estimated, fixed)
        assert cost.total == (justified + fixed if status == "complete" else None)
        assert cost.unpriced_kwh == (kwh if quality and not priced else 0)
        history = finance.history("grid", DAY, DAY+2*ONE)
        day, following = history["days"]
        assert day["energy_status"] == state
        check_money(day, justified, estimated, fixed, status)
        later = "complete" if tomorrow is not None else "partial"
        check_money(following, F(".60"), None, tomorrow, later)
        # 5 and 6 December 2026 share a week, month and year.
        assert len(history["periods"]) == 3
        for period in (history["summary"], *history["periods"].values()):
            check_money(period, justified+F(".60"), estimated, optional_sum(fixed, tomorrow), status)
            assert period["complete_days"] == int(status == "complete") + int(later == "complete")
            assert period["energy_complete_days"] == 1 + int(state == "complete")


@pytest.mark.parametrize("monthly", (None, "0", "31"))
@pytest.mark.parametrize("quality,price,exact,model,state", (
    ("measured", "0", 0, None, "complete"),
    ("corrected", ".20", 0, None, "complete"),
    ("estimated", ".20", None, 0, "estimated"),
    ("unqualified", "0", None, 0, "estimated"),
    ("statistical", ".20", None, 0, "estimated"),
    ("measured", None, None, None, "unavailable"),
    ("estimated", None, None, None, "unavailable"),
    (None, ".20", None, None, "unavailable"),
))
def test_fixed_charge_cannot_supply_an_energy_proof(tmp_path, monthly, quality, price, exact, model, state):
    store, finance, ids = setup(tmp_path / "entry")
    _, meter = store.series(ids["energy"])
    a, b = bounds(DAY, store.zone)
    base_price(finance, a, price, monthly=monthly)
    if quality:
        publish(store, Change("grid", DAY, meter, (cell(a, b, 0, quality=quality),)), end=b)
    else:
        store.close(b, era=store.era())
    fixed = None if monthly is None else F(monthly)/31
    status = ("unavailable" if state == "unavailable" and fixed is None else "partial"
              if fixed is None or state == "unavailable" else state)
    report = store.read("grid", DAY)
    assert report.view.kwh == (0 if quality else None)
    assert report.cost.total == (fixed if status == "complete" else None)
    history = finance.history("grid", DAY, DAY+ONE)
    assert history["days"][0]["energy_status"] == state
    for row in (history["days"][0], history["summary"]):
        check_money(row, exact, model, fixed, status)


@pytest.mark.parametrize("extra", (None, "estimated", "statistical", "unqualified", "confirmed-hp"))
def test_only_independent_contributions_complete_the_opaque_total(tmp_path, extra):
    store, finance, ids = setup(tmp_path / "entry")
    _, meter = store.series(ids["energy"])
    a, b = bounds(DAY, store.zone)
    finance.apply({"id": "n1", "contract": {"effective": a, "regime": "hphc", "payload": {
        "supplier": "Fixture", "monthly": "31", "hc": "22:00-06:00", "prices": {"hp": ".20", "hc": ".50"}}}})
    six, seven = a+6*HOUR, a+7*HOUR
    cells = (Cell(((a, six), (seven, b)), 1), cell(six, seven, 1))
    target = proof_id(View((Group(meter, cells),)))
    hc = Series("subset", 1, role="partition", category="hc", target=target)
    claims = [cell(a+HOUR, a+2*HOUR, 1)]
    changes = [Change("grid", DAY, meter, cells)]
    confirmed = extra == "confirmed-hp"
    if confirmed:
        hp = Series("subset2", 1, role="partition", category="hp", target=target)
        changes.append(Change("grid", DAY, hp, (cell(six, seven, 1),)))
    elif extra:
        claims.append(cell(b-2*HOUR, b-HOUR, 0, quality=extra))
    changes.append(Change("grid", DAY, hc, tuple(claims)))
    publish(store, *changes, end=b)
    cost = store.read("grid", DAY).cost
    assert (cost.justified_kwh, cost.unpriced_kwh, cost.total) == (
        (2, 0, F("1.70")) if confirmed else (1, 1, None))
    history = finance.history("grid", DAY, DAY+ONE)
    for row in (history["days"][0], history["summary"]):
        check_money(row, F(".70") if confirmed else F(".50"), None, 1, "complete" if confirmed else "partial")


@pytest.mark.parametrize("quality,price,expected", (
    ("measured", ".10", "complete"), ("estimated", ".10", "estimated"),
    ("estimated", None, "partial"), ("measured", None, "partial"),
))
def test_positive_attachment_never_replaces_native_coverage(tmp_path, quality, price, expected):
    store, finance, ids = setup(tmp_path / "entry")
    _, meter = store.series(ids["energy"])
    a, b = bounds(DAY, store.zone)
    terms(finance, "hphc", a, price, "31")
    terms(finance, "hphc", a+5*HOUR, ".10", "31")
    cells = (cell(a, a+5*HOUR, 0, quality=quality), cell(a+5*HOUR, b, 2))
    hp = Series("hp", 1, role="partition", category="hp", target=proof_id(View((Group(meter, cells),))))
    publish(store, Change("grid", DAY, meter, cells),
            Change("grid", DAY, hp, (cell(a+8*HOUR, a+10*HOUR, 2),)), end=b)
    cost = store.read("grid", DAY).cost
    assert cost.total == (F("1.60") if expected == "complete" else None)
    report = finance.history("grid", DAY, DAY+ONE)
    for row in (report["days"][0], report["summary"]):
        check_money(row, F(".60"), 0 if expected == "estimated" else None, 1, expected)


@pytest.mark.parametrize("linked", (False, True), ids=("curve", "daily-and-curve"))
@pytest.mark.parametrize("price", (None, "0"), ids=("missing", "free"))
@pytest.mark.parametrize("quantity", (1, 0))
def test_official_curve_keeps_all_required_tariff_intervals(tmp_path, linked, price, quantity):
    store = store_at(tmp_path / "entry", mode="enedis")
    store.initialize()
    finance = HAFinance(store)
    a, b = bounds(DAY, store.zone)
    six = a+6*HOUR
    base_price(finance, a, price, monthly="31")
    base_price(finance, six, ".30", monthly="31")
    curve = Series("conso_api", 0, "curve", meter="meter")
    changes = [Change("grid", DAY, curve, (cell(a, six, 0), cell(six, b, quantity)))]
    if linked:
        daily = Series("conso_api", 0, "official", meter="meter")
        changes.append(Change("grid", DAY, daily, (cell(a, b, quantity),)))
    publish(store, *changes, end=b)
    report = store.read("grid", DAY)
    assert bool(report.view.alternative) == linked
    history = finance.history("grid", DAY, DAY+ONE)
    exact = F(".30") * quantity
    state = "partial" if price is None else "complete"
    cost = report.cost
    actual = (cost.justified, cost.subscription, cost.total, "price" in cost.missing,
              history["days"][0]["status"], _wire(history["summary"])["status"])
    assert actual == (exact, 1, None if price is None else exact+1, price is None, state, state)
    for row in (history["days"][0], history["summary"]):
        check_money(row, exact, None, 1, state)


@pytest.mark.parametrize("quality,expected", (("measured", "complete"), ("estimated", "estimated")))
def test_deferred_register_coverage_keeps_quality_of_empty_reading(tmp_path, quality, expected):
    store, finance, ids = setup(tmp_path / "entry")
    _, meter = store.series(ids["energy"])
    a, b = bounds(DAY, store.zone)
    terms(finance, "hphc", a, ".10", "0")
    hp = Series("hp", 9, "direct", "register", "hp", meter.meter, False)
    hc = Series("hc", 9, "direct", "register", "hc", meter.meter, False)
    publish(store, Change("grid", DAY, meter, (cell(a, b, 3),)),
            Change("grid", DAY, hp, (cell(a, a+12*HOUR, 2), cell(a+12*HOUR, b, 0, quality=quality))),
            Change("grid", DAY, hc, (cell(a, b, 1),)), end=b)
    assert store.read("grid", DAY).cost.total == (F(".70") if expected == "complete" else None)
    history = finance.history("grid", DAY, DAY+ONE)
    for row in (history["days"][0], history["summary"]):
        check_money(row, F(".70"), 0 if quality == "estimated" else None, 0, expected)


@pytest.mark.parametrize("quality,expected", (("measured", "complete"), ("estimated", "estimated")))
@pytest.mark.parametrize("closed", (True, False))
def test_crossing_can_restore_only_time_coverage(tmp_path, quality, expected, closed):
    store, finance, ids = setup(tmp_path / "entry")
    _, meter = store.series(ids["energy"])
    a, b = bounds(DAY, store.zone)
    end = b+24*HOUR
    base_price(finance, a, ".20", monthly="31")
    publish(store, Change("grid", DAY, meter, (cell(a, b-HOUR, 2),)),
            Change("grid", DAY, meter, (cell(b-HOUR, b+HOUR, 0, quality=quality),), bridge=True),
            Change("grid", DAY+ONE, meter, (cell(b+HOUR, end, 1),)), end=end if closed else b)
    outcome = finance.history("grid", DAY, DAY+2*ONE)
    assert all(r["status"] == "partial" for r in outcome["days"])
    row = outcome["summary"]
    assert row["period_support_complete"] and row["kwh"] == 3
    check_money(row, F(".60"), 0 if quality == "estimated" else None, 2, expected if closed else "partial")


@pytest.mark.parametrize("quality,expected", (("measured", "provisional"), ("estimated", "estimated")))
def test_open_and_disjoint_aggregation_keep_the_weakest_evidence(tmp_path, quality, expected):
    store, finance, ids = setup(tmp_path / "entry")
    _, meter = store.series(ids["energy"])
    scope, asset = store.series(ids["equipment:oven"])
    a, b = bounds(DAY, store.zone)
    base_price(finance, a, ".20", monthly="31")
    changes = []
    for name, series in (("grid", meter), (scope, asset), ("equipment:light", Series("light", 2))):
        changes.extend((Change(name, DAY, series, (cell(a, b, 0, quality=quality),)),
                        Change(name, DAY+ONE, series, (cell(b, b+HOUR, 1),))))
    publish(store, *changes, end=b)

    def summary(name):
        return finance.history(name, DAY, DAY+2*ONE, open_at=b+HOUR)["summary"]

    model = 0 if quality == "estimated" else None
    check_money(summary("grid"), F(".20"), model, 2, expected)
    check_money(combine_periods([summary(scope), summary("equipment:light")]), F(".40"), model, None, expected)
