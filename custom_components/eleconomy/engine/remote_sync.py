"""Gateway identity, consent, quota and persisted request reservations."""

from contextlib import nullcontext
from dataclasses import dataclass
from datetime import date
import hmac
import json
import secrets

from .gateways import ConsoAPI, MyElectricalData
from .model import HOUR, TEMPO_ZONE, bounds, day_at
from .tariffs import ONE_DAY

GATEWAYS = {adapter.name: adapter for adapter in (MyElectricalData, ConsoAPI)}


@dataclass(frozen=True)
class Window:
    serial: int
    start: date
    end: date
    backfill: bool
    kind: str = "daily"


class RemoteLedger:
    def __init__(self, store, gateway, history_days):
        if store.zone != TEMPO_ZONE or gateway not in GATEWAYS or not 0 <= history_days <= 1095:
            raise ValueError("Unsupported remote configuration")
        self.store, self.gateway, self.history_days = store, gateway, history_days

    @staticmethod
    def _digest(salt, meter):
        return hmac.digest(bytes.fromhex(salt), meter.encode(), "sha256").hex()

    def check_meter(self, meter):
        with self.store.transaction(write=False) as db:
            return self._matches(db, meter)

    def _matches(self, db, meter):
        bound = self.store._setting(db, "remote_meter")
        salt = self.store._setting(db, "remote_salt")
        return bound is None or (salt is not None and hmac.compare_digest(self._digest(salt, meter), bound))

    def activate(self, meter, credential_id):
        with self.store.transaction() as db:
            if not self._matches(db, meter):
                raise ValueError("Different meter")
            if self.store._setting(db, "remote_salt") is None:
                self.store._set(db, "remote_salt", secrets.token_hex(32))
            state = self._read(db)
            identity = self._digest(self.store._setting(db, "remote_salt"), meter)
            if state.get("identity") != identity:
                # Preserve the cooldown but no result/cursor from another meter.
                state = {key: state[key] for key in ("serial", "next") if key in state}
                state["identity"] = identity
            if state.get("credential_id") != credential_id:
                state.update(credential_id=credential_id, error=None, failures=0, serial=state.get("serial", 0)+1)
                self._write(db, state)

    def _read(self, db):
        return json.loads(self.store._setting(db, f"remote_state:{self.gateway}") or "{}")

    def _write(self, db, state):
        self.store._set(db, f"remote_state:{self.gateway}", json.dumps(state))

    def request_optional(self, kind):
        if (self.gateway, kind) not in ((ConsoAPI.name, "index"), (MyElectricalData.name, "contract")):
            raise ValueError("Unsupported optional request")
        with self.store.transaction() as db:
            state = self._read(db)
            if (state.get("credential_id") and state.get("error") not in ("reauth", "forbidden")
                    and state.get("queued") != kind):
                state["queued"] = kind
                self._write(db, state)

    def _max_daily(self):
        return GATEWAYS[self.gateway].max_days

    def reserve(self, now, kind=None, *, _db=None):
        today = day_at(now, TEMPO_ZONE)
        with (self.store.transaction() if _db is None else nullcontext(_db)) as db:
            state = self._read(db)
            if now < state.get("next", 0) or state.get("error") in ("reauth", "forbidden"):
                return None
            if not state.get("credential_id"):
                return None
            # One request per rolling day for Conso API, including restarts and
            # failures. MED alternates a small retrospective page with refresh.
            max_days = self._max_daily()
            interval = 24 * HOUR
            history = self.history_days or 1095
            floor = today - history*ONE_DAY
            cutoff = self.store._automatic_floor(db)
            if cutoff:
                first = day_at(cutoff, TEMPO_ZONE)
                floor = max(floor, first + ONE_DAY if bounds(first, TEMPO_ZONE)[0] < cutoff else first)
            end = today
            backfill = False
            if kind is None:
                kind = state.get("queued")
            if kind not in (None, "daily", "curve", "index", "contract") or (
                kind == "index" and self.gateway != ConsoAPI.name
                or kind == "contract" and self.gateway != MyElectricalData.name
            ):
                raise ValueError("Unsupported remote operation")
            routine = kind is None
            if self.gateway == MyElectricalData.name:
                if state.get("history_depth") != history:
                    state.update(history_depth=history, floor=str(floor))
                # Do not keep importing a moving extra day at the old end.
                floor = max(floor, date.fromisoformat(state.setdefault("floor", str(floor))))
                cursor = date.fromisoformat(state.get("cursor", str(today - min(7, history)*ONE_DAY)))
                # Only request old detail in the configured retention horizon;
                # earlier periods continue as daily totals. Both cursors persist.
                detail_floor = max(floor, today - self.store.policy.half_days*ONE_DAY)
                detail_floor = max(detail_floor, date.fromisoformat(
                    self.store._setting(db, "half_floor") or str(detail_floor),
                ))
                detail_cursor = date.fromisoformat(state.get("curve_cursor", str(today - min(7, history)*ONE_DAY)))
                if cursor > floor or detail_cursor > detail_floor:
                    interval = 12 * HOUR
                    if routine and state.get("history_next"):
                        backfill = True
                        if detail_cursor > detail_floor and (
                            cursor <= floor or state.get("previous_backfill") == "daily"
                        ):
                            kind, floor, end = "curve", detail_floor, detail_cursor
                        else:
                            kind, end = "daily", cursor
                if routine and not backfill and state.get("recent_kind") == "daily":
                    kind = "curve"
                kind = kind or "daily"
            else:
                kind = kind or ("daily" if now < state.get("curve_retry", 0) else "curve")
            start = max(floor, end - (max_days if backfill and kind == "daily" else 7)*ONE_DAY)
            if start >= end:
                return None
            serial = state.get("serial", 0) + 1
            request = [str(start), str(end), backfill, kind]
            state.update(serial=serial, next=now+interval, interval=interval, attempted=now, request=request, operation=kind)
            if routine and not backfill and kind in ("daily", "curve"):
                state["recent_kind"] = kind
            self._write(db, state)
            return Window(serial, start, end, backfill, kind)

    @staticmethod
    def _active(state, window):
        return (state.get("serial") == window.serial and state.get("finished") != window.serial
                and state.get("request") == [str(window.start), str(window.end), window.backfill, window.kind])

    def fail(self, window, code, now, retry_after=None, *, _db=None):
        with (self.store.transaction() if _db is None else nullcontext(_db)) as db:
            state = self._read(db)
            if not self._active(state, window):
                return
            failures = min(state.get("failures", 0)+1, 6)
            if window.backfill:
                state["history_next"] = False  # keep daily refresh available; advance no cursor.
                state["previous_backfill"] = window.kind  # don't starve the other stream on failure
            if self.gateway == ConsoAPI.name and window.kind == "curve" and code in ("unavailable", "invalid_payload"):
                state["curve_retry"] = now+48*HOUR
            if state.get("queued") == window.kind:
                state.pop("queued")
            state.setdefault("outcomes", {})[window.kind] = code
            delay = 2 ** failures * HOUR
            if retry_after is not None:
                delay = max(delay, retry_after * HOUR // 3600)
            state.update(finished=window.serial, error=code, failures=failures, next=max(state["next"], now+delay))
            self._write(db, state)

    def status(self):
        with self.store.transaction(write=False) as db:
            state = self._read(db)
            return {"gateway": self.gateway, **{key: state.get(key) for key in
                    ("error", "next", "attempted", "success", "latest", "cursor", "curve_cursor", "floor", "operation",
                     "outcomes", "curve_latest", "curve_complete", "index_count", "index_at", "contract", "queued")}}
