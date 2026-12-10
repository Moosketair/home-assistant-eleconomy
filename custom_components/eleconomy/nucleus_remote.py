"""Reuse gateway transport/reservations; normalize only the admitted response."""

from dataclasses import replace
from datetime import date, timedelta
import hmac
import json

from .engine.gateways import ConsoAPI
from .engine.model import HOUR, bounds
from .engine.remote_sync import RemoteLedger, Window
from .nucleus.imports import Imports
from .nucleus.proofs import Series, cell, overlaps
from .nucleus.store import Change


def historical_cells(zone, day, sample, *, curve, declared=False):
    a, b = bounds(day, zone)
    if curve:
        return tuple(cell(p.start, p.end, p.kwh, step=p.end-p.start,
                          quality="declared" if declared else p.quality) for p in sample.intervals)
    return (cell(a, b, sample, quality="declared" if declared else "measured"),)


def publish_units(store, db, request, kind, source, units, *, started=False):
    """Same durable flow for a received gateway or confirmed file batch."""
    jobs = Imports(store)
    era = store._get(db, "era", 0)
    if not started:
        jobs.start(request, {"kind": kind}, era=era, _db=db)
    days = sorted(units)
    jobs.plan(request, [(day, "grid", source) for day in days], era=era, _db=db)
    for i in range(0, len(days), 32):
        batch = [units[day] for day in days[i:i+32]]
        ticket = store._ticket(db, [change for proofs, _ in batch for change in proofs])
        jobs.publish(request, i, batch, ticket, _db=db)
    store._set(db, "import_latest:" + kind, request)


class NucleusLedger(RemoteLedger):
    """Keeps gateway limits and consent; no global ordering between providers."""

    def attest_epochs(self, meter, epochs):
        if not epochs:
            return
        store = self.store
        with store.transaction() as db:
            if not self._matches(db, meter):
                raise ValueError("Different meter")
            fingerprint = self._digest(store._setting(db, "remote_salt"), meter)
            records = store._get(db, "sources")
            for epoch in epochs:
                record = records[str(epoch)]
                previous = record.get("meter")
                if previous is not None and previous != fingerprint:
                    raise ValueError("Cannot transfer an attested source epoch")
                # Never rebind a published local series that didn't have
                # remote consent at its creation.
                scope, s = store.series(epoch)
                if previous or (store._get(db, store._point_key(scope, s)) is None and not record.get("opened_local")):
                    record["meter"] = fingerprint
                    store._set(db, f"remote_epoch:{epoch}", fingerprint)
            store._set(db, "sources", records)
            store.epochs_by_id = {int(i): r for i, r in records.items()}

    def _request_id(self, window):
        return f"gateway:{self.gateway}:{window.serial}"

    def reserve(self, now, kind=None):
        store = self.store
        with store.transaction() as db:
            state = self._read(db)
            serial = state.get("serial")
            if (state.get("job") and state.get("job_serial") == serial
                    and state.get("finished") != serial):
                if now < state["next"]:
                    return None  # The previous attempt might have reached the provider.
                a, b, backfill, stream = state["request"]
                serial += 1
                window = Window(serial, date.fromisoformat(a), date.fromisoformat(b), backfill, stream)
                state.update(serial=serial, job_serial=serial, attempted=now, next=now+state["interval"])
                self._write(db, state)
                return window
            window = super().reserve(now, kind, _db=db)
            if not window or window.kind not in ("daily", "curve"):
                return window
            era = store._get(db, "era", 0)
            jobs = Imports(store)
            request = self._request_id(window)
            previous = store._get(db, "import_latest:enedis")
            state = self._read(db)
            jobs.start(request, {"kind": "enedis", "window": state["request"], "gateway": self.gateway},
                       era=era, replaces=previous, _db=db)
            store._set(db, "import_latest:enedis", request)
            state.update(job=request, job_serial=window.serial)
            self._write(db, state)
        return window

    def complete(self, window, rows, now, meter):
        store = self.store
        with store.transaction() as db:
            state = self._read(db)
            if not self._active(state, window):
                return False
            bound = store._get(db, "remote_meter")
            fingerprint = self._digest(store._get(db, "remote_salt"), meter)
            if not hmac.compare_digest(state.get("identity", ""), fingerprint) or bound not in (None, fingerprint):
                raise ValueError("Different meter")
            if window.kind in ("daily", "curve"):
                if len({row.day for row in rows}) != len(rows) or any(
                        not window.start <= row.day < window.end for row in rows):
                    raise ValueError("Remote response outside its reservation")
                floor = store._automatic_floor(db)
                rows = [row for row in rows if bounds(row.day, store.zone)[0] >= floor]
                if not rows:
                    # Preserve existing evidence and the backfill cursor.
                    state.update(finished=window.serial, error="unavailable", history_next=False)
                    state.setdefault("outcomes", {})[window.kind] = "unavailable"
                    if window.kind == "curve" and self.gateway == ConsoAPI.name:
                        state["curve_retry"] = now+48*HOUR
                    if state.get("queued") == window.kind:
                        state.pop("queued")
                    self._write(db, state)
                    self._publish(db, window, (), fingerprint, state["job"])
                    return True
            if rows and window.kind != "contract" and bound is None:
                store._set(db, "remote_meter", fingerprint)
            if window.kind in ("daily", "curve"):
                self._publish(db, window, rows, fingerprint, state["job"])
                if window.backfill:
                    cursor = "cursor" if window.kind == "daily" else "curve_cursor"
                    state.update({cursor: str(window.start)}, history_next=False, previous_backfill=window.kind)
                else:
                    state["history_next"] = True
                    state.setdefault("cursor", str(window.start))
                    state.setdefault("curve_cursor", str(window.start))
                if rows:
                    last = str(max(row.day for row in rows))
                    state["latest"] = max(last, state.get("latest", ""))
                    if window.kind == "curve":
                        state.update(curve_latest=last, curve_complete=sum(row.complete for row in rows))
                if window.kind == "curve" and self.gateway == ConsoAPI.name and not any(
                        row.complete and row.day == window.end-timedelta(days=1) for row in rows):
                    state["curve_retry"] = now+48*HOUR
            elif window.kind == "index":
                rows = [r for r in rows if r[0] >= store._automatic_floor(db)]
                state.update(index_count=len(rows), index_at=max((r[0] for r in rows), default=None))
            elif window.kind == "contract":
                if rows:
                    state["contract"] = {**rows, "observed": now}
            else:
                raise ValueError("Unsupported remote operation")
            if state.get("queued") == window.kind:
                state.pop("queued")
            result = None if rows else "unavailable"
            state.setdefault("outcomes", {})[window.kind] = result or "available"
            state.update(finished=window.serial, error=result, failures=0)
            if rows:
                state["success"] = now
            self._write(db, state)
            return True

    def fail(self, window, code, now, retry_after=None):
        store = self.store
        with store.transaction() as db:
            state = self._read(db)
            if not self._active(state, window):
                return
            super().fail(window, code, now, retry_after, _db=db)
            if window.kind in ("daily", "curve"):
                Imports(store).stop(state["job"], "failed", era=store._get(db, "era", 0), _db=db)

    def _publish(self, db, window, rows, fingerprint, request):
        store = self.store
        curve = window.kind == "curve"
        by_day = {row.day: row if curve else row.kwh for row in rows}
        if len(by_day) != len(rows) or any(not window.start <= day < window.end for day in by_day):
            raise ValueError("Remote response outside its reservation")
        series = Series(self.gateway, 0, "curve" if curve else "official", meter=fingerprint)
        units = {}
        for i in range((window.end-window.start).days):
            day = window.start + timedelta(days=i)
            sample = by_day.get(day)
            if sample is None:
                units[day] = ([], "missing")
                continue
            cells = historical_cells(store.zone, day, sample, curve=curve)
            change = Change("grid", day, series, cells)
            version, prior = store.series_cells(db, change)
            if curve:
                full_corrected = sample.complete and all(c.quality == "corrected" for c in cells)
                if full_corrected:
                    kept, fresh = [], cells
                else:
                    # A reservation is not an upstream correction. Admit
                    # disjoint additions and exact-support quality upgrades only.
                    rank = {"estimated": 0, "unqualified": 1, "measured": 2, "corrected": 3}
                    by_support = {c.support: c for c in cells}
                    kept = [p for p in prior if p.support not in by_support
                            or rank[by_support[p.support].quality] <= rank[p.quality]
                            or not sample.complete]
                    fresh = tuple(c for c in cells if not any(overlaps(c.support, p.support) for p in kept))
            else:
                kept, fresh = [], cells
            updated = tuple(sorted((*kept, *fresh)))
            if updated != prior:
                if prior or version:
                    change = replace(change, cells=updated, correction=bounds(day, store.zone),
                                     version=max(version+1, window.serial))
                else:
                    change = replace(change, cells=updated)
                proofs = (change,)
            else:
                proofs = ()
            units[day] = proofs, "partial" if curve and not sample.complete else "ok"
        publish_units(store, db, request, "enedis", self.gateway, units, started=True)
