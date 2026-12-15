"""Financial explanations from the unmodified model on synthetic Local proofs."""

from datetime import date, timedelta

import pytest

from custom_components.eleconomy.engine.forecast import overview, plan_settings, update_payment_plan
from custom_components.eleconomy.ui_data import home_forecast
from tests.test_finance import build, contract, import_day, point

TODAY = date(2026, 11, 1)
DAY = timedelta(days=1)


@pytest.mark.parametrize(("scenario", "expected"), [
    ("short_history", {"comparable": "2026-11-01"}),
    ("missing_price", {"missing_price": "2026-11-01"}),
    ("no_contract", {"subscription": "2026-11-01", "missing_contract": "2026-11-01"}),
    ("no_subscription", {"subscription": "2026-11-01"}),
    ("mixed_rates", {"incompatible_rates": "2026-11-01"}),
    ("observed_exceeds", {}),
    ("qualified", {}),
])
def test_local_forecast_reports_only_evidence_from_existing_branches(tmp_path, scenario, expected):
    store, fin, epoch = build(tmp_path)
    if scenario != "no_contract":
        contract(fin, monthly=None if scenario == "no_subscription" else "30")
    if scenario in ("missing_price", "mixed_rates"):
        contract(fin, label="2026-11-01T12:00" if scenario == "mixed_rates" else str(TODAY),
                 prices={} if scenario == "missing_price" else {"base": ".30"}, monthly="30")
    if scenario not in ("short_history", "no_contract"):
        for i in range(10, 0, -1):
            import_day(store, epoch["energy"], TODAY-i*DAY, [(None, None, "1")])
    if scenario == "observed_exceeds":
        import_day(store, epoch["energy"], TODAY, [(None, "06:00", "1000")])
    as_of = point(TODAY, "07:00")
    raw = overview(fin, "grid", TODAY, {}, open_at=as_of, periods=["month"])["month"]
    out = home_forecast(fin, "grid", TODAY, {}, as_of, ["month"])["month"]
    assert out.get("blockers", {}) == expected
    assert {k: v for k, v in out.items() if k != "blockers"} == raw
    if scenario == "observed_exceeds":
        assert out["reason"] == "observed_exceeds_forecast"
    assert (out["total"] is not None) == (scenario == "qualified")


@pytest.mark.parametrize("old_gap", [False, True])
def test_local_cycle_light_projection_separates_closed_and_payment_blockers(tmp_path, old_gap):
    store, fin, epoch = build(tmp_path)
    contract(fin, monthly="30")
    today = date(2026, 11, 13)
    for i in range(12):
        if not old_gap or i >= 4:
            import_day(store, epoch["energy"], TODAY+i*DAY, [(None, None, "4")])
    raw = {"start": str(TODAY), "end": "2026-12-01",
           "payments": [{"date": "2026-11-14", "status": "planned"}]}
    plan = plan_settings(update_payment_plan({}, raw, confirm=True))
    result = home_forecast(fin, "grid", today, plan, point(today, "08:00"), ["cycle"])
    assert result["cycle"]["confirmed"] is True
    bill = result["billing"]
    assert bill["modeled_energy_days"] == bill["future_days"] == 18
    assert bill["subscription_days"] == 18
    assert (bill["total"] is None) is old_gap
    assert bill.get("blockers", {}) == ({"closed_coverage": str(TODAY)} if old_gap else {})
    assert result["settlement"]["payment_plan_configured"] is True
    assert result["settlement"]["unknown_future_payment"] == "2026-11-14"
    assert result["settlement"]["settlement"] is None


@pytest.mark.parametrize(("prices", "parts", "expected"), [
    ({"hc": ".10", "hp": ".30"}, [(None, None, "8")], "unpriced"),
    ({"hc": ".10"}, [(None, "06:00", "2"), ("06:00", "22:00", "4"), ("22:00", None, "2")],
     "missing_price"),
])
def test_closed_hphc_total_with_kwh_does_not_confuse_allocation_and_missing_price(tmp_path, prices, parts, expected):
    store, fin, epoch = build(tmp_path)
    contract(fin, regime="hphc", prices=prices, hc="22:00-06:00", monthly="30")
    import_day(store, epoch["energy"], TODAY, parts)
    now = TODAY+DAY
    plan = plan_settings({"start": str(TODAY), "end": str(now), "payments": []})
    bill = home_forecast(fin, "grid", now, plan, point(now, "07:00"), ["cycle"])["billing"]
    assert bill["actual"]["kwh"] == 8
    assert bill["actual"]["subscription"] == 1
    assert bill["total"] is None and bill["blockers"] == {expected: str(TODAY)}
