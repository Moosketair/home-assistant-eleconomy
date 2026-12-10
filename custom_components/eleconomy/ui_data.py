"""Read-only projections for the UI, using the existing financial calculations."""

from collections import Counter
from datetime import date
from hashlib import sha256

from .engine.equipment import shares
from .engine.evidence import catalog_from
from .engine.finance import _allocate, days, observed_summary, rounded, summarize
from .engine.forecast import PLAN_METADATA, overview, settlement
from .engine.model import HALF, TEMPO_ZONE, bounds, day_at, instant
from .engine.store import decode, dump
from .engine.tariffs import ONE_DAY, amount


def consumption_status(row):
    """Coverage of kWh is independent of prices and subscription."""
    if row["kwh"] is None:
        return "pending" if row.get("pending") else "unavailable"
    if row.get("open") and row["through"] is not None and row["coverage_us"] == row["through"]-row["since"] > 0:
        return "provisional"
    if row["coverage_us"] != row["day_us"]:
        return "partial"
    return "estimated" if (row.get("quality") or "").startswith("estimated") else "complete"


def _consumption_summary(rows):
    statuses = [consumption_status(row) for row in rows]
    known = sum(row["kwh"] is not None for row in rows)
    if not known:
        return {"kwh_status": "pending" if "pending" in statuses else "unavailable"}
    return {
        "kwh_status": ("partial" if any(status not in ("estimated", "complete", "provisional") for status in statuses)
                       else "provisional" if "provisional" in statuses
                       else "estimated" if "estimated" in statuses else "complete"),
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
                result.update(next_at=left, next_category=other.category)
                return result
    return result


def dashboard(finance, scope, today, plan, now):
    """Keep overview/forecast and short histories separate from fast live reads."""
    data = overview(finance, scope, today, plan, open_at=now)
    data["plan"] = {k: v for k, v in plan.items() if k not in PLAN_METADATA}
    data["simulation_basis"] = _simulation_basis(today, plan, data["billing"])
    current = data["budget"]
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
    current.update(dated_goal=dated_goal, dated_level="under_provisional" if dated_level == "under" else dated_level,
                   monthly_exceeded=level(current["actual"], projection_goal) == "over",
                   projected_level=level(data["month"]["total"], projection_goal))
    return data


def _simulation_basis(today, plan, billing):
    """Compare exact calculation inputs without reconstructing amounts in JS."""
    total = billing["total"] if billing else None
    return sha256(dump([today.isoformat(), plan, str(total)]).encode()).hexdigest()


def simulation(finance, scope, today, plan, monthly):
    candidate = str(amount(monthly))
    data = overview(finance, scope, today, plan)
    billing = data["billing"]
    trial = {**plan}
    if "payments" in plan:
        trial["payments"] = [
            {**p, "amount": candidate}
            if p["status"] == "planned" and not p["keep"] and date.fromisoformat(p["date"]) >= today else p
            for p in plan["payments"]
        ]
    return {"unchanged": data["settlement"], "simulation_basis": _simulation_basis(today, plan, billing),
            "trial": settlement(billing["total"] if billing else None, trial, today)}


def chart_row(row, label):
    """Only stack categories that add to the selected value before rounding."""
    kwh, energy, fixed, total = (row[k] for k in ("kwh", "energy", "subscription", "total"))
    quantities, costs = row["categories_kwh"], row["category_cost"]
    if row.get("index_status") == "residual" and kwh is not None:
        kwh_stack = {**quantities, "unallocated": row["index_difference_kwh"]}
    else:
        kwh_stack = quantities if kwh is not None and sum(quantities.values()) == kwh else {}
    cost_stack = costs if energy is not None and sum(costs.values()) == energy else {}
    total_stack = ({**(cost_stack or {"energy": energy}), "subscription": fixed}
                   if total is not None and energy is not None and fixed is not None
                   and energy + fixed == total else {})

    def segments(group):
        # Geometry only: money strings still go through the established exact
        # rounding; these finite ratios don't become financial results.
        summed = sum(group.values())
        return [{"key": cat, "value": val, "ratio": float(val / summed)}
                for cat, val in sorted(group.items()) if val > 0] if summed > 0 else []

    return {**row, "label": label, "segments": {"kwh": segments(kwh_stack),
                                               "energy": segments(cost_stack),
                                               "total": segments(total_stack)}}


def _half_hours(store, db, catalog, scope, day, source, now=None):
    if hasattr(store, "half_rows"):
        return [chart_row({**row, "kwh_status": consumption_status(row)},
                          instant(row["at"]).astimezone(store.zone).isoformat())
                for row in store.half_rows(db, catalog, scope, day, now)]
    start, end = bounds(day, store.zone)
    if not source or source["pending"] or not source.get("total"):
        return []
    primary = source["total"]
    if "epoch" not in primary or primary.get("origin") in ("statistics", "mixed"):
        return []  # no local profile may be passed off as the consolidated series
    slices = catalog.slices(day)
    rows = {at: decode(payload) for at, payload in db.execute(
        """SELECT bucket,payload FROM profiles WHERE day=? AND epoch=? AND origin=?
           AND grain='half' ORDER BY bucket""",
        (day.isoformat(), primary["epoch"], primary["origin"]),
    )}
    result = []
    for at in range(start, end, HALF):
        until = min(end, at + HALF)
        row = rows.get(at)
        if row and now is not None and row.ranges and row.ranges[-1][1] > now:
            row = None
        kwh = row.amount if row and row.covered else None
        energy, _, cats, costs = (_allocate(slices, [(row.ranges[0][0], row.ranges[-1][1], kwh)])
                                  if row and row.covered and scope != "site_load"
                                  else (None, None, {}, {}))
        estimated = row and row.quality.startswith("estimated")
        status = ("unavailable" if kwh is None else "partial" if row.covered != until-at
                  else "estimated" if estimated else "complete")
        result.append(chart_row({
            "at": at, "kwh": kwh, "energy": energy, "total": None, "subscription": None, "kwh_status": status,
            "categories_kwh": cats, "category_cost": costs, "status": status,
            "energy_status": status if energy is not None else "unavailable",
            "coverage_us": row.covered if row else 0, "day_us": until-at,
            "power_coverage_us": row.covered if row and row.quality == "estimated_power" else 0,
            "origin": primary["origin"] if row else None, "quality": row.quality if row else None,
        }, instant(at).astimezone(store.zone).isoformat()))
    return result if any(r["kwh"] is not None for r in result) else []


def curve_view(db, catalog, day, report):
    """Keep the original interval duration; a chart is not a new measure."""
    from fractions import Fraction

    from .engine.finance import part
    from .engine.curves import decimal_energy
    from .engine.model import HOUR
    from .engine.remote_curves import curve_detail

    if not report or report["pending"] or not (curve := report.get("curve")):
        return None
    points, detailed, compacted = curve_detail(db, day, curve)
    slices = catalog.slices(day)
    intervals = []
    if detailed:
        for p in points:
            rate = part(slices, p.start, p.end)
            category, price = rate or (None, None)
            intervals.append({
                "start": p.start, "end": p.end, "kwh": decimal_energy(p.kwh), "quality": p.quality, "category": category,
                "watts": Fraction(p.kwh) * (1000 * HOUR) / (p.end - p.start),
                "price": price,
                "energy": None if price is None else Fraction(price)*Fraction(p.kwh),
            })
    return {
        **curve, "start": report["start"], "end": report["end"],
        "difference_kwh": report.get("curve_difference_kwh"),
        "used_for_tariff": report.get("curve_proof") == curve,
        "intervals": intervals, "detail_retained": detailed, "compacted": compacted,
    }


def _timeline_rows(rows, resolution):
    summary = _summary(rows)
    if resolution == "month":
        groups = {}
        for row in rows:
            groups.setdefault(row["day"][:7], []).append(row)
        output = [chart_row({**_summary(group),
                             "coverage_us": sum(r["coverage_us"] for r in group),
                             "direct_coverage_us": sum(r["direct_coverage_us"] for r in group),
                              "statistical_coverage_us": sum(r["statistical_coverage_us"] for r in group),
                              "power_coverage_us": sum(r["power_coverage_us"] for r in group),
                             "day_us": sum(r["day_us"] for r in group)}, label)
                  for label, group in groups.items()]
    else:
        output = [chart_row({**row, "kwh_status": consumption_status(row)}, row["day"]) for row in rows]
    return {"summary": summary, "bars": output, "resolution": resolution}


def _summary(rows):
    current = rows[-1] if rows and rows[-1].get("open") else None
    cost = observed_summary(summarize(rows[:-1]), current) if current else summarize(rows)
    return {**cost, **_consumption_summary(rows)}


def timeline(finance, scope, start, end, resolution, now=None):
    store = finance.store
    with store.transaction(write=False) as db:
        catalog = catalog_from(db, store.zone)
        rows = finance.rows(db, catalog, scope, start, end)
        if now is not None:
            today = day_at(now, store.zone)
            if end == today+ONE_DAY:
                rows[-1] = finance.day_row(db, catalog, scope, today, open_at=now)
        if resolution == "half":
            report = store.day(start, scope, db=db)
            detail = _half_hours(store, db, catalog, scope, start, report, now)
            summary = _summary(rows)
            return {"summary": summary, "bars": detail, "definition": rows[0], "resolution": "half",
                    "curve": store.curve_view(db, catalog, start, scope) if hasattr(store, "curve_view")
                    else curve_view(db, catalog, start, report)}
        result = _timeline_rows(rows, resolution)
        if hasattr(finance, "include_trans_civil"):
            result["summary"] = finance.include_trans_civil(db, catalog, scope, start, end, result["summary"], now=now)
            if resolution == "month":
                for i, row in enumerate(result["bars"]):
                    first = date.fromisoformat(row["label"] + "-01")
                    stop = (first.replace(day=28)+4*ONE_DAY).replace(day=1)
                    result["bars"][i] = chart_row(finance.include_trans_civil(
                        db, catalog, scope, max(first, start), min(stop, end), row, now=now), row["label"])
        return result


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


def device_period(finance, scope, asset, roots, today, bindings):
    """Derive totals, chart and closed-day share from one WAL snapshot."""
    first = today.replace(day=1)
    with finance.store.transaction(write=False) as db:
        catalog = catalog_from(db, finance.store.zone)
        rows = finance.rows(db, catalog, asset, first, today+ONE_DAY)
        if first < today and asset in roots:
            site = finance.rows(db, catalog, scope, first, today)
            peers = {key: rows[:-1] if key == asset else finance.rows(db, catalog, key, first, today)
                     for key in roots}
            share = shares(site, peers, lambda r: r["epoch"] in bindings.get(r["scope"], [])).get(asset)
        else:
            share = None
    data = _timeline_rows(rows, "day")
    return {"today": data["bars"][-1], "month": data["summary"], "bars": data["bars"],
            "share_percent": share}
