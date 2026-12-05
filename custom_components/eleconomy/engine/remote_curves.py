"""Persistence and selection shared by gateway curves and local file imports."""

import hashlib
import json
from collections import defaultdict
from datetime import date, timedelta
from fractions import Fraction

from .curves import Interval, QUALITIES
from .evidence import add_evidence, pack, unpack
from .model import HALF, HOUR, day_at, bounds


def _wire(rows):
    return [[p.start, p.end, str(p.kwh), p.quality] for p in rows]


def _items(payload):
    return (Interval(a, b, Fraction(kwh), quality) for a, b, kwh, quality in json.loads(payload))


def digest(curve):
    return hashlib.sha256(json.dumps(_wire(curve.intervals), separators=(",", ":")).encode()).hexdigest()


def _archive(rows, catalog, day):
    groups = {}
    slices = catalog.slices(day)
    if len(slices) > 1:
        for p in rows:
            if p.kwh:
                add_evidence(groups, slices, p.start, p.end, p.kwh)
    return pack(groups)


def _half_profile(rows):
    """Combine exact, contiguous buckets only; never split metered intervals."""
    halves = defaultdict(list)
    long = []
    for p in rows:
        if p.end-p.start >= HALF:
            long.append(p)
        elif p.start//HALF == (p.end-1)//HALF:
            halves[p.start//HALF].append(p)
    for bucket, points in halves.items():
        if sum(p.end-p.start for p in points) == HALF:
            start = bucket*HALF
            long.append(Interval(start, start+HALF, sum((p.kwh for p in points), Fraction()),
                                 max((p.quality for p in points), key=QUALITIES.index)))
    return sorted(long, key=lambda p: p.start)


def store_curves(store, db, rows, origin, now, catalog, *, file_identity=None):
    floor = max(str(day_at(now, store.zone)-timedelta(days=store.policy.half_days)),
                store._setting(db, "half_floor") or "")
    labels = []
    for curve in rows:
        label = str(curve.day)
        last, = db.execute("""SELECT coalesce(max(revision),0) FROM curve_days
                               WHERE day=? AND origin=?""", (label, origin)).fetchone()
        previous = db.execute("""SELECT digest FROM curve_days
                WHERE day=? AND origin=? AND complete=? ORDER BY revision DESC LIMIT 1""",
                              (label, origin, curve.complete)).fetchone()
        fingerprint = digest(curve)
        if previous and previous[0] == fingerprint:
            continue
        revision = last+1
        durations = [p.end-p.start for p in curve.intervals]
        db.execute("""INSERT INTO curve_days(day,origin,revision,digest,quality,kwh,exact_kwh,
            coverage,complete,resolution_min,resolution_max,points,received,evidence,file_identity)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            label, origin, revision, fingerprint, curve.quality, str(curve.kwh), str(curve.exact_kwh), curve.coverage,
            curve.complete, min(durations), max(durations), len(durations), now,
            _archive(curve.intervals, catalog, curve.day), file_identity,
        ))
        if label >= floor:
            cutoff = now-store.policy.raw_hours*HOUR
            compact = min(durations) < HALF and bounds(curve.day, store.zone)[0] < cutoff
            detail = _half_profile(curve.intervals) if compact else curve.intervals
            db.execute("INSERT INTO curve_detail VALUES (?,?,?,?,?)",
                       (label, origin, revision, json.dumps(_wire(detail), separators=(",", ":")), compact))
        labels.append(label)
    return labels


def archive_and_purge(db, catalog, floor, raw_cutoff):
    # Re-evaluate the exact proof at expiry (tariffs may have appeared since ingestion).
    for day, origin, revision, payload, compacted in db.execute(
        """SELECT day,origin,revision,payload,compacted FROM curve_detail JOIN curve_days USING(day,origin,revision)
            WHERE day<? OR (compacted=0 AND resolution_min<? AND day<=?)""",
        (floor, HALF, str(day_at(raw_cutoff, catalog.zone))),
    ):
        local_day = date.fromisoformat(day)
        if day >= floor and bounds(local_day, catalog.zone)[0] >= raw_cutoff:
            continue
        rows = list(_items(payload))
        archive = _archive(rows, catalog, local_day)
        if archive != "[]":
            # Preserve the proof at ingestion. The tariff may have changed
            # before either purge, and it may later be restored or corrected.
            field = "half_evidence" if compacted else "native_expiry_evidence"
            db.execute(f"""UPDATE curve_days SET {field}=? WHERE day=? AND origin=? AND revision=?
                           AND {field}='[]'""",
                       (archive, day, origin, revision))
        if day >= floor:
            db.execute("UPDATE curve_detail SET payload=?,compacted=1 WHERE day=? AND origin=? AND revision=?",
                       (json.dumps(_wire(_half_profile(rows)), separators=(",", ":")), day, origin, revision))
    return db.execute("DELETE FROM curve_detail WHERE day<?", (floor,)).rowcount


def candidates(db, day):
    rows = db.execute("""SELECT origin,revision,kwh,exact_kwh,coverage,complete,quality,
                                resolution_min,resolution_max,points,received,file_identity
        FROM curve_days WHERE day=? AND (complete,revision) IN (
            SELECT d.complete,max(d.revision) FROM curve_days AS d
            WHERE d.day=curve_days.day AND d.origin=curve_days.origin GROUP BY d.complete
        )""", (day,))
    return [dict(zip(("origin", "revision", "value", "exact", "coverage", "complete", "curve_quality",
                      "resolution_min", "resolution_max", "points", "received", "file_identity"), row, strict=True))
            for row in rows]


def preferred(rows):
    return max(rows, key=lambda r: (
        r["complete"], r["origin"] != "file", r["coverage"],
        {"estimated": 0, "unqualified": 1, "measured": 2, "corrected": 3}[r["curve_quality"]],
        r["received"], -r["resolution_max"], r["origin"], r["revision"],
    ), default=None)


def curve_detail(db, day, curve):
    key = str(day), curve["origin"], curve["revision"]
    row = db.execute("SELECT payload,compacted FROM curve_detail WHERE day=? AND origin=? AND revision=?", key).fetchone()
    return (tuple(_items(row[0])), True, bool(row[1])) if row else ((), False, False)


def archived_sets(db, day, curve):
    key = str(day), curve["origin"], curve["revision"]
    row = db.execute("""SELECT evidence,native_expiry_evidence,half_evidence FROM curve_days
        WHERE day=? AND origin=? AND revision=?""", key).fetchone()
    return [tuple(Interval(a, b, kwh, curve["curve_quality"])
                  for a, b, kwh in unpack(payload, Fraction).values())
            for payload in dict.fromkeys(row or ()) if payload != "[]"]
