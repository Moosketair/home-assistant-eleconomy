"""Read-only projections for the UI, using the existing financial calculations."""

from collections import Counter
from datetime import date
from fractions import Fraction
from hashlib import sha256

from .engine.equipment import shares
from .engine.evidence import catalog_from
from .engine.finance import consumption_status, days, period_consumption_status, rounded
from .engine.forecast import MAX_GENERATED_ROWS, PLAN_METADATA, cycle_settlement, overview
from .engine.model import TEMPO_ZONE, bounds, day_at, instant
from .engine.tariffs import ONE_DAY, amount
from .nucleus.proofs import union
from .nucleus.store import dump


def _consumption_summary(rows, status=None):
    status = status or period_consumption_status(rows)
    if status in ("pending", "unavailable"):
        return {"kwh_status": status}
    return {
        "kwh_status": status,
        "qualities": sorted({r["quality"] for r in rows if r.get("quality")}),
        "origins": sorted({r["origin"] for r in rows if r.get("origin")}),
    }


def current_terms(catalog, now, watts, observed, *, prefer_observed=False):
    day = day_at(now, catalog.zone)
    rate = catalog.rate(now, observed, prefer_observed=prefer_observed)
    scheduled = catalog.rate(now)
    contract = rate.contract
    subscription, subscription_complete = catalog.subscription(day)
    result = {
        **catalog.live(now, watts, observed, prefer_observed=prefer_observed), "as_of": now, "day": day.isoformat(),
        "regime": contract.regime if contract else None, "next_at": None, "next_category": None,
        "tariff_zone": TEMPO_ZONE.key if contract and contract.regime == "tempo" else catalog.zone.key,
        "tempo_today": None, "tempo_tomorrow": None,
        "subscription_day": subscription,
        "subscription_day_complete": subscription_complete,
        "contract": None,
        "price_level": "neutral",
        "category_origin": None,
        "category_conflict": bool(contract and contract.regime != "base" and observed and scheduled.category
                                  and scheduled.category != observed),
    }
    if not contract:
        return result
    if rate.category:
        result["category_origin"] = (
            "contract" if contract.regime == "base" else "sensor" if observed == rate.category
            else "tempo_calendar" if contract.regime == "tempo" else "manual_schedule"
        )
    result["contract"] = {
        "effective": contract.effective, "revision": contract.revision, "end": contract.end,
        "supplier": contract.supplier, "offer": contract.offer, "regime": contract.regime,
        "prices": contract.prices, "monthly": contract.monthly if contract.annual is None else None,
        "annual": contract.annual, "hc": contract.hc,
        "seasons": contract.seasons,
        "price_origins": {cat: info.get("kind") for cat, info in (contract.price_origins or {}).items()},
    }
    if contract.regime == "hphc" and contract.transition_day(day) and (
        contract.season_uncertain or contract.season_transition is not None
    ):
        # The browser must not choose one season for an entire transition day.
        # Export the model's real civil-day windows, including unknown portions.
        result["season_day"] = [
            {"start": left, "end": right, "category": rate.category}
            for left, right, rate in catalog.slices(day)
        ]
    prices = tuple(contract.prices.values())
    if rate.price is not None and prices and all(price is not None for price in prices) and min(prices) != max(prices):
        if rate.price == min(prices):
            result["price_level"] = "low"
        elif rate.price == max(prices):
            result["price_level"] = "high"
    if contract.regime == "tempo":
        tariff_day = day_at(now, TEMPO_ZONE, 6)
        result.update(
            tempo_today=catalog.colors.get(tariff_day) or (rate.category.split("_")[0] if rate.category else None),
            tempo_tomorrow=catalog.colors.get(tariff_day + ONE_DAY),
            tempo_day=tariff_day.isoformat(),
        )
        season = date(tariff_day.year - (tariff_day.month < 9), 9, 1)
        end = date(season.year+1, 9, 1)
        last = tariff_day + ONE_DAY if tariff_day+ONE_DAY in catalog.colors else tariff_day
        covered = tuple(catalog.colors.get(day) for day in days(season, min(last+ONE_DAY, end)))
        if covered and all(covered):
            counts = Counter(covered)
            remaining = {color: quota-counts[color] for color, quota in (
                ("blue", (end-season).days-65), ("white", 43), ("red", 22),
            )}
            if all(value >= 0 for value in remaining.values()):
                result["tempo_remaining"] = remaining
    if not rate.category or scheduled.category != rate.category:
        return result
    # Do not treat midnight alone as a change. Stop at an uncertain boundary
    # rather than jumping past it to a later but known rate.
    for label in (day, day + ONE_DAY, day + 2 * ONE_DAY):
        for left, _, other in catalog.slices(label):
            if left <= now:
                continue
            if other.category is None:
                return result
            if (other.category, other.price) != (rate.category, rate.price):
                result.update(next_at=left, next_category=other.category, next_price=other.price)
                return result
    return result


def dashboard(finance, scope, today, plan, now):
    """Keep overview/forecast and short histories separate from fast live reads."""
    trace = {"adjustments": {}, "future": []}
    data = overview(finance, scope, today, plan, open_at=now, cycle_trace=trace, diagnostics=True)
    if data["today"] is not None:
        data["observed"]["today"] = {**data["today"], "kwh_status": consumption_status(data["today"])}
    data["annual"] = annual_scenario(data, plan)
    data["cycle_lines"] = cycle_lines(data, plan, trace)
    bill = data["billing"]
    spent = bill.get("observed", bill["actual"])["total"] if bill else None
    data["remaining"] = (bill["total"] - spent if bill and bill["total"] is not None
                         and spent is not None else None)
    data["next_amount"] = next((p["amount"] if p["amount"] is not None else plan.get("monthly")
                                for p in plan.get("payments", [])
                                if p["date"] == data["settlement"].get("next_payment")), None)
    data["plan"] = {k: v for k, v in plan.items() if k not in PLAN_METADATA}
    data["simulation_basis"] = _simulation_basis(today, plan, data["billing"])
    _budget_levels(data, scope, today)
    return data


def _budget_levels(data, scope, today):
    current = data["budget"]
    actual = data["observed"]["month"]
    goal = current["goal"]
    through = (today - today.replace(day=1)).days
    span = (date.fromisoformat(data["month"]["end_exclusive"]) - today.replace(day=1)).days
    dated_goal = goal * (through + 1) / span if goal is not None and scope != "site_load" else None
    projection_goal = goal if scope != "site_load" else None
    def level(value, limit):
        if value is None or limit is None:
            return "unknown"
        if value > limit and rounded(value) != rounded(limit):
            return "over"
        return "near" if value >= limit * 9 / 10 else "under"
    dated_level = level(current["actual"], dated_goal)
    dated_exceeded = level(current["actual_minimum"], dated_goal) == "over"
    current.update(dated_goal=dated_goal, dated_level=(
                       "over" if dated_exceeded else
                       "unknown" if actual["status"] in ("partial", "estimated") or dated_level == "over" else
                       "under_provisional" if dated_level == "under" else dated_level),
                   monthly_exceeded=level(current["actual_minimum"], projection_goal) == "over",
                   projected_level=level(data["month"]["total"], projection_goal))


def home_forecast(finance, scope, today, plan, now, periods):
    data = overview(finance, scope, today, plan, open_at=now, periods=periods, diagnostics=True)
    if data["today"] is not None:
        data["observed"]["today"] = {**data["today"], "kwh_status": consumption_status(data["today"])}
    if "month" in periods:
        _budget_levels(data, scope, today)
    return {key: data[key] for key in ("month", "year", "settlement", "budget", "observed", "billing", "cycle")
            if key in data and (key not in ("billing", "cycle") or "cycle" in periods)}


def settings_values(plan):
    """The same saved settings used by the dashboard, without a forecast."""
    return {"monthly": plan.get("schedule", {}).get("amount", plan.get("monthly")), "goal": plan.get("budget")}


def annual_scenario(data, plan, monthly=None, count=None):
    """A complete modelled year, never the remaining portion of a cycle."""
    schedule = plan.get("schedule", {})
    following = data.get("next_cycle") or {}
    waiting_for_cycle = plan.get("next_count") is not None and following.get("total") is None
    period = following if following.get("total") is not None else data["year"]
    total = period["total"]
    configured = plan.get("next_count") or schedule.get("count")
    current = schedule.get("amount", plan.get("monthly"))
    count = configured if count is None else count
    if count is not None and (type(count) is not int or not 1 <= count <= MAX_GENERATED_ROWS):
        raise ValueError("Invalid annual instalment count")
    monthly = current if monthly is None else monthly
    trial = Fraction(amount(monthly)) if monthly is not None else None
    paid = trial * count if trial is not None and count else None
    end = period.get("end", period.get("end_exclusive"))
    start = period.get("start")
    recommendation = total / count if total is not None and count and not waiting_for_cycle else None
    return {
        "start": start, "end": end, "total": total, "count": count, "current": current,
        "monthly": trial, "payments": paid,
        "difference": trial - Fraction(current) if trial is not None and current is not None else None,
        "settlement": total - paid if total is not None and paid is not None else None,
        "recommended": recommendation if recommendation is not None and recommendation <= 1_000_000 else None,
        "recommendation_blocked": "next_cycle" if waiting_for_cycle else None,
        "basis": sha256(dump([start, end, str(total), current, configured, waiting_for_cycle]).encode()).hexdigest(),
    }


def annual_trial(finance, scope, today, plan, now, monthly, count):
    data = overview(finance, scope, today, plan, open_at=now)
    return annual_scenario(data, plan, monthly, count)


def cycle_lines(data, plan, trace):
    """Only expose cumulative points justified by the exact forecast inputs."""
    bill, balance = data["billing"], data["settlement"]
    if not bill or balance["settlement"] is None:
        return None
    known = estimated = paid = Fraction()
    costs, payments = [], []
    if not bill["actual"].get("trans_civil"):
        for row in trace["closed"]:
            known += row["total"] or Fraction()
            estimated += trace["adjustments"].get(row["day"], 0)
            costs.append({"day": row["day"], "known": known, "estimated": known + estimated,
                          "modeled": row["day"] in trace["adjustments"] or row["status"] == "estimated"})
    # Indivisible cross-midnight blocks are never apportioned to days.
    past = (bill["actual"]["total"] or Fraction()) + (bill["historical_estimated_energy"] or Fraction())
    for day, subtotal in trace["future"]:
        costs.append({"day": day, "future": past + subtotal})
    for row in sorted(plan["payments"], key=lambda r: r["date"]):
        state = balance["payment_states"][row["date"]]
        if state in ("confirmed", "presumed", "today", "scheduled"):
            paid += Fraction(row["amount"] if row["amount"] is not None else plan["monthly"])
            payments.append({"day": row["date"], "paid": paid, "state": state})
    return {"costs": costs, "payments": payments, "past": past}


def _simulation_basis(today, plan, billing):
    """Compare exact calculation inputs without reconstructing amounts in JS."""
    total = billing["total"] if billing else None
    return sha256(dump([today.isoformat(), plan, str(total)]).encode()).hexdigest()


def simulation(finance, scope, today, plan, monthly, now=None):
    candidate = str(amount(monthly))
    data = overview(finance, scope, today, plan, open_at=now)
    billing = data["billing"]
    trial = {**plan}
    if "payments" in plan:
        trial["payments"] = [
            {**p, "amount": candidate}
            if p["status"] == "planned" and not p["keep"] and date.fromisoformat(p["date"]) >= today else p
            for p in plan["payments"]
        ]
    return {"unchanged": data["settlement"], "simulation_basis": _simulation_basis(today, plan, billing),
             "trial": cycle_settlement(billing, trial, today)}


def chart_row(row, label):
    """Only stack categories that add to the selected value before rounding."""
    kwh, energy, fixed, total = (row[k] for k in ("kwh", "energy", "subscription", "total"))
    quantities, costs = row["categories_kwh"], row["category_cost"]
    if row.get("index_status") == "residual" and kwh is not None:
        kwh_stack = {**quantities, "unallocated": row["index_difference_kwh"]}
    else:
        kwh_stack = quantities if kwh is not None and sum(quantities.values()) == kwh else {}
    cost_stack = costs if energy is not None and sum(costs.values()) == energy else {}
    total_stack = (cost_stack or ({"energy": energy} if energy is not None else {})).copy()
    if fixed is not None:
        total_stack["subscription"] = fixed
    if total is None or sum(total_stack.values()) != total:
        total_stack = {}

    def segments(group):
        # Geometry only: money strings still go through the established exact
        # rounding; these finite ratios don't become financial results.
        summed = sum(group.values())
        return [{"key": cat, "value": val, "ratio": float(val / summed)}
                for cat, val in sorted(group.items()) if val > 0] if summed > 0 else []

    return {**row, "label": label, "enedis": row.get("enedis") or all_remote([row]), "segments": {"kwh": segments(kwh_stack),
                                               "energy": segments(cost_stack),
                                               "total": segments(total_stack)}}


def _half_hours(store, db, catalog, scope, day, now=None):
    return [chart_row({**row, "kwh_status": consumption_status(row)},
                      instant(row["at"]).astimezone(store.zone).isoformat())
             for row in store.half_rows(db, catalog, scope, day, now, expenses=True)]


def _timeline_rows(rows, resolution, summarize):
    summary = summarize(rows)
    if resolution == "month":
        groups = {}
        for row in rows:
            groups.setdefault(row["day"][:7], []).append(row)
        output = [chart_row({**summarize(group),
                             "coverage_us": sum(r["coverage_us"] for r in group),
                             "direct_coverage_us": sum(r["direct_coverage_us"] for r in group),
                              "statistical_coverage_us": sum(r["statistical_coverage_us"] for r in group),
                              "power_coverage_us": sum(r["power_coverage_us"] for r in group),
                             "day_us": sum(r["day_us"] for r in group)}, label)
                  for label, group in groups.items()]
    else:
        output = [chart_row({**row, "kwh_status": consumption_status(row)}, row["day"]) for row in rows]
    return {"summary": summary, "bars": output, "resolution": resolution}


def _summary(finance, db, catalog, scope, rows, now=None):
    cost = finance.period_summary(db, catalog, scope, rows, now=now)
    result = {**cost, **_consumption_summary(rows, cost.get("kwh_status"))}
    result["enedis"] = all_remote(rows)
    if result["kwh_status"] in ("estimated", "complete") and rows:
        result["daily_kwh"] = result["kwh"] / len(rows)
        if result["status"] in ("estimated", "complete"):
            result["daily_total"] = result["total"] / len(rows)
    return result


def all_remote(rows):
    return bool(rows) and all(
        r.get("origin") in {"myelectricaldata", "conso_api", "myelectricaldata_curve", "conso_api_curve"}
        and not r.get("pending") and not r.get("open") and consumption_status(r) == "complete"
        for r in rows)


def _recovery_gap(rows, summary, today, zone):
    """Find the first closed gap in coverage, including indivisible blocks."""
    crossings = tuple(interval for part in summary.get("trans_civil", ()) for interval in part["support"])
    first = last = None
    for row in rows:
        day = row["day"]
        if day >= today:
            break
        missing = not row.get("pending") and row["coverage_us"] + row["statistical_coverage_us"] < row["day_us"]
        if missing and crossings:
            left, right = bounds(date.fromisoformat(day), zone)
            clipped = ((max(left, a), min(right, b)) for a, b in crossings if a < right and b > left)
            missing = union((*row["_support"], *clipped)) != ((left, right),)
        if missing:
            first = first or day
            last = day
        elif first:
            break
    return {"start": first, "last": last} if first else None


def timeline(finance, scope, start, end, resolution, now=None, *, include_statistics=False):
    store = finance.store
    with store.transaction(write=False) as db:
        catalog = catalog_from(db, store.zone)
        today = day_at(now, store.zone) if now is not None else None
        opened = today is not None and end == today+ONE_DAY
        rows = []

        def observe(day, tariffs):
            rows.append(finance.day_row(db, catalog, scope, day, tariffs=tariffs,
                                        open_at=now if opened and day == today else None))

        reference = {}
        if include_statistics:
            if not 0 < (end-start).days <= 3660 + int(opened):
                raise ValueError("Finance range out of bounds")
            estimate = store.statistical_reference(db, catalog, scope, start, end, open_at=now, observe=observe,
                                                  display_only=True)
            reference["statistical_reference"] = estimate
        if not rows:  # Includes a contested statistical reference.
            if opened:
                rows = finance.rows(db, catalog, scope, start, today) if start < today else []
                rows.append(finance.day_row(db, catalog, scope, today, open_at=now))
            else:
                rows = finance.rows(db, catalog, scope, start, end)
        if include_statistics:
            explain_statistical_reference(estimate, rows)
        if resolution == "half":
            detail = _half_hours(store, db, catalog, scope, start, now)
            summary = _summary(finance, db, catalog, scope, rows, now)
            return {"summary": summary, "bars": detail, "definition": rows[0], "resolution": "half",
                    "curve": store.curve_view(db, catalog, start, scope), **reference}
        result = _timeline_rows(rows, resolution, lambda group: _summary(finance, db, catalog, scope, group, now))
        result.update(reference)
        if resolution == "day" and today is not None and result["summary"]["kwh_status"] in ("partial", "unavailable"):
            if gap := _recovery_gap(rows, result["summary"], today.isoformat(), store.zone):
                result["recovery_gap"] = gap
        return result


def explain_statistical_reference(estimate, rows):
    if estimate and estimate.get("nature") == "estimated":
        estimate["shared_with_observed"] = any(
            row["statistical_coverage_us"] or (
                row["estimated_energy"] is not None and row["_tariff_proofs"] and
                any(group.series.origin == "statistics" for group in row["_tariff_proofs"][2])
            ) for row in rows
        )
    return estimate


def reliability(store, scope, start, end):
    reports = []
    with store.transaction(write=False) as db:
        for day in days(start, end):
            report = store.day(day, scope, db=db)
            usable = report and not report.get("invalidated") and "total" in report
            comparisons = store.differences(scope, day, db=db) if usable else {}
            total = report["total"] if usable else None
            origin = total.get("origin") if total else None
            duration = (report["end"] - report["start"]) if usable else None
            official = {"myelectricaldata", "conso_api", "myelectricaldata_curve", "conso_api_curve"}
            measured = {row["epoch"] for row in report["local"] if
                        row["quality"] == "measured" and row["coverage"] == duration} if usable else set()
            independent = [value["concordance"] for pair, value in comparisons.items()
                           if pair.partition("/")[2] in official and value["reference_epoch"] in measured
                           and total and
                           (origin in official or value["reference_epoch"] == total.get("epoch"))]
            verification = ("difference" if "divergent" in independent else
                            "daily_agreement" if "concordant" in independent else
                             "partial" if total and total["coverage"] + total.get("statistical_coverage", 0) != duration else
                            "official_only" if origin in official else "unverified" if total else "unavailable")
            def observed_intervals(row):
                if row["origin"] not in ("statistics", "mixed"):
                    return row
                return {**row, "statistic_intervals_us": (
                    row.get("statistical_coverage", None if row["ranges_truncated"] else
                            sum(b-a for a, b in row["ranges"])))}

            reports.append({
                "day": day.isoformat(), "pending": bool(report and report["pending"]),
                "duration": duration,
                "reference": observed_intervals(total) if total else None,
                "verification": verification,
                "sources": [observed_intervals(r) for r in report["local"]
                            if r["kind"] in ("energy", "power")] if usable else [],
                "differences": comparisons,
                "curve": report.get("curve") if usable else None,
                "curve_difference_kwh": report.get("curve_difference_kwh") if usable else None,
            })
    return reports


def device_period(finance, scope, asset, roots, today, bindings, share_only=False):
    """Derive totals, chart and closed-day share from one WAL snapshot."""
    first = today.replace(day=1)
    if share_only and (first >= today or asset not in roots):
        return {"share_percent": None}
    with finance.store.transaction(write=False) as db:
        catalog = catalog_from(db, finance.store.zone)
        rows = finance.rows(db, catalog, asset, first, today if share_only else today+ONE_DAY)
        if first < today and asset in roots:
            site = finance.rows(db, catalog, scope, first, today)
            peers = {key: (rows if share_only else rows[:-1]) if key == asset else finance.rows(db, catalog, key, first, today)
                     for key in roots}
            share = shares(site, peers, lambda r: r["epoch"] in bindings.get(r["scope"], [])).get(asset)
        else:
            share = None
        if share_only:
            return {"share_percent": share}
        data = _timeline_rows(rows, "day", lambda group: _summary(finance, db, catalog, asset, group))
    return {"today": data["bars"][-1], "month": data["summary"], "bars": data["bars"],
            "share_percent": share}
