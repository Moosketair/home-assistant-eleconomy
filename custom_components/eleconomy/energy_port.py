"""Read-only adapter to the preferences used by Home Assistant's Energy dashboard."""

from dataclasses import dataclass

from homeassistant.components.energy.data import async_get_manager
from homeassistant.core import valid_entity_id

from .sources import compatible


@dataclass(frozen=True)
class EquipmentPreview:
    count: int = 0
    candidates: tuple[tuple[str, str], ...] = ()
    grid: tuple[str, ...] = ()


async def energy_preferences(hass, excluded=()) -> EquipmentPreview:
    if "energy" not in hass.config.components:
        return EquipmentPreview()
    # Same native accessor as energy/get_prefs. Never enable Energy, mutate its
    # data, or invoke its update API. HA itself owns loading/migration.
    data = (await async_get_manager(hass)).data
    if data is None:
        return EquipmentPreview()
    devices = data["device_consumption"]
    grid = tuple(dict.fromkeys(
        entity
        for source in data["energy_sources"] if source["type"] == "grid"
        for entity in (source.get("stat_energy_from"), source.get("stat_rate"))
        if as_entity(entity)
    ))
    # Raw statistic IDs can describe grid meters without usable entity states.
    # Still exclude their entity IDs, the selected main sources and children.
    seen = {*grid, *(entity for entity in excluded if entity)}
    candidates = []
    for item in devices:
        if item.get("included_in_stat"):
            continue
        energy, power = item["stat_consumption"], item.get("stat_rate")
        if energy in seen or power in seen:
            continue
        entity = next((e for e, kind in ((energy, "energy"), (power, "power"))
                       if as_entity(e) and compatible(hass, e, (kind,))), None)
        if entity is not None:
            state = hass.states.get(entity)
            candidates.append((entity, str(item.get("name") or state.name)))
            seen.update(e for e in (energy, power) if e)
    return EquipmentPreview(len(devices), tuple(candidates), grid)


def as_entity(value):
    return isinstance(value, str) and valid_entity_id(value)
