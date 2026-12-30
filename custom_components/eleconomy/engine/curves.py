"""Shared normalization for measured grid import. No temporal interpolation."""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction

from .model import HOUR, TEMPO_ZONE, ZERO, bounds, day_at, instant, number, stamp

STEPS = {f"PT{minutes}M": minutes * HOUR // 60 for minutes in (5, 10, 15, 30, 60)}
MAX_POINTS_DAY = 300  # 25 hours at five minutes
QUALITIES = ("measured", "corrected", "unqualified", "estimated")
WIRE_CLOCK = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}"
                        r"(?:Z|[+-][0-9]{2}:?[0-9]{2})?")


class AmbiguousClock(ValueError):
    """Local time in a gap or repeated hour: no unique physical instant."""


def local_stamp(clock):
    if clock.tzinfo is not None:
        return stamp(clock)
    candidates = {stamp(clock.replace(tzinfo=TEMPO_ZONE, fold=fold)) for fold in (0, 1)}
    valid = [ts for ts in candidates if instant(ts).astimezone(TEMPO_ZONE).replace(tzinfo=None) == clock]
    if len(valid) != 1:
        raise AmbiguousClock
    return valid[0]


def quantity(raw):
    if (isinstance(raw, bool) or not isinstance(raw, (str, int, Decimal))
            or len(str(raw)) > 40):
        raise ValueError("Invalid quantity")
    val = number(raw)
    if not ZERO <= val <= 10**9:
        raise ValueError("Quantity out of range")
    return val


def decimal_energy(value):
    """Project exact rational energy onto the existing Decimal interfaces."""
    return Decimal(value.numerator) / Decimal(value.denominator)


@dataclass(frozen=True)
class Interval:
    start: int
    end: int
    kwh: Fraction
    quality: str

    @classmethod
    def average_power(cls, start, end, value, unit, quality):
        if not 0 < end-start <= HOUR or unit not in ("W", "kW"):
            raise ValueError("Unsupported integration")
        # A five-minute integral can have a factor of three in the denominator.
        # Preserve the rational value before aggregation and tariff valuation.
        return cls(start, end, Fraction(quantity(value)) * (end-start) / (HOUR * (1000 if unit == "W" else 1)),
                   quality)


@dataclass(frozen=True)
class CurveDay:
    day: date
    intervals: tuple[Interval, ...]

    @property
    def kwh(self):
        return decimal_energy(self.exact_kwh)

    @property
    def exact_kwh(self):
        return sum((p.kwh for p in self.intervals), Fraction())

    @property
    def coverage(self):
        return sum(p.end-p.start for p in self.intervals)

    @property
    def complete(self):
        left, right = bounds(self.day, TEMPO_ZONE)
        return self.coverage == right-left

    @property
    def quality(self):
        return max((p.quality for p in self.intervals), key=QUALITIES.index)


def normalize(intervals):
    groups = defaultdict(list)
    for point in sorted(set(intervals), key=lambda p: (p.start, p.end)):
        day = day_at(point.start, TEMPO_ZONE)
        rows = groups[day]
        if (len(rows) >= MAX_POINTS_DAY or not 0 < point.end-point.start <= HOUR
                or point.end > bounds(day, TEMPO_ZONE)[1]
                or (rows and rows[-1].end > point.start)):
            raise ValueError("Cross-day or overlapping intervals")
        rows.append(point)
    return tuple(CurveDay(day, tuple(rows)) for day, rows in groups.items())


def parse_v2_curve(payload, meter, start, end, *, med=False):
    """MED V2 has already shifted Enedis end labels to interval starts."""
    if (payload.get("idPrm") != meter
            or payload.get("periode") != {"dateDebut": str(start), "dateFin": str(end)}
            or payload.get("etapeMetier", None if not med else "BRUT") not in ("BEST", "BRUT")
            or payload.get("modeCalcul", None if not med else "MESURE") != "MESURE"):
        raise ValueError("Invalid curve metadata")
    measure, = payload["grandeur"]
    if (measure["grandeurMetier"], measure["grandeurPhysique"], measure["unite"]) != ("CONS", "PA", "W"):
        raise ValueError("Not active grid import")
    points = measure["points"]
    if not isinstance(points, list) or len(points) > 2 * MAX_POINTS_DAY * (end-start).days:
        raise ValueError("Invalid curve size")
    left, right = bounds(start, TEMPO_ZONE)[0], bounds(end, TEMPO_ZONE)[0]
    rows = []
    for p in points:
        if not WIRE_CLOCK.fullmatch(p["d"]):
            raise ValueError("Invalid timestamp")
        clock = datetime.fromisoformat(p["d"])
        duration = STEPS[p.get("p", payload.get("pas"))]
        try:
            at = local_stamp(clock)
        except AmbiguousClock:
            continue
        interval_start = at if med else at - duration
        interval_end = interval_start + duration
        if not left <= interval_start < interval_end <= right:
            raise ValueError("Point outside the window")
        nature = p.get("n")
        if nature in ("S", "T", "F", "G", "H"):
            continue  # no energy inferred from an interruption or time-change marker
        quality = {"B": "measured", "R": "measured", "C": "corrected", "E": "estimated"}.get(
            nature, "unqualified")
        if p.get("iv") not in (None, "", "0", 0) or p.get("ec") not in (None, "", "0", 0):
            if quality != "estimated":
                quality = "unqualified"
        rows.append(Interval.average_power(interval_start, interval_end, p["v"], "W", quality))
    return normalize(rows)
