"""Financial links are not inferred from payment presumption."""

from datetime import date
from fractions import Fraction

from custom_components.eleconomy.engine.forecast import plan_settings, settlement, update_payment_plan


def test_presumption_does_not_confirm_a_new_billing_date():
    raw = {"start": "2026-03-01", "end": "2027-03-01", "schedule": {
        "first": "2026-03-05", "day": 5, "count": 11, "amount": "150", "balance_date": "2027-02-05",
    }}
    today, debit = date(2026, 12, 6), date(2026, 12, 5)
    plan = update_payment_plan({}, raw, confirm=True)
    result = settlement(Fraction(1800), plan_settings(plan), today)
    assert result["presumed_paid"] == 1500 and result["confirmed_paid"] is None
    assert result["future_planned"] == result["settlement"] == 150
    on_debit = settlement(Fraction(1800), plan_settings(plan), debit)
    assert on_debit["presumed_paid"] == 1350 and on_debit["future_planned"] == 300
    assert on_debit["payment_states"][str(debit)] == "today"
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
