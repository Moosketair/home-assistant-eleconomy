"""Read-only, bounded analyses of the same evidence shown in History."""

import calendar
import csv
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from io import StringIO

from .engine.evidence import catalog_from
from .engine.curves import decimal_energy
from .engine.finance import days, known_spending, rounded, summarize
from .engine.model import HALF, HOUR, bounds, day_at, instant
from .engine.remote_sync import GATEWAYS
from .engine.tariffs import ONE_DAY
from .ui_data import _consumption_summary, _half_hours, _summary, _timeline_rows, all_remote, chart_row, consumption_status

TRUSTED_REMOTE = frozenset(GATEWAYS) | {f"{gateway}_curve" for gateway in GATEWAYS}


def _month(day, offset):
    month_number = day.year * 12 + day.month - 1 + offset
    year, month = divmod(month_number, 12)
    if not 1971 <= year <= 9998:
        raise ValueError("Month outside supported range")
    return day.replace(year=year, month=month+1,
                       day=min(day.day, calendar.monthrange(year, month+1)[1]))


def _rows(finance, db, catalog, scope, start, end, today, now):
    if not start <= today < end:
        return finance.rows(db, catalog, scope, start, end)
    closed = finance.rows(db, catalog, scope, start, today) if start < today else []
    following = today + ONE_DAY
    return [*closed, finance.day_row(db, catalog, scope, today, open_at=now),
            *(finance.rows(db, catalog, scope, following, end) if following < end else ())]


def _delta(left, right):
    if left is None or right is None:
        return {"difference": None, "percent": None, "direction": "unknown"}
    diff = left - right
    return {"current": left, "reference": right,
            "difference": diff, "percent": Fraction(diff) * 100 / Fraction(right) if right else None,
            "direction": "higher" if diff > 0 else "lower" if diff < 0 else "equal"}


def _same_perimeter(a, b, attested):
    a_remote, b_remote = a["origin"] in TRUSTED_REMOTE, b["origin"] in TRUSTED_REMOTE
    if a_remote or b_remote:
        return (a_remote and b_remote) or (b if a_remote else a)["epoch"] in attested
    if a["epoch"] is None or b["epoch"] is None:
        return a["origin"] == b["origin"] == "enedis_simulated"
    return a["epoch"] == b["epoch"] or (a["epoch"] in attested and b["epoch"] in attested)


def _comparison(finance, db, catalog, scope, start, end, today, now, lag, reference=None):
    """Match closed days first, or two exact half-hour prefixes on an open day."""
    zone = finance.store.zone
    attested = finance.store._remote_epochs(db)
    target = reference or (_month(start, -1 if lag == "month" else -12) if lag in ("month", "year")
                           else start - timedelta(days=1 if lag == "day" else 7))
    if target >= start or target.year < 1971:
        raise ValueError("Invalid reference")
    closed_end = min(end, today)
    count = min(max(0, (closed_end-start).days), (start-target).days)
    if lag == "month":
        count = min(count, (_month(target.replace(day=1), 1)-target).days)
    if lag == "year":
        if target.day != start.day:
            count = 0  # no February 29 equivalent
        elif start.month == start.day == 1:
            count = min(count, (target.replace(year=target.year+1)-target).days)
    left_end, right_end = start + count * ONE_DAY, target + count * ONE_DAY
    result = {"method": "closed_days", "lag": lag, "start": str(start), "end": str(left_end),
              "reference_start": str(target), "reference_end": str(right_end),
              "through": None, "reference_through": None, "estimated": False,
              "kwh": _delta(None, None), "eur": _delta(None, None), "eur_status": "unavailable"}
    if start == today and end == today + ONE_DAY and (target.day == start.day or lag in ("day", "week", "custom")):
        store = finance.store
        current = _rows(finance, db, catalog, scope, today, end, today, now)[0]
        reference = finance.rows(db, catalog, scope, target, target+ONE_DAY)[0]
        a, b = bounds(today, zone)
        c, d = bounds(target, zone)
        through = current["through"]
        if (not _same_perimeter(current, reference, attested) or
                through is None or through == a or (through-a) % HALF or b-a != d-c
                or consumption_status(current) != "provisional"):
            return result
        slots = (through-a)//HALF
        end_ref = c + through-a
        left = store.half_rows(db, catalog, scope, today, now, expenses=True, until=through)
        right = store.half_rows(db, catalog, scope, target, None, expenses=True, until=end_ref)
        coverage = [consumption_status(r) for r in left + right]
        # A same wall-clock cutoff is also required, not merely equal UTC lengths.
        if (len(left) != slots or len(right) != slots or
                instant(through).astimezone(zone).time() != instant(end_ref).astimezone(zone).time() or
                any(state not in ("complete", "estimated") for state in coverage) or
                sum(r["kwh"] for r in left) != current["kwh"]):
            return result
        result.update(
            method="energy_prefix", end=str(end), reference_end=str(target+ONE_DAY), through=through,
            reference_through=end_ref, estimated="estimated" in coverage,
            kwh=_delta(sum(r["kwh"] for r in left), sum(r["kwh"] for r in right)),
        )
        def prefix_cost(rows, subscription):
            amounts = [row["energy"] for row in rows if row["energy"] is not None]
            return known_spending(sum(amounts) if amounts else None, subscription)

        costs = prefix_cost(left, current["subscription"]), prefix_cost(right, reference["subscription"])
        if None not in costs:
            states = {row["energy_status"] for row in left + right}
            result["eur"] = _delta(*costs)
            result["eur_status"] = (
                "partial" if states - {"complete", "estimated"}
                or not current["subscription_complete"] or not reference["subscription_complete"]
                else "estimated" if "estimated" in states else "provisional")
        return result
    if not count:
        return result
    if lag == "year":
        # Keep only the calendar-equivalent prefix before February 29 shifts
        # the pairing; comparing March 1 to February 29 would be misleading.
        count = next((i for i, (a, b) in enumerate(zip(days(start, left_end), days(target, right_end)))
                      if (a.month, a.day) != (b.month, b.day)), count)
        if not count:
            return result
        left_end, right_end = start + count*ONE_DAY, target + count*ONE_DAY
        result.update(end=str(left_end), reference_end=str(right_end))
    left = finance.rows(db, catalog, scope, start, left_end)
    right = finance.rows(db, catalog, scope, target, right_end)
    if any(a["day_us"] != b["day_us"] or (a["kwh"] is not None and b["kwh"] is not None
           and not _same_perimeter(a, b, attested)) for a, b in zip(left, right)):
        return result
    if all(consumption_status(r) in ("complete", "estimated") for r in left + right):
        result["kwh"] = _delta(sum(r["kwh"] for r in left), sum(r["kwh"] for r in right))
        result["estimated"] = any(consumption_status(r) == "estimated" for r in left + right)
    amounts = [finance.period_summary(db, catalog, scope, rows) for rows in (left, right)]
    if all(row["total"] is not None for row in amounts):
        result["eur"] = _delta(*(row["total"] for row in amounts))
        statuses = {row["status"] for row in amounts}
        result["eur_status"] = "partial" if "partial" in statuses else "estimated" if "estimated" in statuses else "complete"
    return result


def comparison(finance, scope, start, end, now, lag):
    with finance.store.transaction(write=False) as db:
        catalog = catalog_from(db, finance.store.zone)
        return _comparison(finance, db, catalog, scope, start, end, day_at(now, catalog.zone), now, lag)


def home_observed(finance, scope, today, now, periods, compare=True):
    """Only the requested actuals and their comparisons, on a single snapshot."""
    end = today + ONE_DAY
    spans = {"today": (today, end, "day"), "yesterday": (today-ONE_DAY, today, "day"),
             "month": (today.replace(day=1), end, "month"), "year": (today.replace(month=1, day=1), end, "year")}
    with finance.store.transaction(write=False) as db:
        catalog = catalog_from(db, finance.store.zone)
        output = {}
        for key in periods:
            start, stop, lag = spans[key]
            rows = _rows(finance, db, catalog, scope, start, stop, today, now)
            # The dashboard displays the plain open-day row and the exact
            # period summaries (including the closed subtotal) for month/year.
            if key == "today":
                actual = {**rows[0], "kwh_status": consumption_status(rows[0])}
            elif key == "yesterday":
                actual = chart_row({**rows[0], "kwh_status": consumption_status(rows[0])}, rows[0]["day"])
            else:
                actual = finance.period_summary(db, catalog, scope, rows, now=now)
                actual["closed_total"] = finance.period_summary(db, catalog, scope, rows[:-1])["total"]
            output[key] = {"row": actual, "comparison": (
                _comparison(finance, db, catalog, scope, start, stop, today, now, lag) if compare else None)}
        return output


def _paired_rows(finance, db, catalog, scope, rows, target, lag, attested):
    """Keep row positions even when a civil day or a perimeter cannot be paired."""
    first = date.fromisoformat(rows[0]["day"])
    refs = finance.rows(db, catalog, scope, target, target + len(rows)*ONE_DAY)
    for row, ref in zip(rows, refs):
        day = date.fromisoformat(ref["day"])
        if (day >= first or row["day_us"] != ref["day_us"]
                or lag == "month" and day.month != target.month
                or lag == "year" and row["day"][5:] != ref["day"][5:]
                or not _same_perimeter(row, ref, attested)):
            yield None
        else:
            yield ref


def compare_series(finance, scope, start, end, now, lag, resolution, reference):
    """Produce points in the same civil bins as timeline, never pad with zeros."""
    store = finance.store
    with store.transaction(write=False) as db:
        catalog = catalog_from(db, store.zone)
        today = day_at(now, store.zone)
        result = _comparison(finance, db, catalog, scope, start, end, today, now, lag, reference)
        target = date.fromisoformat(result["reference_start"])
        rows = _rows(finance, db, catalog, scope, start, end, today, now)
        paired = list(_paired_rows(finance, db, catalog, scope, rows, target, lag, store._remote_epochs(db)))
        points = result["points"] = []

        def append(left, right, label):
            point = {"label": label}
            if left and right:
                if all(r.get("kwh_status") in ("complete", "estimated") for r in (left, right)):
                    point["kwh"] = right["kwh"]
                if all(r["status"] in ("complete", "estimated") for r in (left, right)):
                    point["total"] = right["total"]
            points.append(point)

        if resolution == "half":
            if paired[0]:
                for a, b in zip(_half_hours(store, db, catalog, scope, start, now),
                                _half_hours(store, db, catalog, scope, target, now)):
                    if a["label"][11:16] == b["label"][11:16]:
                        append(a, b, b["label"])
                    else:
                        points.append({})
        else:
            groups = {}
            for index, row in enumerate(rows):
                groups.setdefault(row["day"][:7 if resolution == "month" else 10], []).append(index)
            for indices in groups.values():
                refs = [paired[i] for i in indices]
                if None in refs:
                    points.append({})
                    continue
                def summary(group):
                    if len(group) == 1:
                        return {**group[0], "kwh_status": consumption_status(group[0])}
                    return _summary(finance, db, catalog, scope, group)
                append(summary([rows[i] for i in indices]), summary(refs), refs[0]["day"])
                points[-1]["last"] = refs[-1]["day"]
        return result


def _focus_equipment(graph, detail):
    """Keep the selected perimeter and the ancestry needed to verify it."""
    devices = graph["devices"]
    if detail in devices:
        return {**graph, "devices": {detail: {**devices[detail], "parent": None}}, "disjoint": False}
    field, _, name = detail.partition(":")
    if field not in ("room", "category"):
        raise ValueError("Unknown equipment selection")
    selected = {key for key, row in devices.items() if row["include"] and row[field] == name}
    if not selected:
        raise ValueError("Unknown equipment group")
    needed = set(selected)
    for key in selected:
        while (parent := devices[key]["parent"]) is not None and parent not in needed:
            needed.add(parent)
            key = parent
    # Ancestors are not group members unless their configured label matches,
    # but their inclusion is part of the proof that branches are disjoint.
    return {**graph, "devices": {key: devices[key] for key in needed}}


def equipment_report(finance, scope, start, end, graph, bindings, now, lag, detail, resolution, *, focus=False):
    """Compare the same attested roots; group totals never feed the site total."""
    from .engine.equipment import analysis

    if focus:
        graph = _focus_equipment(graph, detail)
    today = day_at(now, finance.store.zone)
    target = (_month(start, -1 if lag == "month" else -12) if lag in ("month", "year")
              else start - (end-start if lag == "custom" else ONE_DAY * (7 if lag == "week" else 1)))

    def enrich(db, catalog, assets, result):
        roots = result["disjoint_roots"]
        count = min((target.replace(day=1) + ONE_DAY*32).replace(day=1)-target,
                    end-start) if lag == "month" else end-start
        closed = max(0, min(count.days, (today-start).days, (start-target).days))
        deltas = result["comparisons"] = {}
        pairs = {}
        for key, rows in assets.items():
            if not closed:
                break
            left = rows[:closed]
            if any(a["epoch"] is None or a["energy_status"] != "complete"
                   or a["coverage_us"] != a["day_us"] for a in left):
                continue
            right = list(_paired_rows(finance, db, catalog, key, left, target, lag, set()))
            if all(b and a["epoch"] == b["epoch"] and b["energy_status"] == "complete"
                   and b["coverage_us"] == a["day_us"] for a, b in zip(left, right)):
                pairs[key] = left, right

        def aggregate(keys):
            series = [r for key in keys for r in assets[key]]
            if series and all(r["kwh"] is None or r["epoch"] in bindings.get(r["scope"], ()) for r in series):
                return summarize(series)

        def compare(keys):
            if keys and all(key in pairs for key in keys):
                return {"start": str(start), "end": str(start + closed*ONE_DAY),
                        "reference_start": str(target), "reference_end": str(target + closed*ONE_DAY),
                        "kwh": _delta(*(sum(r["kwh"] for k in keys for r in pairs[k][i]) for i in (0, 1))),
                        "eur": _delta(*(sum(r["energy"] for k in keys for r in pairs[k][i]) for i in (0, 1)))}

        for key in pairs:
            deltas[key] = compare([key])
        result["tracked"] = aggregate(roots)
        if result["tracked"]:
            result["comparison"] = compare(roots)
        if result.get("shares") and all(r.get("kwh") is not None for r in (result["unidentified"] or {}).values()):
            result["share"] = sum(result["shares"].values())
        else:
            result["shares"] = {}
        for field, groups in result["groups"].items():
            for name, group in groups.items():
                if not group["summary"]:
                    continue
                members = group["disjoint_members"]
                key = f"{field}:{name}"
                group["summary"].update(_consumption_summary([r for k in members for r in assets[k]]))
                deltas[key] = compare(members)
                if all(k in result["shares"] for k in members):
                    result["shares"][key] = sum(result["shares"][k] for k in members)
                # The engine counts rows. A group can have several rows per civil day.
                group["summary"]["expected_days"] = (end-start).days
                group["summary"]["complete_days"] = sum(
                    all(r["status"] in ("complete", "estimated") for r in day_rows)
                    for day_rows in zip(*(assets[k] for k in members)))
        residuals = list((result["unidentified"] or {}).values())
        if residuals and all(r.get("kwh") is not None for r in residuals):
            result["untracked_kwh"] = sum(r["kwh"] for r in residuals)
        if detail in assets:
            rows = assets[detail]
            result["detail"] = _timeline_rows(rows, resolution,
                lambda group: _summary(finance, db, catalog, detail, group))
            if resolution == "half":
                result["detail"]["bars"] = _half_hours(finance.store, db, catalog, detail, start, now)
        elif detail:
            field, _, name = detail.partition(":")
            group = result["groups"].get(field, {}).get(name)
            if group and group["summary"]:
                members = group["disjoint_members"]
                bars = []
                bins = {}
                for i, row in enumerate(assets[members[0]]):
                    bins.setdefault(row["day"][:7 if resolution == "month" else 10], []).append(i)
                for label, indices in bins.items():
                    rows = [assets[k][i] for k in members for i in indices]
                    bars.append(chart_row({**summarize(rows), **_consumption_summary(rows)}, label))
                result["detail"] = {"summary": group["summary"], "bars": bars,
                                    "resolution": "month" if resolution == "month" else "day"}
        if "detail" in result:
            row = result["detail"]["summary"]
            if row["kwh"] and row["status"] in ("complete", "estimated"):
                row["average"] = Decimal(rounded(row["energy"] * 10000 / row["kwh"])) / 10000

    return analysis(finance, scope, start, end, graph, attested_epochs=bindings, with_shares=not focus,
                    with_reference=not focus, enrich=enrich)


def background(finance, scope, now):
    """Lower quartile of positive means from fully covered nights."""
    store = finance.store
    today = day_at(now, store.zone)
    nights, samples, remote_nights = 0, [], 0
    with store.transaction(write=False) as db:
        catalog = catalog_from(db, store.zone)
        for day in days(today-14*ONE_DAY, today):
            report = store.day(day, scope, db=db)
            if not report or report["pending"] or not report["total"]:
                continue
            curve = report.get("curve")
            if curve and curve["origin"] != "file" and curve["curve_quality"] in ("measured", "corrected"):
                detail = store.curve_view(db, catalog, day, scope)
                detailed = detail["detail_retained"]
                points = [(p["start"], p["end"], p["kwh"]) for p in detail["intervals"]]
                night_start = bounds(day, store.zone)[0]
                night_end = bounds(day, store.zone, hour=5)[0]
                night = [(kwh, b-a) for a, b, kwh in points if night_start <= a < b <= night_end]
                if (detailed and night and all(kwh > 0 for kwh, _ in night)
                        and sum(length for _, length in night) == night_end-night_start):
                    remote_nights += 1
                    nights += 1
                    samples.extend((Fraction(kwh)*HOUR/length, length) for kwh, length in night)
                    continue
            if report["total"]["quality"] == "consolidated":
                # The estimate can use an attested local profile, but that
                # profile never becomes a tariff allocation of the remote sum.
                epochs = report["total"].get("reference_epochs") or ()
                reference = max((r for r in report["local"] if r["epoch"] in epochs and
                                 r["role"] in ("power","energy")),
                                default=None, key=lambda r: (r["role"] == "energy", r["epoch"]))
                if reference is None:
                    continue
                report = {**report, "total": reference}
            nightly = [r for r in _half_hours(store, db, catalog, scope, day)
                       if instant(r["at"]).astimezone(store.zone).hour < 5]
            if not nightly or any(r["kwh_status"] not in ("complete", "estimated") or r["kwh"] <= 0
                                  for r in nightly):
                continue
            nights += 1
            samples.extend((Fraction(r["kwh"])*HOUR/r["day_us"], r["day_us"]) for r in nightly)
        if nights < 7:
            return {"watts": None, "nights": nights}
        samples.sort()
        threshold = sum(duration for _, duration in samples)
        accumulated = 0
        for kw, duration in samples:
            accumulated += duration
            if accumulated*4 >= threshold:
                break
        result = {"watts": round(float(kw*1000), 1), "nights": nights, "sample_count": len(samples),
                  "remote_nights": remote_nights, "eur_day": None, "eur_month": None, "eur_year": None}
        if scope == "site_load":
            return result
        daily = []
        for day in days(today-28*ONE_DAY, today):
            slices = catalog.slices(day)
            if not slices or any(rate.price is None for _, _, rate in slices):
                return result
            daily.append(sum((kw * Fraction(rate.price) * (b-a) / HOUR for a,b,rate in slices), Fraction()))
        mean = sum(daily) / len(daily)
        result.update(eur_day=mean, eur_month=mean*calendar.monthrange(today.year, today.month)[1],
                      eur_year=mean*(366 if calendar.isleap(today.year) else 365))
        return result


def calendar_month(finance, scope, start, now, equipment, budget_goal=None):
    end = _month(start, 1)
    if start.day != 1:
        raise ValueError("Expected first day of a month")
    store = finance.store
    today = day_at(now, store.zone)
    with store.transaction(write=False) as db:
        catalog = catalog_from(db, store.zone)
        observed_end = max(start, min(end, today + ONE_DAY))
        observed = _rows(finance, db, catalog, scope, start, observed_end, today, now) if observed_end > start else []
        bars = [chart_row({**row, "kwh_status": consumption_status(row),
                            "outdoor_c": store.temperature(db, day)}, row["day"])
                for day, row in zip(days(start, observed_end), observed)]
        bars += [{"label": str(day), "kwh_status": "future", "status": "future"}
                 for day in days(observed_end, end)]
        closed_end = max(start, min(end, today))
        devices = {}
        if closed_end > start:
            for asset in equipment:
                rows = finance.rows(db, catalog, asset, start, closed_end)
                stat = _summary(finance, db, catalog, asset, rows)
                if stat["kwh_status"] in ("complete", "estimated"):
                    devices[asset] = stat
        ranked = sorted(devices, key=lambda a: (-devices[a]["kwh"], a))[:5]
        summary = _summary(finance, db, catalog, scope, observed, now)
        budget = Fraction(Decimal(budget_goal)) if budget_goal is not None and start <= today < end else None
        return {"start": str(start), "end": str(end), "month_closed": end <= today, "days": bars, "summary": summary,
                "devices": {key: devices[key] for key in ranked}, "device_end": str(closed_end),
                "comparison": _comparison(finance, db, catalog, scope, start, end, today, now, "month"),
                "budget_goal": budget, "budget_actual": summary["total"] if budget is not None else None}


def provenance_month(finance, scope, start, now):
    """Calendar markers only: omit all summaries, weather and comparisons."""
    end = _month(start, 1)
    if start.day != 1:
        raise ValueError("Expected first day of a month")
    store = finance.store
    today = day_at(now, store.zone)
    with store.transaction(write=False) as db:
        catalog = catalog_from(db, store.zone)
        stop = max(start, min(end, today + ONE_DAY))
        observed = _rows(finance, db, catalog, scope, start, stop, today, now) if stop > start else ()
        markers = [{"label": row["day"], "kwh": row["kwh"], "origin": row["origin"], "open": row.get("open", False),
                    "kwh_status": consumption_status(row), "enedis": row.get("enedis") or all_remote([row])}
                   for row in observed]
        return {"days": markers + [{"label": str(day), "kwh": None} for day in days(stop, end)]}


def calendar_detail(finance, scope, day, now, equipment, include_curve=True):
    store = finance.store
    today = day_at(now, store.zone)
    if day > today:
        raise ValueError("Future day")
    with store.transaction(write=False) as db:
        catalog = catalog_from(db, store.zone)
        row = _rows(finance, db, catalog, scope, day, day+ONE_DAY, today, now)[0]
        devices = {asset: _rows(finance, db, catalog, asset, day, day+ONE_DAY, today, now)[0]
                   for asset in equipment}
        if not include_curve:
            return {"row": row, "devices": devices}
        return {"row": row, "devices": devices, "outdoor_c": store.temperature(db, day),
                "bars": _half_hours(store, db, catalog, scope, day, now),
                "curve": store.curve_view(db, catalog, day, scope)}


def _csv_text(value):
    # Prefix text recognised as a formula even after ignored whitespace or
    # control/format characters; the other CSV cells are typed, not free text.
    safe = "".join(c for c in value if c.isprintable())
    return "'" + safe if safe.lstrip().startswith(("=", "+", "-", "@")) else safe


def export_csv(finance, scope, start, end, now, equipment, french):
    """One civil day per observation; no raw identifiers, URLs or files."""
    store = finance.store
    today = day_at(now, store.zone)
    output = StringIO(newline="")
    writer = csv.writer(output, delimiter=";" if french else ",")
    writer.writerow(("date", "scope", "metric", "unit", "value", "status", "origin", "quality",
                      "coverage_us", "day_us", "direct_coverage_us", "statistical_coverage_us", "pending",
                      "power_coverage_us"))

    def value(number, unit):
        if number is None:
            return ""
        text = str(rounded(number)) if unit == "EUR" else format(decimal_energy(Fraction(number)), "f")
        return text.replace(".", ",") if french else text

    with store.transaction(write=False) as db:
        catalog = catalog_from(db, store.zone)
        for asset, label in [(scope, "site"), *equipment.items()]:
            label = _csv_text(label)
            for r in _rows(finance, db, catalog, asset, start, end, today, now):
                label_day = r["day"]
                def write(metric, unit, number, status, quality=r["quality"], origin=r["origin"],
                          coverage=r["coverage_us"]):
                    writer.writerow((label_day, label, metric, unit, value(number, unit), status, origin, quality,
                                      coverage, r["day_us"], r["direct_coverage_us"] if coverage is not None else "",
                                      r["statistical_coverage_us"] if coverage is not None else "", int(r["pending"]),
                                      r["power_coverage_us"] if coverage is not None else ""))

                write("consumption", "kWh", r["kwh"], consumption_status(r))
                write("energy_cost", "EUR", r["energy"], r["energy_status"])
                if r["kwh"] is not None:
                    write("priced_consumption", "kWh", r["priced_kwh"], r["energy_status"])
                    write("unpriced_consumption", "kWh", r["unpriced_kwh"], r["energy_status"])
                if r["index_difference_kwh"] is not None:
                    write("meter_minus_tariff_indexes", "kWh", r["index_difference_kwh"], r["index_status"])
                if asset == scope:
                    write("subscription", "EUR", r["subscription"],
                          "complete" if r["subscription_complete"] else "partial",
                          None, "tariff", None)
                    write("total_cost", "EUR", r["total"], r["status"])
                for cat, kwh in sorted(r["categories_kwh"].items()):
                    write("tariff_energy_" + cat, "kWh", kwh, r["tariff_status"])
                for cat, cost in sorted(r["category_cost"].items()):
                    write("tariff_cost_" + cat, "EUR", cost, r["tariff_status"])
                if asset == scope:
                    differences = store.differences(scope, date.fromisoformat(label_day), db=db)
                    for i, diff in enumerate(differences.values(), 1):
                        write(f"source_difference_{i}", "kWh", Decimal(diff["signed_kwh"]), diff["concordance"],
                              None, None, diff["coverage"])
    return {"csv": output.getvalue(), "filename": f"eleconomy-{start}-{end}.csv"}
