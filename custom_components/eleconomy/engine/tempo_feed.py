"""Published Tempo dates; no interpolation and no unannounced colors."""

import csv
from datetime import datetime
from io import StringIO

from .model import HOUR, TEMPO_ZONE, day_at, stamp
from .tariffs import ONE_DAY, date_value

TODAY_URL = "https://jourtempo.fr/api/v1/tempo.json"
HISTORY_URL = "https://jourtempo.fr/api/v1/tempo-historique.csv"
COLORS_FR = {"bleu": "blue", "blanc": "white", "rouge": "red"}


def published(payload, now):
    day = day_at(now, TEMPO_ZONE, 6)
    if not isinstance(payload, dict) or payload.get("api") != "v1":
        raise ValueError("Invalid Tempo version")
    verified = stamp(datetime.fromisoformat(payload["verifie_le"]))
    expiry = stamp(datetime.fromisoformat(payload["perime_apres"]))
    if not verified <= now <= expiry or now-verified > 36*HOUR:
        raise ValueError("Stale Tempo feed")
    calendar = payload["calendrier"]
    if not isinstance(calendar, dict) or len(calendar) > 367:
        raise ValueError("Invalid Tempo calendar")
    before = day.replace(year=day.year-(day.month<9), month=9, day=1)
    result = {}
    for label, color in calendar.items():
        date = date_value(label)
        if not before <= date <= day+ONE_DAY or color not in COLORS_FR:
            raise ValueError("Invalid Tempo date or color")
        result[date] = COLORS_FR[color]
    for key, label in (("aujourdhui", day), ("demain", day+ONE_DAY)):
        item = payload[key]
        if date_value(item["date"]) != label or result.get(label) != COLORS_FR.get(item["code"]):
            raise ValueError("Inconsistent Tempo publication")
        if item["code"] not in (*COLORS_FR, "inconnu"):
            raise ValueError("Unknown Tempo color")
    return result


def historical(text, now):
    cutoff = day_at(now, TEMPO_ZONE, 6)
    rows = csv.DictReader(StringIO(text, newline=""))
    if rows.fieldnames != ["date", "couleur", "saison"]:
        raise ValueError("Invalid Tempo CSV")
    result = {}
    for i, row in enumerate(rows):
        day = date_value(row["date"])
        if i >= 20000 or day in result or row["couleur"] not in COLORS_FR or day > cutoff+ONE_DAY:
            raise ValueError("Invalid Tempo history")
        if day < cutoff:
            result[day] = COLORS_FR[row["couleur"]]
    return result
