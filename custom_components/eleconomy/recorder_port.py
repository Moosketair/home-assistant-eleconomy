"""Read-only, bounded adapter for the Recorder interfaces in Core 2026.11.1."""

from datetime import UTC
from decimal import Decimal

from .engine.model import HOUR, Span, advance, bounds, instant, number, stamp
from .sources import reading

MAX_STATES = 25_000  # per source per civil day; discard the whole overflowing snapshot


class SeriesChanged(ValueError):
    """A read cannot use its requested Recorder series authority."""

    def __init__(self, *, present=True):
        self.present = present
        super().__init__("Statistic identity or unit changed during recovery")


class RecorderWindow(dict):
    """Intervals and the signature checked in the same Recorder read."""

    signature = None


def recent_period_states(hass, entity, since, now):
    """At most one day of significant changes, for editable suggestions only."""
    from homeassistant.components.recorder.history import get_significant_states

    start = max(since, now - 24 * HOUR)
    if start >= now:
        return ()
    rows = get_significant_states(
        hass, instant(start), instant(now), [entity], include_start_time_state=False,
        significant_changes_only=True,
    ).get(entity, ())
    if len(rows) > MAX_STATES:
        return ()
    return tuple(dict.fromkeys(row.state for row in reversed(rows)
                               if not row.attributes.get("restored")))[:64]


def power_samples(hass, source, start, end, gap, max_kw):
    """Observed active power only, within the current Recorder run and identity fence.

    Invalid states and long pauses generate explicit breaks. A dense window is
    reduced by selecting observed points, never by filling missing time bins.
    """
    from homeassistant.components.recorder.history import get_significant_states
    from homeassistant.components.recorder import get_instance

    run = get_instance(hass).recorder_runs_manager.current
    if run is None:
        return []
    start = max(start, stamp(run.start))
    samples = []
    previous = None
    count = 0
    for left in range(start, end, HOUR):
        right = min(end, left + HOUR)
        chunk = get_significant_states(
            hass, instant(left - 1), instant(right), [source.entity],
            include_start_time_state=False, significant_changes_only=False,
        ).get(source.entity, ())
        count += len(chunk)
        if count > MAX_STATES:
            raise ValueError("Recorder history too dense for one day")
        for state in chunk:
            at = stamp(state.last_updated)
            point = reading(state, source, at)
            if point.value is None or point.value > max_kw:
                previous = None
                continue
            samples.append({"at": at, "watts": str(point.value * 1000),
                            "break": previous is None or at - previous > gap})
            previous = at
    step = (len(samples) + 599) // 600
    if step <= 1:
        return samples
    return [{**samples[i], "break": any(p["break"] for p in samples[max(0, i-step+1):i+1])}
            for i in range(0, len(samples), step)]


def state_spans(states, source, policy, start, end, runs):
    previous = None
    for state in states:
        at = stamp(state.last_updated)
        if not start <= at <= end:
            continue
        previous, span, _ = advance(
            source, previous, reading(state, source, at),
            policy.energy_gap if source.kind == "energy" else policy.power_gap, policy.max_kw,
        )
        if span and any(left <= span.start < span.end <= right for left, right in runs):
            # Recorder omits unchanged reports; it is not evidence that a W sensor
            # reported throughout the day. Keep the bounded rectangle as an estimate.
            yield span


def statistics_unit(meta, entity):
    info = meta.get(entity, (None, {}))[1]
    unit = info.get("unit_of_measurement")
    if (info.get("source") == "recorder" and info.get("has_sum")
            and info.get("unit_class") in ("energy", None) and unit in ("Wh", "kWh", "MWh")):
        return unit
    return None


def statistical_spans(rows, unit, start, end, max_kw: Decimal, since: int, *, check_reset=False):
    previous = None
    scale = {"Wh": Decimal("0.001"), "kWh": Decimal(1), "MWh": Decimal(1000)}[unit]
    for row in rows:
        try:
            if row.get("unit_of_measurement", unit) != unit:
                raise ValueError("Mixed statistic units")
            at = round(row["start"] * 1_000_000)
            # A normalized HA statistical sum need not be positive (only its delta).
            value = number(row["sum"]) * scale
            state = number(row["state"]) * scale if check_reset else None
            reset = row.get("last_reset") if check_reset else None
        except (KeyError, TypeError, ValueError, ArithmeticError):
            previous = None
            continue
        if (previous is not None and previous[0] >= since
                and at - previous[0] == HOUR and start <= at and at + HOUR <= end):
            delta = value - previous[1]
            if (0 <= delta <= max_kw and (not check_reset or
                    (reset == previous[3] and state >= previous[2]
                     and abs(delta - (state - previous[2])) <= Decimal("0.000001")))):
                yield Span(at, at + HOUR, delta, "recorder_unverified")
        previous = at, value, state, reset


def fetch(hass, source, policy, day, zone, raw_days, since, tariff=False, *, until=None, expected_series=None):
    """Runs on Recorder's executor. Never accesses SQL tables or writes HA history."""
    from homeassistant.components.recorder.history import get_significant_states
    from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period
    from homeassistant.components.recorder import get_instance

    start, end = bounds(day, zone, 6 if tariff else 0)
    if until is not None:
        end = min(end, until)
    results = RecorderWindow()
    if max(start, since) >= end:
        return results
    if raw_days and source.kind != "period":
        manager = get_instance(hass).recorder_runs_manager
        # Core has no public bounded enumeration of internal restarts. Only
        # use intervals fully inside a known uninterrupted Recorder run.
        current, first = manager.current, manager.first
        runs = [(stamp(current.start), end)] if current is not None else []
        if first is not None and first.end and not first.closed_incorrect:
            # Recorder writes these bounds in UTC. SQLite returns persisted
            # DATETIME values without an offset, unlike the in-memory run.
            runs.append(tuple(stamp(t if t.tzinfo is not None else t.replace(tzinfo=UTC))
                              for t in (first.start, first.end)))
        # Bound each Recorder query to one physical hour. Keep one actual copy
        # of samples at shared boundaries (the HA helper uses strict endpoints).
        states = []
        earliest = start + max(0, (since-start)//HOUR)*HOUR
        for at in range(earliest, end, HOUR):
            if not any(left < min(end, at + HOUR) and right >= at for left, right in runs):
                continue
            stop = min(end, at + HOUR)
            chunk = get_significant_states(
                hass, instant(at - 1), instant(stop + (stop == end)), [source.entity],
                include_start_time_state=False, significant_changes_only=False,
            ).get(source.entity, ())
            if len(states) + len(chunk) > MAX_STATES:
                raise ValueError("Recorder history too dense for one day")
            states.extend(chunk)
        spans = tuple(state_spans(states, source, policy, max(start, since), end, runs))
        if spans:
            results["recorder"] = spans
    if source.kind == "energy":
        ids = {source.entity}
        meta = get_metadata(hass, statistic_ids=ids)
        unit = statistics_unit(meta, source.entity)
        if expected_series is not None and (unit is None or [meta[source.entity][0], unit] != expected_series):
            raise SeriesChanged(present=source.entity in meta)
        if unit is not None:
            stats = statistics_during_period(
                hass, instant(start - HOUR), instant(end), ids, "hour", {"energy": unit}, {"sum", "state", "last_reset"},
            ).get(source.entity, ())
            current = get_metadata(hass, statistic_ids=ids)
            if statistics_unit(current, source.entity) != unit or current[source.entity][0] != meta[source.entity][0]:
                raise SeriesChanged(present=source.entity in current)
            results.signature = [meta[source.entity][0], unit]
            spans = tuple(statistical_spans(stats, unit, start, end, policy.max_kw, since, check_reset=True))
            if spans:
                results["statistics"] = spans
    return results


def fetch_current(hass, source, policy, day, zone, raw, since, until, **options):
    return fetch(hass, source, policy, day, zone, raw, since, until=until, **options)
