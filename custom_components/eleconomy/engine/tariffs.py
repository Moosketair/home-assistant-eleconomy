"""Dated TTC tariff inputs and UTC price windows, independent of HA."""

from bisect import bisect_right
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from functools import lru_cache
import re
from typing import Protocol

from .model import HOUR, REGIMES, SECOND, TEMPO_ZONE, bounds, day_at, instant, number, stamp

COLORS = ("blue", "white", "red")
ONE_DAY = timedelta(days=1)


def amount(raw, maximum=1_000_000) -> Decimal:
    if len(str(raw)) > 64:
        raise ValueError("Amount too long")
    value = number(raw)
    _, digits, exponent = value.as_tuple()
    precision = exponent + len(digits) - len("".join(map(str, digits)).rstrip("0"))
    if not 0 <= value <= maximum or (value and precision < -8):
        raise ValueError("Invalid TTC amount")
    return value


def date_value(raw) -> date:
    if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", raw):
        raise ValueError("Expected YYYY-MM-DD")
    value = date.fromisoformat(raw)
    if not 1971 <= value.year <= 9998:
        raise ValueError("Unsupported date")
    return value


def local_candidates(wall, zone):
    results = set()
    for fold in (0, 1):
        ts = stamp(wall.replace(tzinfo=zone, fold=fold))
        if instant(ts).astimezone(zone).replace(tzinfo=None) == wall:
            results.add(ts)
    return results


def effective_at(raw, zone):
    """Dates mean civil midnight; explicit offsets disambiguate repeated times."""
    if not isinstance(raw, str):
        raise ValueError("Invalid effective date")
    if "T" not in raw:
        value = datetime.combine(date_value(raw), time())
    else:
        date_value(raw.split("T", 1)[0])
        value = datetime.fromisoformat(raw)
    if value.tzinfo is not None:
        return stamp(value)
    candidates = local_candidates(value, zone)
    if len(candidates) != 1:
        raise ValueError("Nonexistent or ambiguous civil time")
    return candidates.pop()


def windows(raw):
    """Canonical disjoint wall-clock minute intervals, splitting at midnight."""
    if raw in (None, ""):
        return ()
    if not isinstance(raw, str) or len(raw) > 160:
        raise ValueError("Invalid HC ranges")
    parts = []
    for item in raw.split(","):
        match = re.fullmatch(r"\s*(\d\d):(\d\d)-(\d\d):(\d\d)\s*", item)
        if not match:
            raise ValueError("Expected HH:MM-HH:MM")
        h, m, j, n = map(int, match.groups())
        if h >= 24 or j >= 24 or m >= 60 or n >= 60:
            raise ValueError("Invalid HC time")
        a, b = 60 * h + m, 60 * j + n
        if a == b:
            raise ValueError("Empty HC range")
        parts.extend(((a, 1440), (0, b)) if a > b and b else ((a, b or 1440),))
    parts.sort()
    if any(b > c for (_, b), (c, _) in zip(parts, parts[1:])) or sum(b-a for a, b in parts) == 1440:
        raise ValueError("Overlapping or all-day HC")
    return tuple(parts)


@dataclass(frozen=True)
class Contract:
    effective: int
    revision: int
    regime: str
    supplier: str
    offer: str
    monthly: Decimal | Fraction | None
    prices: dict[str, Decimal | None]
    hc: tuple = ()
    seasons: tuple = ()
    end: int | None = None
    price_origins: dict | None = None
    contract_id: int | None = None
    season_transition: int | None = None
    season_uncertain: bool = False
    annual: Decimal | None = None

    @classmethod
    def parse(cls, effective, revision, regime, payload):
        supplier, offer = payload["supplier"], payload.get("offer", "")
        if (regime not in REGIMES or not isinstance(supplier, str) or not supplier.strip()
                or not isinstance(offer, str) or max(len(supplier), len(offer)) > 120):
            raise ValueError("Invalid contract identity")
        end = payload.get("end")
        if end is not None and (type(end) is not int or end <= effective):
            raise ValueError("Invalid contract end")
        monthly = payload.get("monthly")
        monthly = amount(monthly) if monthly is not None else None
        annual = payload.get("annual")
        if annual is not None:
            if monthly is not None:
                raise ValueError("Both monthly and annual standing charges supplied")
            annual = amount(annual, 12_000_000)
            monthly = Fraction(annual) / 12
        raw = payload.get("prices", {})
        if raw.keys() - set(REGIMES[regime].categories):
            raise ValueError("Unexpected category")
        prices = {key: amount(raw[key]) if raw.get(key) is not None else None
                  for key in REGIMES[regime].categories}
        hc = windows(payload.get("hc"))
        raw_seasons = payload.get("seasons", {})
        if not isinstance(raw_seasons, dict) or len(raw_seasons) > 12:
            raise ValueError("Invalid seasons")
        seasons = []
        for key, value in raw_seasons.items():
            label = date_value("2001-" + key)
            schedule = windows(value)
            if not schedule:
                raise ValueError("Empty HC season")
            seasons.append(((label.month, label.day), schedule))
        if (regime != "hphc" and (hc or seasons)) or (hc and seasons):
            raise ValueError("Incompatible HC schedules")
        transition = payload.get("season_transition")
        uncertain = payload.get("season_uncertain", False)
        if (type(uncertain) is not bool or (uncertain and not seasons)
                or (transition is not None and (not seasons or type(transition) is not int
                                                or not 0 <= transition < 1440))):
            raise ValueError("Invalid seasonal transition")
        origins = payload.get("price_origins", {})
        if not isinstance(origins, dict) or origins.keys() - prices.keys():
            raise ValueError("Invalid price provenance")
        return cls(effective, revision, regime, supplier.strip(), offer.strip(), monthly,
                   prices, hc, tuple(sorted(seasons)), end, origins,
                   season_transition=transition, season_uncertain=uncertain, annual=annual)

    def hours(self, day):
        if not self.seasons:
            return self.hc
        index = bisect_right(self.seasons, ((day.month, day.day), ((1441, 1441),))) - 1
        return self.seasons[index][1]

    def transition_day(self, day):
        return any(label == (day.month, day.day) for label, _ in self.seasons)

    def category(self, local):
        day = local.date()
        minute = local.hour * 60 + local.minute

        def category(hours):
            return ("hc" if any(a <= minute < b for a, b in hours) else "hp") if hours else None

        regular = category(self.hours(day))
        if not (self.season_uncertain or self.season_transition is not None) or not self.transition_day(day):
            return regular
        previous = category(self.hours(day-ONE_DAY))
        if previous == regular:
            return regular
        cutover = self.season_transition
        if cutover is None or len(local_candidates(datetime.combine(day, time()) +
                                                   timedelta(minutes=cutover), local.tzinfo)) != 1:
            return None
        return previous if minute < cutover else regular


class TariffProvider(Protocol):
    """Future adapter boundary: return validated, dated inputs, not inferred rates."""

    def contracts(self, start: date, end: date) -> tuple[Contract, ...]: ...

    def tempo_colors(self, start: date, end: date) -> dict[date, str]: ...


@dataclass(frozen=True)
class Rate:
    contract: Contract | None
    category: str | None
    segment: tuple | None = None  # structural Tempo window, even while the color is unknown

    @property
    def price(self):
        return self.contract.prices.get(self.category) if self.contract else None


@lru_cache(maxsize=1024)
def zone_boundaries(zone, day, minutes):
    left, right = bounds(day, zone)
    midnight = datetime.combine(day, time())
    marks = {left, right}
    for minute in minutes:
        marks.update(local_candidates(midnight + timedelta(minutes=minute), zone))
    # A clock jump may change category even when its wall time is not a range boundary.
    cursor = left
    while cursor < right:
        hi = min(cursor + 6 * HOUR, right)
        offset = instant(cursor).astimezone(zone).utcoffset()
        if instant(hi).astimezone(zone).utcoffset() != offset:
            lo, stop = cursor // SECOND, hi // SECOND
            while stop - lo > 1:
                mid = (lo + stop) // 2
                if instant(mid * SECOND).astimezone(zone).utcoffset() == offset:
                    lo = mid
                else:
                    stop = mid
            marks.add(stop * SECOND)
        cursor = hi
    return frozenset(marks)


class Catalog:
    def __init__(self, zone, contracts=(), colors=None, *, terms=()):
        self.zone = zone
        self.contracts = tuple(sorted(contracts, key=lambda c: c.effective))
        self.starts = tuple(c.effective for c in self.contracts)
        if len(set(self.starts)) != len(self.starts):
            raise ValueError("Expected active contract revisions only")
        self.colors = dict(colors or {})
        self.terms = tuple(terms)
        self._term_starts = tuple(c.effective for c in self.terms)
        if any(value not in COLORS for value in self.colors.values()):
            raise ValueError("Invalid Tempo color")
        self._windows = {}

    def contract(self, at):
        index = bisect_right(self.starts, at) - 1
        row = self.contracts[index] if index >= 0 else None
        return row if row and (row.end is None or at < row.end) else None

    def technical_terms(self, at):
        index = bisect_right(self._term_starts, at) - 1
        row = self.terms[index] if index >= 0 else None
        return row if row and (row.end is None or at < row.end) else None

    def rate(self, at, observed=None, *, prefer_observed=False):
        c = self.contract(at)
        if c is None:
            return Rate(None, None)
        if c.regime == "base":
            return Rate(c, "base")
        if c.regime == "tempo":
            local = instant(at).astimezone(TEMPO_ZONE)
            hp = "hp" if 6 <= local.hour < 22 else "hc"
            label = day_at(at, TEMPO_ZONE, 6)
            color = self.colors.get(label)
            category = f"{color}_{hp}" if color else None
            if observed in REGIMES["tempo"].categories:
                if not observed.endswith("_" + hp) or category not in (None, observed):
                    return Rate(c, None, (label, hp))
                category = observed
            return Rate(c, category, (label, hp))
        local = instant(at).astimezone(self.zone)
        category = c.category(local)
        if observed in REGIMES["hphc"].categories:
            category = observed if prefer_observed or category in (None, observed) else None
        return Rate(c, category)

    def slices(self, day):
        if day in self._windows:
            return self._windows[day]
        left, right = bounds(day, self.zone)
        relevant = self.contracts[max(0, bisect_right(self.starts, left) - 1):
                                  bisect_right(self.starts, right - 1)]
        marks = {left, right}
        for c in relevant:
            marks.update(ts for ts in (c.effective, c.end) if ts is not None and left < ts < right)
        if any(c.regime == "hphc" and (c.hc or c.seasons) for c in relevant):
            minutes = {m for c in relevant for pair in c.hours(day) for m in pair}
            for c in relevant:
                if c.transition_day(day) and (c.season_uncertain or c.season_transition is not None):
                    minutes.update(m for pair in c.hours(day-ONE_DAY) for m in pair)
                    if c.season_transition is not None:
                        minutes.add(c.season_transition)
            marks.update(zone_boundaries(self.zone, day, tuple(sorted(minutes))))
        if any(c.regime == "tempo" for c in relevant):
            start_day = day_at(left, TEMPO_ZONE)
            last_day = day_at(right - 1, TEMPO_ZONE)
            while start_day <= last_day:
                marks.update(zone_boundaries(TEMPO_ZONE, start_day, (360, 1320)))
                start_day += ONE_DAY
        result = []
        edges = sorted(ts for ts in marks if left <= ts <= right)
        for a, b in zip(edges, edges[1:]):
            rate = self.rate(a)
            if result and result[-1][2] == rate:
                a = result.pop()[0]
            result.append((a, b, rate))
        if len(self._windows) >= 1024:
            self._windows.clear()
        self._windows[day] = tuple(result)
        return self._windows[day]

    def subscription(self, day, *, window=None):
        left, right = bounds(day, self.zone)
        start, end = window or (left, right)
        known = Fraction()
        covered = 0
        for a, b, rate in self.slices(day):
            duration = min(end, b) - max(start, a)
            contract = rate.contract
            if duration > 0 and contract and contract.monthly is not None:
                covered += duration
                known += Fraction(contract.monthly) * duration / (right-left) / monthrange(day.year, day.month)[1]
        return (known if covered else None), covered == end-start

    def live(self, at, watts, observed=None, *, prefer_observed=False):
        rate = self.rate(at, observed, prefer_observed=prefer_observed)
        try:
            watts = number(watts) if watts is not None else None
        except ValueError:
            watts = None
        return {
            "category": rate.category,
            "price_eur_per_kwh": rate.price,
            "eur_per_hour": (Fraction(rate.price) * Fraction(watts) / 1000
                             if rate.price is not None and watts is not None and watts >= 0 else None),
        }
