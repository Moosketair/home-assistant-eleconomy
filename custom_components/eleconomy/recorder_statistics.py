"""Recorder ORM boundary: one read-only statement for metadata and hourly rows."""

from .engine.model import HOUR


class RecorderStatisticsUnavailable(ValueError):
    """The Recorder schema or database could not provide a coherent read."""


def _query(hass, statement):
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
        with session_scope(hass=hass, read_only=True) as session, session.no_autoflush:
            try:
                return session.execute(query).all()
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


def hourly_statistics(hass, entity, start, end):
    """Return presence, series signature and rows from the same SQL result."""
    # start includes the preceding hour needed to compute the first delta.
    hours = (end - start + HOUR - 1) // HOUR
    if not 0 < hours <= 49:
        raise RecorderStatisticsUnavailable("Invalid Recorder hourly window")

    def statement(select, stats, meta):
        return (select(meta.id, meta.source, meta.has_sum, meta.unit_class, meta.unit_of_measurement,
                       stats.start_ts, stats.sum, stats.state, stats.last_reset_ts)
                .outerjoin(stats, (stats.metadata_id == meta.id)
                           & (stats.start_ts >= start / 1_000_000) & (stats.start_ts < end / 1_000_000))
                .where(meta.statistic_id == entity).order_by(stats.start_ts).limit(hours + 1))

    rows = _query(hass, statement)
    if not rows:
        return False, None, ()
    if len(rows) > hours:
        raise RecorderStatisticsUnavailable("Unexpected density in Recorder hourly statistics")
    signature = _signature(*rows[0][:5])
    return True, signature, tuple(
        {"start": at, "sum": total, "state": state, "last_reset": reset}
        for _, _, _, _, _, at, total, state, reset in rows if at is not None and signature
    )
