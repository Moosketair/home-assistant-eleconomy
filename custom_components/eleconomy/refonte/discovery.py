"""Suggest meter, prices and devices. Only an administrator can confirm them."""

from decimal import Decimal
import re
import unicodedata

from .tariff import Contract, amount


def words(value):
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub("[^a-z0-9]+", " ", ascii_value.lower()).strip()


def compatible(state):
    attrs = state.attributes
    unit = attrs.get("unit_of_measurement")
    device = attrs.get("device_class")
    kind = attrs.get("state_class")
    if device in (None, "energy") and unit in ("Wh", "kWh") and kind in ("total_increasing", "total"):
        return "energy"
    if device in (None, "power") and unit in ("W", "kW") and kind in (None, "measurement"):
        return "power"
    return None


def price_hint(state):
    tag = words(state.entity_id.split(".", 1)[-1])
    label = words(state.name)
    unit = state.attributes.get("unit_of_measurement")
    if unit in ("€/kWh", "EUR/kWh"):
        if tag in ("hp", "prix hp", "tarif hp", "prix kwh hp") or label in ("prix heures pleines", "tarif heures pleines"):
            return "hp"
        if tag in ("hc", "prix hc", "tarif hc", "prix kwh hc") or label in ("prix heures creuses", "tarif heures creuses"):
            return "hc"
        if tag in ("prix base", "tarif base", "prix kwh base"):
            return "base"
    if (tag in ("abonnement electricite", "abonnement mensuel electricite", "abonnement edf")
            and unit in (None, "€", "€/mois", "EUR", "EUR/month")):
        return "monthly"
    return None


def discover(states, preferences, identity):
    grid = {s.get("stat_energy_from") for s in preferences.get("energy_sources", []) if s["type"] == "grid"}
    meters = {"energy": [], "power": []}
    suggestions = {}
    alternatives = {}
    all_states = {s.entity_id: s for s in states}
    for key, state in all_states.items():
        if not key.startswith(("sensor.", "input_number.", "number.")) or key.startswith("sensor.eleconomy"):
            continue
        if hint := price_hint(state):
            try:
                value = amount(state.state, 10000 if hint == "monthly" else 10)
            except ValueError:
                continue
            if value > 0:
                alternatives.setdefault(hint, []).append(dict(
                    value=str(Decimal(value)/1_000_000), id=key,
                    unit=state.attributes.get("unit_of_measurement")))
        kind = compatible(state)
        if not kind or not key.startswith("sensor."):
            continue
        uid = identity(key)
        if not uid:
            continue
        tags = words(f"{key} {state.name}").split()
        linky = ("linky" in tags and "east" in tags and kind == "energy"
                 and not {"injection", "production", "export"}.intersection(tags))
        meters[kind].append(dict(id=key, name=state.name, unit=state.attributes["unit_of_measurement"],
                                grid=key in grid, linky=linky, identity=uid))
    for items in meters.values():
        items.sort(key=lambda i: (not i["grid"], not i["linky"], i["name"].casefold()))
    for field, variants in alternatives.items():
        if len(variants) == 1:
            suggestions[field] = variants[0]
    primary = [row for row in meters["energy"] if row["grid"]]
    if not primary:
        primary = [row for row in meters["energy"] if row["linky"]]
    devices, seen = [], set(grid)
    for device in preferences.get("device_consumption", []):
        key = device.get("stat_consumption")
        if not key or key in seen:
            continue
        state = all_states.get(key)
        name = device.get("name") or (state.name if state else key)
        devices.append(dict(id=key, name=name, unit=state.attributes.get("unit_of_measurement", "") if state else "",
                            parent=device.get("included_in_stat")))
        seen.add(key)
    return dict(**meters, suggested=primary[0]["id"] if len(primary) == 1 else "",
                prices=suggestions, devices=devices)


def validated(form, catalog, current):
    if not isinstance(form, dict) or form.get("confirmed") is not True:
        raise ValueError("confirmation")
    previous_day = (current or {}).get("cycle_day", 1)
    cycle_day = form.get("cycle_day", previous_day)
    if type(cycle_day) is not int or not 1 <= cycle_day <= 31:
        raise ValueError("cycle_day")
    if not isinstance(form.get("contracts"), list) or not 1 <= len(form["contracts"]) <= 64:
        raise ValueError("contracts")
    rates = []
    for raw in form["contracts"]:
        Contract.parse(raw)
        rates.append({k: raw[k] for k in ("effective", "hp", "hc", "monthly", "confirmed", "mode", "slots")
                      if k in raw and not (k == "hc" and raw["mode"] == "base")})
    rates.sort(key=lambda rate: rate["effective"])
    power = form.get("power") or ""
    # A billing-day edit must not adopt a transient device catalog or restart
    # local history, even if a configured sensor is momentarily unavailable.
    if (current and cycle_day != previous_day and form.get("switch_confirmed") is not True
            and form.get("energy") == current["energy"]
            and power == current["power"]
            and list(map(Contract.parse, rates)) == list(map(Contract.parse, current["contracts"]))):
        return dict(current, cycle_day=cycle_day)
    energy = next((e for e in catalog["energy"] if e["id"] == form.get("energy")), None)
    if not energy or (power and power not in {p["id"] for p in catalog["power"]}):
        raise ValueError("meter")
    site = energy["identity"]
    if current and current["site"] != site and not form.get("switch_confirmed") is True:
        raise ValueError("switch")
    return dict(energy=energy["id"], unit=energy["unit"], name=energy["name"], site=site, power=power,
                devices=[d for d in catalog["devices"] if d["id"] != energy["id"]],
                contracts=rates, cycle_day=cycle_day)


async def catalog_from_ha(hass):
    from homeassistant.components.energy.data import async_get_manager
    from homeassistant.helpers import entity_registry as er

    prefs = (await async_get_manager(hass)).data if "energy" in hass.config.components else None
    registry = er.async_get(hass)

    def identity(key):
        entry = registry.async_get(key)
        if not entry:
            return key
        return None if entry.platform == "eleconomy" or entry.disabled else entry.id

    return discover(hass.states.async_all(), prefs or {}, identity)
