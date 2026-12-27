"""Read-only, bounded adapter for the Recorder interfaces in Core 2026.11.1."""

from contextlib import closing, contextmanager, nullcontext
from datetime import UTC
from decimal import Decimal
from hashlib import sha256
from itertools import chain
import json
from time import monotonic
from types import SimpleNamespace

from .engine.model import (
    HOUR, CounterBoundary, CounterCapacity, CounterWindow, Reading, Source, Span,
    advance, bounds, instant, number, stamp,
)
from .recorder_statistics import RecorderStatisticsUnavailable, hourly_statistics
from .sources import reading

MAX_STATES = 25_000  # per raw source and cut, including counter context
_VETOES = ("reversal", "unconfirmed_reset", "outlier")
RAW_PAGE_SIZE = 512


class RawBudgetExceeded(Exception):
    """The raw cut cannot be reconciled within its observation budget."""


class SnapshotBudgetExceeded(RecorderStatisticsUnavailable):
    """The coherent snapshot ran out of time, rather than losing its authority."""


class SeriesChanged(ValueError):
    """A read cannot use its requested Recorder series authority."""

    def __init__(self, *, present=True):
        self.present = present
        super().__init__("Statistic identity or unit changed during recovery")


class RecorderWindow(dict):
    """Intervals and the signature checked in the same Recorder read."""

    signature = None
    raw_limited = False
    physical_cut = False
    recorder_cut = "separate"
    statistics_stamp = None
    statistical_inputs = ()


def _statistics_stamp(signature, rows, since):
    # Created timestamps do not change on HA's updates of existing rows.
    # Compare the inputs to the hourly reduction, never the number of rows.
    # hourly_statistics attaches the effective ancestral guard to the first
    # row. An older correction can change it without changing either endpoint.
    return sha256(repr((signature, since, rows)).encode()).digest()


def statistics_stamps(hass, windows, zone):
    """Cheap change detection only; each window includes its hourly predecessor."""
    if not 0 < len(windows) <= 24:
        raise ValueError("Invalid Recorder snapshot size")
    output, prefixes = {}, {}
    with _mixed_cut(hass) as session:
        for lane, day, since in windows:
            start, end = bounds(day, zone)
            _, signature, rows = hourly_statistics(hass, lane.entity, start-HOUR, end, since=since,
                                                   session=session, prefixes=prefixes)
            output[lane.role, day] = _statistics_stamp(signature, rows, since)
    return output


def fetch_batch(hass, requests):
    """One bounded Recorder snapshot, including every linked lane of a civil day."""
    if not 0 < len(requests) <= 24:
        raise ValueError("Invalid Recorder snapshot size")
    results = []
    prefixes = {}
    with _mixed_cut(hass) as session:
        for reader, args, options in requests:
            try:
                results.append(reader(*args, **options, session=session, prefixes=prefixes))
            except SeriesChanged as err:
                results.append(err)
    # Bind the actual evidence, including identity and signature. Re-reading
    # identical evidence must not create another durable revision.
    days = {}
    for (_, args, _), result in zip(requests, results, strict=True):
        source, day = args[1], args[3]
        if (isinstance(result, RecorderWindow) and result and
                (source.role == "energy" or source.role.startswith("tariff:"))):
            days.setdefault(day, []).append((source, result))
    for lanes in days.values():
        if len(lanes) < 2:
            continue
        evidence = sorted((s.role, s, w.signature, dict(w)) for s, w in lanes)
        cut = sha256(repr(evidence).encode()).hexdigest()
        for _, window in lanes:
            window.recorder_cut = cut
    return results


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


def state_spans(states, source, policy, start, end, runs, *, since=None, previous=None, rejected=None,
                qualified=None):
    result = []
    floor = start if since is None else since
    frontier = previous
    if qualified is None:
        qualified = set()
    # Midnight is also the preceding cut's inclusive physical endpoint.
    # The checkpoint carries its point decision even after native purge.
    if (rejected is not None and previous and previous.at == start and previous.value is not None
            and previous.counter and previous.counter.broken in _VETOES):
        rejected.add((start//HOUR, previous.value))
    for state in states:
        at = stamp(state.last_updated)
        if not floor <= at <= end:
            continue
        missing_frontier = frontier is not None and at > frontier.at
        # Reduce against the complete checkpoint, including any unresolved
        # outlier. Only observations in this cut can support a new interval
        # or attest a reset between two observations.
        frontier = None
        previous, span, reason = advance(
            source, previous, reading(state, source, at),
            policy.energy_gap if source.kind == "energy" else policy.power_gap, policy.max_kw,
            allow_reset=not missing_frontier,
        )
        if reason in ("conflict", "late"):
            raise ValueError("Inconsistent Recorder observation order or identity")
        if (rejected is not None and previous.value is not None
                and (at >= start-HOUR or (at//HOUR, previous.value) in rejected)):
            # An outlier disqualifies an observation at an instant. HA's
            # hourly premise does not identify that instant. Only the
            # actual qualified counter (never a retained veto) can clear it.
            premise = at//HOUR, previous.value
            if reason in _VETOES:
                rejected.add(premise)
            elif (guard := previous.counter) and guard.at == at and guard.level == previous.value:
                qualified.add(premise)
        if (not missing_frontier and span and span.admissible and start <= span.start
                and any(left <= span.start < span.end <= right for left, right in runs)):
            # Recorder omits unchanged reports; it is not evidence that a W sensor
            # reported throughout the day. Keep the bounded rectangle as an estimate.
            result.append(span)
    if rejected is not None:
        rejected.difference_update(qualified)
    return tuple(result), previous


@contextmanager
def _mixed_cut(hass):
    """Keep raw pages, metadata and statistics on one read-only snapshot."""
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy.exc import SQLAlchemyError

    try:
        with session_scope(hass=hass, read_only=True) as session:
            if session.in_transaction():
                raise RecorderStatisticsUnavailable("Recorder reader already in use")
            dialect = session.get_bind().dialect.name
            if dialect == "sqlite":
                conn = session.connection()
                # Legacy sqlite3 transaction control does not start a
                # database transaction for SELECT, even in an ORM transaction.
                if not conn.connection.driver_connection.in_transaction:
                    conn.exec_driver_sql("BEGIN")
            else:
                session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            session.info["eleconomy_deadline"] = monotonic() + .5
            yield session
            _check_snapshot_budget(session)
    except SQLAlchemyError:
        raise RecorderStatisticsUnavailable("Recorder read snapshot unavailable") from None


def _check_snapshot_budget(session):
    if monotonic() >= session.info.get("eleconomy_deadline", float("inf")):
        raise SnapshotBudgetExceeded("Recorder read exceeded snapshot budget")


def _raw_states(hass, entity, start, end, *, session=None, window_start=None):
    """Page one ordered SQL result, so mutations between pages cannot splice a chain."""
    from homeassistant.components.recorder.db_schema import StateAttributes, States, StatesMeta
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import select

    statement = (
        select(States.last_updated_ts, States.state, StateAttributes.shared_attrs)
        .join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
        .outerjoin(StateAttributes, StateAttributes.attributes_id == States.attributes_id)
        .where(StatesMeta.entity_id == entity, States.last_updated_ts >= start / 1_000_000,
               States.last_updated_ts <= end / 1_000_000)
        .order_by(States.last_updated_ts, States.state_id)
        .execution_options(yield_per=RAW_PAGE_SIZE)
    )
    window_start = max(start, window_start) if window_start is not None else start
    count = prefix = 0
    last_attrs = attributes = None
    scope = nullcontext(session) if session is not None else session_scope(hass=hass, read_only=True)
    with scope as reader:
        # Reject a dense day before materializing its observations. Context
        # before this day is reduced to a single guard on the same snapshot.
        overflow = (select(States.state_id).join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
                    .where(StatesMeta.entity_id == entity, States.last_updated_ts >= window_start/1_000_000,
                           States.last_updated_ts <= end/1_000_000).offset(MAX_STATES).limit(1))
        if reader.execute(overflow).first():
            raise RawBudgetExceeded
        last_value = pending = None
        with reader.execute(statement) as result:
            for page in result.partitions():
                _check_snapshot_budget(reader)
                for at, value, attrs in page:
                    ts = round(at*1_000_000)
                    if ts < window_start:
                        prefix += 1
                        # The prefix cannot supply intervals. For an exact
                        # plateau keep its first and final observation, never
                        # coalescing a marker, attribute change or day sample.
                        if (attributes is not None and not attributes.get("last_reset")
                                and attrs == last_attrs and value == last_value):
                            pending = ts
                            continue
                    else:
                        count += 1
                    if pending is not None:
                        yield SimpleNamespace(last_updated=instant(pending), state=last_value, attributes=attributes)
                        pending = None
                    if attrs != last_attrs or attributes is None:
                        attributes = json.loads(attrs) if attrs else {}
                        last_attrs = attrs
                    last_value = value
                    yield SimpleNamespace(last_updated=instant(ts), state=value, attributes=attributes)
        if pending is not None:
            yield SimpleNamespace(last_updated=instant(pending), state=last_value, attributes=attributes)
    if count + bool(prefix) > MAX_STATES or (not count and prefix > MAX_STATES):
        raise RawBudgetExceeded


def statistical_spans(rows, unit, start, end, max_kw: Decimal, since: int, *, check_reset=False,
                      rejected_levels=(), levels=None):
    previous = None
    checkpoint = None
    source = Source("energy", "statistics", "statistics", "energy", "", semantics="total_increasing")
    scale = {"Wh": Decimal("0.001"), "kWh": Decimal(1), "MWh": Decimal(1000)}[unit]
    for row in rows:
        prefix = check_reset and "prior_level" in row
        if prefix:
            prior_at, prior_level, prior_reset = row["prior_level"]
            checkpoint = Reading(round(prior_at*1_000_000), number(prior_level)*scale,
                                 instant(round(number(prior_reset)*1_000_000)).isoformat()
                                 if prior_reset is not None else None)
        rejected = row.get("rejected_resets", ()) if check_reset else ()
        try:
            if row.get("unit_of_measurement", unit) != unit:
                raise ValueError("Mixed statistic units")
            at = round(row["start"] * 1_000_000)
            if at < since:
                continue
            if at % HOUR:
                raise ValueError("Invalid hourly statistics")
            reset = row.get("last_reset") if check_reset else None
            if reset is not None:
                reset_at = round(number(reset)*1_000_000)
                reset = instant(reset_at).isoformat()
                if row.get("rejected_reset"):
                    rejected = (*rejected, reset_at)
        except (KeyError, TypeError, ValueError, ArithmeticError):
            previous = None
            continue
        state = None
        if check_reset:
            try:
                state = number(row["state"]) * scale
                if state < 0:
                    state = None
            except (KeyError, ValueError):
                pass
            checkpoint, physical, reason = advance(source, checkpoint,
                                                   Reading(at, state, reset, rejected_resets=rejected), HOUR, max_kw,
                                                   allow_reset=not prefix or row.get("attested_reset", False))
            if reason in ("conflict", "late") or (previous and previous[0] == at):
                raise ValueError("Duplicate or unordered hourly statistics")
            if state is None:
                previous = None
                continue
            if levels is not None:
                levels[at//HOUR] = state
        try:
            # A normalized HA statistical sum need not be positive (only its delta).
            value = number(row["sum"]) * scale
        except (KeyError, ValueError):
            previous = None
            continue
        if check_reset:
            # An isolated upward discontinuity can start a new *estimated*
            # pair only if the next two sums and levels corroborate it.
            if (reason == "outlier" and previous and previous[2] is not None
                    and previous[2] > checkpoint.counter.level and state >= previous[2]
                    and reset == previous[3] and at - previous[0] == HOUR
                    and abs(value-previous[1] - (state-previous[2])) <= Decimal("0.000001")
                    and 0 <= value-previous[1] <= max_kw):
                baseline = Reading(previous[0], previous[2], reset, rejected_resets=checkpoint.rejected_resets)
                checkpoint, physical, _ = advance(source, baseline, Reading(at, state, reset), HOUR, max_kw)
        if (previous is not None and previous[0] >= since
                and at - previous[0] == HOUR and start <= at and at + HOUR <= end):
            delta = value - previous[1]
            if (0 <= delta <= max_kw and (previous[0]//HOUR, previous[2]) not in rejected_levels
                    and (at//HOUR, state) not in rejected_levels and (not check_reset or
                    (physical and physical.admissible and abs(delta - physical.value) <= Decimal("0.000001")))):
                yield Span(at, at + HOUR, delta, "recorder_unverified")
        previous = at, value, state, reset


def fetch(hass, source, policy, day, zone, raw_days, since, tariff=False, *, until=None, expected_series=None,
          counter_boundary=None, load_counter_boundary=None, session=None, prefixes=None, fingerprint=False):
    """Runs on Recorder's executor. Never writes HA history."""
    from homeassistant.components.recorder import get_instance

    start, end = bounds(day, zone, 6 if tariff else 0)
    if until is not None:
        end = min(end, until)
    results = RecorderWindow()
    if max(start, since) >= end:
        return results
    runs = []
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
    read_raw = any(a < end and b > start for a, b in runs)
    if read_raw and source.kind == "energy" and load_counter_boundary is not None:
        counter_boundary = load_counter_boundary()
    continuing = bool(counter_boundary and day == counter_boundary.day and counter_boundary.pending)
    raw_end = end
    if continuing:
        # A partial cut can settle only its unfinished hour. Keep the
        # already sealed physical coverage and never replay the whole day.
        raw_end = (counter_boundary.pending[0][0]+1)*HOUR
        read_raw = read_raw and end >= raw_end
    if counter_boundary and ((day <= counter_boundary.day and not continuing) or since > counter_boundary.point.at):
        # An older window cannot enlarge a previous decision. If the
        # authority moved past the checkpoint, it cannot warrant a base.
        read_raw = False
    mixed = source.kind == "energy" and (read_raw or since < start-HOUR)
    rejected = set()
    with _mixed_cut(hass) if mixed and session is None else nullcontext(session) as session:
        if read_raw:
            qualified = set()
            if counter_boundary:
                rejected.update(counter_boundary.pending)
                if counter_boundary.qualified:
                    hour = counter_boundary.pending[0][0]
                    qualified.update((hour, level) for level in counter_boundary.qualified)
            earliest = max(start, since)
            # Rebuild the guard, never the contribution, from the authorised
            # prefix. Even an unclean run can contain an opposing level.
            if source.kind == "energy":
                lower = min(stamp(run.start if run.start.tzinfo else run.start.replace(tzinfo=UTC))
                            for run in (first, current) if run is not None)
                earliest = max(since, lower)
                if counter_boundary:
                    earliest = max(earliest, counter_boundary.point.at)
            last_raw = raw_end-1 if continuing else raw_end
            try:
                with closing(_raw_states(hass, source.entity, earliest, last_raw, session=session,
                                         window_start=start)) as states:
                    first_point = next(states, None)
                    previous = counter_boundary.point if counter_boundary else None
                    carry = bool(rejected or (previous and previous.at == start and previous.counter
                                              and previous.counter.broken in _VETOES))
                    if first_point is not None or carry:
                        stream = chain((first_point,), states) if first_point is not None else ()
                        spans, checkpoint = state_spans(stream, source, policy, max(start, since), raw_end, runs,
                                                        since=since, rejected=rejected, previous=previous,
                                                        qualified=qualified)
            except (RawBudgetExceeded, CounterCapacity):
                results.raw_limited = True
                rejected.clear()
            else:
                if first_point is not None or carry:
                    if checkpoint is not None and source.kind == "energy":
                        # The inclusive endpoint starts the next bucket at an
                        # exact hour. Settle its evidence only once that bucket closes.
                        pending = tuple(sorted(p for p in rejected if (p[0]+1)*HOUR > raw_end))
                        rejected.difference_update(pending)
                        kept = tuple(sorted(q for h, q in qualified if h == pending[0][0])) if pending else ()
                        results.physical_cut = CounterWindow(
                            counter_boundary, CounterBoundary(day, checkpoint, pending, kept))
                    if spans and not continuing:
                        results["recorder"] = spans
        if source.kind == "energy":
            options = {"session": session} if session is not None else {}
            if prefixes is not None:
                options["prefixes"] = prefixes
            present, signature, stats = hourly_statistics(hass, source.entity, start-HOUR, end, since=since, **options)
            if expected_series is not None and signature != expected_series:
                raise SeriesChanged(present=present)
            if signature:
                results.signature = signature
            if fingerprint:
                results.statistics_stamp = _statistics_stamp(signature, stats, since)
    if source.kind == "energy" and signature and stats:
        results.levels = {}
        spans = tuple(statistical_spans(stats, signature[1], start, end, policy.max_kw, since,
                                        check_reset=True, levels=results.levels))
        results.statistical_inputs = spans
        if rejected:
            denied = {hour for hour, level in results.levels.items() if (hour, level) in rejected}
            spans = tuple(p for p in spans if p.start//HOUR not in denied and p.start//HOUR-1 not in denied)
        if spans:
            results["statistics"] = spans
    if results.physical_cut and rejected:
        # A previously published cell can still depend on this raw level
        # after Recorder has replaced or purged its hourly rows.
        cut = results.physical_cut
        results.physical_cut = CounterWindow(cut.predecessor, cut.closing, tuple(sorted(rejected)))
    return results


def fetch_current(hass, source, policy, day, zone, raw, since, until, **options):
    if not raw:
        if load := options.pop("load_counter_boundary", None):
            options["counter_boundary"] = load()
        boundary = options.get("counter_boundary")
        raw = bool(boundary and boundary.pending and until >= (boundary.pending[0][0]+1)*HOUR)
    return fetch(hass, source, policy, day, zone, raw, since, until=until, **options)
