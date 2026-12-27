"""Read Home Assistant energy statistics for one Europe/Paris civil day."""

from collections import Counter, defaultdict
from datetime import date, datetime, time as wall_time, timedelta
from decimal import Decimal, ROUND_HALF_EVEN
from functools import lru_cache
from math import isfinite
from time import time
from typing import NamedTuple
from zoneinfo import ZoneInfo

HOUR = 3600
FIVE_MINUTES = 300
UNIT_SCALE = {"Wh": 1000, "kWh": 1_000_000, "MWh": 1_000_000_000}
SQLITE_INT_MAX = (1 << 63) - 1
SOURCE_CHUNK = 24
Span = tuple[int, int, int]
DayRead = dict[str, tuple[list[Span], dict[str, int]]]


class _Point(NamedTuple):
    total: int
    index: int | None
    reset: float | None


async def read_day(hass, day: date, sources: dict[str, str]) -> DayRead:
    """Return closed UTC intervals in micro-kWh and issue counts per source.

    ``gap`` counts missing elapsed five-minute slots. Recorder's metadata
    describes persisted values, even if the configured sensor exposes a
    different convertible unit. A database failure leaves the day retryable.
    """
    if not sources:
        return {}
    try:
        from homeassistant.helpers.recorder import get_instance

        recorder = get_instance(hass)
        return await recorder.async_add_executor_job(_read_day, hass, day, tuple(sources))
    except Exception:
        # A driver exception can contain entity IDs, connection URLs or SQL
        # parameters. Report a retryable failure without that context.
        raise RuntimeError("Recorder statistics read unavailable") from None


def _read_day(hass, day: date, ids: tuple[str, ...]) -> DayRead:
    paris = ZoneInfo("Europe/Paris")
    start = int(datetime.combine(day, wall_time.min, paris).timestamp())
    midnight = int(datetime.combine(day + timedelta(days=1), wall_time.min, paris).timestamp())
    end = max(start, min(midnight, int(time()) // FIVE_MINUTES * FIVE_MINUTES))
    if start == end:
        return {source: ([], {}) for source in ids}
    output = {}
    for offset in range(0, len(ids), SOURCE_CHUNK):
        group = ids[offset:offset + SOURCE_CHUNK]
        rows = _read_rows(hass, group, start, end)
        output.update(_reduce(rows, group, start, end))
    return output


@lru_cache(maxsize=1)
def _statement():
    from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta, StatisticsShortTerm
    from sqlalchemy import bindparam, func, literal, null, select, union_all

    meta = StatisticsMeta

    def projection(table, width):
        return (
            select(meta.statistic_id, meta.source, meta.has_sum, meta.unit_class,
                   meta.unit_of_measurement, literal(width), table.start_ts,
                   table.sum, table.state, table.last_reset_ts)
            .outerjoin(table, (table.metadata_id == meta.id)
                       & (table.start_ts >= bindparam("start") - width)
                       & (table.start_ts < bindparam("end")))
            .where(meta.statistic_id.in_(bindparam("ids", expanding=True)))
        )

    # Core indexes start_ts independently. The oldest retained fine row marks
    # the only hour where a missing fine prefix can be attributed to retention.
    # Include it in the same statement so a concurrent purge cannot split cuts.
    retention = select(null(), null(), null(), null(), null(), literal(0),
                       func.min(StatisticsShortTerm.start_ts), null(), null(), null())
    return union_all(projection(Statistics, HOUR), projection(StatisticsShortTerm, FIVE_MINUTES),
                     retention).limit(bindparam("max_rows"))


def _read_rows(hass, ids: tuple[str, ...], start: int, end: int) -> list:
    from homeassistant.helpers.recorder import session_scope

    # One indexed range per series and resolution, with one predecessor at
    # each resolution. Even a 25-hour day fits in 327 rows per configured ID.
    capacity = len(ids) * (26 + 301) + 1
    params = {"ids": ids, "start": start, "end": end, "max_rows": capacity + 1}
    statement = _statement()
    with session_scope(hass=hass, read_only=True) as session:
        try:
            with session.no_autoflush:
                rows = session.execute(statement, params).all()
        except Exception:
            # Core logs exceptions that escape its session context manager.
            rows = None
    if rows is None or len(rows) > capacity:
        raise RuntimeError("Recorder statistics read unavailable")
    return rows


def _scaled(value, factor: int) -> int | None:
    if value is None:
        return None
    scaled = Decimal(str(value)) * factor
    if not scaled.is_finite() or scaled.copy_abs() > SQLITE_INT_MAX:
        return None
    # Quantize cumulative endpoints before subtraction so consecutive fine
    # deltas telescope to the same amount as the corresponding hourly delta.
    return int(scaled.to_integral_value(rounding=ROUND_HALF_EVEN))


def _reduce(rows, ids: tuple[str, ...], start: int, end: int) -> DayRead:
    metadata = {}
    series = defaultdict(dict)
    problems = defaultdict(Counter)
    retained_from = None
    for source, provider, has_sum, unit_class, unit, width, at, total, state, reset in rows:
        if width == 0:
            retained_from = int(at) if at is not None and isfinite(at) else None
            continue
        eligible = has_sum and unit_class in (None, "energy") and unit in UNIT_SCALE
        metadata[source] = (eligible, provider == "recorder")
        if not eligible or at is None:
            continue
        if not isfinite(at) or at != int(at) or int(at) % width:
            problems[source]["invalid_statistics"] += 1
            continue
        key = source, width
        stamp = int(at)
        cumulative = _scaled(total, UNIT_SCALE[unit])
        if stamp in series[key]:
            cumulative = None
            problems[source]["invalid_statistics"] += 1
        series[key][stamp] = None if cumulative is None else _Point(
            cumulative, _scaled(state, UNIT_SCALE[unit]), reset,
        )

    output = {}
    for source in ids:
        issues = problems[source]
        spans = []
        if source not in metadata:
            issues["missing_statistics"] += 1
        elif not metadata[source][0]:
            issues["unsupported_statistics"] += 1
        else:
            fine = series[source, FIVE_MINUTES]
            hourly = series[source, HOUR]
            local = metadata[source][1]
            for left in range(start, end, HOUR):
                right = min(left + HOUR, end)
                fine_times = range(left, right, FIVE_MINUTES)
                has_fine = any(at in fine for at in fine_times)
                fine_results = {at: _delta(fine, at, FIVE_MINUTES, local) for at in fine_times} if has_fine else {}
                coarse = _delta(hourly, left, HOUR, local) if right - left == HOUR else (None, None)
                use_coarse = coarse[0] is not None and _retention_seam(
                    fine, fine_results, left, right, retained_from, hourly.get(left),
                )
                if not has_fine or use_coarse:
                    value, reason = coarse
                    if value is not None:
                        spans.append((left, right, value))
                    if reason is not None:
                        issues[reason] += 1
                    continue
                for at, (value, reason) in fine_results.items():
                    if value is not None:
                        spans.append((at, at + FIVE_MINUTES, value))
                    if reason is not None:
                        issues[reason] += 1
        uncovered = end - start - sum(right - left for left, right, _ in spans)
        if uncovered:
            issues["gap"] = uncovered // FIVE_MINUTES
        output[source] = spans, dict(issues)
    return output


def _retention_seam(fine, results, start: int, end: int, retained_from: int | None, coarse_end: _Point | None) -> bool:
    if retained_from is None or not start <= retained_from < end or fine.get(retained_from) is None:
        return False
    last_fine = fine.get(end - FIVE_MINUTES)
    if coarse_end is None or last_fine is None or coarse_end.total != last_fine.total:
        return False
    # Recover the hourly total only when the purged prefix explains every
    # missing fine delta. Any break in the retained suffix is kept visible.
    return all(value is not None for at, (value, _) in results.items() if at > retained_from)


def _delta(points, start: int, width: int, local: bool) -> tuple[int | None, str | None]:
    before = points.get(start - width)
    current = points.get(start)
    if before is None or current is None:
        return None, None
    delta = current.total - before.total
    if delta < 0 or current.reset != before.reset:
        return None, "reset"
    if current.reset is not None and current.reset > start:
        return None, "reset"
    if local:
        # Recorder's own sensor statistics contain the matching end index.
        # An external statistic can validly provide only the cumulative sum.
        if before.index is None or current.index is None:
            return None, "invalid_statistics"
        index_delta = current.index - before.index
        if index_delta < 0:
            return None, "reset"
        if abs(index_delta - delta) > 2:
            return None, "index_jump"
    if delta > SQLITE_INT_MAX:
        return None, "index_jump"
    return delta, None
