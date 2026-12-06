"""Structured HA fields for advanced finance, preserving the beta.1 persistence format."""

import json

from homeassistant.helpers import selector

from .finance_fields import (hour_string, money, object_selector as _object, season_selector, seasonal_rows,
                             transition_minute)
from .finance_flow import object_field
from .onboarding import choices, entities


def finance_selectors():
    text = selector.TextSelector()
    date = selector.DateSelector()
    boolean = selector.BooleanSelector()
    return {
        "payment_plan": _object("payment_plan", {
            "start": date, "end": date, "monthly": text,
            "payments": _object("payments", {
                "date": date, "status": choices(("paid", "planned"), "payment_status"),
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
        previous = object_field(old)
        raw = dict(data["payment_plan"])
        if old and previous == raw:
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
            data["payment_plan"] = json.dumps(raw)
    return data


def saved_fields(settings):
    suggested = dict(settings.get("finance_plan_form", {}))
    if "payment_plan" in suggested:
        suggested["payment_plan"] = object_field(suggested["payment_plan"])
    if stored := settings.get("equipment_graph_form"):
        graph = object_field(stored)
        if "devices" in graph:
            graph["devices"] = [{"entity": entity, **detail} for entity, detail in graph["devices"].items()]
        suggested["equipment_graph"] = graph
    return suggested
