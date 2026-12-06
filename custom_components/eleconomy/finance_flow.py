"""HA adapters for the regime-specific financial form."""

import json

from .engine.equipment import graph_settings
from .engine.forecast import plan_settings
from .engine.model import HOUR, REGIMES, day_at, stamp
from .engine.tariffs import COLORS, Contract, amount, date_value, effective_at
from .finance_fields import money
from .sources import registry_identity


def object_field(value, *, limit=24_000):
    if not value:
        return {}
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("Invalid input length")

    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate key")
        return result

    result = json.loads(value, object_pairs_hook=unique)
    if not isinstance(result, dict):
        raise ValueError("Expected object")
    return result


def payment_plan_field(value):
    # Up to 366 validated rows of dates, status and a bounded decimal string.
    # Accept earlier schedules already saved beyond the generic object limit.
    return object_field(value, limit=64_000)


def encode_payment_plan(plan):
    encoded = json.dumps(plan, separators=(",", ":"))
    payment_plan_field(encoded)  # every accepted write must be readable later
    return encoded


def saved_payment_plan(settings):
    """Treat the saved editable plan as authoritative when it exists."""
    form = settings.get("finance_plan_form", {})
    if "payment_plan" not in form:
        return settings.get("finance_plan", {})
    return plan_settings({**payment_plan_field(form["payment_plan"]), "budget": form.get("budget")})


def validate_paid_dates(plan, today):
    """A date arriving later does not turn a future declaration into a receipt."""
    for row in plan.get("payments", []):
        if row["status"] == "paid" and date_value(row["date"]) > today:
            raise ValueError("Future instalment cannot be marked paid")


def finance_input(hass, zone, now, form, selected, sources, ident, *, preserved_end=None):
    # Native forms can resubmit the suggested budget during a tariff-only
    # save. Do not reinterpret or rewrite an unchanged beta.1 value.
    saved_budget = selected.get("finance_plan_form", {}).get("budget")
    form = dict(form)
    for key, value in form.items():
        if value in (None, "") or (key == "budget" and value == saved_budget):
            continue
        if key.startswith("eur_") or key in ("monthly_subscription", "annual_subscription", "budget"):
            form[key] = money(value)
    regime, scope = selected["regime"], selected["scope"]
    command = {"id": ident}
    effective = form.get("effective")
    if effective:
        if not form.get("confirm_ttc"):
            raise ValueError("TTC and effective date confirmation required")
        if not form.get("supplier"):
            raise ValueError("Supplier required")
        at = effective_at(effective, zone)
        prices, origins = {}, {}
        excluded = {source["entity"] for source in sources}
        for cat in REGIMES[regime].categories:
            manual, entity = form.get("eur_" + cat), form.get("price_" + cat)
            if entity:
                # This is an explicit snapshot of an effective barème, not a
                # live energy-price history inferred from a current sensor.
                if manual not in (None, "") or entity in excluded or day_at(at, zone) != day_at(now, zone) or at > now:
                    raise ValueError("Incompatible price source/effective date")
                identity = registry_identity(hass, entity)
                state = hass.states.get(entity)
                observed = stamp(state.last_reported) if state else None
                if (state is None or state.attributes.get("unit_of_measurement") not in ("EUR/kWh", "€/kWh")
                        or not 0 <= now - observed <= HOUR // 4):
                    raise ValueError("Invalid or stale price unit/state")
                prices[cat] = str(amount(state.state, 10_000))
                origins[cat] = {"kind": "ha_snapshot", "entity": entity,
                                "identity": identity, "observed": observed}
            else:
                prices[cat] = str(amount(manual, 10_000)) if manual not in (None, "") else None
        if not any(price is not None for price in prices.values()) and not form.get("allow_unknown"):
            raise ValueError("No price supplied")
        if any(price is None for price in prices.values()) and not form.get("allow_unknown"):
            raise ValueError("Incomplete price grid")
        monthly = form.get("monthly_subscription")
        annual = form.get("annual_subscription")
        if monthly in (None, "") and annual in (None, "") and not form.get("allow_unknown"):
            raise ValueError("Monthly subscription not supplied")
        payload = {
            "supplier": form["supplier"], "offer": form.get("offer", ""),
            "monthly": str(amount(monthly)) if monthly not in (None, "") else None,
            "prices": prices, "price_origins": origins,
            "end": effective_at(form["contract_end"], zone) if form.get("contract_end") else preserved_end,
        }
        if annual not in (None, ""):
            payload["annual"] = str(amount(annual, 12_000_000))
        if regime == "hphc":
            payload.update(hc=form.get("hc"), seasons=object_field(form.get("seasons")))
            if "season_transition" in form:
                payload["season_transition"] = form["season_transition"]
            if form.get("season_uncertain"):
                payload["season_uncertain"] = True
        contract = Contract.parse(at, 1, regime, payload)
        if regime == "hphc" and not (contract.hc or contract.seasons
                                    or any(s["regime"] == regime and (
                                        s["role"] == "period" or s["role"].startswith("tariff:")) for s in sources)
                                    or form.get("allow_unknown")):
            raise ValueError("Missing off-peak schedule or source")
        command["contract"] = {"effective": at, "regime": regime, "payload": payload,
                               "correct": form.get("correct_contract", False)}
    elif any(value for k, value in form.items() if k not in (
            "colors", "correct_colors", "payment_plan", "equipment_graph", "confirm_graph", "budget",
    )):
        raise ValueError("Missing effective date")
    colors = object_field(form.get("colors"))
    if len(colors) > 366:
        raise ValueError("Too many colors")
    for label, color in colors.items():
        date_value(label)
        if color is not None and color not in COLORS:
            raise ValueError("Invalid Tempo color")
    command.update(colors=colors, correct_colors=form.get("correct_colors", False))
    editable = {}
    if "payment_plan" in form or "budget" in form:
        fields = {**selected.get("finance_plan_form", {}),
                  **{key: form[key] for key in ("payment_plan", "budget") if key in form}}
        plan = payment_plan_field(fields.get("payment_plan"))
        if "payment_plan" in form and fields["payment_plan"] != selected.get("finance_plan_form", {}).get("payment_plan"):
            validate_paid_dates(plan, day_at(now, zone))
        if "budget" in fields:
            plan["budget"] = fields["budget"]
        editable["finance_plan"] = plan_settings(plan)
        editable["finance_plan_form"] = fields
    if "equipment_graph" in form and (form.get("confirm_graph")
                                      or form["equipment_graph"] != selected.get("equipment_graph_form")):
        equipment = {src["entity"]: src["scope"] for src in sources if src["role"].startswith("equipment:")}
        graph = graph_settings(
            object_field(form["equipment_graph"]), equipment, scope,
        )
        if graph["disjoint"]:
            if not form.get("confirm_graph"):
                raise ValueError("Confirm disjoint physical equipment and current sources")
            graph["attestation"] = ident
            graph["source_terms"] = graph_source_terms(graph, sources, selected["incarnations"])
        editable["equipment_graph"] = graph
        editable["equipment_graph_form"] = form["equipment_graph"]
    if effective or colors:
        editable["finance_command"] = command
    return editable


def graph_source_terms(graph, sources, proofs):
    return {src["role"]: [src["entity"], src["identity"], src["kind"],
                          src["scope"], src["semantics"], proofs.get(src["role"])]
            for src in sources
            if src["scope"] in graph["devices"] or
            (src["scope"] == graph["reference"] and src["role"] in ("energy", "power"))}
