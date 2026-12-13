"""The configured equipment perimeter shared by the UI and native projections."""

from dataclasses import dataclass
from hashlib import sha256


@dataclass(frozen=True)
class Asset:
    key: str
    name: str
    detail: str


def equipment_graph(runtime):
    graph, bindings = runtime.active_equipment_graph()
    existing = graph.get("devices", {})
    # Unclassified equipment can be read individually, never implicitly summed.
    nodes = {
        src.scope: existing.get(src.scope, {
            "include": False, "parent": None, "room": "", "category": "",
        }) for src in runtime.sources.values() if src.role.startswith("equipment:")
    }
    removed = existing.keys() - nodes.keys()
    if removed:
        nodes = {key: {**node, "parent": node["parent"] if node["parent"] in nodes else None}
                 for key, node in nodes.items()}
    return {**graph, "devices": nodes, "disjoint": bool(graph.get("disjoint") and not removed)}, bindings


def assets(runtime):
    """Keep archived scopes out of the picker. Groups are identified by type and label."""
    graph, _ = equipment_graph(runtime)
    output = {}
    for source in runtime.sources.values():
        if source.role.startswith("equipment:"):
            state = runtime.hass.states.get(source.entity)
            name = runtime.equipment_aliases.get(source.scope) or (state.name if state else source.entity)
            output[source.scope] = Asset(source.scope, name, source.scope)
    for node in graph["devices"].values():
        for field in ("room", "category"):
            if node["include"] and node[field]:
                detail = f"{field}:{node[field]}"
                key = "group:" + sha256(detail.encode()).hexdigest()[:32]
                output[key] = Asset(key, node[field], detail)
    return output
