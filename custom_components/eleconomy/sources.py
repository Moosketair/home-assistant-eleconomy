"""Semantic adapter for HA state and registry objects."""

from hashlib import sha256
import json
import re

from homeassistant.helpers import entity_registry as er

from .engine.model import MAX_COMPARISONS, MAX_EQUIPMENT, REGIMES, Reading, Source, kind, measure, stamp

DOMAIN = "eleconomy"


def registry_identity(hass, entity: str) -> str:
    record = er.async_get(hass).async_get(entity)
    if record is None:
        return f"unregistered:{entity}"
    if record.platform == DOMAIN or record.disabled:
        raise ValueError("recursive" if record.platform == DOMAIN else "incompatible")
    return record.id


def recorder_identity_binding(hass, source: Source) -> tuple[str, int, int] | None:
    record = er.async_get(hass).async_get(source.entity)
    if record is None or record.platform == DOMAIN or record.disabled or record.id != source.identity:
        return None
    created, modified = stamp(record.created_at), stamp(record.modified_at)
    if created > 0 and modified > 0:
        return record.id, created, max(created, modified)


def recorder_identity_since(hass, source: Source) -> int | None:
    # Recorder keys history by entity name, not registry UUID. Core cannot
    # distinguish a past entity_id reassignment from a past cosmetic edit.
    binding = recorder_identity_binding(hass, source)
    return binding[2] if binding else None

def state_kind(state):
    if state is None:
        return None
    attrs = state.attributes
    return kind(attrs.get("unit_of_measurement"), attrs.get("device_class"), attrs.get("state_class"))


def reading(state, source: Source, at: int) -> Reading:
    if state is None or state.state in ("unavailable", "unknown"):
        return Reading(at, None)
    if source.kind == "period":
        if state.attributes.get("restored"):
            return Reading(at, None)
        return Reading(at, json.loads(source.semantics).get(state.state))
    if state_kind(state) != source.kind:
        return Reading(at, None)
    if source.kind == "energy" and state.attributes.get("state_class") != source.semantics:
        return Reading(at, None)
    try:
        value = measure(state.state, state.attributes["unit_of_measurement"], source.kind)
    except ValueError:
        return Reading(at, None)
    marker = state.attributes.get("last_reset") if source.kind == "energy" else None
    return Reading(at, value, None if marker is None else str(marker))


def source_config(hass, data: dict) -> list[dict]:
    sources = []
    seen = set()
    scope = data["scope"]
    regime = data["regime"]

    def add(entity, role, allowed, *, source_scope=scope, semantics="", source_regime=regime):
        if entity in seen:
            raise ValueError("duplicate")
        identity = registry_identity(hass, entity)
        state = hass.states.get(entity)
        of_kind = "period" if allowed == ("period",) else state_kind(state)
        if state is None or of_kind not in allowed:
            raise ValueError("incompatible")
        if of_kind == "energy":
            semantics = state.attributes["state_class"]
        source = Source(role, entity, identity, of_kind, source_scope, source_regime, semantics)
        if of_kind != "period" and reading(state, source, 0).value is None and state.state not in (
            "unknown", "unavailable",
        ):
            raise ValueError("incompatible")
        seen.add(entity)
        sources.append(vars(source))

    if not (data.get("energy") or data.get("power")) and data.get("mode") != "enedis":
        raise ValueError("required")
    if data.get("energy"):
        add(data["energy"], "energy", ("energy",), source_regime="base")
    if data.get("power"):
        add(data["power"], "power", ("power",), source_regime="base")
    for role, name in (("comparison", "comparisons"), ("equipment", "equipment")):
        entities = data.get(name, [])
        if len(entities) > (MAX_COMPARISONS if role == "comparison" else MAX_EQUIPMENT):
            raise ValueError("too_many")
        for entity in entities:
            # Archive distinct physical equipment channels instead of summing aliases/parents.
            identity = registry_identity(hass, entity)
            alias = sha256(identity.encode()).hexdigest()[:24]
            add(entity, f"{role}:{alias}", ("energy", "power"),
                source_scope=f"equipment:{alias}" if role == "equipment" else scope, source_regime="base")
    for category in REGIMES[regime].categories:
        if entity := data.get(category):
            add(entity, f"tariff:{category}", ("energy",))
    if data.get("period"):
        try:
            mapping = json.loads(data.get("period_map", ""))
            if (not isinstance(mapping, dict) or not 1 <= len(mapping) <= 64
                    or not all(isinstance(v, str) and v in REGIMES[regime].categories for v in mapping.values())
                    or any(key in ("unknown", "unavailable", "") or len(key) > 255 for key in mapping)):
                raise ValueError
        except ValueError as err:
            raise ValueError("period_map") from err
        add(data["period"], "period", ("period",), semantics=json.dumps(mapping, sort_keys=True))
    if data.get("temperature"):
        add(data["temperature"], "temperature", ("temperature",), source_regime="base")
    return sources


def compatible(hass, entity, allowed):
    try:
        registry_identity(hass, entity)
        state = hass.states.get(entity)
        of_kind = state_kind(state)
        return of_kind in allowed and (state.state in ("unknown", "unavailable") or
                measure(state.state, state.attributes["unit_of_measurement"], of_kind) is not None)
    except ValueError:
        return False


def source_hints(hass, grid, selected):
    """Hints only: same-device channels need explicit confirmation of scope."""
    registry = er.async_get(hass)
    devices = {entry.device_id for entity in selected
               if entity and (entry := registry.async_get(entity)) and entry.device_id}
    peers = (entry.entity_id for entry in registry.entities.values() if entry.device_id in devices)
    return tuple(entity for entity in dict.fromkeys((*grid, *sorted(peers)))
                 if entity not in selected and compatible(hass, entity, ("energy", "power")))[:8]


_TIC_INDEX = re.compile(r"(?:^|[_ -])(EAST|EASF(?:0[1-9]|10))$", re.IGNORECASE | re.ASCII)


def tic_indexes(hass):
    """Names are clues, not authority to assign an index or certify its scope."""
    registry = er.async_get(hass)
    found = {"east": [], "easf": []}
    for state in hass.states.async_all("sensor"):
        entity = state.entity_id
        record = registry.async_get(entity)
        name = record.original_name if record else None
        tag = _TIC_INDEX.search(name or "") or _TIC_INDEX.search(state.object_id)
        if tag and compatible(hass, entity, ("energy",)):
            found["east" if tag[1].upper() == "EAST" else "easf"].append(entity)
    return {key: tuple(sorted(entities)[:8]) for key, entities in found.items()}
