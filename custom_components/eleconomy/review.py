"""Values for HA's localized native review. No storage or timezone conversion."""

from datetime import date
from html import escape
import re

from .engine.model import REGIMES
from .finance_fields import hour_string, money


def _safe(value):
    name = " ".join(value.split())[:160]
    return re.sub(r"([\\`*_{}\[\]()#!|~])", r"\\\1", escape(name))


def _name(hass, entity):
    if not entity:
        return ""
    state = hass.states.get(entity)
    name = state.name if state else entity
    return _safe(name if isinstance(name, str) and name.strip() else entity)


_MONTHS = {
    "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
           "novembre", "décembre"),
    "en": ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"),
}


def _amount(raw, digits, separator, unit, missing):
    if not raw:
        return missing
    whole, _, fraction = money(raw).partition(".")
    return f"{whole.lstrip('0') or '0'}{separator}{fraction.ljust(digits, '0')} {unit}"


def review_values(hass, draft, financial):
    energy = _name(hass, draft.get("energy"))
    power = _name(hass, draft.get("power"))
    if energy and energy == power:
        energy += f" ({_safe(draft['energy'])})"
        power += f" ({_safe(draft['power'])})"
    values = {"equipment": len(draft.get("equipment", ())), "comparisons": len(draft.get("comparisons", ()))}
    effective = financial.get("effective")
    day = date.fromisoformat(effective) if effective else None
    ranges = hour_string(financial.get("hc", []))
    temperature = _name(hass, draft.get("temperature"))
    for language, months in _MONTHS.items():
        fr = language == "fr"
        missing = "Non renseigné" if fr else "Not entered"
        optional = f"{missing} ({'facultatif' if fr else 'optional'})"
        later = "À compléter ultérieurement" if fr else "Can be added later"
        decimal, monthly = (",", "€/mois") if fr else (".", "€/month")
        date_label = missing
        if day:
            month = months[day.month - 1]
            date_label = f"{day.day} {month} {day.year}" if fr else f"{month} {day.day}, {day.year}"
        hours = (ranges.replace(":", " h ").replace("-", " – ").replace(",", " ; ") if fr
                 else ranges.replace("-", "–").replace(",", "; "))
        localized = {"energy": energy or missing, "power": power or missing, "temperature": temperature or optional,
                     "date": date_label, "hours": hours or missing,
                     "subscription": _amount(financial.get("monthly_subscription"), 2, decimal, monthly, optional),
                     "budget": _amount(draft.get("budget"), 2, decimal, monthly, optional)}
        localized.update({f"price_{key}": _amount(financial.get(f"eur_{key}"), 4, decimal, "€/kWh", later)
                          for key in REGIMES[draft["regime"]].categories})
        # HA validates the same plain placeholders in every translation.
        # The alternate locale's values are only referenced in a Markdown comment.
        values.update({f"{key}_{language}": val.replace("-", "&#45;") if "--" in val else val
                       for key, val in localized.items()})
    return values
