"""Parse documented Enedis residential CSV exports without estimating energy.

Current layouts: https://parsewatt.fr/blog/formats-courbe-de-charge-enedis
Historic layout and a mixed-step example: https://github.com/bokub/ha-linky/issues/99
"""

from collections import Counter, defaultdict
import csv
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO
import re
from unicodedata import normalize

from .tariff import PARIS, UNIT, bounds

MAX_CSV_BYTES = 8 * 1024 * 1024
MAX_POWER_KW = 100

_CURVE = ("debut", "fin", "valeur (en kw)")
_DAILY = ("date", "valeur (en kwh)")
_LEGACY = ("horodate", "valeur")
_LEGACY_METADATA = ("identifiant prm", "type de donnees", "date de debut", "date de fin",
                    "grandeur physique", "grandeur metier", "etape metier", "unite", "pas en minutes")
_PRM_KEYS = {"identifiant prm", "prm"}
_METADATA_KEYS = _PRM_KEYS | {"option tarifaire", "puissance souscrite", "type de donnees", "periode"}
_TYPES = {_CURVE: {"consommation", "consommation horaire", "courbe de charge"},
          _DAILY: {"consommation", "consommation journaliere", "consommation quotidienne"}}
_UNKNOWN = "Format Enedis non reconnu. Utilisez un CSV de consommation."
_CONFLICT = "Le fichier contient des mesures contradictoires ou qui se chevauchent."
_MULTIPLE = "Le fichier contient plusieurs compteurs ou séries de mesures."
_LINE = "Ligne illisible"
_TIME = "Date ou heure invalide"
_AMBIGUOUS = "Heure locale ambiguë"
_STEP = "Pas de mesure indéterminé ou invalide"
_VALUE = "Valeur de consommation invalide"
_OUTSIDE = "Hors période sélectionnée"
_FUTURE = "Mesure non échue"
_DUPLICATE = "Doublon identique"

_DATE = r"(?:20[0-9]{2}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}/[0-9]{1,2}/20[0-9]{2})"
_TIMESTAMP = re.compile(rf"({_DATE})[ T]([0-9]{{2}}:[0-9]{{2}}(?::[0-9]{{2}})?)(Z|[+-][0-9]{{2}}:[0-9]{{2}})?")
_NUMBER = re.compile(r"[0-9]{1,6}(?:[.,][0-9]{1,9})?")

Interval = tuple[int, int]
Span = tuple[int, int, int]


@dataclass(frozen=True)
class ParsedCsv:
    days: dict[date, list[Span]]
    summary: dict
    prm: str | None = field(repr=False)


def _label(value: str) -> str:
    return " ".join("".join(c for c in normalize("NFD", value.casefold())
                            if not "\u0300" <= c <= "\u036f").split())


def _day(value: str) -> date:
    if not re.fullmatch(_DATE, value):
        raise ValueError
    if "/" in value:
        day, month, year = map(int, value.split("/"))
        return date(year, month, day)
    return date.fromisoformat(value)


def _instants(value: str, *, offset_required: bool = False) -> tuple[int, ...]:
    match = _TIMESTAMP.fullmatch(value)
    if match is None or (offset_required and match[3] is None):
        raise ValueError
    day, clock, offset = match.groups()
    obj = datetime.fromisoformat(f"{_day(day)}T{clock}{offset or ''}")
    if obj.tzinfo is not None:
        stamp = int(obj.timestamp())
        # An offset-free time is parsed below as French civil time. Explicit
        # timestamps can be UTC or carry the correct local offset for Paris.
        if offset not in ("Z", "+00:00") and datetime.fromtimestamp(stamp, PARIS).utcoffset() != obj.utcoffset():
            raise ValueError
        return (stamp,)
    candidates = set()
    for fold in (0, 1):
        stamp = int(obj.replace(tzinfo=PARIS, fold=fold).timestamp())
        if datetime.fromtimestamp(stamp, PARIS).replace(tzinfo=None) == obj:
            candidates.add(stamp)
    if not candidates:
        raise ValueError
    return tuple(sorted(candidates))


def _records(text: str, delimiter: str):
    # Each documented record is a single physical line. An unterminated quote
    # therefore rejects one row and cannot consume the rest of the export.
    for line in StringIO(text, newline=""):
        if not line.strip():
            continue
        if len(line) > 4096:
            yield None
            continue
        try:
            row = [value.strip() for value in next(csv.reader((line,), delimiter=delimiter, strict=True))]
        except csv.Error:
            yield None
            continue
        while row and not row[-1]:
            row.pop()
        if row:
            yield row


def _with_prm(current: str | None, value: str) -> str:
    if not re.fullmatch(r"[0-9]{14}", value):
        raise ValueError("Le numéro de compteur du fichier est invalide.")
    if current is not None and value != current:
        raise ValueError(_MULTIPLE)
    return value


def _header(rows):
    prm = None
    data_type = None
    for _, row in zip(range(16), rows):
        if row is None:
            return None
        names = tuple(map(_label, row))
        if names in (_CURVE, _DAILY):
            if data_type is not None and data_type not in _TYPES[names]:
                raise ValueError("Le fichier ne décrit pas une série de consommation compatible.")
            return names == _DAILY, False, None, prm
        if names == _LEGACY_METADATA:
            meta = next(rows, None)
            if meta is None or len(meta) not in (8, 9):
                raise ValueError(_UNKNOWN)
            prm = _with_prm(prm, meta[0]) if meta[0] else prm
            kind, _, _, physical, direction, _, unit, *step = map(_label, meta[1:])
            if (kind != "courbe de charge" or data_type not in (None, kind, "consommation", "consommation horaire")
                    or physical not in ("energie active", "puissance active") or direction != "consommation"):
                raise ValueError("Le fichier ne décrit pas une courbe de consommation compatible.")
            if unit != "w":
                raise ValueError("L’unité de la courbe Enedis est absente ou non reconnue.")
            if step and step[0] not in {"10", "15", "30", "60"}:
                raise ValueError("Le pas de la courbe Enedis est non reconnu.")
            measure = next(rows, None)
            if not measure or tuple(map(_label, measure)) != _LEGACY:
                raise ValueError(_UNKNOWN)
            return False, True, 60 * int(step[0]) if step else None, prm
        if names == _LEGACY:
            raise ValueError("L’unité de la courbe Enedis est absente ou non reconnue.")
        if len(row) == 1 and names[0] in _PRM_KEYS:
            value = next(rows, None)
            if not value or len(value) != 1:
                raise ValueError(_UNKNOWN)
            prm = _with_prm(prm, value[0])
        elif len(row) == 2 and names[0] in _METADATA_KEYS:
            if names[0] in _PRM_KEYS:
                prm = _with_prm(prm, row[1])
            elif names[0] == "type de donnees":
                if data_type is not None and data_type != names[1]:
                    raise ValueError(_MULTIPLE)
                data_type = names[1]
        else:
            return None
    return None


def _resolve(records: list[tuple[tuple[Interval, ...], Decimal]]):
    """Use chronological order only for a day with a repeated local hour."""
    if all(len(intervals) == 1 for intervals, _ in records):
        return [intervals[0] for intervals, _ in records]
    # Earliest feasible finish leaves the most room for the rest of the day.
    # The reverse pass does the same for the preceding measurements. A record
    # with different assignments in the two passes has no unique UTC interval.
    earlier = []
    end = -1
    for candidates, _ in records:
        choice = min((pair for pair in candidates if pair[0] >= end), key=lambda pair: pair[1], default=None)
        if choice is None:
            raise ValueError(_CONFLICT)
        earlier.append(choice)
        end = choice[1]
    later = []
    start = 2**63 - 1
    for candidates, _ in reversed(records):
        choice = max((pair for pair in candidates if pair[1] <= start), key=lambda pair: pair[0], default=None)
        if choice is None:
            raise ValueError(_CONFLICT)
        later.append(choice)
        start = choice[0]
    return [early if early == late else None for early, late in zip(earlier, reversed(later), strict=True)]


def _same_day(left: int, right: int) -> bool:
    return datetime.fromtimestamp(left, PARIS).date() == datetime.fromtimestamp(right - 1, PARIS).date()


def _read_measurements(rows, *, daily, legacy, step, first, last, now):
    rejected = Counter()
    records = defaultdict(list)
    legacy_points = {}
    duplicates = set()
    for row in rows:
        if row is not None:
            key = _label(row[0])
            if key in _METADATA_KEYS or key in ("debut", "horodate", "date"):
                raise ValueError(_MULTIPLE)
        if row is None or len(row) != (2 if legacy or daily else 3):
            rejected[_LINE] += 1
            continue
        if not _NUMBER.fullmatch(row[-1]):
            rejected[_VALUE] += 1
            continue
        value = Decimal(row[-1].replace(",", "."))
        if legacy:
            try:
                end, = _instants(row[0], offset_required=True)
            except ValueError:
                rejected[_TIME] += 1
                continue
            if value > MAX_POWER_KW * 1000:
                rejected[_VALUE] += 1
            elif end in legacy_points:
                if legacy_points[end] != value:
                    raise ValueError(_CONFLICT)
                rejected[_DUPLICATE] += 1
            else:
                legacy_points[end] = value
            continue
        try:
            if daily:
                candidates = (bounds(_day(row[0])),)
            else:
                candidates = tuple((left, right) for left in _instants(row[0]) for right in _instants(row[1])
                                   if left % 1800 == 0 and right - left in (1800, 3600) and _same_day(left, right))
        except ValueError:
            rejected[_TIME] += 1
            continue
        if not candidates:
            rejected[_STEP] += 1
            continue
        start, end = candidates[0]
        if value > (Decimal(MAX_POWER_KW * (end - start)) / 3600 if daily else MAX_POWER_KW):
            rejected[_VALUE] += 1
            continue
        day = datetime.fromtimestamp(start, PARIS).date()
        if not first <= day <= last:
            rejected[_OUTSIDE] += 1
            continue
        if all(right > now for _, right in candidates):
            rejected[_FUTURE] += 1
            continue
        if len(candidates) == 1:
            token = candidates[0], value
            if token in duplicates:
                rejected[_DUPLICATE] += 1
                continue
            duplicates.add(token)
        elif records[day] and records[day][-1][0] == candidates:
            # Consecutive copies of the same ambiguous wall interval do not
            # prove that both occurrences of the repeated hour were measured.
            if records[day][-1][1] != value:
                raise ValueError(_CONFLICT)
            rejected[_DUPLICATE] += 1
            continue
        records[day].append((candidates, value))

    if legacy:
        for end, value in legacy_points.items():
            # With an empty step field, historic exports can combine 30- and
            # 60-minute rows. A half-hour endpoint (or an adjacent preceding
            # half-hour endpoint) proves 30 min. An hourly gap proves nothing.
            width = step
            if width is None and (end % 3600 == 1800 or end - 1800 in legacy_points):
                width = 1800
            if width is None or end % width or not _same_day(end - width, end):
                rejected[_STEP] += 1
                continue
            start = end - width
            day = datetime.fromtimestamp(start, PARIS).date()
            if not first <= day <= last:
                rejected[_OUTSIDE] += 1
                continue
            if end > now:
                rejected[_FUTURE] += 1
                continue
            records[day].append((((start, end),), value))
    return records, rejected


def parse_csv(payload: bytes, *, first: date, last: date, now: int) -> ParsedCsv:
    """Return measured UTC intervals for the inclusive Paris date range."""
    if type(first) is not date or type(last) is not date or not 2000 <= first.year <= last.year <= 2099 or first > last:
        raise ValueError("La période d’import est invalide.")
    if type(now) is not int:
        raise ValueError("La date de référence est invalide.")
    if not isinstance(payload, bytes):
        raise ValueError(_UNKNOWN)
    if len(payload) > MAX_CSV_BYTES:
        raise ValueError("Le fichier CSV dépasse 8 Mio.")
    if b"\x00" in payload or payload.startswith(b"PK\x03\x04"):
        raise ValueError(_UNKNOWN)
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = payload.decode("cp1252")
        except UnicodeDecodeError:
            raise ValueError(_UNKNOWN) from None

    for delimiter in (";", ","):
        rows = _records(text, delimiter)
        header = _header(rows)
        if header is not None:
            break
    else:
        raise ValueError(_UNKNOWN)
    daily, legacy, step, prm = header
    records, rejected = _read_measurements(rows, daily=daily, legacy=legacy, step=step, first=first, last=last, now=now)

    days = {}
    total = count = 0
    for day, entries in sorted(records.items()):
        values = {}
        for span, (_, value) in zip(_resolve(entries), entries, strict=True):
            if span is None:
                rejected[_AMBIGUOUS] += 1
                continue
            left, right = span
            if right > now:
                rejected[_FUTURE] += 1
                continue
            if span in values:
                if values[span] != value:
                    raise ValueError(_CONFLICT)
                rejected[_DUPLICATE] += 1
                continue
            values[span] = value
        spans = []
        for (left, right), value in sorted(values.items()):
            if spans and left < spans[-1][1]:
                raise ValueError(_CONFLICT)
            micro = value * UNIT
            if not daily:
                micro = micro * (right - left) / (3_600_000 if legacy else 3600)
            quantity = int(micro.to_integral_value(rounding=ROUND_HALF_UP))
            spans.append((left, right, quantity))
            total += quantity
            count += 1
        if spans:
            days[day] = spans
    if not days:
        raise ValueError("Aucune consommation exploitable sur la période sélectionnée.")
    return ParsedCsv(days, {"first": min(days).isoformat(), "last": max(days).isoformat(),
                            "energy": total, "rows": count, "rejected": sum(rejected.values()),
                            "reasons": dict(sorted(rejected.items())), "daily": daily}, prm)
