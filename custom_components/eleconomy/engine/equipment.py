"""Non-additive equipment views and explicitly disjoint attribution."""

from collections import defaultdict
from fractions import Fraction

from ..nucleus.valuation import residual_fit
from .evidence import catalog_from
from .finance import combine_periods


def graph_settings(raw, equipment, reference):
    """Translate current entity selections to stable, archived equipment scopes."""
    if not isinstance(raw, dict) or raw.keys() - {"devices", "disjoint"}:
        raise ValueError("Invalid equipment analysis")
    devices = raw.get("devices", {})
    confirmed = raw.get("disjoint", False)
    if not isinstance(devices, dict) or type(confirmed) is not bool or devices.keys() - equipment.keys():
        raise ValueError("Unknown equipment")
    result = {}
    for entity, item in devices.items():
        if not isinstance(item, dict) or item.keys() - {"parent", "room", "category", "include"}:
            raise ValueError("Invalid equipment fields")
        parent = item.get("parent")
        if parent is not None and parent not in devices:
            raise ValueError("Parent must be configured")
        include = item.get("include", True)
        if type(include) is not bool:
            raise ValueError("Invalid equipment flag")
        labels = {key: item.get(key, "") for key in ("room", "category")}
        if any(not isinstance(value, str) or len(value) > 80 for value in labels.values()):
            raise ValueError("Invalid equipment label")
        result[equipment[entity]] = {
            **labels, "include": include, "parent": equipment.get(parent),
        }
    for start in result:
        path = {start}
        node = result[start]["parent"]
        while node is not None:
            if node in path:
                raise ValueError("Equipment hierarchy cycle")
            path.add(node)
            node = result[node]["parent"]
    return {"devices": result, "disjoint": confirmed, "reference": reference}


def roots(nodes, graph):
    selected = set(nodes)
    out = []
    for node in sorted(selected):
        parent = graph[node]["parent"]
        while parent is not None and parent not in selected:
            parent = graph[parent]["parent"]
        if parent is None:
            out.append(node)
    return out


def separate_branches(nodes, graph):
    """Only physical roots, not arbitrary siblings, are attested as disjoint."""
    if len(nodes) <= 1:
        return True
    seen = set()
    for node in nodes:
        while graph[node]["parent"] is not None:
            node = graph[node]["parent"]
        if node in seen or not graph[node]["include"]:
            return False
        seen.add(node)
    return True


def _priced_categories(row):
    """Amounts from the common valuation, only when they explain the energy subtotal."""
    amounts = defaultdict(Fraction, row["category_cost"])
    for category, amount in row.get("estimated_category_cost", {}).items():
        amounts[category] += amount
    if (row.get("energy") is None or sum(amounts.values()) != row["energy"]
            or any(qty and category not in amounts for category, qty in row["categories_kwh"].items())):
        return None
    return amounts


def residual(general, equipment):
    out = {"status": "unavailable", "kwh": None, "energy": None, "categories_kwh": {},
           "overlap_kwh": None}
    if general["origin"] == "enedis_simulated":
        return {**out, "status": "independent_official_total"}
    rows = [general, *equipment]
    if not all(r["kwh"] is not None and r["coverage_us"] == r["day_us"] for r in rows):
        return out
    value = general["kwh"] - sum(r["kwh"] for r in equipment)
    if value < 0:
        return {**out, "status": "inconsistent", "overlap_kwh": -value}
    estimated = any((r["quality"] or "").startswith("estimated") for r in rows)
    with_cost = all(r["energy_status"] in ("complete", "estimated")
                    and sum(r["categories_kwh"].values()) == r["kwh"] for r in rows)
    estimated_cost = estimated or any(r["energy_status"] == "estimated" for r in rows)
    proofs = [r.get("_tariff_proofs") for r in rows]
    physical, priced = (residual_fit(proofs[0][0], [p[1:] for p in proofs], with_cost=with_cost)
                        if all(proofs) else (True, None))
    if not physical:
        return {**out, "status": "inconsistent_tariff"}
    out.update(kwh=value, status="estimated_energy_only" if estimated else "energy_only")
    if not with_cost:
        return out
    # A model incompatible with a branch can't price the residue. It also
    # cannot refute the difference between the measured energy quantities.
    conflict = out if estimated_cost else {**out, "status": "inconsistent_tariff", "kwh": None}
    categories = defaultdict(Fraction, {cat: Fraction(qty) for cat, qty in general["categories_kwh"].items()})
    for row in equipment:
        for cat, qty in row["categories_kwh"].items():
            categories[cat] -= Fraction(qty)
    if priced is False or any(qty < 0 for qty in categories.values()):
        return conflict
    if priced is None:
        return out
    cost, *priced_members = map(_priced_categories, rows)
    if cost is None or any(member is None for member in priced_members):
        return out
    for member in priced_members:
        for cat, amount in member.items():
            cost[cat] -= amount
    if any(amount < 0 or (amount and not categories.get(cat)) for cat, amount in cost.items()):
        return conflict
    out.update(status="estimated" if estimated_cost else "complete",
               categories_kwh=dict(categories), energy=sum(cost.values(), Fraction()))
    return out


def shares(general, assets, attested):
    """Return only shares of a single fully covered, attested local whole."""
    def usable(row):
        return (row["kwh"] is not None and row["coverage_us"] == row["day_us"]
                and row["origin"] != "enedis_simulated" and attested(row))

    if not assets or not all(map(usable, general)):
        return {}
    total = sum(r["kwh"] for r in general)
    if not total or any(not all(map(usable, series)) for series in assets.values()):
        return {}
    if any(sum(row["kwh"] for row in peers) > ref["kwh"]
           for ref, peers in zip(general, zip(*assets.values()))):
        return {}
    return {key: 100 * sum(r["kwh"] for r in rows) / total for key, rows in assets.items()}


def analysis(finance, scope, start, end, graph, *, attested_epochs=None, with_shares=False, enrich=None,
             with_reference=True):
    graph_nodes = graph.get("devices", {})
    with finance.store.transaction(write=False) as db:
        catalog = catalog_from(db, finance.store.zone)
        can_attribute = with_reference and graph.get("disjoint") and graph.get("reference") == scope
        main = finance.rows(db, catalog, scope, start, end) if can_attribute else []
        assets = {node: finance.rows(db, catalog, node, start, end) for node in graph_nodes}
        summaries = {node: finance.period_summary(db, catalog, node, series) for node, series in assets.items()}
        result = _attribution(graph, scope, main, assets, summaries, attested_epochs, with_shares)
        if enrich:
            enrich(db, catalog, assets, result)
        return result


def _attribution(graph, scope, main, assets, summaries, attested_epochs, with_shares):
    graph_nodes = graph.get("devices", {})
    eligible = [node for node, row in graph_nodes.items() if row["include"]]
    top = roots(eligible, graph_nodes)
    attestation = bool(top and graph.get("disjoint") and graph.get("reference") == scope)
    disjoint = attestation and separate_branches(top, graph_nodes)
    output = {"devices": summaries,
              "disjoint_roots": top if disjoint else [], "groups": {}, "unidentified": None,
              "attribution_status": ("attested" if disjoint else "unproven_disjoint" if attestation
                                     else "unattested")}

    def attested(row):
        return attested_epochs is None or row["epoch"] in attested_epochs.get(row["scope"], [])
    for field in ("room", "category"):
        groups = defaultdict(list)
        for node in eligible:
            if group := graph_nodes[node][field]:
                groups[group].append(node)
        # A group is a parallel view, never an input to the general total.
        output["groups"][field] = {}
        for label, nodes in groups.items():
            candidate = roots(nodes, graph_nodes)
            proven = attestation and separate_branches(candidate, graph_nodes)
            status = "attested" if proven else "unproven_disjoint" if attestation else "unattested"
            group = {"members": sorted(nodes), "disjoint_members": candidate if proven else [],
                     "status": status, "summary": None}
            if proven:
                if all(period_attested(node, assets[node], summaries[node], attested_epochs) for node in candidate):
                    group["summary"] = combine_periods([summaries[node] for node in candidate])
                else:
                    group["status"] = "unattested_epoch"
            output["groups"][field][label] = group
    if disjoint and main:
        output["unidentified"] = {}
        for index, row in enumerate(main):
            peers = [assets[node][index] for node in top]
            output["unidentified"][row["day"]] = (residual(row, peers)
                if all(map(attested, (row, *peers))) else
                {"status": "unattested_epoch", "kwh": None, "energy": None})
    if with_shares:
        output["shares"] = shares(main, {node: assets[node] for node in top}, attested) if disjoint else {}
    return output


def period_attested(scope, rows, summary, epochs):
    if epochs is None:
        return True
    permitted = epochs.get(scope, ())
    return all(s.epoch in permitted for row in (*rows, *summary.get("trans_civil", ()),
                                               *summary.get("boundary_bridges", ()))
               for s in row["_series"])
