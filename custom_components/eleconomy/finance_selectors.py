"""Structured HA fields for advanced finance, preserving the beta.1 persistence format."""

import json

from homeassistant.helpers import selector
from .engine.forecast import PLAN_METADATA, plan_settings, update_payment_plan
from .engine.tariffs import ONE_DAY, date_value

from .finance_fields import (hour_string, money, object_selector as _object, season_selector, seasonal_rows,
                             transition_minute)
from .finance_flow import encode_payment_plan, object_field, payment_plan_field, validate_paid_dates
from .onboarding import choices, entities


PAYMENT_SECTIONS = {
    "schedule_settings": ("monthly", "schedule"),
    "billing_period": ("cycle_mode", "billing_start", "billing_last_day", "preview_annual",
                       "confirm_billing_link", "clear_billing", "next_count"),
    "payment_exceptions": ("payments", "clear_schedule"),
}


def payments_fields():
    text = selector.TextSelector()
    date = selector.DateSelector()
    return {
        "monthly": text, "billing_start": date, "billing_last_day": date,
        "cycle_mode": choices(("none", "automatic", "manual"), "cycle_mode"),
        "next_count": selector.NumberSelector({"min": 0, "max": 24, "mode": "box", "step": 1}),
        "clear_billing": selector.BooleanSelector(),
        "preview_annual": selector.BooleanSelector(),
        "confirm_billing_link": selector.BooleanSelector(),
        "clear_schedule": selector.BooleanSelector(),
        "schedule": _object("instalment_schedule", {
            "first": date, "day": selector.NumberSelector({"min": 1, "max": 31, "mode": "box", "step": 1}),
            "count": selector.NumberSelector({"min": 1, "max": 24, "mode": "box", "step": 1}),
            "amount": text, "balance_date": date,
        }, required=("first", "day", "count", "amount")),
        "payments": _object("payments", {
            "date": date, "status": choices(("paid", "planned", "skipped", "refused", "deferred"), "payment_status"),
            "amount": text, "keep": selector.BooleanSelector(),
        }, multiple=True, label="date", required=("status",)),
    }


def payment_suggestions(settings):
    stored = payment_plan_field(settings.get("finance_plan_form", {}).get("payment_plan"))
    out = {k: v for k, v in stored.items() if k not in ({"start", "end"} | PLAN_METADATA)}
    if "start" in stored:
        out["billing_start"] = stored["start"]
        out.setdefault("cycle_mode", "manual")
    if "end" in stored:
        out["billing_last_day"] = (date_value(stored["end"]) - ONE_DAY).isoformat()
    return out


def payment_changes(user_input, settings, today):
    old_form = settings.get("finance_plan_form", {})
    previous = payment_plan_field(old_form.get("payment_plan"))
    raw = dict(previous)
    if "monthly" in user_input:
        monthly = user_input["monthly"]
        if monthly in (None, ""):
            raw.pop("monthly", None)
        else:
            raw["monthly"] = money(monthly)
    if user_input.get("clear_billing"):
        raw.pop("start", None)
        raw.pop("end", None)
        raw.pop("cycle_mode", None)
    else:
        for form_key, key in (("billing_start", "start"), ("billing_last_day", "end")):
            if value := user_input.get(form_key):
                day = date_value(value)
                raw[key] = (day + ONE_DAY if key == "end" else day).isoformat()
    if "cycle_mode" in user_input:
        mode = user_input["cycle_mode"]
        if not (user_input.get("clear_billing") and mode == "manual"):
            raw["cycle_mode"] = mode
    if "next_count" in user_input:
        count = user_input["next_count"]
        if type(count) not in (int, float) or not float(count).is_integer():
            raise ValueError("Expected whole instalment count")
        if count:
            raw["next_count"] = int(count)
        else:
            raw.pop("next_count", None)
    if user_input.get("clear_schedule"):
        raw.pop("schedule", None)
    elif schedule := user_input.get("schedule"):
        replacement = {**schedule, "amount": money(schedule["amount"])}
        for field in ("day", "count"):
            if not float(schedule[field]).is_integer():
                raise ValueError("Expected whole days and counts")
            replacement[field] = int(schedule[field])
        raw["schedule"] = replacement
    if "payments" in user_input:
        raw["payments"] = []
        for row in user_input["payments"]:
            value = row.get("amount")
            raw["payments"].append({**row, "amount": money(value) if value not in (None, "") else None})
    validate_paid_dates(raw, today)
    raw = update_payment_plan(previous, raw, confirm=user_input.get("confirm_billing_link", False))
    return {
        "finance_plan": plan_settings({**raw, "budget": old_form.get("budget")}),
        "finance_plan_form": {**old_form, "payment_plan": encode_payment_plan(raw)},
    }


def finance_selectors():
    text = selector.TextSelector()
    date = selector.DateSelector()
    boolean = selector.BooleanSelector()
    return {
        "payment_plan": _object("payment_plan", {
            "start": date, "end": date, "monthly": text,
            "payments": _object("payments", {
                "date": date, "status": choices(("paid", "planned", "skipped", "refused", "deferred"), "payment_status"),
                "amount": text, "keep": boolean,
            }, multiple=True, label="date"),
        }),
        "equipment_graph": _object("equipment_graph", {
            "disjoint": boolean,
            "devices": _object("equipment_devices", {
                "entity": entities(), "parent": entities(), "room": text, "category": text, "include": boolean,
            }, multiple=True, label="entity"),
        }),
        "colors": _object("tempo_colors", {
            "date": date, "color": choices(("blue", "white", "red", "withdraw"), "tempo_color"),
        }, multiple=True, label="date"),
        "seasons": season_selector(),
    }


def _index(rows, key, value):
    result = {}
    for row in rows:
        label = row[key]
        if label in result:
            raise ValueError("Duplicate row")
        result[label] = value(row)
    return result


def to_legacy_form(form, settings):
    """Keep the internal command and saved settings, without accepting JSON from users."""
    data = dict(form)
    if "hc" in data:
        data["hc"] = hour_string(data["hc"])
    if "seasons" in data:
        seasons = seasonal_rows(data["seasons"]) if data["seasons"] else {}
        data["seasons"] = json.dumps(seasons) if seasons else ""
        if seasons:
            data["season_uncertain"] = True
    if transition := data.pop("season_transition", None):
        data["season_transition"] = transition_minute(transition)
    if "colors" in data:
        data["colors"] = json.dumps(_index(data["colors"], "date", lambda row:
                                          None if row["color"] == "withdraw" else row["color"]))
    if "equipment_graph" in data:
        graph = data["equipment_graph"]
        devices = _index(graph.get("devices", []), "entity", lambda row:
                         {key: val for key, val in row.items() if key != "entity"})
        old = settings.get("equipment_graph_form")
        raw = {**graph, **({"devices": devices} if "devices" in graph else {})}
        data["equipment_graph"] = old if old and object_field(old) == raw else json.dumps(raw)
    if "payment_plan" in data:
        old = settings.get("finance_plan_form", {}).get("payment_plan")
        previous = payment_plan_field(old)
        raw = dict(data["payment_plan"])
        visible_previous = {k: v for k, v in previous.items() if k not in PLAN_METADATA}
        if old and visible_previous == raw:
            data["payment_plan"] = old
        else:
            if raw.get("monthly") not in (None, "", previous.get("monthly")):
                raw["monthly"] = money(raw["monthly"])
            if "payments" in raw:
                amounts = {row["date"]: row.get("amount") for row in previous.get("payments", [])}
                raw["payments"] = [
                    {**row, "amount": money(row["amount"])}
                    if row.get("amount") not in (None, "", amounts.get(row["date"])) else row
                    for row in raw["payments"]
                ]
            data["payment_plan"] = encode_payment_plan(update_payment_plan(previous, raw))
    return data


def saved_fields(settings):
    suggested = dict(settings.get("finance_plan_form", {}))
    if "payment_plan" in suggested:
        suggested["payment_plan"] = {
            k: v for k, v in payment_plan_field(suggested["payment_plan"]).items() if k not in PLAN_METADATA
        }
    if stored := settings.get("equipment_graph_form"):
        graph = object_field(stored)
        if "devices" in graph:
            graph["devices"] = [{"entity": entity, **detail} for entity, detail in graph["devices"].items()]
        suggested["equipment_graph"] = graph
    return suggested
