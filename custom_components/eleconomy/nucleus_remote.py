"""Reuse gateway transport/reservations; normalize only the admitted response."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
import hmac
import json

from .engine.gateways import ConsoAPI
from .engine.model import HOUR, Source, bounds, day_at
from .engine.remote_sync import RemoteLedger, Window
from .nucleus.imports import Imports
from .nucleus.proofs import Series, cell, overlaps
from .nucleus.session import SESSION_KEY
from .nucleus.store import Change, Stale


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
        resolved = False

        @contextmanager
        def commit():
            with store.barrier.lock:
                if resolved and (store.barrier.review.get("grid") != "identity" or store.barrier.pending["grid"]):
                    raise Stale("Meter review changed during attestation")
                yield
                store.epochs_by_id = {int(i): r for i, r in records.items()}
                if resolved:
                    store.barrier.invalidate(("grid",))
                    del store.barrier.review["grid"]
                    store.pending_meter_change = None

        with store._tx(True, commit_guard=commit) as db:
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
            if store.pending_meter_change and self._read(db).get("identity") == fingerprint:
                old, new = store.pending_meter_change
                prior, current = records[str(old)], records[str(new)]
                active = store._get(db, "active_sources")
                state = store._session_state(db)
                grid = [row for row in (records[str(i)] for i in active.values())
                        if row["source"]["kind"] in ("energy", "power")
                        and store.signal_scope(Source(**row["source"])) == "grid"]
                if (state["review"].get("grid") == "identity" and store._get(db, "remote_meter") is None
                        and active.get("energy") == new and new in epochs
                        and prior["meter"] != fingerprint and prior.get("closed") == current["opened"]
                        and store._get(db, f"remote_epoch:{old}") == prior["meter"]
                        and current in grid and all(r.get("meter") == fingerprint and "suspended" not in r
                                                    and "closed" not in r for r in grid)):
                    del state["review"]["grid"]
                    store._set(db, SESSION_KEY, state)
                    resolved = True

    def _request_id(self, window):
        return f"gateway:{self.gateway}:{window.serial}"

    def _reserve_reconstruction(self, db, job, plan, progress, state, now):
        store = self.store
        era = store._get(db, "era", 0)
        jobs = Imports(store)
        if state.get("error") in ("reauth", "forbidden"):
            if progress["status"] == "active":
                jobs.stop(job, "interrupted", era=era, _db=db)
            return None
        if now < state.get("next", 0) or not state.get("credential_id"):
            return None
        cursor = progress["cursor"]
        if cursor == len(plan):
            return None  # The last commit is still being verified.
        if progress["status"] == "interrupted":
            jobs.stop(job, "active", era=era, _db=db)
        count = self._max_daily()
        start = date.fromisoformat(plan[min(cursor+count, len(plan))-1][0])
        end = date.fromisoformat(plan[cursor][0])+timedelta(days=1)
        serial = state.get("serial", 0)+1
        interval = (24 if self.gateway == ConsoAPI.name else 12)*HOUR
        state.update(serial=serial, next=now+interval, interval=interval, attempted=now,
                     request=[str(start), str(end), True, "daily"], operation="daily",
                     job=job, job_serial=serial)
        self._write(db, state)
        return Window(serial, start, end, True, "daily")

    def reserve(self, now, kind=None):
        store = self.store
        with store.transaction() as db:
            state = self._read(db)
            serial = state.get("serial")
            pending = state.get("job") and state.get("job_serial") == serial and state.get("finished") != serial
            recent = False
            if reconstruction := store._get(db, "v10_enedis_job"):
                plan, status = Imports._load(db, reconstruction)
                if status["status"] in ("active", "interrupted"):
                    if status["parameters"]["gateway"] != self.gateway:
                        Imports(store).stop(reconstruction, "cancelled", era=store._get(db, "era", 0), _db=db)
                    elif not pending or state["job"] == reconstruction:
                        recent = (self.gateway != ConsoAPI.name and not pending and state.get("v10_recent_due")
                                  and status["cursor"] < len(plan)
                                  and state.get("error") not in ("reauth", "forbidden")
                                  and day_at(now, store.zone) > date.fromisoformat(plan[0][0])+timedelta(days=1))
                        if not recent:
                            return self._reserve_reconstruction(db, reconstruction, plan, status, state, now)
                        # The bounded backfill keeps its own cursor. Use the
                        # next ordinary rolling slot to catch up recent days.
                        kind = state.get("queued") or ("curve" if state.get("v10_recent_kind") == "daily" else "daily")
            if pending:
                if now < state["next"]:
                    return None  # The previous attempt might have reached the provider.
                a, b, backfill, stream = state["request"]
                serial += 1
                window = Window(serial, date.fromisoformat(a), date.fromisoformat(b), backfill, stream)
                state.update(serial=serial, job_serial=serial, attempted=now, next=now+state["interval"])
                self._write(db, state)
                return window
            window = super().reserve(now, kind, _db=db)
            if not window:
                return None
            state = self._read(db)
            if recent:
                state["v10_recent_due"] = False
                if window.kind in ("daily", "curve"):
                    state["v10_recent_kind"] = window.kind
            if window.kind not in ("daily", "curve"):
                # Optional reads spend a gateway slot, not a reconstruction page.
                state.pop("job", None)
                state.pop("job_serial", None)
                self._write(db, state)
                return window
            era = store._get(db, "era", 0)
            jobs = Imports(store)
            request = self._request_id(window)
            previous = store._get(db, "import_latest:enedis")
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
                if state["job"] == store._get(db, "v10_enedis_job"):
                    return self._complete_reconstruction(db, state, window, rows, fingerprint, now)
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
            if (window.kind == "daily" and window.backfill and state.get("job_serial") == window.serial
                    and state.get("job") and state["job"] == store._get(db, "v10_enedis_job")):
                if code == "unavailable":
                    self._complete_reconstruction(db, state, window, (), state["identity"], now)
                else:
                    super().fail(window, code, now, retry_after, _db=db)
                    updated = self._read(db)
                    updated["v10_recent_due"] = True
                    self._write(db, updated)
                    jobs = Imports(store)
                    jobs.stop(state["job"], "interrupted", era=store._get(db, "era", 0), _db=db)
                return
            super().fail(window, code, now, retry_after, _db=db)
            if window.kind in ("daily", "curve"):
                Imports(store).stop(state["job"], "failed", era=store._get(db, "era", 0), _db=db)

    def _complete_reconstruction(self, db, state, window, rows, fingerprint, now):
        store = self.store
        job = state["job"]
        plan, progress = Imports._load(db, job)
        cursor = progress["cursor"]
        units = self._units(db, window, rows, fingerprint)
        batch = [units[date.fromisoformat(label)]
                 for label, _, _ in plan[cursor:cursor+len(units)]]
        if rows and store._get(db, "remote_meter") is None:
            store._set(db, "remote_meter", fingerprint)
        ticket = store._ticket(db, [change for changes, _ in batch for change in changes])
        Imports(store).publish(job, cursor, batch, ticket, _db=db)
        outcome = "available" if rows else "unavailable"
        state.setdefault("outcomes", {})["daily"] = outcome
        state.update(finished=window.serial, error=None if rows else outcome, failures=0, v10_recent_due=True)
        if rows:
            state.update(success=now, latest=max(state.get("latest", ""), str(max(row.day for row in rows))))
        self._write(db, state)
        return True

    def _publish(self, db, window, rows, fingerprint, request):
        units = self._units(db, window, rows, fingerprint)
        publish_units(self.store, db, request, "enedis", self.gateway, units, started=True)

    def _units(self, db, window, rows, fingerprint):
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
        return units
