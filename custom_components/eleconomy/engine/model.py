"""Pure data contracts, measure validation and civil-time arithmetic."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal
from zoneinfo import ZoneInfo

SECOND = 1_000_000
HOUR = 3600 * SECOND
HALF = HOUR // 2
MAX_COMPARISONS = 12
MAX_EQUIPMENT = 64
# General/site reference and the redundant Base register occupy separate scopes.
MAX_RECORDER_DAY_SCOPES = MAX_EQUIPMENT + MAX_COMPARISONS + 2
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
TEMPO_ZONE = ZoneInfo("Europe/Paris")
ZERO = Decimal(0)
TOLERANCE = Decimal("0.001")  # kWh, solely for counter jitter, not reconciliation
MAX_VALUE = Decimal("1000000000000")
Kind = Literal["energy", "power", "period", "temperature"]


@dataclass(frozen=True)
class Regime:
    categories: tuple[str, ...]
    tariff_hour: int = 0


REGIMES = {
    "base": Regime(("base",)),
    "hphc": Regime(("hp", "hc")),
    "tempo": Regime(("blue_hp", "blue_hc", "white_hp", "white_hc", "red_hp", "red_hc"), 6),
}


def stamp(dt: datetime) -> int:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Naive timestamp")
    delta = dt - EPOCH
    return (delta.days * 86400 + delta.seconds) * SECOND + delta.microseconds


def instant(ts: int) -> datetime:
    return EPOCH + timedelta(microseconds=ts)


def bounds(day: date, zone: ZoneInfo, hour: int = 0) -> tuple[int, int]:
    at = time(hour, tzinfo=zone)
    return stamp(datetime.combine(day, at)), stamp(datetime.combine(day + timedelta(days=1), at))


def day_at(ts: int, zone: ZoneInfo, hour: int = 0) -> date:
    local = instant(ts).astimezone(zone)
    return local.date() - timedelta(days=local.hour < hour)


def number(value: object) -> Decimal:
    try:
        value = Decimal(str(value))
    except InvalidOperation as err:
        raise ValueError("Not numeric") from err
    if not value.is_finite() or value.copy_abs() > MAX_VALUE or (value and value.adjusted() < -12):
        raise ValueError("Invalid magnitude")
    return value


def kind(unit: str | None, device: str | None, state_class: str | None) -> Kind | None:
    """The administrator must also confirm direction, perimeter and semantics."""
    if device == "energy" and state_class in ("total_increasing", "total") and unit in ("Wh", "kWh", "MWh"):
        return "energy"
    if device == "power" and state_class == "measurement" and unit in ("W", "kW"):
        return "power"
    if device == "temperature" and state_class == "measurement" and unit in ("°C", "°F", "K"):
        return "temperature"
    return None


def measure(raw: object, unit: str, of_kind: Kind) -> Decimal:
    value = number(raw)
    if of_kind in ("energy", "power"):
        if unit not in (("Wh", "kWh", "MWh") if of_kind == "energy" else ("W", "kW")):
            raise ValueError("Incompatible unit")
        if value < 0:
            raise ValueError("Negative unidirectional reading")
        if unit == "MWh":
            return number(value * 1000)
        return value / 1000 if unit in ("W", "Wh") else value
    if of_kind == "temperature":
        if unit not in ("°C", "°F", "K"):
            raise ValueError("Incompatible temperature unit")
        if unit == "°F":
            value = (value - 32) * 5 / 9
        elif unit == "K":
            value -= Decimal("273.15")
        if not Decimal("-100") <= value <= 100:
            raise ValueError("Implausible outdoor temperature")
        return value
    raise ValueError("Not a numeric role")


@dataclass(frozen=True)
class Source:
    role: str
    entity: str
    identity: str
    kind: Kind
    scope: str
    regime: str = "base"
    semantics: str = ""


@dataclass(frozen=True)
class Reading:
    at: int
    value: Decimal | str | None
    reset: str | None = None  # canonical Home Assistant last_reset marker, when present
    invalidate: bool = False


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    value: Decimal
    quality: str = "measured"


def advance(source: Source, previous: Reading | None, current: Reading,
            max_gap: int, max_kw: Decimal) -> tuple[Reading, Span | None, str | None]:
    """Return the next checkpoint, optionally a supported interval, and a reason."""
    if previous is not None and current.at <= previous.at:
        return previous, None, None
    if current.value is None:
        return current, None, "unavailable"
    if source.kind == "period":
        return current, None, None
    value = current.value
    assert isinstance(value, Decimal)
    if source.kind == "power" and value > max_kw:
        return Reading(current.at, None), None, "outlier"
    if previous is None or previous.value is None:
        return current, None, None
    duration = current.at - previous.at
    if duration > max_gap:
        return current, None, "gap"
    old = previous.value
    assert isinstance(old, Decimal)
    if source.kind == "energy":
        if previous.reset != current.reset:
            return current, None, "reset"
        delta = value - old
        if delta < -TOLERANCE:
            return current, None, "reset"
        if delta < 0:
            # Keep the high-water mark, but advance time. A rebound is not new energy.
            return Reading(current.at, old, current.reset), None, "jitter"
        if delta * HOUR > max_kw * duration:
            return Reading(current.at, None), None, "outlier"
        return current, Span(previous.at, current.at, delta), None
    if source.kind == "power":
        return current, Span(previous.at, current.at, old * duration / HOUR, "estimated_power"), None
    return current, Span(previous.at, current.at, old, "estimated_temperature"), None


@dataclass
class Profile:
    """An aggregate, not a series of raw states. Coverage is a union of UTC ranges."""

    value: Decimal = ZERO
    ranges: list[tuple[int, int]] = field(default_factory=list)
    quality: str = "measured"

    def add(self, span: Span) -> None:
        if span.end <= span.start:
            raise ValueError("Invalid interval")
        if self.ranges and span.start < self.ranges[-1][1]:
            raise ValueError("Overlapping or unordered intervals in one profile")
        if span.quality == "estimated_temperature":
            self.value += span.value * (span.end - span.start)  # °C × microseconds
        else:
            self.value += span.value
        self.quality = span.quality
        if self.ranges and span.start == self.ranges[-1][1]:
            self.ranges[-1] = (self.ranges[-1][0], span.end)
        else:
            self.ranges.append((span.start, span.end))

    @property
    def covered(self) -> int:
        if self.quality == "recorder_unverified":
            return 0  # an hourly row is not coverage evidence
        return sum(b - a for a, b in self.ranges)

    @property
    def amount(self) -> Decimal:
        if self.quality == "estimated_temperature":
            return self.value / self.covered
        return self.value


def fragments(span: Span, zone: ZoneInfo, *, half: bool = False, hour: int = 0):
    """Never split a measured delta or place a coarse stat in a finer bucket."""
    if half and span.quality == "recorder_unverified":
        return
    cursor = span.start
    used = ZERO
    while cursor < span.end:
        day = day_at(cursor, zone, hour)
        start, end = bounds(day, zone, hour)
        if half:
            start += ((cursor - start) // HALF) * HALF
            end = min(start + HALF, end)
        end_part = min(end, span.end)
        zero_delta = span.quality == "measured" and span.value == ZERO
        if end_part != span.end and not (span.quality.startswith("estimated_") or zero_delta):
            return  # the energy crossing the boundary cannot be attributed
        if span.quality == "estimated_power":
            value = (span.value - used if end_part == span.end else
                     span.value * (end_part - cursor) / (span.end - span.start))
        else:
            value = span.value
        yield day.isoformat(), start, Span(cursor, end_part, value, span.quality)
        cursor = end_part
        used += value


@dataclass(frozen=True)
class Thresholds:
    absolute: Decimal = Decimal("0.5")
    relative: Decimal = Decimal("10")
    minimum: Decimal = Decimal("0.2")
    consecutive: int = 3

    def __post_init__(self):
        if (not all(v.is_finite() for v in (self.absolute, self.relative, self.minimum))
                or min(self.absolute, self.relative) < 0 or self.minimum <= 0
                or not 1 <= self.consecutive <= 30):
            raise ValueError("Invalid reliability thresholds")


def compare(reference: Decimal, other: Decimal, thresholds: Thresholds) -> dict:
    signed = other - reference
    percent = 100 * signed / reference if reference >= thresholds.minimum else None
    divergent = abs(signed) > thresholds.absolute and (
        percent is None or abs(percent) > thresholds.relative
    )
    return {
        "signed_kwh": str(signed), "absolute_kwh": str(abs(signed)),
        "relative_percent": None if percent is None else str(percent),
        "concordance": "divergent" if divergent else "concordant",
        "thresholds": {
            "absolute_kwh": str(thresholds.absolute), "relative_percent": str(thresholds.relative),
            "minimum_kwh": str(thresholds.minimum), "consecutive": thresholds.consecutive,
        },
    }
