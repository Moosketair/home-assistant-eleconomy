"""Recorder ORM boundary: one read-only snapshot for metadata and hourly rows."""

from contextlib import nullcontext
from functools import lru_cache

from .engine.model import HOUR, CounterCapacity, attested_reset, number


class RecorderStatisticsUnavailable(ValueError):
    """The Recorder schema or database could not provide a coherent read."""


def _query(hass, statement, parameters=None, *, session=None):
    # Keep HA's private models and SQLAlchemy local to this optional adapter.
    # Never fall back to another reader if the projection is not available.
    try:
        from sqlalchemy import select
        from sqlalchemy.exc import SQLAlchemyError
        from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta
        from homeassistant.helpers.recorder import session_scope
    except ImportError:
        raise RecorderStatisticsUnavailable("Recorder statistics models unavailable") from None

    try:
        query = statement(select, Statistics, StatisticsMeta)
        scope = nullcontext(session) if session is not None else session_scope(hass=hass, read_only=True)
        with scope as reader, reader.no_autoflush:
            try:
                return reader.execute(query, parameters).all()
            except SQLAlchemyError:
                # Do not log bound entity names or other database details.
                pass
    except (AttributeError, SQLAlchemyError):
        pass
    raise RecorderStatisticsUnavailable("Recorder statistics read unavailable")


def _signature(metadata_id, source, has_sum, unit_class, unit):
    if (type(metadata_id) is int and metadata_id > 0 and source == "recorder"
            and has_sum and unit_class in ("energy", None) and unit in ("Wh", "kWh", "MWh")):
        return [metadata_id, unit]
    return None


def inventory(hass, entities, *, latest=False):
    """Planning/attestation only; never used to assign an identity to rows."""
    if not entities:
        return {}

    def statement(select, stats, meta):
        query = select(meta.statistic_id, meta.id, meta.source, meta.has_sum, meta.unit_class,
                       meta.unit_of_measurement).where(meta.statistic_id.in_(entities))
        if latest:
            # A later row without a sum must not hide an older usable series.
            last = (select(stats.start_ts)
                    .where(stats.metadata_id == meta.id, stats.start_ts.is_not(None), stats.sum.is_not(None))
                    .order_by(stats.start_ts.desc()).limit(1))
            query = query.add_columns(last.scalar_subquery())
        return query

    output = {}
    for entity, metadata_id, source, has_sum, unit_class, unit, *last in _query(hass, statement):
        signature = _signature(metadata_id, source, has_sum, unit_class, unit)
        if latest:
            start = round(last[0] * 1_000_000) if signature and last[0] is not None else None
            output[entity] = ("eligible" if start is not None else "no_history" if signature else
                              "unsupported_statistics", signature, start)
        elif signature:
            output[entity] = signature
    return output


@lru_cache(maxsize=1)
def _hourly_projection(select, stats, meta):
    from sqlalchemy import bindparam

    return (select(meta.id, meta.source, meta.has_sum, meta.unit_class, meta.unit_of_measurement,
                   stats.start_ts, stats.sum, stats.state, stats.last_reset_ts)
            .outerjoin(stats, (stats.metadata_id == meta.id) & (stats.start_ts >= bindparam("lower"))
                       & (stats.start_ts < bindparam("upper")))
            .where(meta.statistic_id == bindparam("entity")).order_by(stats.start_ts).limit(bindparam("bound")))


@lru_cache(maxsize=1)
def _prefix_projection(select, stats, meta):
    from sqlalchemy import bindparam

    history = (stats.metadata_id == bindparam("series"), stats.start_ts >= bindparam("fence"),
               stats.start_ts < bindparam("lower"))
    high = (select(stats.start_ts, stats.state).where(*history, stats.state.is_not(None))
            .order_by(stats.state.desc(), stats.start_ts.desc()).limit(1).subquery())
    # A reset can appear even on a row with an unavailable index.
    markers = select(stats.last_reset_ts).where(*history, stats.last_reset_ts.is_not(None)).exists()
    last = select(stats.start_ts).where(*history).order_by(stats.start_ts.desc()).limit(1).scalar_subquery()
    return select(high.c.start_ts, high.c.state, markers, last)


def _extend_guard(guard, rows):
    """Keep the maximum since the last witnessed origin, never an old sum."""
    high, last, pending = guard
    rejected = set(pending)
    raw_marker = marker = None
    for start, state, reset in rows:
        at = round(start*1_000_000)
        if at % HOUR or (last is not None and at <= last):
            raise RecorderStatisticsUnavailable("Invalid Recorder prefix order")
        if reset != raw_marker:
            marker = round(number(reset)*1_000_000) if reset is not None else None
            raw_marker = reset
        if marker is not None and marker > at:
            rejected.add(marker)
        if state is not None and state >= 0:
            if last is not None and attested_reset(last, at, marker, rejected):
                number(state)  # an invalid level cannot remove the prior veto
                high = None
            if high is None or state >= high[1]:
                high = start, state, reset
        if rejected:
            rejected = {t for t in rejected if t > at}
            if len(rejected) > 256:
                raise CounterCapacity("Too many unresolved future reset markers")
        last = at
    return high, last, tuple(sorted(rejected))


def _read_guard(hass, session, metadata_id, since, lower):
    if session is None:
        raise RecorderStatisticsUnavailable("Prefix requires a shared Recorder reader")
    rows = _query(hass, _prefix_projection, {"series": metadata_id, "fence": since/1_000_000,
                                             "lower": lower/1_000_000}, session=session)
    if rows:
        at, state, markers, last = rows[0]
        if not markers:
            return (at, state, None), round(last*1_000_000), ()

    # A maximum alone cannot distinguish a valid origin from a future
    # declaration, even when every earlier level was unavailable.
    from sqlalchemy import select
    from homeassistant.components.recorder.db_schema import Statistics as stats

    statement = (select(stats.start_ts, stats.state, stats.last_reset_ts)
                 .where(stats.metadata_id == metadata_id, stats.start_ts >= since / 1_000_000,
                        stats.start_ts < lower / 1_000_000)
                 .order_by(stats.start_ts).execution_options(yield_per=512))
    with session.execute(statement) as result:
        return _extend_guard((None, None, ()), result)


def hourly_statistics(hass, entity, start, end, *, since=None, session=None, prefixes=None):
    """Return presence, series signature and rows from the same SQL result."""
    # start includes the preceding hour needed to compute the first delta.
    hours = (end - start + HOUR - 1) // HOUR
    if not 0 < hours <= 49:
        raise RecorderStatisticsUnavailable("Invalid Recorder hourly window")

    # This map lives only for the duration of one physical transaction.
    # The last hour of a day is the next window's first sample, not a guard.
    previous = prefixes.get((entity, since, start)) if prefixes is not None else None
    parameters = {"entity": entity, "lower": start / 1_000_000, "upper": end / 1_000_000, "bound": hours + 1}
    rows = _query(hass, _hourly_projection, parameters, session=session)
    if not rows:
        return False, None, ()
    if len(rows) > hours:
        raise RecorderStatisticsUnavailable("Unexpected density in Recorder hourly statistics")
    signature = _signature(*rows[0][:5])
    if previous and previous[0] != signature:
        raise RecorderStatisticsUnavailable("Recorder series changed within snapshot")
    samples = tuple(
        {"start": at, "sum": total, "state": state, "last_reset": reset}
        for _, _, _, _, _, at, total, state, reset in rows if at is not None and signature
    )
    if len(samples) < 2 or since is None:
        # A single sum cannot prove a delta. In particular there is no
        # reason to pin the Recorder WAL while scanning its entire history.
        return True, signature, samples
    guard = previous[1] if previous else (None, None, ())
    if since < start and not previous:
        guard = _read_guard(hass, session, signature[0], since, start)
    high, last, rejected = guard
    first = samples[0]
    if high:
        first["prior_level"] = high
        if first["last_reset"] is not None:
            # Only the immediate predecessor can attest the first transition.
            marker = round(number(first["last_reset"])*1_000_000)
            first["attested_reset"] = attested_reset(last, round(first["start"]*1_000_000), marker, rejected)
    if rejected:
        first["rejected_resets"] = rejected
    if prefixes is not None:
        extend = ((r["start"], r["state"], r["last_reset"]) for r in samples
                  if since <= r["start"]*1_000_000 < end-HOUR)
        prefixes[entity, since, end-HOUR] = signature, _extend_guard(guard, extend)
    return True, signature, samples
