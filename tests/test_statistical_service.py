"""Statistical display shares the valuation without changing physical totals."""
from datetime import timedelta
from decimal import Decimal

import pytest

from custom_components.eleconomy import nucleus_ha
from custom_components.eleconomy.engine.model import HOUR, Reading, bounds
from custom_components.eleconomy.ui_analysis import equipment_report
from custom_components.eleconomy.ui_data import timeline
from tests.test_a2_calculation import DAY, ONE, base_price, commit, recorder, setup


@pytest.mark.parametrize("focus", [False, True])
@pytest.mark.parametrize("contested", [False, True])
def test_equipment_exposes_only_a_separate_statistical_estimate(tmp_path, focus, contested):
    store, finance, epochs = setup(tmp_path/"entry")
    asset = "equipment:oven"
    epoch = epochs[asset]
    start, boundary = bounds(DAY, store.zone)
    base_price(finance, start, ".25")
    commit(store, epoch, DAY, recorder(start, 0, 6))
    if contested:
        commit(store, epoch, DAY, recorder(start, 0, 8))
    store.ingest([(epoch, Reading(boundary, Decimal(110))), (epoch, Reading(boundary+HOUR//60, Decimal(111)))])
    graph = {"devices": {asset: {"include": True, "parent": None, "category": "", "room": "Kitchen"}},
             "disjoint": True, "reference": "grid"}
    result = equipment_report(finance, "grid", DAY, DAY+ONE, graph, {asset: [epoch]}, boundary+HOUR,
                              "custom", asset, "day", focus=focus)
    detail = result["detail"]
    assert detail["summary"]["kwh"] is None
    assert detail["bars"][0]["kwh"] is None
    assert not result.get("comparison") and not any(result["comparisons"].values())
    estimate = detail["statistical_reference"]
    if contested:
        assert estimate == {"status": "contested"}
    else:
        assert estimate["kwh"] == 6 and estimate["estimated_energy"] == Decimal("1.5")
        assert estimate["justified_energy"] is None
        assert estimate["nature"] == "estimated" and estimate["coverage"] == "partial"
        assert estimate["coverage_us"] == HOUR and not estimate["shared_with_observed"]
        assert estimate["days"][0]["origin"] == "statistics"


def test_statistical_cost_reuse_has_same_projections_and_respects_price_changes(tmp_path, monkeypatch):
    store, finance, epochs = setup(tmp_path/"entry")
    start = bounds(DAY, store.zone)[0]
    base_price(finance, start, ".25")
    different = DAY+timedelta(days=3)
    base_price(finance, bounds(different, store.zone)[0], ".30")
    end = DAY+timedelta(days=7)
    for offset in range(7):
        day = DAY+timedelta(days=offset)
        if offset != 5:
            commit(store, epochs["energy"], day, recorder(bounds(day, store.zone)[0], 0, 4))

    def estimate(display):
        with store.transaction(write=False) as db:
            return store.statistical_reference(db, store._catalog(db), "grid", DAY, end,
                                               display_only=display)

    expected = estimate(False)
    for row in expected["days"]:
        row.pop("_tariff_proofs")
    original = nucleus_ha.value
    calls = []

    def counted(view, *args, **kwargs):
        if view.native:
            calls.append(view.support)
        return original(view, *args, **kwargs)

    monkeypatch.setattr(nucleus_ha, "value", counted)
    assert estimate(True) == expected
    assert len(calls) == 2  # one valuation per distinct date-relative proof and tariff
    assert expected["coverage"] == "partial" and expected["justified_energy"] is None
    assert expected["kwh"] == 24 and expected["estimated_energy"] == Decimal("6.60")
    chart = timeline(finance, "grid", DAY, end, "month", include_statistics=True)
    assert chart["statistical_reference"]["estimated_energy"] == expected["estimated_energy"]
