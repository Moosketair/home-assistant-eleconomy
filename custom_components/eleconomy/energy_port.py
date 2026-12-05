"""Optional warm-only preview of Energy's already-loaded in-memory preferences."""

from homeassistant.core import valid_entity_id

from .sources import registry_identity, state_kind


def equipment_preview(hass) -> list[str]:
    # This accessor is deliberately not async_get_manager/energy/get_prefs.
    # Never initialize Energy, register a listener, or touch its backing store.
    from homeassistant.components.energy.data import EnergyManager

    manager = hass.data.get("energy_manager")
    if not isinstance(manager, EnergyManager) or not isinstance(manager.data, dict):
        return []
    items = manager.data.get("device_consumption")
    if not isinstance(items, list) or len(items) > 1024:
        return []
    candidates = []
    for item in items:
        if not isinstance(item, dict):
            return []
        # A child still can be tracked separately, but don't suggest a duplicate hierarchy.
        if item.get("included_in_stat"):
            continue
        for key in ("stat_consumption", "stat_rate"):
            entity = item.get(key)
            if not isinstance(entity, str) or not valid_entity_id(entity):
                continue
            try:
                registry_identity(hass, entity)
            except ValueError:
                continue
            if state_kind(hass.states.get(entity)) in ("energy", "power"):
                candidates.append(entity)
                break
    return list(dict.fromkeys(candidates))[:64]
