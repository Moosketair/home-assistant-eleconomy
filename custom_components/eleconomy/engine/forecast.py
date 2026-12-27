"""Deterministic tariff-aware scenario forecasts, payments and budgets."""

from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction

from .evidence import catalog_from
from .finance import days, rounded
from .model import REGIMES, bounds, day_at
from .tariffs import ONE_DAY, amount, date_value
from ..nucleus.proofs import union
from ..nucleus.valuation import Tariffs, scenario_cost, scenario_residual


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
            or raw.keys() - ({"start", "end", "monthly", "payments", "budget", "schedule",
                              "cycle_mode", "next_count"} | PLAN_METADATA)):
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
    if "cycle_mode" in raw:
        mode = raw["cycle_mode"]
        if mode not in ("manual", "automatic", "none") or (mode == "manual") != (start is not None):
            raise ValueError("Incompatible cycle mode and dates")
        result["cycle_mode"] = mode
    if "next_count" in raw:
        count = raw["next_count"]
        if type(count) is not int or not 1 <= count <= MAX_GENERATED_ROWS:
            raise ValueError("Invalid next-cycle instalment count")
        result["next_count"] = count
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


def settlement(total, plan, as_of, observed=None, *, cost_range=(None, None), diagnostics=False):
    out = {"status": "insufficient_data", "settlement": None, "replacement": None,
           "rounding_balance": None, "paid": None, "planned": None, "remaining_installments": None,
           "balance_to_date": None, "balance_to_date_status": None}
    if diagnostics:
        out["payment_plan_configured"] = "payments" in plan
    out.update(balance_minimum=None, balance_maximum=None, balance_direction=None, settlement_nature=None)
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
            if diagnostics:
                out.setdefault("unknown_future_payment", row["date"])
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
    lower, upper = cost_range
    minimum = lower - confirmed - presumed - planned if lower is not None and paid_known and plan_known else None
    maximum = upper - confirmed if upper is not None else None
    direction = (
        "due" if minimum is not None and Fraction(rounded(minimum)) > 0 else
        "credit" if maximum is not None and Fraction(rounded(maximum)) < 0 else
        "balanced" if minimum is not None and maximum is not None and rounded(minimum) == rounded(maximum) == "0.00"
        else None
    )
    out.update(balance_minimum=minimum, balance_maximum=maximum, balance_direction=direction)
    if not paid_known:
        return out
    paid = confirmed + presumed
    out.update(paid=paid, planned=planned if plan_known else None, remaining_installments=count)
    if observed and observed["total"] is not None:
        status = observed["status"]
        if presumed and status in ("complete", "provisional"):
            status = "estimated"
        out.update(balance_to_date=observed["total"] - paid, balance_to_date_status=status)
    if total is None:
        return out
    if plan_known:
        difference = total - paid - planned
        sign = Fraction(rounded(difference))
        out.update(settlement=difference, status="due" if sign > 0 else "credit" if sign < 0 else "balanced",
                   settlement_nature="exact" if minimum == maximum == difference else "estimated")
    if kept_known and count:
        replacement = max(Fraction(), total - paid - kept) / count
        out.update(replacement=replacement,
                   rounding_balance=total - paid - kept - Fraction(rounded(replacement)) * count)
    return out


def cycle_settlement(cycle, plan, today, *, diagnostics=False):
    if cycle is None:
        return settlement(None, plan, today, diagnostics=diagnostics)
    return settlement(cycle["total"], plan, today, cycle.get("observed", cycle["actual"]),
                      cost_range=(cycle["cost_minimum"], cycle["cost_maximum"]), diagnostics=diagnostics)


def spending_minimum(summary):
    if summary["status"] == "complete":
        return summary["total"]
    energy = [value for key in ("energy_minimum", "justified_energy") if (value := summary.get(key)) is not None]
    fixed = summary.get("subscription")
    return max(energy, default=Fraction()) + (fixed or 0) if energy or fixed is not None else None


def budget_status(goal, actual, prediction):
    goal = Fraction(goal) if goal is not None else None
    total = actual["total"]
    return {"goal": goal, "actual": total, "actual_status": actual["status"],
            "actual_minimum": spending_minimum(actual),
            "remaining": goal - total if goal is not None and total is not None else None,
            "projected_overrun": (max(Fraction(), prediction - goal)
                                  if goal is not None and prediction is not None else None)}


def _repertoire(rows, regime):
    result = []
    categories = set(REGIMES[regime].categories)
    for row in rows:
        if (row["energy_status"] in ("complete", "estimated") and not row.get("pending")
                and row.get("quality") != "estimated_power"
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
    if not active or not all(active):
        return None, "missing_contract"
    if len({c.regime for c in active}) != 1 or any(c.prices != active[0].prices for c in active):
        return None, "incompatible_rates"
    return active[0], None


def _note(blockers, reason, day):
    """Keep only the first example for each demonstrated blocker."""
    if blockers is not None:
        blockers.setdefault(reason, str(day))


def _day_type(day):
    return day.weekday() < 5


def _sample(rows, regime, workday):
    peers = _repertoire([r for r in rows if _day_type(date.fromisoformat(r["day"])) == workday], regime)
    if len(peers) >= 4:
        return peers, "day_type"
    peers = _repertoire(rows, regime)
    return (peers, "days") if len(peers) >= 7 else ([], None)


def _significant(quantity, reference, thresholds):
    return (quantity > Fraction(thresholds.absolute) and
            (reference < Fraction(thresholds.minimum) or 100*quantity > Fraction(thresholds.relative)*reference))


def _crossing_support(parts, zone):
    """Keep the original monolithic valuation; track only its day coverage."""
    touched = defaultdict(list)
    uncertain = set()
    for part in parts:
        for a, b in part["support"]:
            for day in days(day_at(a, zone), day_at(b-1, zone) + ONE_DAY):
                start, end = bounds(day, zone)
                touched[str(day)].append((max(a, start), min(b, end)))
                if part["_energy_evidence"] != "complete":
                    uncertain.add(str(day))
    return touched, uncertain


def _historical_gaps(closed, tariffs, thresholds, crossings=(), adjustments=None, blockers=None,
                      boundaries=()):
    """Estimate *expenses only*. Affected months need the existing 80% seasonal coverage standard."""
    months = defaultdict(list)
    for row in closed:
        months[row["day"][:7]].append(row)
    modeled, missing, complement = 0, 0, Fraction()
    methods = Counter()
    samples = {}
    catalog = tariffs.catalog
    touched, uncertain = _crossing_support(crossings, catalog.zone) if crossings else ({}, set())
    _, boundary_days = _crossing_support((p | {"_energy_evidence": "partial"} for p in boundaries), catalog.zone)
    for row in closed:
        label = row["day"]
        day = date.fromisoformat(label)
        if label in boundary_days:
            missing += 1
            _note(blockers, "closed_coverage", day)
            continue
        if label in touched:
            # A fully covered and priced crossing needs no estimate. An
            # uncertain crossing blocks only its own days, never an estimate
            # on a separate day. No part of its expense is assigned to a day.
            if (label in uncertain or not row["subscription_complete"] or row["pending"]
                    or (row["kwh"] is not None and row["_energy_evidence"] != "complete")
                    or union((*row["_support"], *touched[label])) != (bounds(day, catalog.zone),)):
                missing += 1
                _note(blockers, "pending" if row["pending"] else "subscription"
                       if not row["subscription_complete"] else "closed_coverage", day)
            continue
        if row["status"] in ("complete", "estimated"):
            continue
        missing += 1
        if not row["subscription_complete"] or row["pending"] or row["quality"] == "estimated_power":
            if row["pending"]:
                _note(blockers, "pending", day)
            if not row["subscription_complete"]:
                _note(blockers, "subscription", day)
            if row["quality"] == "estimated_power":
                _note(blockers, "power_only", day)
            continue
        cost = row["energy"] or Fraction()
        floor = max(cost, row.get("energy_minimum") or Fraction())
        excess = row["partition_excess_kwh"] or Fraction()
        quantity = row["kwh"] or Fraction()
        if excess or row["tariff_conflict"] is not None:
            _note(blockers, "breakdown", day)
            continue
        # Only the selected reference's unknown cost is estimated. A small
        # unpriced quantity on a fully covered day has a tariff-bounded range.
        unpriced = row["unpriced_kwh"]
        full = row["_support"] == (bounds(day, catalog.zone),)
        if (full and unpriced is not None and unpriced >= 0 and (row["energy"] is not None or unpriced)
                and not _significant(unpriced, quantity, thresholds)):
            adjustment = scenario_residual(row)
            if adjustment is not None and adjustment >= 0 and cost + adjustment >= floor:
                complement += adjustment
                if adjustments is not None:
                    adjustments[label] = adjustment
                modeled += 1
                methods["bounded_price"] += 1
                continue
        contract, reason = _tariff_scenario(catalog, day)
        if contract is None:
            _note(blockers, reason, day)
            continue
        # Larger *unallocated* quantities on a measured full day must not be
        # redistributed into a made-up tariff mix.
        if full:
            if blockers is not None:
                # "price" in daily evidence can also mean unknown category.
                # Only a positive known category with a blank price is proof here.
                missing_price = any(kwh > 0 and cat in contract.prices and contract.prices[cat] is None
                                    for cat, kwh in row["categories_kwh"].items())
                _note(blockers, "missing_price" if missing_price else
                      "unpriced" if unpriced else "closed_coverage", day)
            continue
        month = row["day"][:7]
        key = month, contract.regime, _day_type(day)
        if key not in samples:
            cohort = months[month]
            representative = 5 * len(_repertoire(cohort, contract.regime)) >= 4 * len(cohort)
            peers, _ = _sample(cohort, contract.regime, key[2]) if representative else ([], None)
            samples[key] = _mean(peers) if peers else None
        expected, reason = scenario_cost(samples[key], contract, day, tariffs, observed=row)
        if expected is None:
            _note(blockers, "closed_coverage" if reason == "comparable" else reason, day)
            continue
        if expected < floor:
            _note(blockers, "observed_exceeds_forecast", day)
            continue
        complement += expected - cost
        if adjustments is not None:
            adjustments[label] = expected - cost
        modeled += 1
        methods["comparable_month"] += 1
    return modeled, missing, complement, methods


def predict(db, finance, catalog, scope, start, end, as_of, *, seasonal, current=None, open_at=None,
            reference_cycle=None, sample_before=None, series_cache=None, trace=None, diagnostics=False):
    # as_of is the open civil day. Its model includes the observed prefix
    # once; the prefix remains separately available as evidence.
    closed_end = min(end, max(start, as_of))
    def series(first, last):
        key = first, last
        if series_cache is None:
            return finance.rows(db, catalog, scope, first, last)
        if key not in series_cache:
            series_cache[key] = finance.rows(db, catalog, scope, first, last)
        return series_cache[key]

    closed = series(start, closed_end) if closed_end > start else []
    actual = finance.period_summary(db, catalog, scope, closed)
    if start <= as_of < end and current is None:
        current = (series(as_of, as_of+ONE_DAY)[0] if open_at is None else
                   finance.day_row(db, catalog, scope, as_of, open_at=open_at))
    observed = finance.period_summary(db, catalog, scope, [*closed, current], now=open_at) if current else actual
    open_start = bounds(as_of, catalog.zone)[0] if current is not None else None
    opening_bridge = open_start is not None and any(
        stop > open_start
        for field in ("trans_civil", "boundary_bridges")
        for part in observed.get(field, ()) for _, stop in part["support"]
    )
    recent = series(as_of - ONE_DAY * 42, as_of) if reference_cycle is None and closed_end < end else []
    earlier = {}
    prior_month = defaultdict(list)
    if seasonal and closed_end < end:
        first = date(closed_end.year-1, closed_end.month, 1)
        last = date((end-ONE_DAY).year-1, (end-ONE_DAY).month, 1)
        stop = (last.replace(day=28) + ONE_DAY * 4).replace(day=1)
        if reference_cycle is not None:
            first, stop = max(first, reference_cycle[0]), min(stop, reference_cycle[1])
        limit = min(as_of, stop, sample_before or as_of)
        earlier = {r["day"]: r for r in series(first, limit)} if first < limit else {}
        for label, item in earlier.items():
            prior_month[label[:7]].append(item)
    sample_cache = {}
    coverage_cache = {}
    by_method = Counter()
    future_energy, future_fixed = Fraction(), Fraction()
    fixed_days = 0
    future_blockers = {}
    tariffs = Tariffs(catalog)
    for day in days(closed_end, end):
        fixed, fixed_ok = catalog.subscription(day)
        if fixed is not None:
            future_fixed += fixed
        fixed_days += fixed_ok
        if not fixed_ok:
            _note(future_blockers, "subscription", day)
        if scope == "site_load":
            continue
        today_row = current if day == as_of else None
        if today_row is not None:
            if opening_bridge:
                _note(future_blockers, "closed_coverage", day)
                continue
            if (today_row["_support"] == (bounds(day, catalog.zone),)
                    and today_row["_energy_evidence"] in ("complete", "estimated")
                    and not today_row["pending"]):
                future_energy += today_row["energy"]
                by_method["observed_day"] += 1
                if trace is not None:
                    trace["future"].append((str(day), future_energy + future_fixed))
                continue
        c, reason = _tariff_scenario(catalog, day)
        if c is None:
            _note(future_blockers, reason, day)
            continue
        baseline = None
        method = None
        if seasonal:
            month = f"{day.year-1:04d}-{day.month:02d}"
            n = monthrange(day.year-1, day.month)[1]
            month_key = month, c.regime
            if month_key not in coverage_cache:
                expected = n
                if reference_cycle is not None:
                    first_day = date(day.year-1, day.month, 1)
                    lo = max(first_day, reference_cycle[0])
                    hi = min(first_day + n * ONE_DAY, reference_cycle[1])
                    # The expected slice is the confirmed cycle, not the
                    # shortened set read before the current day has closed.
                    expected = (hi - lo).days
                coverage_cache[month_key] = (
                    expected > 0 and 5 * len(_repertoire(prior_month[month], c.regime)) >= 4 * expected)
            if coverage_cache[month_key]:
                comparable = day.replace(year=day.year-1, day=min(n, day.day))
                matching = _repertoire([earlier.get(comparable.isoformat(), {
                    "energy_status": "unavailable",
                })], c.regime)
                if matching:
                    baseline, method = matching[0], "prior_year"
                elif reference_cycle is not None:
                    key = month, c.regime, _day_type(day)
                    if key not in sample_cache:
                        peers, _ = _sample(prior_month[month], c.regime, key[2])
                        sample_cache[key] = _mean(peers) if peers else None
                    baseline, method = sample_cache[key], "prior_year_month"
        if baseline is None and reference_cycle is None:
            sample_key = c.regime, _day_type(day)
            if sample_key not in sample_cache:
                peers, label = _sample(recent, *sample_key)
                sample_cache[sample_key] = (_mean(peers), f"recent_{label}") if peers else (None, None)
            baseline, method = sample_cache[sample_key]
        cost, reason = scenario_cost(baseline, c, day, tariffs, observed=today_row)
        if cost is None:
            _note(future_blockers, reason, day)
            continue
        if today_row is not None and cost < max(today_row["energy"] or 0, today_row["energy_minimum"] or 0):
            _note(future_blockers, "observed_exceeds_forecast", day)
            continue
        future_energy += cost
        if trace is not None:
            trace["future"].append((str(day), future_energy + future_fixed))
        by_method[method] += 1
    future = (end - closed_end).days
    known_future = sum(by_method.values())
    historical_blockers = {}
    modeled, missing, complement, historical_methods = _historical_gaps(
        closed, tariffs, finance.store.thresholds, actual.get("trans_civil", ()),
        trace["adjustments"] if trace is not None else None, historical_blockers,
        actual.get("boundary_bridges", ()))
    if trace is not None:
        trace["closed"] = closed
    past_total_known = modeled == missing
    complete = known_future == fixed_days == future and past_total_known and start < end and scope != "site_load"
    minimum = spending_minimum(observed) if scope != "site_load" else None
    maximum = None
    if not future and not actual.get("boundary_bridges") and not actual["pending_days"]:
        if actual["status"] == "complete":
            minimum = maximum = actual["total"]
        elif actual["energy_maximum"] is not None and actual["subscription_complete_days"] == len(closed):
            maximum = actual["energy_maximum"] + (actual["subscription"] or 0)
    result = {
        "start": start.isoformat(), "end_exclusive": end.isoformat(), "as_of": as_of.isoformat(),
        "actual": actual, "future_days": future, "modeled_energy_days": known_future,
        "subscription_days": fixed_days, "methods": dict(by_method),
        "future_energy": future_energy if known_future else None,
        "future_subscription": future_fixed if fixed_days or future_fixed else None,
        "total": (actual["total"] or Fraction()) + complement + future_energy + future_fixed if complete else None,
        "cost_minimum": minimum, "cost_maximum": maximum,
        "status": ("forecast" if future or modeled else actual["status"]) if complete else "insufficient_data",
        "historical_missing_days": missing, "historical_modeled_days": modeled,
        "historical_estimated_energy": complement if modeled else None, "historical_methods": dict(historical_methods),
        "assumptions": ["dated_ttc_then_last_active_terms", "open_day_modeled_whole",
                         "same_regime_historical_category_mix", "tempo_known_target_colors_only",
                         "historical_expense_scenario_only", "leap_day_prior_february_28"],
    }
    if current is not None:
        observed["closed_total"] = actual["total"]
        result["observed"] = observed
    total = result["total"]
    if total is not None and (total < max(minimum or 0, observed["total"] or 0)
                              or (maximum is not None and total > maximum)):
        result.update(total=None, status="insufficient_data", reason="observed_exceeds_forecast")
    if "observed_exceeds_forecast" in historical_blockers or "observed_exceeds_forecast" in future_blockers:
        result["reason"] = "observed_exceeds_forecast"
    if diagnostics and not complete:
        blockers = historical_blockers if not past_total_known else {}
        for reason, day in future_blockers.items():
            _note(blockers, reason, day)
        blockers.pop("observed_exceeds_forecast", None)  # exposed as the dedicated reason
        if scope == "site_load":
            blockers = {"scope": str(start)}
        if blockers:
            result["blockers"] = blockers
    return result


def _anniversary(day, year):
    return day.replace(year=year, day=min(day.day, monthrange(year, day.month)[1]))


def _same_contract(catalog, start, end):
    left, right = bounds(start, catalog.zone)[0], bounds(end, catalog.zone)[0]
    contract = catalog.technical_terms(left)
    return contract is not None and catalog.technical_terms(right - 1) == contract


def billing_cycle(catalog, plan, today):
    """A suggestion is read-only and never grants payment association."""
    if "start" in plan:
        return {"mode": "manual", "start": plan["start"], "end": plan["end"],
                "confirmed": _covers(_confirmed_terms(plan), _billing_terms(plan))}
    mode = plan.get("cycle_mode", "none")
    result = {"mode": mode, "confirmed": False}
    if mode != "automatic":
        return result
    terms = catalog.technical_terms(bounds(today, catalog.zone)[0])
    if terms is None:
        return {**result, "reason": "missing_contract_start"}
    anchor = day_at(terms.effective, catalog.zone)
    if terms.effective != bounds(anchor, catalog.zone)[0]:
        return {**result, "reason": "missing_contract_start"}
    start = _anniversary(anchor, today.year)
    if start > today:
        start = _anniversary(anchor, today.year - 1)
    end = _anniversary(anchor, start.year + 1)
    terms_end = (plan.get("schedule") or {}).get("balance_date")
    if (not _same_contract(catalog, start, end)
            or any(not start.isoformat() <= r["date"] < end.isoformat()
                   for r in plan.get("payments", ()) if r["status"] not in OMITTED)
            or terms_end and not start.isoformat() <= terms_end <= end.isoformat()):
        return {**result, "reason": "conflicting_cycle_dates"}
    return {**result, "start": start.isoformat(), "end": end.isoformat(), "basis": "contract_anniversary"}


def overview(finance, scope, today, plan, *, live=None, open_at=None, cycle_trace=None,
             periods=("month", "year", "cycle"), diagnostics=False):
    first = today.replace(day=1)
    next_month = (first.replace(day=28) + ONE_DAY * 4).replace(day=1)
    year = today.replace(month=1, day=1)
    with finance.store.transaction(write=False) as db:
        catalog = catalog_from(db, finance.store.zone)
        reference = billing_cycle(catalog, plan, today)
        need_today = ("month" in periods or "year" in periods or
                      "cycle" in periods and reference.get("start", "9999") <= str(today) < reference.get("end", ""))
        current = ((finance.rows(db, catalog, scope, today, today+ONE_DAY)[0] if open_at is None else
                    finance.day_row(db, catalog, scope, today, open_at=open_at)) if need_today else None)
        series_cache = {}
        month = predict(db, finance, catalog, scope, first, next_month, today,
                        seasonal=False, current=current, open_at=open_at,
                        series_cache=series_cache, diagnostics=diagnostics) if "month" in periods else None
        annual = predict(db, finance, catalog, scope, year, year.replace(year=year.year+1), today,
                          seasonal=True, current=current, open_at=open_at,
                         series_cache=series_cache, diagnostics=diagnostics) if "year" in periods else None
        cycle = next_cycle = None
        if "cycle" in periods and "start" in reference:
            start, end = date.fromisoformat(reference["start"]), date.fromisoformat(reference["end"])
            cycle = predict(db, finance, catalog, scope, start, end, today, seasonal=True,
                             current=current if start <= today < end else None, open_at=open_at,
                             series_cache=series_cache, trace=cycle_trace, diagnostics=diagnostics)
            if "year" in periods and (count := plan.get("next_count")):
                next_cycle = {"count": count, "monthly": None}
                if end == _anniversary(start, start.year + 1) and reference["confirmed"]:
                    next_end = _anniversary(end, end.year + 1)
                    if start <= today < next_end and _same_contract(catalog, start, next_end):
                        next_cycle.update(start=str(end), end=str(next_end))
                        scenario = predict(db, finance, catalog, scope, end, next_end, today, seasonal=True,
                                           current=current if end <= today < next_end else None, open_at=open_at,
                                           reference_cycle=(start, end), series_cache=series_cache)
                        if scenario["total"] is not None:
                            next_cycle.update(monthly=scenario["total"] / count, total=scenario["total"],
                                              basis="observed_then_prior_year" if today > end or (
                                                  today == end and current and current["kwh"] is not None
                                              ) else "prior_year")
        result = {"today": current, "month": month, "year": annual, "billing": cycle,
                   "cycle": reference, "next_cycle": next_cycle,
                   "settlement": cycle_settlement(cycle, plan, today, diagnostics=diagnostics)}
        actual = month["actual"] if month else {}
        if open_at is not None:
            result["observed"] = {"today": current, **{
                key: period.pop("observed") for key, period in (("month", month), ("year", annual)) if period
            }}
            actual = result["observed"].get("month", {})
        if month:
            result["budget"] = budget_status(plan.get("budget"), actual, month["total"])
        if live is not None:
            result["live"] = catalog.live(*live)
        return result
