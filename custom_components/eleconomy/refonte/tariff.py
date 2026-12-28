"""Dated French TTC contracts. No inferred slots, prices or estimate of missing kWh."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import re
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
ONE = timedelta(days=1)
UNIT = 1_000_000  # both micro-kWh and micro-euros


def civil(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"20\d\d-\d\d-\d\d", raw):
        raise ValueError("date")
    return date.fromisoformat(raw)


def bounds(day):
    return tuple(int(datetime.combine(d, time.min, PARIS).timestamp()) for d in (day, day + ONE))


def amount(value, cap):
    try:
        raw = str(value).strip().replace(",", ".")
        if not re.fullmatch(r"\d{1,5}(?:\.\d{1,6})?", raw):
            raise ValueError("price")
        number = Decimal(raw)
        if number > cap:
            raise ValueError("price")
        return int(number * UNIT)
    except InvalidOperation:
        raise ValueError("price") from None


def minute(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("time")
    return int(value[:2]) * 60 + int(value[3:])


@dataclass(frozen=True)
class Contract:
    effective: date
    hp: int
    hc: int | None
    monthly: int
    slots: tuple[tuple[int, int], ...]

    @classmethod
    def parse(cls, raw):
        if not isinstance(raw, dict) or raw.get("confirmed") is not True:
            raise ValueError("confirmation")
        mode = raw.get("mode")
        if mode not in ("hphc", "base"):
            raise ValueError("mode")
        slots = raw.get("slots", [])
        if not isinstance(slots, list) or len(slots) > 8 or (mode == "base" and slots):
            raise ValueError("slots")
        spans = []
        for pair in slots:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("slots")
            left, right = map(minute, pair)
            if left == right:
                raise ValueError("slots")
            if left < right:
                spans.append((left, right))
            else:
                spans.append((left, 1440))
                if right:
                    spans.append((0, right))
        spans.sort()
        if any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
            raise ValueError("overlap")
        # A confirmed incomplete schedule is allowed for viewing energy only.
        return cls(civil(raw.get("effective")), amount(raw.get("hp"), 10),
                   amount(raw.get("hc"), 10) if mode == "hphc" else None,
                   amount(raw.get("monthly"), 10000), tuple(spans))

    def subscription(self, day):
        count = monthrange(day.year, day.month)[1]
        # Consecutive rounded cumulative amounts sum to the exact monthly price.
        return ((self.monthly * day.day + count // 2) // count
                - (self.monthly * (day.day - 1) + count // 2) // count)

    def category(self, instant):
        if self.hc is None:
            return "base"
        if not self.slots:
            return None
        clock = datetime.fromtimestamp(instant, PARIS)
        point = clock.hour * 60 + clock.minute
        return "hc" if any(a <= point < b for a, b in self.slots) else "hp"


@lru_cache(maxsize=1024)
def changes(day, contract):
    """Observe actual civil transitions including both folds of the autumn hour."""
    start, end = bounds(day)
    if contract.hc is None or not contract.slots:
        return ()
    possible = set(range(start + 3600, end, 3600))
    for pair in contract.slots:
        for m in pair:
            wall = datetime.combine(day, time.min) + timedelta(minutes=m)
            for fold in (0, 1):
                possible.add(int(wall.replace(tzinfo=PARIS, fold=fold).timestamp()))
    return tuple(t for t in possible if start < t < end and contract.category(t - 1) != contract.category(t))


def price_day(day, rows, contract):
    """Use cumulative rounding within a day. Never split kWh across a rate change."""
    start, end = bounds(day)
    totals = dict(energy=0, priced=0, cost=0, seconds=0, local=0, enedis=0,
                  hp=0, hc=0, base=0, hp_cost=0, hc_cost=0, base_cost=0,
                  subscription=contract.subscription(day) if contract else None,
                  duration=end-start, observed=0, unpriced=0)
    transitions = changes(day, contract) if contract else ()
    running = 0
    graph = []
    for left, right, value, source in rows:
        kind, cost = None, None
        if (contract and not (source in ("daily", "xlsx_daily") and contract.hc is not None)
                and not any(left < t < right for t in transitions)):
            kind = contract.category(left)
        if kind:
            running += value * (contract.hc if kind == "hc" else contract.hp)
            cost = (running + UNIT // 2) // UNIT - totals["cost"]
            totals["cost"] += cost
            totals["priced"] += value
            totals[kind] += value
            totals[kind + "_cost"] += cost
        else:
            totals["unpriced"] += right-left
        totals["seconds"] += right-left
        totals["energy"] += value
        totals["local" if source == "local" else "enedis"] += value
        totals["observed"] = right
        graph.append([left, right, value, source, kind, cost])
    return totals, graph


def active(contracts, day):
    return next((c for c in reversed(contracts) if c.effective <= day), None)
