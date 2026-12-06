"""Values for HA's localized native review. No storage or timezone conversion."""

from datetime import date
from decimal import Decimal
from fractions import Fraction
from html import escape
import json
import re

from .engine.model import REGIMES
from .finance_fields import hour_string, money


def _safe(value):
    name = " ".join(value.split())[:160]
    return _escape_text(name)


def _escape_text(value):
    text = escape(re.sub(r"([\\`*_{}\[\]()#!|~])", r"\\\1", value))
    # Keep URLs and email addresses as text, even with GFM autolinking.
    text = re.sub(r"(?i)(https?|ftp):(?=//)", r"\1&#58;", text)
    text = re.sub(r"(?i)\bwww\.", "www&#46;", text)
    return text.replace("@", "&#64;")


def _exact_state(value):
    # Keep ordinary internal spaces readable; show any spaces which the HTML
    # renderer would collapse. JSON also distinguishes literal backslashes,
    # control characters, non-ASCII whitespace, and bidirectional marks.
    special = {i for run in re.finditer(r"^ +| +$| {2,}", value) for i in range(*run.span())}
    encoded = "".join(r"\u0020" if i in special else json.dumps(char, ensure_ascii=True)[1:-1]
                      for i, char in enumerate(value))
    return _escape_text(f'"{encoded}"')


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
    financial = dict(financial)
    if financial.get("subscription_amount"):
        financial[f"{financial.get('subscription_period', 'monthly')}_subscription"] = financial["subscription_amount"]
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
        def display_date(day):
            month = months[day.month - 1]
            return f"{day.day} {month} {day.year}" if fr else f"{month} {day.day}, {day.year}"
        date_label = display_date(day) if day else missing
        hours = (ranges.replace(":", " h ").replace("-", " – ").replace(",", " ; ") if fr
                 else ranges.replace("-", "–").replace(",", "; "))
        localized = {"energy": energy or missing, "power": power or missing, "temperature": temperature or optional,
                      "date": date_label, "hours": hours or missing,
                      "supplier": _safe(financial.get("supplier") or missing),
                      "subscription": _amount(financial.get("monthly_subscription"), 2, decimal, monthly, optional),
                      "annual": _amount(financial.get("annual_subscription"), 2, decimal,
                                        "€/an" if fr else "€/year", optional),
                      "payment": _amount(financial.get("supplier_monthly"), 2, decimal, monthly, optional),
                       "billing": (f"{display_date(date.fromisoformat(financial['cycle_start']))} → "
                                   f"{display_date(date.fromisoformat(financial['cycle_end']))}"
                                   if financial.get("cycle_start") and financial.get("cycle_end") else optional),
                      "comparison_names": "; ".join(_name(hass, e) for e in draft.get("comparisons", ())) or optional,
                      "budget": _amount(draft.get("budget"), 2, decimal, monthly, optional)}
        localized.update({f"price_{key}": _amount(financial.get(f"eur_{key}"), 4, decimal, "€/kWh", later)
                          for key in REGIMES[draft["regime"]].categories})
        # HA validates the same plain placeholders in every translation.
        # The alternate locale's values are only referenced in a Markdown comment.
        values.update({f"{key}_{language}": val.replace("-", "&#45;") if "--" in val else val
                       for key, val in localized.items()})
    return values


def review_summary(draft, financial, values):
    result = {}
    for language in _MONTHS:
        fr = language == "fr"
        def tr(a, b):
            return a if fr else b

        def localized(key):
            return values[f"{key}_{language}"]

        sections = []
        def section(title, rows):
            sections.append("**" + title + "**\n" + "\n".join(f"- {k} : {v}" for k, v in rows))

        mode = draft["mode"]
        rows = [(tr("Mode", "Mode"), {"local": "Local", "enedis": "Enedis",
                                      "hybrid": tr("Hybride", "Hybrid")}[mode]),
                (tr("Périmètre", "Scope"),
                 tr("Consommation du logement", "Household consumption") if draft["scope"] == "site_load"
                  else tr("Électricité achetée au réseau", "Electricity bought from the grid"))]
        if mode != "enedis":
            rows.extend([(tr("Compteur général", "Main meter"), localized("energy")),
                         (tr("Puissance instantanée", "Instantaneous power"), localized("power"))])
        if mode != "local":
            rows.append((tr("Connexion Enedis", "Enedis connection"), values["gateway"]))
        section(tr("Collecte électrique", "Electricity collection"), rows)
        section(tr("Équipements", "Equipment"), [(tr("Sélectionnés", "Selected"), values["equipment"])] +
                ([(tr("Noms", "Names"), values["devices"])] if values["equipment"] else []))
        regime = draft["regime"]
        categories = {
            "base": "Base", "hp": tr("heures pleines", "peak"), "hc": tr("heures creuses", "off-peak"),
        }
        for color, name in (("blue", tr("bleu", "blue")), ("white", tr("blanc", "white")), ("red", tr("rouge", "red"))):
            for period in ("hp", "hc"):
                categories[f"{color}_{period}"] = f"{name}, {categories[period]}"
        section(tr("Contrat d’électricité", "Electricity contract"), [
            (tr("Fournisseur", "Supplier"), localized("supplier")),
            (tr("Régime", "Tariff"), {"base": "Base", "hphc": tr("Heures pleines / heures creuses", "Peak / off-peak"),
                                     "tempo": "Tempo"}[regime]),
            (tr("Date d’application", "Effective date"), localized("date")),
            *[(tr(f"Prix du kWh en {categories[cat]} (TTC)", f"Price per kWh: {categories[cat]} (incl. tax)"),
               localized(f"price_{cat}")) for cat in REGIMES[regime].categories],
        ])
        if regime != "base":
            method = draft.get("offpeak_method") or ("auto" if draft.get("period") else "none")
            if financial.get("skip_calendar"):
                method = "auto" if draft.get("period") else "none"
            rows = [(tr("Méthode", "Method"), {
                "auto": tr("Capteur", "Sensor"), "manual": tr("Horaires", "Schedule"),
                "both": tr("Capteur et horaires", "Sensor and schedule"), "none": tr("Non configurée", "Not configured"),
            }[method])]
            for key, title in (
                ("period_sensor", tr("Capteur de tarif actif", "Active tariff sensor")),
                ("tariff_sources", tr("Index tarifaires", "Tariff meters")),
                ("period_mapping", tr("Correspondances", "Mappings")),
                ("schedule", tr("Horaires des heures creuses (durée nominale)", "Off-peak schedule (nominal duration)")),
            ):
                if values[key] != "—":
                    rows.append((title, values[key]))
            section(tr("Détection tarifaire et horaires", "Tariff detection and schedule"), rows)
        annual = financial.get("annual_subscription") or (
            financial.get("subscription_amount") if financial.get("subscription_period") == "annual" else None)
        rows = [(tr("Abonnement fixe TTC", "Fixed standing charge incl. tax"), localized("annual" if annual else "subscription"))]
        if annual:
            exact = Fraction(money(annual)) / 12
            display = f"{Decimal(exact.numerator) / Decimal(exact.denominator):.2f}"
            rows.append((tr("Équivalent mensuel (arrondi à l’affichage)", "Monthly equivalent (rounded for display)"),
                         f"{display.replace('.', ',') if fr else display} " + tr("€/mois", "€/month")))
        rows.extend([(tr("Mensualité prélevée", "Monthly debit"), localized("payment")),
                     (tr("Cycle (arrêt avant la seconde date)", "Billing cycle (ends before the second date)"), localized("billing"))])
        section(tr("Abonnement et paiements", "Standing charge and payments"), rows)
        section(tr("Personnalisation", "Personal preferences"), [
            (tr("Budget personnel", "Personal budget"), localized("budget")),
            (tr("Température extérieure", "Outdoor temperature"), localized("temperature")),
            (tr("Comparaisons", "Comparison sensors"), localized("comparison_names")),
        ])
        requested = values["history_selected"] != "—"
        section(tr("Récupération historique", "Historical recovery"), [
            (tr("Import Home Assistant", "Home Assistant import"),
             tr("Demandé", "Requested") if requested else tr("Non demandé", "Not requested")),
            *([(tr("Période demandée (dernier jour inclus)", "Requested period (last day included)"), values["history_selected"])]
              if requested else []),
            (tr("Sources détectées (dernière statistique)", "Detected sources (latest statistic)"), values["history_available"]),
            (tr("Limite", "Limit"), tr("Première mesure et continuité non établies.",
                                       "First measurement and continuity not established.")),
        ])
        # Also safe inside the alternate language's HTML comment.
        result[f"summary_{language}"] = "\n\n".join(sections).replace("--", "&#45;&#45;")
    return result
