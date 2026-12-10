"""Deterministic tariff-aware scenario forecasts, payments and budgets."""

from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction

from .evidence import catalog_from
from .finance import days, observed_summary, rounded, summarize
from .model import REGIMES
from .tariffs import ONE_DAY, amount, date_value


PLAN_METADATA = frozenset({"billing_link", "billing_binding"})
MAX_PAYMENT_ROWS = 366
MAX_GENERATED_ROWS = 24
OMITTED = frozenset({"skipped", "refused", "deferred"})


def _billing_terms(plan):
    """Canonical terms of the *effective* calendar, never of the form inputs."""
    if "payments" not in plan or not plan.get("start") or not plan.get("end"):
        return None
    return {
        "cycle": [plan["start"], plan["end"]],
        "balance": (plan.get("schedule") or {}).get("balance_date"),
        "dates": sorted(row["date"] for row in plan["payments"] if row["status"] not in OMITTED),
    }


def _read_binding(binding):
    if binding is None:
        return None
    if not isinstance(binding, dict) or binding.keys() != {"cycle", "balance", "dates"}:
        raise ValueError("Invalid billing plan association")
    cycle, balance, dates = binding["cycle"], binding["balance"], binding["dates"]
    if (not isinstance(cycle, list) or len(cycle) != 2
            or not 0 < (date_value(cycle[1]) - date_value(cycle[0])).days <= 366
            or not isinstance(dates, list) or len(dates) > MAX_PAYMENT_ROWS + MAX_GENERATED_ROWS):
        raise ValueError("Invalid billing plan association")
    canonical = sorted(date_value(value).isoformat() for value in dates)
    if len(canonical) != len(set(canonical)):
        raise ValueError("Duplicate confirmed instalment date")
    return {"cycle": [date_value(value).isoformat() for value in cycle],
            "balance": date_value(balance).isoformat() if balance is not None else None, "dates": canonical}


def _confirmed_terms(plan):
    if "billing_binding" in plan:
        return plan["billing_binding"]
    if "schedule" in plan or "billing_link" in plan:
        # A previous beta.4 link attested only the two bounds, not the dates.
        return None
    # beta.3 itemized plans were only accepted with all dates inside the cycle.
    terms = _billing_terms(plan)
    if terms and all(terms["cycle"][0] <= day < terms["cycle"][1] for day in terms["dates"]):
        return terms
    return None


def _covers(binding, terms):
    return bool(binding and terms and binding["cycle"] == terms["cycle"]
                and binding["balance"] == terms["balance"]
                and set(terms["dates"]).issubset(binding["dates"]))


def update_payment_plan(previous, proposed, *, confirm=False):
    """Save an edit against the previous proof; never infer proof from the edit."""
    draft = {k: v for k, v in proposed.items() if k not in PLAN_METADATA}
    draft["billing_binding"] = None
    normalized = plan_settings(draft)
    terms = _billing_terms(normalized)
    if confirm:
        if terms is None:
            raise ValueError("A payment plan and both billing dates are required")
        draft["billing_binding"] = terms
    else:
        binding = _confirmed_terms(plan_settings(previous))
        if _covers(binding, terms):
            draft["billing_binding"] = binding
    return draft


def plan_settings(raw):
    if (not isinstance(raw, dict)
            or raw.keys() - ({"start", "end", "monthly", "payments", "budget", "schedule"} | PLAN_METADATA)):
        raise ValueError("Invalid payment/budget fields")
    schedule = raw.get("schedule")
    result = {}
    if raw.get("budget") not in (None, ""):
        result["budget"] = str(amount(raw["budget"]))
    start = end = None
    if raw.get("start") or raw.get("end"):
        start, end = date_value(raw.get("start")), date_value(raw.get("end"))
        if not 0 < (end - start).days <= 366:
            raise ValueError("Invalid cycle length")
        result.update(start=start.isoformat(), end=end.isoformat())
    if raw.get("monthly") not in (None, ""):
        result["monthly"] = str(amount(raw["monthly"]))
    if "billing_binding" in raw:
        result["billing_binding"] = _read_binding(raw["billing_binding"])
    if "billing_link" in raw:
        link = raw["billing_link"]
        if (not isinstance(link, list) or len(link) != 2
                or not 0 < (date_value(link[1]) - date_value(link[0])).days <= 366):
            raise ValueError("Invalid billing plan association")
        result["billing_link"] = link.copy()
    generated = {}
    if schedule is not None:
        if not isinstance(schedule, dict) or set(schedule) - {"amount", "first", "day", "count", "balance_date"}:
            raise ValueError("Invalid instalment schedule")
        first = date_value(schedule.get("first"))
        debit_day, count = schedule.get("day"), schedule.get("count")
        if (type(debit_day) is not int or type(count) is not int
                or not (1 <= debit_day <= 31 and 1 <= count <= MAX_GENERATED_ROWS)):
            raise ValueError("Invalid debit day or number of instalments")
        fixed = str(amount(schedule.get("amount")))
        balance_date = date_value(schedule["balance_date"]) if schedule.get("balance_date") else None
        for i in range(count):
            y, m = divmod((first.year * 12 + first.month - 1) + i, 12)
            at = first if not i else date(y, m+1, min(debit_day, monthrange(y, m+1)[1]))
            generated[at] = {"date": at.isoformat(), "status": "planned", "keep": False, "amount": fixed}
        if balance_date is not None and balance_date <= max(generated):
            raise ValueError("Settlement date cannot be a fixed instalment")
        result.update(schedule={"amount": fixed, "first": first.isoformat(), "day": debit_day, "count": count,
                                "balance_date": balance_date.isoformat() if balance_date else None},
                      scheduled_fixed_total=str(amount(fixed)*count))
    if schedule is None and "payments" not in raw:
        return result  # no supplied list is not proof of an empty payment plan
    payments = raw.get("payments", [])
    if not isinstance(payments, list) or len(payments) > MAX_PAYMENT_ROWS:
        raise ValueError("Invalid payment list")
    seen = set()
    records = dict(generated)
    for row in payments:
        if not isinstance(row, dict) or row.keys() - {"date", "status", "amount", "keep"}:
            raise ValueError("Invalid payment entry")
        at, status, value = date_value(row.get("date")), row.get("status"), row.get("amount")
        keep = row.get("keep", False)
        # Dates outside consumption, or outside the generated calendar, may be
        # legitimate. They cannot affect settlement without attestation.
        if (at in seen or status not in ("paid", "planned", *OMITTED)
                or (status in OMITTED and (keep or value is not None))
                or type(keep) is not bool or (keep and status == "paid") or (value is None and status == "paid")):
            raise ValueError("Duplicate or incompatible payment")
        seen.add(at)
        records[at] = {"date": at.isoformat(), "status": status, "keep": keep,
                       "amount": str(amount(value)) if value is not None else
                       generated.get(at, {}).get("amount") if status == "planned" else None}
        if schedule is not None and status not in OMITTED and (
            at not in generated or keep or Fraction(records[at]["amount"]) != Fraction(fixed)
        ):
            records[at]["modified"] = True
    if schedule is not None and balance_date is not None and any(
        at == balance_date and row["status"] not in OMITTED for at, row in records.items()
    ):
        raise ValueError("A fixed instalment cannot replace settlement")
    result["payments"] = [records[day] for day in sorted(records)]
    return result


def settlement(total, plan, as_of):
    out = {"status": "insufficient_data", "settlement": None, "replacement": None,
           "rounding_balance": None, "paid": None, "planned": None, "remaining_installments": None}
    if "payments" not in plan:
        return out
    confirmed, presumed, planned, kept = Fraction(), Fraction(), Fraction(), Fraction()
    count = 0
    plan_known = kept_known = paid_known = True
    states = {}
    for row in plan["payments"]:
        at = date.fromisoformat(row["date"])
        if row["status"] in OMITTED:
            states[row["date"]] = row["status"]
            continue
        if row["status"] == "paid":
            if at > as_of:
                paid_known = False
                states[row["date"]] = "check_date"
            else:
                confirmed += Fraction(row["amount"])
                states[row["date"]] = "confirmed"
            continue
        value = row["amount"] if row["amount"] is not None else plan.get("monthly")
        if at < as_of:
            if value is not None:
                presumed += Fraction(value)
                states[row["date"]] = "presumed"
            else:
                paid_known = False
                states[row["date"]] = "unknown_amount"
            continue
        # On the local debit date it remains scheduled unless explicitly
        # confirmed. Nothing here claims a bank posting time.
        states[row["date"]] = "today" if at == as_of else "scheduled"
        count += not row["keep"]
        if value is None:
            plan_known = False
            kept_known &= not row["keep"]
        else:
            planned += Fraction(value)
            if row["keep"]:
                kept += Fraction(value)
    linked = _covers(_confirmed_terms(plan), _billing_terms(plan))
    out.update(confirmed_paid=confirmed if "confirmed" in states.values() else None,
               presumed_paid=presumed if "presumed" in states.values() else None,
               future_planned=planned if plan_known else None,
               next_payment=next((d for d, status in states.items() if status in ("today", "scheduled")), None),
               payment_states=states, unresolved_past=not paid_known)
    if not linked:
        return {**out, "cycle_not_linked": True}
    if not paid_known:
        return out
    paid = confirmed + presumed
    out.update(paid=paid, planned=planned if plan_known else None, remaining_installments=count)
    if total is None:
        return out
    if plan_known:
        difference = total - paid - planned
        sign = Fraction(rounded(difference))
        out.update(settlement=difference, status="due" if sign > 0 else "credit" if sign < 0 else "balanced")
    if kept_known and count and total >= paid + kept:
        replacement = (total - paid - kept) / count
        out.update(replacement=replacement,
                   rounding_balance=total - paid - kept - Fraction(rounded(replacement)) * count)
    return out


def budget_status(goal, actual, prediction):
    goal = Fraction(goal) if goal is not None else None
    total = actual["total"]
    return {"goal": goal, "actual": total, "actual_status": actual["status"],
            "remaining": goal - total if goal is not None and total is not None else None,
            "projected_overrun": (max(Fraction(), prediction - goal)
                                  if goal is not None and prediction is not None else None)}


def _repertoire(rows, regime):
    result = []
    categories = set(REGIMES[regime].categories)
    for row in rows:
        if (row["energy_status"] in ("complete", "estimated")
                and row["regime"] == regime
                and set(row["categories_kwh"]) <= categories
                and sum(row["categories_kwh"].values()) == row["kwh"]):
            result.append(row["categories_kwh"])
    return result


def _mean(values):
    cats = set().union(*values)
    return {cat: sum(Fraction(row.get(cat, 0)) for row in values) / len(values) for cat in cats}


def _tariff_scenario(catalog, day):
    active = [r.contract for _, _, r in catalog.slices(day)]
    if (not active or not all(active) or len({c.regime for c in active}) != 1
            or any(c.prices != active[0].prices for c in active)):
        return None
    return active[0]


def predict(db, finance, catalog, scope, start, end, as_of, *, seasonal):
    # as_of is the current (open) civil day. Model it as a whole; exclude
    # its potentially partial measured value so it cannot be counted twice.
    closed_end = min(end, max(start, as_of))
    closed = finance.rows(db, catalog, scope, start, closed_end) if closed_end > start else []
    actual = summarize(closed)
    if hasattr(finance, "include_trans_civil"):
        actual = finance.include_trans_civil(db, catalog, scope, start, closed_end, actual)
    recent = finance.rows(db, catalog, scope, as_of - ONE_DAY * 42, as_of)
    earlier = {}
    prior_month = defaultdict(list)
    if seasonal and closed_end < end:
        first = date(closed_end.year-1, closed_end.month, 1)
        last = date((end-ONE_DAY).year-1, (end-ONE_DAY).month, 1)
        stop = (last.replace(day=28) + ONE_DAY * 4).replace(day=1)
        earlier = {r["day"]: r for r in finance.rows(db, catalog, scope, first, stop)}
        for label, item in earlier.items():
            prior_month[label[:7]].append(item)
    sample_cache = {}
    monthly_cache = {}
    by_method = Counter()
    future_energy, future_fixed = Fraction(), Fraction()
    fixed_days = 0
    for day in days(closed_end, end):
        fixed, fixed_ok = catalog.subscription(day)
        if fixed is not None:
            future_fixed += fixed
        fixed_days += fixed_ok
        c = _tariff_scenario(catalog, day)
        if c is None or scope == "site_load":
            continue
        baseline = None
        method = None
        if seasonal:
            month = f"{day.year-1:04d}-{day.month:02d}"
            n = monthrange(day.year-1, day.month)[1]
            month_key = month, c.regime
            if month_key not in monthly_cache:
                monthly_cache[month_key] = len(_repertoire(prior_month[month], c.regime))
            comparable = day.replace(year=day.year-1, day=min(n, day.day))
            matching = _repertoire([earlier.get(comparable.isoformat(), {
                "energy_status": "unavailable",
            })], c.regime)
            if matching and monthly_cache[month_key] >= (4 * n + 4) // 5:
                baseline, method = matching[0], "prior_year"
        if baseline is None:
            sample_key = c.regime, day.weekday() < 5
            if sample_key not in sample_cache:
                similar = _repertoire([
                    r for r in recent if (date.fromisoformat(r["day"]).weekday() < 5) == sample_key[1]
                ], c.regime)
                all_days = _repertoire(recent, c.regime)
                sample_cache[sample_key] = ((_mean(similar), "recent_day_type") if len(similar) >= 4 else
                                            (_mean(all_days), "recent_days") if len(all_days) >= 7 else (None, None))
            baseline, method = sample_cache[sample_key]
        if baseline is None or any(c.prices[cat] is None for cat, kwh in baseline.items() if kwh):
            continue
        future_energy += sum(Fraction(kwh) * Fraction(c.prices[cat]) for cat, kwh in baseline.items() if kwh)
        by_method[method] += 1
    future = (end - closed_end).days
    known_future = sum(by_method.values())
    expected_past = (closed_end - start).days
    past_total_known = expected_past == 0 or actual["total"] is not None
    complete = (known_future == fixed_days == future
                 and past_total_known and start < end)
    return {
        "start": start.isoformat(), "end_exclusive": end.isoformat(), "as_of": as_of.isoformat(),
        "actual": actual, "future_days": future, "modeled_energy_days": known_future,
        "subscription_days": fixed_days, "methods": dict(by_method),
        "future_energy": future_energy if known_future else None,
        "future_subscription": future_fixed if fixed_days or future_fixed else None,
        "total": (actual["total"] or Fraction()) + future_energy + future_fixed if complete else None,
        "status": ("forecast" if future else actual["status"]) if complete else "insufficient_data",
        "historical_missing_days": expected_past - actual["complete_days"],
        "assumptions": ["dated_ttc_then_last_active_terms", "open_day_modeled_whole",
                        "same_regime_historical_category_mix", "tempo_future_colors_not_predicted",
                        "historical_gaps_not_filled", "leap_day_prior_february_28"],
    }


def overview(finance, scope, today, plan, *, live=None, open_at=None):
    first = today.replace(day=1)
    next_month = (first.replace(day=28) + ONE_DAY * 4).replace(day=1)
    year = today.replace(month=1, day=1)
    with finance.store.transaction(write=False) as db:
        catalog = catalog_from(db, finance.store.zone)
        month = predict(db, finance, catalog, scope, first, next_month, today, seasonal=False)
        annual = predict(db, finance, catalog, scope, year, year.replace(year=year.year+1), today, seasonal=True)
        current = (finance.rows(db, catalog, scope, today, today+ONE_DAY)[0] if open_at is None else
                   finance.day_row(db, catalog, scope, today, open_at=open_at))
        cycle = None
        if "start" in plan:
            cycle = predict(db, finance, catalog, scope, date.fromisoformat(plan["start"]),
                            date.fromisoformat(plan["end"]), today, seasonal=True)
        result = {"today": current, "month": month, "year": annual, "billing": cycle,
                  "settlement": settlement(cycle["total"] if cycle else None, plan, today)}
        actual = month["actual"]
        if open_at is not None:
            result["observed"] = {"today": current, **{
                key: observed_summary(period["actual"], current) for key, period in (("month", month), ("year", annual))
            }}
            if hasattr(finance, "include_trans_civil"):
                for key, start in (("month", first), ("year", year)):
                    result["observed"][key] = finance.include_trans_civil(
                        db, catalog, scope, start, today+ONE_DAY, result["observed"][key], now=open_at)
            actual = result["observed"]["month"]
        result["budget"] = budget_status(plan.get("budget"), actual, month["total"])
        if live is not None:
            result["live"] = catalog.live(*live)
        return result
