"""Allow-listed technical information; never use ITC as a commercial tariff."""

import re
from datetime import datetime

from .curves import WIRE_CLOCK, local_stamp, quantity
from .model import TEMPO_ZONE, bounds, instant

SEASONLESS = re.compile(r"HC\s*\(([^()]{1,120})\)", re.I)
CLOCK_RANGE = re.compile(r"([01]?[0-9]|2[0-3])[Hh:]([0-5][0-9])\s*-\s*"
                         r"([01]?[0-9]|2[0-3])[Hh:]([0-5][0-9])")
CODE = re.compile(r"[A-Za-z0-9_.-]{1,32}")


def parse_contract(payload, meter):
    rows = payload["situation_contrat"]
    if isinstance(rows, dict):
        rows = [rows]
    consumer, = [r for r in rows if r.get("contract_type") == "Contrat GRD-F"
                 and r.get("segment") == "C5"]
    if consumer["usage_point_id"] != meter:
        raise ValueError("Invalid contract identity")
    tariff = consumer.get("distribution_tariff")
    structure = None
    if isinstance(tariff, str) and len(tariff) <= 180:
        normalized = " ".join(tariff.lower().split())
        if "heures pleines heures creuses" in normalized:
            structure = "two_season_hphc" if "deux saisons" in normalized else "hphc_distribution"
    raw_start = consumer.get("contract_start")
    started = None
    if isinstance(raw_start, str) and (
        re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw_start) or WIRE_CLOCK.fullmatch(raw_start)
    ):
        try:
            local = instant(local_stamp(datetime.fromisoformat(raw_start))).astimezone(TEMPO_ZONE)
            if not (local.hour or local.minute or local.second):
                started = str(local.date())
        except (ValueError, OverflowError):
            pass
    # The activation date is not a date of entry into force of a relay schedule.
    raw = (((payload.get("comptage") or {}).get("relais") or {}).get("plageHeuresCreuses"))
    ranges = []
    if isinstance(raw, str) and (match := SEASONLESS.fullmatch(raw.strip())):
        for token in match[1].split(";"):
            span = CLOCK_RANGE.fullmatch(token.strip())
            if not span or span[1].zfill(2)+span[2] == span[3].zfill(2)+span[4]:
                ranges = []
                break
            ranges.append(f"{span[1].zfill(2)}:{span[2]}-{span[3].zfill(2)}:{span[4]}")
    return {"segment": "C5", "hc": sorted(set(ranges)), "effective": None,
            "distribution": structure, "contract_started": started,
            "calendar": "confirm" if ranges else "unavailable"}


def parse_indexes(payload, meter, start, end):
    if (payload["idPrm"] != meter or payload["grandeur"] != []
            or payload["periode"] != {"dateDebut": str(start), "dateFin": str(end)}):
        raise ValueError("Invalid index identity")
    left = bounds(start, TEMPO_ZONE)[0]
    right = bounds(end, TEMPO_ZONE)[0]
    result = set()

    def values(kind, calendar, record, stage, context, reading):
        dial = record["codeCadran"]
        if not isinstance(dial, str) or not CODE.fullmatch(dial):
            raise ValueError("Unsupported index dial")
        for v in record["valeur"]:
            clock = v["d"]
            if not WIRE_CLOCK.fullmatch(clock):
                raise ValueError("Unsupported index timestamp")
            at = local_stamp(datetime.fromisoformat(clock))
            if not left <= at < right or type(v["v"]) is not int:
                raise ValueError("Invalid index point")
            credibility = v.get("iv")
            if credibility is not None and (type(credibility) is not int or not 0 <= credibility <= 999):
                raise ValueError("Invalid index quality")
            result.add((at, kind, calendar, dial, str(quantity(v["v"])/1000),
                        stage, context, reading, credibility if credibility is not None else -1))
            if len(result) > 1024:
                raise ValueError("Too many index readings")

    for ctx in payload.get("contexte", []):
        stage, context, reading = (ctx.get(k) for k in ("etapeMetier", "contexteReleve", "typeReleve"))
        if (stage not in ("BEST", "BRUT") or context not in ("COL", "TOP", "FMR", "CRD", "CRI")
                or reading not in ("AP", "AQ", "AS", "AV", "LC", "RM", "RC")):
            raise ValueError("Unknown index context")
        for measure in ctx["grandeur"]:
            if (measure["grandeurMetier"], measure["grandeurPhysique"], measure["unite"]) != ("CONS", "EA", "Wh"):
                continue
            if measure.get("cadranTotalisateur"):
                values("total", "", measure["cadranTotalisateur"], stage, context, reading)
            for calendar in measure.get("calendrier", []):
                ident = calendar["idCalendrier"]
                if not CODE.fullmatch(ident):
                    raise ValueError("Invalid index calendar")
                for category in calendar["classeTemporelle"]:
                    values("register", ident, category, stage, context, reading)
    # No deltas: a meter installation identifier/continuity isn't in this response.
    return tuple(sorted(result))
