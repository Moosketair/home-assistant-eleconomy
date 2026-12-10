"""Pure fixtures for the installed HA store, with no Core or Recorder required."""

from custom_components.eleconomy.engine.model import Policy, Thresholds, bounds
from custom_components.eleconomy.nucleus.proofs import Series, cell
from custom_components.eleconomy.nucleus.store import Change
from custom_components.eleconomy.nucleus_ha import HAStore


def store_at(path, zone="Europe/Paris", mode="local", policy=Policy()):
    return HAStore(path, entry_id="test-entry", zone=zone, mode=mode, policy=policy, thresholds=Thresholds())


def configure(store, sources, now):
    return store.configure(sources, now, {}, "", {}, {}, {})


def publish_day(store, epoch, day, origin, spans, **kwargs):
    a, b = bounds(day, store.zone)
    if spans and max(p.end for p in spans) == b:
        store.close(b, era=store.era())
    return store.import_day(epoch, day, origin, spans, **kwargs)


def replace_day(store, epoch, day, origin, spans):
    """Explicit authoritative correction in a test. Ordinary imports only add evidence."""
    scope, series = store.series(epoch, origin)
    cells = tuple(cell(p.start, p.end, p.value,
                       quality={"estimated_power": "estimated", "recorder_unverified": "statistical"}.get(
                           p.quality, p.quality)) for p in spans)
    base = Change(scope, day, series, cells)
    with store.transaction(write=False) as db:
        version, _ = store.series_cells(db, base)
    if spans and max(p.end for p in spans) == bounds(day, store.zone)[1]:
        store.close(bounds(day, store.zone)[1], era=store.era())
    update = Change(scope, day, series, cells, version=version+1, correction=bounds(day, store.zone))
    return store.apply((update,), store.ticket((update,)))


def official(store, day, quantity, version=0, meter="meter"):
    a, b = bounds(day, store.zone)
    store.close(b, era=store.era())
    change = Change("grid", day, Series("conso_api", 0, "official", meter=meter),
                    (cell(a, b, quantity),), version=version, correction=(a, b) if version else None)
    return store.apply((change,), store.ticket((change,)))
