"""N3.R1 period invariants on disposable SQLite, without HA or a gateway."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction as F
from itertools import permutations

import pytest

from custom_components.eleconomy.engine.equipment import analysis, residual
from custom_components.eleconomy.engine.model import HOUR, TEMPO_ZONE, bounds
from custom_components.eleconomy.nucleus.proofs import Cell, Series, cell
from custom_components.eleconomy.nucleus.store import Change
from custom_components.eleconomy.nucleus_ha import HAFinance
from custom_components.eleconomy.ui_data import device_period
from tests.test_nucleus_n3_adapters import A, B, DAY, END, apply, new_store

STOP = END+timedelta(days=1)
C = bounds(STOP, TEMPO_ZONE)[0]
LEFT, RIGHT = B-HOUR//12, B+HOUR//12
LOCAL = Series("energy", 1, meter="local")
ATTESTED = replace(LOCAL, meter="simulated-meter")
REMOTE = Series("myelectricaldata", 0, "curve", meter=ATTESTED.meter)


def contract(finance, rate=".30", fixed="0", effective=A):
    finance.apply({"id": f"barème-{effective}", "contract": {"effective": effective, "regime": "base",
                  "payload": {"supplier": "Synthétique", "monthly": fixed, "prices": {"base": rate}}}})


@pytest.mark.parametrize(("civil", "bridge", "allowed"), [
    (LOCAL, LOCAL, True),
    (LOCAL, replace(LOCAL, epoch=2), False),
    (REMOTE, LOCAL, False),
    (REMOTE, ATTESTED, True),
    (REMOTE, replace(ATTESTED, meter="other"), False),
    (replace(ATTESTED, relay="explicit"), replace(ATTESTED, epoch=2, relay="explicit"), True),
    (replace(ATTESTED, relay="explicit"), replace(ATTESTED, epoch=2, relay="different"), False),
])
def test_crossing_needs_counting_identity_not_just_adjacent_support(tmp_path, civil, bridge, allowed):
    store = new_store(tmp_path / "period.nucleus.sqlite", mode="hybrid")
    finance = HAFinance(store)
    contract(finance)
    apply(store, Change("grid", DAY, civil, (cell(A, LEFT, 1),)),
          Change("grid", END, civil, (cell(RIGHT, C, 1),)),
          Change("grid", DAY, bridge, (cell(LEFT, RIGHT, 1, index=True),), bridge=True))
    store.close(C, era=0)

    outcome = finance.history("grid_import", DAY, STOP)
    assert [r["kwh"] for r in outcome["days"]] == [1, 1]
    assert all(r["total"] is None for r in outcome["days"])
    row = outcome["summary"]
    assert row["kwh"] == (3 if allowed else 2)
    assert row["energy"] == row["known_spending"] == (F(".90") if allowed else F(".60"))
    assert row["total"] == (F(".90") if allowed else None)
    assert row["status"] == ("complete" if allowed else "partial")
    assert bool(store.history_range("grid_import", DAY, STOP)["trans_civil"]) is allowed
    with store.transaction(write=False) as db:
        # Refusal of the sum is not a withdrawal of the independent measure.
        assert store._published(db, ("grid", str(DAY), 1), A)[1].kwh == 1


@pytest.mark.parametrize("order", list(permutations(range(3))))
@pytest.mark.parametrize("gap", ("none", "time", "price", "overlap"))
def test_supported_fractions_priced_once_in_any_order(tmp_path, order, gap):
    store = new_store(tmp_path / "arithmetic.nucleus.sqlite")
    finance = HAFinance(store)
    contract(finance)
    if gap == "price":
        contract(finance, rate=".60", effective=B)
    first_end = {"time": LEFT-1, "overlap": LEFT+1}.get(gap, LEFT)
    changes = [
        Change("grid", DAY, LOCAL, (cell(A, first_end, F(1, 3)),)),
        Change("grid", END, LOCAL, (cell(RIGHT, C, F(1, 3)),)),
        Change("grid", DAY, LOCAL, (cell(LEFT, RIGHT, F(1, 10), index=True),), bridge=True),
    ]
    for i in order:
        apply(store, changes[i])
    store.close(C, era=0)
    history = finance.history("grid_import", DAY, STOP)
    row = history["summary"]
    expected_kwh = F(2, 3) if gap == "overlap" else F(23, 30)
    expected_cost = {"none": ".23", "time": ".23", "price": ".30", "overlap": ".20"}[gap]
    assert row["kwh"] == expected_kwh and row["energy"] == F(expected_cost)
    assert row["total"] == (F(".23") if gap == "none" else None)
    assert row.get("period_support_complete", False) is (gap in ("none", "price"))
    assert finance.history("grid_import", DAY, END)["summary"]["kwh"] == F(1, 3)
    year = finance.history("grid_import", DAY.replace(month=1, day=1),
                           DAY.replace(year=DAY.year+1, month=1, day=1))["summary"]
    assert year["kwh"] == expected_kwh and year["energy"] == F(expected_cost)
    assert year["total"] is None and year["status"] == "partial"


def test_expenses_known_despite_missing_consumption(tmp_path):
    store = new_store(tmp_path / "partial.nucleus.sqlite")
    finance = HAFinance(store)
    first = DAY.replace(day=1)
    end = first.replace(month=12)
    contract(finance, rate=".20", fixed="23.39", effective=bounds(first, TEMPO_ZONE)[0])
    apply(store, Change("grid", DAY, LOCAL, (cell(A, LEFT, 150),)),
          Change("grid", END, LOCAL, (cell(RIGHT, C, 150),)))
    store.close(bounds(end, TEMPO_ZONE)[0], era=0)
    report = finance.history("grid_import", first, end)
    month = report["summary"]
    assert month["kwh"] == 300 and month["energy"] == 60 and month["subscription"] == F("23.39")
    assert month["known_spending"] == F("83.39") and month["total"] is None and month["status"] == "partial"
    assert report["days"][0]["kwh"] is None and report["days"][0]["energy"] is None


DEVICE = "equipment:heater"
GRAPH = {"devices": {DEVICE: {"parent": None, "include": True, "room": "", "category": ""}},
         "disjoint": True, "reference": "grid_import"}


@pytest.mark.parametrize("quantity", (F, Decimal))
def test_equipment_residual_with_category_missing_from_reference(quantity):
    general = {"origin": "live", "coverage_us": HOUR, "day_us": HOUR, "quality": "measured",
               "energy_status": "complete", "kwh": quantity("1"), "categories_kwh": {"hp": quantity("1")},
               "category_cost": {"hp": F(".30")}}
    device = {**general, "kwh": quantity(".5"), "categories_kwh": {"hc": quantity(".5")},
              "category_cost": {"hc": F(".10")}}
    assert residual(general, [device])["status"] == "inconsistent_tariff"


def test_equipment_list_and_detail_include_same_indivisible_cost(tmp_path):
    store = new_store(tmp_path / "device.nucleus.sqlite")
    finance = HAFinance(store)
    contract(finance, rate=".20")
    apply(store, Change(DEVICE, DAY, LOCAL, (cell(LEFT, RIGHT, 1, index=True),), bridge=True))
    store.close(C, era=0)

    listed = analysis(finance, "grid_import", DAY.replace(day=1), STOP, GRAPH)["devices"][DEVICE]
    detail = device_period(finance, "grid_import", DEVICE, [], END, {})["month"]
    for row in (detail, listed):
        assert row["kwh"] == 1 and row["energy"] == F(".20")
        assert row["subscription"] is None and row["total"] is None and row["status"] == "partial"
    assert finance.history(DEVICE, DAY, END)["summary"]["kwh"] is None
    assert finance.history(DEVICE, END, STOP)["summary"]["kwh"] is None


def test_disjoint_support_ignores_envelope_only_day(tmp_path):
    store = new_store(tmp_path / "sparse-support.nucleus.sqlite")
    finance = HAFinance(store)
    contract(finance, rate=".20")
    support = ((LEFT, B), (C, C+HOUR//12))
    end = STOP+timedelta(days=1)
    stop = bounds(end, TEMPO_ZONE)[0]
    apply(store, Change("grid", DAY, LOCAL, (cell(A, LEFT, 1),)),
          Change("grid", END, replace(LOCAL, epoch=2), (cell(B+HOUR, B+2*HOUR, 1),)),
          Change("grid", STOP, LOCAL, (cell(C+HOUR//12, stop, 1),)),
          Change("grid", DAY, LOCAL, (Cell(support, 1),), bridge=True))
    store.close(stop, era=0)
    report = finance.history("grid_import", DAY, end)
    assert [row["kwh"] for row in report["days"]] == [1, 1, 1]
    period = report["summary"]
    assert period["trans_civil"][0]["support"] == support
    assert period["kwh"] == 4 and period["known_spending"] == F(".80")
    assert period["total"] is None and period["status"] == "partial"


@pytest.mark.parametrize("amount", ("0", "23.39"))
def test_open_period_with_known_fixed_cost_only_is_partial(tmp_path, amount):
    store = new_store(tmp_path / "fixed.nucleus.sqlite")
    finance = HAFinance(store)
    contract(finance, fixed=amount)
    with store.transaction(write=False) as db:
        catalog = store._catalog(db)
        current = finance.day_row(db, catalog, "grid_import", DAY, open_at=A+HOUR)
        row = finance.period_summary(db, catalog, "grid_import", [current], now=A+HOUR)
    assert row["subscription"] == row["known_spending"] == F(amount)/30
    assert row["total"] is None and row["status"] == "partial"
