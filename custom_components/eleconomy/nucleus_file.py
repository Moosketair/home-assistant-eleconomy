"""Use the existing CSV decoder and confirmation, with nucleus evidence."""

from dataclasses import replace
from datetime import timedelta
import json
from uuid import uuid4

from .engine.file_import import FileImport
from .engine.model import bounds
from .nucleus.proofs import Series, unpack
from .nucleus.store import Change
from .nucleus_remote import historical_cells, publish_units


class NucleusFile(FileImport):
    def _plan(self, store, db, rows, kind, meter, correct):
        curve = kind == "curve"
        origin = "filecurve" if curve else "file"
        salt = store._get(db, "remote_salt")
        bound = store._get(db, "remote_meter")
        floor = store._automatic_floor(db)
        decisions, snapshot = {}, []
        from .engine.remote_sync import RemoteLedger

        if bound is not None and (salt is None or bound != RemoteLedger._digest(salt, meter)):
            raise ValueError("Different file meter")
        series = Series("file", 0, origin, meter=bound or "")
        for day, sample in sorted(rows.items()):
            a, b = bounds(day, store.zone)
            key = ("grid", str(day), 0)
            revision, main, local, _, comparison = store._published(db, key, a)
            candidates = (*main.native, *main.alternative, *comparison)
            for raw, in db.execute("SELECT payload FROM packets WHERE (scope,day,bridge)=(?,?,?)"
                                   " AND payload IS NOT NULL", key):
                candidates += unpack(json.loads(raw), a)
            remote = any(g.series.origin in ("official", "curve") for g in candidates)
            cells = historical_cells(store.zone, day, sample, curve=curve, declared=True)
            change = Change("grid", day, series, cells)
            version, own = store.series_cells(db, change)
            _, other = store.series_cells(db, replace(change, series=replace(
                series, origin="file" if curve else "filecurve")))
            official = main.native and main.native[0].series.origin in ("official", "curve")
            partial_scope = any(c.start < floor for c in cells)
            if partial_scope:
                decision = "conflict"
            elif own:
                decision = ("duplicate" if cells == own else
                             "new" if correct and not remote and (not curve or sample.complete) else "conflict")
            elif remote:
                decision = ("redundant" if official and (not curve or sample.complete) and main.support == ((a, b),)
                            and main.kwh == sum(c.kwh for c in cells) else "conflict")
            elif other or any(g.series.origin in ("file", "filecurve") for g in main.native):
                decision = "conflict"
            else:
                decision = "new"
            local_overlap = bool(local.native or main.native and main.native[0].series.origin in
                                 ("direct", "recorder", "statistics"))
            decisions[day] = decision
            snapshot.append((str(day), revision, decision, bool(main.native) or remote, local_overlap, version,
                             tuple((c.support, str(c.kwh)) for c in own)))
        return decisions, snapshot

    def _commit(self, store, db, rows, kind, now, identity, accepted, token, bound, correct, decisions):
        curve = kind == "curve"
        origin = "filecurve" if curve else "file"
        units = {day: ((), "excluded" if outcome == "conflict" else outcome)
                 for day, outcome in decisions.items() if outcome != "new"}
        first, last = min(rows), max(rows)
        for offset in range((last-first).days+1):
            day = first+timedelta(days=offset)
            if day not in rows:
                units[day] = (), "missing"
        series = Series("file", 0, origin, meter=bound or "")
        for day in accepted:
            cells = historical_cells(store.zone, day, rows[day], curve=curve, declared=True)
            change = Change("grid", day, series, cells)
            version, old = store.series_cells(db, change)
            if old:
                if not correct:
                    raise ValueError("Explicit correction required")
                change = replace(change, version=version+1, correction=bounds(day, store.zone))
            units[day] = ((change,), "partial" if curve and not rows[day].complete else "ok")
        publish_units(store, db, "file:"+uuid4().hex, "file", "file", units)
