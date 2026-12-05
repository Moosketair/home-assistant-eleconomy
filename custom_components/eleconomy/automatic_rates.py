"""Opt-in single-source, atomic tariff publications from Home Assistant."""

from .engine.model import HOUR, REGIMES, stamp
from .engine.tariffs import amount, effective_at
from .sources import registry_identity


def publication(state, config, zone, now):
    """Return a complete dated price vector, never a mix of entity snapshots."""
    if state is None or state.state in ("unknown", "unavailable") or not 0 <= now-stamp(state.last_reported) <= HOUR//4:
        raise ValueError("No fresh price publication")
    raw = state.attributes.get("eleconomy_tariff")
    if not isinstance(raw, dict) or raw.keys() != {
        "version", "supplier", "regime", "currency", "energy_unit", "tax_included",
        "effective", "valid_until", "prices", "monthly_eur",
    } or (raw["version"], raw["currency"], raw["energy_unit"], raw["tax_included"]) != (1, "EUR", "kWh", True):
        raise ValueError("Unsupported price publication")
    regime = config["regime"]
    if raw["regime"] != regime or not isinstance(raw["prices"], dict) or set(raw["prices"]) != set(REGIMES[regime].categories):
        raise ValueError("Incomplete price publication")
    at, end = (effective_at(raw[k], zone) for k in ("effective", "valid_until"))
    if not now <= at < end or end-at > 366*24*HOUR:
        raise ValueError("Past, expired or unbounded price publication")
    prices = {cat: amount(value) for cat, value in raw["prices"].items()}
    monthly = amount(raw["monthly_eur"])
    if max(prices.values()) > 10 or monthly > 10000:
        raise ValueError("Implausible residential prices")
    return at, end, raw["supplier"], regime, prices, monthly


def read_publication(hass, config, zone, now):
    entity = config["entity"]
    if config["identity"] != registry_identity(hass, entity):
        raise ValueError("Tariff entity has changed")
    return publication(hass.states.get(entity), config, zone, now)
