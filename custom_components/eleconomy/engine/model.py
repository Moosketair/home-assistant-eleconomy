"""Pure data contracts, measure validation and civil-time arithmetic."""

from dataclasses import dataclass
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
class Policy:
    raw_hours: int = 72
    half_days: int = 90
    energy_gap: int = HALF
    power_gap: int = HOUR // 12
    max_kw: Decimal = Decimal("100")

    def __post_init__(self):
        if (not 1 <= self.raw_hours <= 8760 or not 1 <= self.half_days <= 3650
                or not 0 < self.energy_gap <= 24 * HOUR
                or not 0 < self.power_gap <= HOUR or not self.max_kw.is_finite()
                or not 0 < self.max_kw <= 10000
                or max(self.energy_gap, self.power_gap) > self.raw_hours * HOUR):
            raise ValueError("Invalid collection policy")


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
class Counter:
    """A support break does not erase the last qualified physical level."""

    level: Decimal
    at: int
    origin: int | None = None
    broken: str | None = None


@dataclass(frozen=True)
class Reading:
    at: int
    value: Decimal | str | None
    reset: str | None = None  # canonical Home Assistant last_reset marker, when present
    invalidate: bool = False
    counter: Counter | None = None
    rejected_resets: tuple[int, ...] = ()  # future-dated origins still eligible by time alone


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    value: Decimal
    quality: str = "measured"

    @property
    def admissible(self):
        return self.quality != "unconfirmed_reset"


class CounterCapacity(ValueError):
    """A counter needs review before another origin can be considered."""


@dataclass(frozen=True)
class CounterBoundary:
    day: date
    point: Reading
    pending: tuple[tuple[int, Decimal], ...] = ()  # point vetoes in one unfinished hour
    qualified: tuple[Decimal, ...] = ()  # qualified levels in that same hour


@dataclass(frozen=True)
class CounterWindow:
    predecessor: CounterBoundary | None
    closing: CounterBoundary
    opposed: tuple[tuple[int, Decimal], ...] = ()


def reset_time(marker):
    if marker is not None:
        try:
            return stamp(datetime.fromisoformat(marker))
        except (ValueError, TypeError, OverflowError):
            return None


def attested_reset(previous_at, at, marker, rejected):
    """A dated origin must fall after the preceding observation and never have been announced early."""
    return marker is not None and previous_at < marker <= at and marker not in rejected


def _counter(previous, current, max_gap, max_kw, allow_reset, new_session):
    at, value = current.at, current.value
    base = previous.counter if previous else None
    if base is None and previous and previous.value is not None:
        base = Counter(previous.value, previous.at)

    marker = reset_time(current.reset)
    last = reset_time(previous.reset) if previous else None
    rejected = set(previous.rejected_resets if previous else ())
    rejected.update(current.rejected_resets)
    if marker is not None and marker > at:
        rejected.add(marker)
    outstanding = tuple(sorted(t for t in rejected if t > at))
    if len(outstanding) > 256:
        raise CounterCapacity("Too many unresolved future reset markers")

    def point(guard):
        return Reading(at, value, current.reset, counter=guard, rejected_resets=outstanding)

    def retain(reason, scenario=None):
        guard = Counter(base.level, base.at, base.origin, reason) if base else None
        return point(guard), scenario, reason

    if value is None:
        # An empty startup observation is not a new qualified baseline.
        return (point(base), None, "unavailable") if new_session else retain("unavailable")
    assert isinstance(value, Decimal)
    if not base:
        return point(Counter(value, at)), None, None

    changed = marker != last or (marker is None and current.reset != previous.reset)
    # A reset is a dated origin, not an increment. Neither a stale/future
    # marker nor a lone zero licenses subtraction from a depressed level.
    if allow_reset and changed and attested_reset(previous.at, at, marker, rejected):
        return point(Counter(value, at, marker)), None, "reset"
    delta = value - base.level
    if delta < -TOLERANCE:
        if value == 0:
            return retain("unconfirmed_reset")
        if base.broken == "unconfirmed_reset" and not changed and previous.value is not None:
            rise = value - previous.value
            duration = at - previous.at
            if duration <= max_gap and 0 <= rise * HOUR <= max_kw * duration:
                # Conditional on an unproved reset. Not an admissible cell,
                # even if several subsequent rises are physically plausible.
                return retain("unconfirmed_reset", Span(previous.at, at, rise, "unconfirmed_reset"))
        return retain("reversal")
    if delta < 0:
        return retain("jitter" if base.broken in (None, "jitter") else base.broken)
    if new_session and base.broken in (None, "unavailable"):
        # A fresh baseline for the same counter proves no interval across a
        # shutdown. Keep the lower-level veto and reset checks above.
        return point(Counter(value, at, base.origin)), None, "rebase"
    # A missing report breaks support, but cannot make an impossible
    # rise from the last qualified level a new physical origin.
    if delta * HOUR > max_kw * (at - base.at):
        return retain("outlier")
    next_point = point(Counter(value, at, base.origin))
    if previous.value is None:
        return next_point, None, "rebase"
    duration = at - previous.at
    if duration > max_gap:
        return next_point, None, "gap"
    if changed or base.broken not in (None, "jitter"):
        return next_point, None, "rebase"
    if delta * HOUR > max_kw * duration:
        return retain("outlier")
    return next_point, Span(previous.at, at, delta), None


def advance(source: Source, previous: Reading | None, current: Reading,
            max_gap: int, max_kw: Decimal, *, allow_reset=True,
            new_session=False) -> tuple[Reading, Span | None, str | None]:
    """Return the next checkpoint, optionally a supported interval, and a reason."""
    if previous is not None and current.at <= previous.at:
        if current.at == previous.at:
            if (current.value, current.reset) != (previous.value, previous.reset):
                return previous, None, "conflict"
            return previous, None, None
        return previous, None, "late"
    if source.kind == "energy":
        return _counter(previous, current, max_gap, max_kw, allow_reset, new_session)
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
    if source.kind == "power":
        return current, Span(previous.at, current.at, old * duration / HOUR, "estimated_power"), None
    return current, Span(previous.at, current.at, old, "estimated_temperature"), None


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
