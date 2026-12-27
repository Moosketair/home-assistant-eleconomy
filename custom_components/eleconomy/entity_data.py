"""Scalar projections of the same evidence used by the private interface."""

from dataclasses import dataclass

from .engine.equipment import roots, separate_branches
from .engine.evidence import catalog_from
from .engine.finance import rounded, summarize
from .engine.model import day_at, instant
from .engine.tariffs import ONE_DAY
from .ui_api import _context, _live, _live_power, _safe_source
from .ui_data import _consumption_summary, _summary, dashboard
from .ui_equipment import assets, equipment_graph


@dataclass(frozen=True)
class Metric:
    key: str
    category: str
    lane: str
    unit: str | None = None
    period: str | None = None

    @property
    def financial(self):
        return self.unit in ("€", "€/h", "€/kWh") or self.category == "tariff"


PERIODS = ("today", "yesterday", "month", "year")
CATALOG = (
    *(Metric(f"kwh_{p}", "consumption", "period", "kWh", p) for p in PERIODS),
    *(Metric(f"cost_{p}", "expenses", "period", "€", p) for p in PERIODS),
    Metric("forecast_month", "expenses", "forecast", "€"),
    Metric("hourly_cost", "tariff", "live", "€/h"),
    Metric("current_tariff", "tariff", "live"),
    Metric("current_price", "tariff", "live", "€/kWh"),
    Metric("next_tariff", "tariff", "live"),
    Metric("settlement", "budget", "forecast", "€"),
    Metric("recommended_payment", "budget", "forecast", "€"),
    Metric("active_power", "consumption", "live", "W"),
    Metric("next_price", "tariff", "live", "€/kWh"),
    Metric("cycle_cost", "budget", "forecast", "€"),
    Metric("current_payment", "budget", "forecast", "€"),
    Metric("budget_remaining", "budget", "forecast", "€"),
    Metric("import_status", "reliability", "import"),
    Metric("import_progress", "reliability", "import", "%"),
    Metric("unavailable_sources", "reliability", "sources"),
)
ASSET_METRICS = tuple(
    Metric(f"asset_{kind}_{p}", "equipment", "period", unit, p)
    for kind, unit in (("kwh", "kWh"), ("cost", "€"))
    for p in ("today", "month", "year")
)


def catalogue(runtime, choices=None):
    records = {metric.key: (metric, None) for metric in CATALOG}
    for asset in (assets(runtime) if choices is None else choices).values():
        records.update({f"{asset.key}/{m.key}": (m, asset) for m in ASSET_METRICS})
    return records


def dependency(runtime, request):
    """Scalar requests sharing an executor lane need not share an index."""
    _, asset = request
    if asset is None:
        return runtime.scope
    return asset.detail if asset.detail.startswith("equipment:") else None


@dataclass(frozen=True)
class Value:
    value: object = None
    quality: str = "unknown"
    start: str | None = None
    end: str | None = None
    evidence: str | None = None

    @property
    def attributes(self):
        return {key: value for key, value in {
            "quality": self.quality, "period_start": self.start, "period_end_exclusive": self.end,
            "evidence": self.evidence,
        }.items() if value is not None}


def _value(value, quality, span=(None, None), evidence=None):
    return Value(value, (quality or "unknown") if value is None else quality or "complete",
                 *(str(x) if x is not None else None for x in span), evidence)


def _ranges(today):
    month = today.replace(day=1)
    return {
        "today": (today, today + ONE_DAY),
        "yesterday": (today - ONE_DAY, today),
        "month": (month, (month.replace(day=28) + 4 * ONE_DAY).replace(day=1)),
        "year": (today.replace(month=1, day=1), today.replace(month=1, day=1, year=today.year + 1)),
    }


def _period_values(runtime, now, requests, graph_info):
    today = day_at(now, runtime.store.zone)
    ranges = _ranges(today)
    graph, bindings = graph_info
    nodes = graph["devices"]
    needed = {}
    requests_by_key = {}
    for key, (metric, asset) in requests.items():
        start, end = ranges[metric.period]
        detail = asset.detail if asset else runtime.scope
        field, _, name = detail.partition(":")
        scopes = [detail]
        if field in ("room", "category"):
            scopes = roots([node for node, row in nodes.items() if row["include"] and row[field] == name], nodes)
            if (not graph["disjoint"] or graph.get("reference") != runtime.scope
                    or not separate_branches(scopes, nodes)):
                scopes = []
        requests_by_key[key] = metric, scopes, start, end, field in ("room", "category")
        for scope in scopes:
            needed[scope] = min(start, needed.get(scope, start))
    with runtime.store.transaction(write=False) as db:
        catalog = catalog_from(db, runtime.store.zone)
        rows = {}
        for scope, start in needed.items():
            rows[scope] = runtime.finance.rows(db, catalog, scope, start, today) if start < today else []
            rows[scope].append(runtime.finance.day_row(db, catalog, scope, today, open_at=now))
        values = {}
        summaries = {}
        for key, (metric, scopes, start, end, group) in requests_by_key.items():
            summary_key = tuple(scopes), start, end, group
            if summary_key not in summaries:
                data = [row for scope in scopes for row in rows[scope][
                    (start - needed[scope]).days:(end - needed[scope]).days]]
                if group:
                    summary = {} if not data or not all(
                        row["epoch"] in bindings.get(row["scope"], ()) for row in data
                    ) else {**summarize(data), **_consumption_summary(data)}
                else:
                    summary = _summary(runtime.finance, db, catalog, scopes[0], data, now)
                summaries[summary_key] = summary
            summary = summaries[summary_key]
            asset = requests[key][1]
            field, status = (("kwh", "kwh_status") if metric.unit == "kWh" else
                             ("energy", "energy_status") if asset else ("total", "status"))
            quality = summary.get(status, summary.get("status", "unavailable"))
            if summary.get("pending") or summary.get("pending_days"):
                quality = "pending"
            estimates = (metric.unit == "€" and summary.get("estimated_energy") is not None
                         or any(item.startswith("estimated") for item in summary.get("qualities", ())))
            values[key] = _value(summary.get(field), quality, (start, end), "estimated" if estimates else None)
        return values


def _forecast_values(runtime, now, plan):
    d = dashboard(runtime.finance, runtime.scope, day_at(now, runtime.store.zone), plan, now)
    month, cycle, annual, settlement = d["month"], d["billing"] or {}, d["annual"], d["settlement"]
    month_span = month["start"], month["end_exclusive"]
    cycle_span = cycle.get("start"), cycle.get("end_exclusive")
    return {
        "forecast_month": _value(month["total"], "estimated" if month["total"] is not None else month["status"], month_span),
        "cycle_cost": _value(cycle.get("total"), "estimated" if cycle.get("total") is not None else cycle.get("status"), cycle_span),
        "settlement": _value(rounded(settlement["settlement"]) if settlement["settlement"] is not None else None,
                             "estimated" if settlement["settlement"] is not None
                             else settlement["status"], cycle_span, settlement["status"]
                             if settlement["settlement"] is not None else None),
        "recommended_payment": _value(annual["recommended"], "estimated" if annual["recommended"] is not None
                                      else "unknown", (annual["start"], annual["end"])),
        "current_payment": _value(annual["current"], "configured" if annual["current"] is not None else "unknown"),
        "budget_remaining": _value(d["budget"]["remaining"], d["observed"]["month"]["status"], month_span,
                                   "estimated" if d["observed"]["month"].get("estimated_energy") is not None else None),
    }


async def read_values(runtime, lane, requests):
    now = runtime.now()
    execute = runtime.hass.async_add_executor_job
    boundary = None
    if lane == "live":
        source = next((s for s in runtime.sources.values() if s.role == "power"), None)
        power = _live_power(runtime, source, now)
        if requests.keys() - {"active_power"}:
            period = runtime.active_period_status(now)
            watts = power["value"] if power and runtime.scope != "site_load" else None
            tariff = await execute(_live, runtime, now, watts, period)
            if source and not _safe_source(runtime, source):
                power = None
                tariff["eur_per_hour"] = None
            origin = tariff["category_origin"]
            status = "conflict" if tariff["category_conflict"] else "complete" if origin else "unknown"
            evidence = origin or period["period_status"]
            when = tariff["next_at"]
            boundary = when
            values = {
                "current_tariff": _value(tariff["category"], status, evidence=evidence),
                "current_price": _value(tariff["price_eur_per_kwh"], status if tariff["price_eur_per_kwh"] is not None
                                        else "unknown", evidence=evidence),
                "hourly_cost": _value(tariff["eur_per_hour"], status if tariff["eur_per_hour"] is not None else
                                      "unavailable" if not power and source else "unknown", evidence=evidence),
                "next_tariff": _value(instant(when) if when is not None else None, "scheduled" if when else "unknown"),
                "next_price": _value(tariff.get("next_price"), "scheduled" if tariff.get("next_price") is not None else "unknown"),
            }
        else:
            values = {}
        if power:
            expiry = power["observed_at"] + runtime.store.policy.power_gap + 1
            boundary = min(boundary, expiry) if boundary is not None else expiry
        values["active_power"] = _value(power["value"] if power else None,
                                       "measured" if power else "unavailable" if source else "unknown")
    elif lane == "period":
        graph = equipment_graph(runtime)
        values = await execute(_period_values, runtime, now, requests, graph)
        if graph != equipment_graph(runtime):
            values = {}
    elif lane == "forecast":
        plan = runtime.finance_plan
        values = await execute(_forecast_values, runtime, now, plan)
        if plan is not runtime.finance_plan:
            values = {}
    elif lane == "import":
        job = (runtime.configured_history_request or {}).get("id")
        rows = await execute(runtime.store.import_statuses, job)
        # A single active job can be identified without averaging unrelated cursors.
        active = [r for r in rows if r["status"] in ("active", "interrupted")]
        selected = active if active else rows
        row = selected[0] if len(selected) == 1 else None
        values = {
            "import_status": _value(row["status"] if row else "multiple" if selected else None,
                                    "complete" if selected else "unknown", evidence=row["kind"] if row else None),
            "import_progress": _value(row["percent"] if row else None,
                                      "complete" if row and row["percent"] is not None else "unknown",
                                      evidence=row["kind"] if row else None),
        }
    else:
        sources = _context(runtime, now)["sources"]
        values = {"unavailable_sources": _value(
            sum(row["status"] != "available" for row in sources) if sources else None,
            "complete" if sources else "unknown")}
    return {key: values.get(key, Value()) for key in requests}, boundary
