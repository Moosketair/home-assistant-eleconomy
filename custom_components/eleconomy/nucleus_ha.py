"""HA storage and wire projections over the single nucleus reference."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from functools import cached_property
from itertools import chain, islice
import json
from os.path import lexists
from pathlib import Path
from secrets import token_hex
import sqlite3
from stat import S_ISREG
from threading import Condition

from .engine.evidence import catalog_from
from .engine.finance import Finance, days, evidence_sums, known_spending, period_consumption_status
from .engine.model import HALF, HOUR, TEMPO_ZONE, Reading, Source, advance, bounds, day_at, instant
from .engine.schema import CATALOG_DDL
from .nucleus.proofs import Group, Series, View, cell, coverage, duration, group, local_views, overlaps, union, unpack
from .nucleus.imports import Imports, recorder_report
from .nucleus.store import Change, Stale, Store, dump
from .nucleus.valuation import Tariffs, value

_READ_ROWS = ContextVar("eleconomy_read_rows", default=None)


class _Snapshot:
    """Owned by a single read transaction. No data cross a commit."""

    def __init__(self, db):
        self.db = db
        self.rows = {}
        self.proofs = {}
        self.halves = {}

    @cached_property
    def closed_before(self):
        return Store._get(self.db, "closed_before", "")


def _snapshot(db):
    current = _READ_ROWS.get()
    return current if current is not None and current.db is db else None


class TransitionRequired(ValueError):
    """Do not open, repair or replace an older database."""


def _scope(scope):
    return "grid" if scope == "grid_import" else scope


def _quantity(value):
    return None if value is None else Decimal(value.numerator) / Decimal(value.denominator)


def _exact_energy(cost):
    return (cost.justified is not None and cost.estimated is None and not cost.unpriced_kwh
            and cost.partition_excess_kwh is None)


def _source_scope(src):
    return src["role"] if src["role"].startswith("comparison:") else _scope(src["scope"])


def _origin(series):
    return {
        "direct": "live", "official": series.source, "curve": series.source + "_curve",
        "file": "file_daily", "filecurve": "file_curve",
    }.get(series.origin, series.origin)


def _asset(view):
    if not view.native:
        return None
    sources = {part.series for part in view.native}
    series = view.native[0].series
    origins = {_origin(s) for s in sources}
    epoch = series.epoch if len({s.epoch for s in sources}) == 1 and series.epoch else None
    stat = sum(duration(c.support) for g in view.native for c in g.cells if c.quality == "statistical")
    power = series.role == "power"
    quality = ("estimated_power" if power else "consolidated" if series.origin == "official"
               else "declared" if series.origin.startswith("file") else "recorder_unverified"
               if stat == duration(view.support) else "mixed" if stat else "measured")
    return {
        "value": str(_quantity(view.kwh)), "epoch": epoch, "origin": next(iter(origins)) if len(origins) == 1 else "mixed",
        "kind": "power" if power else "energy", "quality": quality, "role": series.role,
        "category": series.category or None,
        "coverage": duration(view.support)-stat, "statistical_coverage": stat,
        "direct_coverage": sum(duration(c.support) for g in view.native if g.series.origin == "direct"
                               and not power for c in g.cells),
        "ranges": view.support[:64], "ranges_truncated": len(view.support) > 64,
    }


class WriterBusy(Stale):
    """A non-blocking handoff could not acquire the writer."""


class HAStore(Store):
    """Five nucleus tables and the four existing catalogue-only metadata tables."""

    application_id = 0x454C4E33
    schema = Store.schema + ";\n".join(CATALOG_DDL) + ";\n"

    def __init__(self, path, *, entry_id, zone, mode, policy, thresholds, transitioned=False):
        self.pending_path = Path(path)
        self.entry_id = entry_id
        self.policy, self.thresholds = policy, thresholds
        self._options = zone, mode
        self.transitioned = transitioned
        self.transition_seed = None
        from zoneinfo import ZoneInfo

        self.zone, self.mode = ZoneInfo(zone), mode
        self.epochs_by_id = {}
        self.session = token_hex(16)
        # HA's live collector and import executors share this store. SQLite's
        # busy retry alone can starve a waiting import under steady reports.
        self._writer_order = Condition()
        self._writer_next = self._writer_serving = 0

    @contextmanager
    def _tx(self, write=False, *, before_commit=None, commit_guard=None, wait=True):
        if not write:
            with super()._tx(before_commit=before_commit, commit_guard=commit_guard, wait=wait) as db:
                yield db
            return
        order = self._writer_order
        with order:
            if not wait and self._writer_next != self._writer_serving:
                raise WriterBusy("History writer occupied during Recorder admission")
            turn = self._writer_next
            self._writer_next += 1
            order.wait_for(lambda: turn == self._writer_serving)
        try:
            with super()._tx(True, before_commit=before_commit, commit_guard=commit_guard, wait=wait) as db:
                yield db
        finally:
            with order:
                self._writer_serving += 1
                order.notify_all()

    def initialize(self, _day=None):
        old = str(self.pending_path).removesuffix(".nucleus.sqlite") + ".sqlite"
        if not self.transitioned and any(lexists(old+suffix) for suffix in ("", "-wal", "-shm", "-journal")):
            raise TransitionRequired("Eleconomy v10 history is preserved; reconstruction requires N4")
        if lexists(self.pending_path):
            st = self.pending_path.lstat()
            if not S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise TransitionRequired("Aliased Eleconomy database preserved")
            with self.pending_path.open("rb") as db_file:
                header = db_file.read(100)
            if header[:16] != b"SQLite format 3\0" or int.from_bytes(header[68:72]) != self.application_id:
                raise TransitionRequired("Foreign Eleconomy database preserved; reconstruction requires N4")
            for suffix in ("-wal", "-shm", "-journal"):
                sidecar = Path(str(self.pending_path)+suffix)
                if lexists(sidecar):
                    meta = sidecar.lstat()
                    if not S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                        raise TransitionRequired("Aliased Eleconomy SQLite sidecar preserved")
            # The owner is planted in the initial rollback-journalled file and
            # never changes. Preflight can read it without creating sidecars.
            try:
                with self._owner_connection() as db:
                    if self._get(db, "owner") != self.entry_id:
                        raise TransitionRequired("Eleconomy database belongs to another entry; file preserved")
                    was_transitioned = bool(self._get(db, "v10_reconstruction"))
                    if self.transitioned != was_transitioned and not self._get(db, "factory"):
                        raise TransitionRequired("Eleconomy reconstruction marker does not match; file preserved")
            except sqlite3.Error:
                raise TransitionRequired("Unrecognized Eleconomy database owner; file preserved") from None
        elif any(lexists(str(self.pending_path)+suffix) for suffix in ("-wal", "-shm", "-journal")):
            raise TransitionRequired("Eleconomy SQLite sidecars exist without their database; files preserved")
        elif self.transitioned and self.transition_seed is None:
            raise TransitionRequired("Reconstructed Eleconomy database is missing; restore it from backup")
        self.pending_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        super().__init__(self.pending_path, zone=self._options[0], mode=self._options[1], reconfigure_mode=True,
                          owner=self.entry_id)

    def _seed(self, db):
        if self.transition_seed is not None:
            self.transition_seed(db)

    @contextmanager
    def _owner_connection(self):
        db = sqlite3.connect(self.pending_path.absolute().as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            yield db
        finally:
            db.close()

    def initial_history(self, today, depth):
        with self._tx(True) as db:
            request = self._get(db, "initial_history")
            if request is None:
                request = {"id": "initial-recorder", "first": str(today-timedelta(days=depth)),
                           "end": str(today), "range": "initial"}
                self._set(db, "initial_history", request)
            return request

    @contextmanager
    def transaction(self, *, write=True):
        with self._tx(write) as db:
            token = _READ_ROWS.set(_Snapshot(db) if not write else None)
            try:
                yield db
            finally:
                _READ_ROWS.reset(token)

    def _published(self, db, key, anchor):
        snapshot = _snapshot(db)
        if snapshot is None or key[2]:
            return super()._published(db, key, anchor)
        # A prefix comparison needs the two daily proofs again, not a year
        # of decoded cells. Keep just the last pair, including empty proofs.
        proofs = snapshot.proofs
        if key not in proofs:
            if len(proofs) >= 2:
                del proofs[next(iter(proofs))]
            proofs[key] = super()._published(db, key, anchor)
        return proofs[key]

    def _catalog(self, db):
        return catalog_from(db, self.zone)

    @staticmethod
    def _catalog_stamp(db):
        return (db.execute("SELECT count(*) FROM contract_revisions").fetchone()[0],
                db.execute("SELECT count(*) FROM tempo_revisions").fetchone()[0])

    _setting = staticmethod(Store._get)

    def recorder_history(self, epochs):
        """Recover beta.5 attestations for epochs not yet snapshotted."""
        with self._tx() as db:
            saved = self._get(db, "recorder_history", {})
            if all(str(epoch) in saved for epoch in epochs):
                return saved, []
            legacy = []
            for raw, in db.execute("SELECT progress FROM jobs WHERE "
                                   "json_extract(progress,'$.parameters.kind')='recorder'"):
                item = json.loads(raw)
                if item.get("source_reports"):
                    legacy.append((item["parameters"], item.get("source_reports", {})))
            return saved, legacy

    def save_recorder_history(self, rows, era):
        with self._tx(True) as db:
            self._authority(db, era)
            self._set(db, "recorder_history", rows)

    def configure(self, sources, now, history_by_role, confirmation, confirmed_at, blocked, proofs):
        with self._tx(True) as db:
            old = self._get(db, "active_sources", {})
            saved = self._get(db, "sources", {})
            first = not self._get(db, "configured")
            restrictions = self._get(db, "v10_source_restrictions", {}) if first else {}
            identity_fields = ("role", "entity", "identity", "scope")
            first_assignment = {}
            if not self.transitioned:
                for key in sorted(saved, key=int):
                    for field in identity_fields:
                        first_assignment.setdefault((field, saved[key]["source"][field]), int(key))
            n = max(map(int, saved), default=0)
            active = {}
            for source in sources:
                role = source.role
                src = asdict(source)
                previous = saved.get(str(old.get(role)))
                proof = proofs.get(role)
                remote_relay = (previous is not None and previous.get("opened_local") and self.mode == "hybrid"
                                and (role in ("energy", "power") or role.startswith("tariff:")))
                same = previous is not None and previous["source"] == src and not remote_relay
                suspended = previous.get("suspended") if previous else None
                fresh = (previous and confirmation and previous.get("confirmation") != confirmation
                         and suspended is not None and confirmed_at.get(role, -1) > suspended)
                if same and (role in blocked or
                             suspended is not None and not fresh or
                             suspended is None and (proof is None or previous.get("proof") == proof)):
                    record = previous
                    if suspended is None and role not in blocked:
                        record["confirmation"] = confirmation
                else:
                    n += 1
                    record = {"epoch": n, "source": src, "opened": now, "proof": proof,
                              "confirmation": confirmation,
                              "opened_local": self.mode == "local",
                              "prior_role": not first}
                    revoked = [r["suspended"] for r in saved.values()
                               if r["source"]["entity"] == source.entity and "suspended" in r]
                    if revoked and (not confirmation or confirmed_at.get(role, -1) <= max(revoked)):
                        record["suspended"] = max(revoked)
                    saved[str(n)] = record
                if (not self.transitioned and source.kind == "energy" and role.startswith("equipment:")
                        and not source.identity.startswith("unregistered:") and all(
                            first_assignment.get((field, src[field]), record["epoch"]) == record["epoch"]
                            for field in identity_fields)):
                    # A first, independent equipment scope is not a change of
                    # source. Recorder's separate identity fence still applies.
                    record["prior_role"] = False
                active[role] = record["epoch"]
                if role in blocked:
                    record["suspended"] = max(record.get("suspended", 0), blocked[role])
                if src["entity"] in restrictions and confirmed_at.get(role, -1) <= restrictions[src["entity"]]:
                    record["suspended"] = max(record.get("suspended", 0), restrictions[src["entity"]])
            for role, epoch in old.items():
                if active.get(role) != epoch:
                    saved[str(epoch)]["closed"] = now
            self._set(db, "sources", saved)
            self._set(db, "active_sources", active)
            self._set(db, "configured", True)
            if restrictions:
                db.execute("DELETE FROM state WHERE key='v10_source_restrictions'")
            self.epochs_by_id = {int(key): row for key, row in saved.items()}
            return active

    def series(self, epoch, origin="direct"):
        src = self.epochs_by_id[epoch]["source"]
        role = src["role"]
        category = role.partition(":")[2] if role.startswith("tariff:") else ""
        if category and category != "base":
            kind = "register"
        elif role.startswith("comparison:") and src["kind"] == "energy":
            # Separate scope, kept for comparison only at presentation.
            kind = "energy"
        else:
            kind = src["kind"]
        meter = self.epochs_by_id[epoch].get("meter", "local" if role in ("energy", "power") or category else "")
        # A redundant Base register cannot replace or count alongside the general.
        scope = "comparison:base" if category == "base" else _source_scope(src)
        return scope, Series(role, epoch, origin, kind, category if kind == "register" else "",
                             meter, calendar=kind != "register")

    def suspensions(self):
        with self._tx() as db:
            rows, active = self._get(db, "sources", {}), self._get(db, "active_sources", {})
            return {role: rows[str(epoch)]["suspended"] for role, epoch in active.items()
                    if "suspended" in rows[str(epoch)]}

    def suspended_roles(self):
        return set(self.suspensions())

    def _gap(self, source):
        return self.policy.energy_gap if source.kind == "energy" else self.policy.power_gap

    def ingest(self, events):
        era = self.era()
        observations = []
        blocked, temperatures, colors = {}, [], {}
        for epoch, reading in events:
            src = self.epochs_by_id[epoch]["source"]
            if reading.invalidate:
                blocked[epoch] = reading.at
            if src["kind"] == "temperature":
                temperatures.append((epoch, reading))
                continue
            if src["regime"] == "tempo" and src["kind"] == "period" and reading.value:
                colors[day_at(reading.at, TEMPO_ZONE, 6)] = reading.value.partition("_")[0]
            scope, s = self.series(epoch)
            unit = {"energy": "kWh", "power": "kW", "period": None}[src["kind"]]
            observations.append((scope, s, reading, unit))
        # Bound each publication to at most 64 day-scopes, including bridges.
        count = sum(self.collect(observations[i:i+16], era=era, session=self.session,
                                 max_index_gap=self.policy.energy_gap, max_w_gap=self.policy.power_gap,
                                 max_kw=self.policy.max_kw) for i in range(0, len(observations), 16))
        if blocked or temperatures or colors:
            with self._tx(True) as db:
                self._authority(db, era)
                if blocked:
                    rows = self._get(db, "sources")
                    for epoch, at in blocked.items():
                        rows[str(epoch)]["suspended"] = at
                    self._set(db, "sources", rows)
                for epoch, reading in temperatures:
                    self._temperature_point(db, epoch, reading)
                for day, color in colors.items():
                    Finance._put_color(db, day, color, "sensor")
        return count

    def _temperature_point(self, db, epoch, reading):
        key = f"point:temperature:{epoch}"
        saved = self._get(db, key)
        if saved and saved[0] == self.session and reading.at <= saved[1]:
            return
        previous = (Reading(saved[1], Decimal(saved[2])) if saved and saved[0] == self.session
                    and saved[2] is not None else None)
        src = Source(**self.epochs_by_id[epoch]["source"])
        point, span, _ = advance(src, previous, reading, self.policy.power_gap, self.policy.max_kw)
        self._set(db, key, [self.session, point.at, str(point.value) if point.value is not None else None])
        if span:
            left = span.start
            while left < span.end:
                day = day_at(left, self.zone)
                a, b = bounds(day, self.zone)
                stop = min(span.end, b)
                old = db.execute("SELECT payload FROM detail WHERE at=? AND series=? AND kind='temperature'",
                                 (a, key)).fetchone()
                old_coverage, old_sum = json.loads(old[0]) if old else (0, "0")
                db.execute("INSERT OR REPLACE INTO detail VALUES (?,?,?,?)", (
                    a, key, "temperature", dump([old_coverage+stop-left, str(Decimal(old_sum)+span.value*(stop-left))])))
                left = stop

    def temperature(self, db, day):
        a, b = bounds(day, self.zone)
        matches = [json.loads(row[0]) for row in db.execute(
            "SELECT payload FROM detail WHERE at=? AND kind='temperature'", (a,))]
        exact = [str(Decimal(total)/coverage) for coverage, total in matches if coverage == b-a]
        return exact[0] if len(exact) == 1 else None

    def history_fence(self, epoch, since):
        record = self.epochs_by_id[epoch]
        with self._tx() as db:
            return max(since, self._get(db, "cutoff", 0), record.get("closed", 0),
                       record.get("opened", 0) if record.get("prior_role") else 0)

    def recorder_changes(self, epoch, day, results, correct=False):
        with self._tx() as db:
            return self._recorder_changes(db, epoch, day, results, correct)

    def _recorder_changes(self, db, epoch, day, results, correct):
        a, b = bounds(day, self.zone)
        floor = self._get(db, "cutoff", 0)
        changes = []
        for origin, spans in results.items():
            scope, s = self.series(epoch, origin)
            cells = tuple(cell(p.start, p.end, p.value,
                               quality="statistical" if origin == "statistics" else
                               "estimated" if s.role == "power" else "measured",
                               step=HOUR if origin == "statistics" else 0,
                               index=origin == "recorder" and s.role == "energy")
                          for p in spans if max(a, floor) <= p.start < p.end <= b)
            if not cells:
                continue
            change = Change(scope, day, s, cells)
            version, prior = self.series_cells(db, change)
            fresh = tuple(c for c in cells if not any(overlaps(c.support, p.support) for p in prior))
            if fresh:
                changes.append(replace(change, cells=fresh, version=version))
            if correct and origin == "statistics":
                previous = {c.support: c for c in prior}
                for c in cells:
                    if c.support in previous and c != previous[c.support]:
                        version += 1
                        changes.append(replace(change, cells=(c,), version=version, correction=(c.start, c.end)))
        return changes

    def series_cells(self, db, change):
        ident = change.series.key
        a = self._domain(change.key)[0]
        _, main, local, _, curves = self._published(db, change.key, a)
        selected = (*main.native, *main.alternative, *local.native, *local.alternative, *curves)
        version, raw = db.execute(
            "SELECT version,payload FROM packets WHERE (scope,day,bridge,series)=(?,?,?,?)",
            (*change.key, dump(ident))).fetchone() or (0, None)
        candidates = unpack(json.loads(raw), a) if raw else ()
        found = {c for g in (*selected, *candidates) if g.series.key == ident for c in g.cells}
        return version, tuple(sorted(found))

    def import_day(self, epoch, day, origin, spans, tariff=False, *, bootstrap_since=0, commit_guard=None):
        if tariff:
            return 0
        with self._tx(True, commit_guard=commit_guard) as db:
            self._authority(db, self._get(db, "era", 0))
            samples = [p for p in spans if p.start >= bootstrap_since]
            return self._apply(db, self._recorder_changes(db, epoch, day, {origin: samples}, False))

    def maintain(self, now, *, published=None):
        era = self.era()
        if self.close(now, era=era) and published is not None:
            published.append(str(day_at(now, self.zone)-timedelta(days=1)))
        self.purge(now, era=era, raw_hours=self.policy.raw_hours, half_days=self.policy.half_days)

    def reset_state(self):
        with self._tx() as db:
            return self._reset_state(db)

    def _reset_state(self, db):
        return self._get(db, "ha_reset", {})

    def _automatic_floor(self, db):
        return self._get(db, "cutoff", 0)

    def erase_energy(self, at, operation, retired=None, rebuild=None):
        with self._tx(True) as db:
            era = self._get(db, "era", 0)
            factory = operation == "factory"
            self._erase(db, None if operation == "erase_rebuild" else at, era, factory)
            if operation == "erase_rebuild":
                db.execute("DELETE FROM state WHERE key='cutoff'")
            else:
                db.execute("DELETE FROM state WHERE key='recorder_history'")
            self._set(db, "last_publication", None)
            db.execute("DELETE FROM state WHERE key GLOB 'import_latest:*' OR key IN ('tempo_history','v10_enedis_job')")
            rows = db.execute("SELECT key,payload FROM state WHERE key GLOB 'remote_state:*'").fetchall()
            for key, raw in rows:
                state = json.loads(raw)
                if isinstance(state, str):
                    state = json.loads(state)
                limits = {k: state[k] for k in ("next", "identity", "credential_id") if k in state}
                if state.get("error") in ("reauth", "forbidden"):
                    limits["error"] = state["error"]
                self._set(db, key, json.dumps({**limits, "serial": state.get("serial", 0)+1}))
            db.execute("DELETE FROM tempo_revisions WHERE origin IS NOT 'manual'")
            if factory:
                for table in ("contract_revisions", "contracts", "tempo_revisions", "finance_commands"):
                    db.execute(f"DELETE FROM {table}")
                db.execute("DELETE FROM state WHERE key NOT IN ('identity','owner','factory','era','cutoff')")
            info = {"at": at, "operation": operation, "era": era+1, "retired": retired, "rebuild": rebuild}
            self._set(db, "ha_reset", info)
            return info

    def maintenance_status(self):
        with self._tx() as db:
            return {"status": "complete", "recalculation_pending_days": 0,
                    "last_publication": self._get(db, "last_publication")}

    def import_statuses(self, recorder=None):
        jobs = Imports(self)
        with self._tx() as db:
            ids = [self._get(db, "v10_enedis_job"), *(self._get(db, "import_latest:" + k) for k in ("enedis", "file"))]
            if recorder is not None:
                ids.append(recorder)
            output = []
            for ident in ids:
                if not ident or not db.execute("SELECT 1 FROM jobs WHERE id=?", (ident,)).fetchone():
                    continue
                plan, status = jobs._load(db, ident)
                total = len(plan) if plan is not None else None
                terminal = status["status"] in ("success", "partial")
                output.append({
                    **{k: v for k, v in status.items() if k not in ("outcomes", "parameters")},
                    "kind": status["parameters"]["kind"],
                    **({"reconstruction": True} if status["parameters"].get("reconstruction") else {}),
                    "total": total,
                    "percent": 100 if terminal else min(99, 100*status["cursor"]//total) if total else None,
                })
            return output

    def previous_recorder_reports(self, request, epochs):
        """One retained report per active epoch outside the current selection."""
        selected = request.get("roles")
        others = epochs.keys() - set(selected or ()) if selected else set()
        if not others:
            return {}
        output = {}
        with self._tx() as db:
            for binding, reports, support, end in db.execute(
                """SELECT json_extract(progress,'$.parameters.epochs'),
                          json_extract(progress,'$.source_reports'),
                          coalesce(json_extract(progress,'$.report_by_source'),'{}'),
                          json_extract(progress,'$.parameters.request.end')
                   FROM jobs
                   WHERE id<>? AND json_extract(progress,'$.parameters.kind')='recorder'
                     AND json_extract(progress,'$.status') IN ('success','partial') AND
                         json_type(progress,'$.source_reports')='object'""", (request["id"],)
            ):
                bindings, details, stats = map(json.loads, (binding, reports, support))
                for role in others & details.keys():
                    if bindings.get(role) != epochs[role]:
                        continue
                    metrics = stats.get(role, {})
                    key = f"{epochs[role]}:0"
                    # Prefer the last retained interval; absent support, keep
                    # the earlier attempt and its reason rather than a blank.
                    rank = (metrics.get("retained_last", ""), metrics.get("last", end or ""),
                            metrics.get("complete_days", 0), metrics.get("partial_days", 0))
                    if key not in output or rank > output[key][0]:
                        output[key] = rank, recorder_report(details[role], metrics)
        return {key: row for key, (_, row) in output.items()}

    def verify_imports(self):
        with self._tx() as db:
            era = self._get(db, "era", 0)
            ids = [self._get(db, "v10_enedis_job"),
                   *(self._get(db, "import_latest:" + kind) for kind in ("file", "enedis"))]
        for ident in ids:
            if ident:
                jobs = Imports(self)
                status = jobs.status(ident)
                if status["status"] == "active" and status["phase"] in ("costs", "final"):
                    jobs.verify(ident, era=era)

    def diagnostic_integrity(self):
        with self._tx() as db:
            return {"quick_check": "ok" if db.execute("PRAGMA quick_check").fetchall() == [("ok",)] else "failed",
                    "schema": 3, "database_bytes": self.path.stat().st_size, "sqlite_version": sqlite3.sqlite_version}

    def queue_recalculation(self, start, end, at):
        # Publication is atomic already; verify just the selected range.
        with self._tx() as db:
            predicates, params = ["bridge=0"], []
            if start is not None:
                predicates.append("day>=?")
                params.append(start)
            if end is not None:
                predicates.append("day<?")
                params.append(end)
            rows = db.execute(f"SELECT scope,day FROM days WHERE {' AND '.join(predicates)}", params)
            tariffs = Tariffs(self._catalog(db))
            for scope, day in rows:
                self._report(db, scope, date.fromisoformat(day), tariffs)
        return {"status": "complete", "remaining_days": 0}

    def diagnostics(self):
        return self.maintenance_status()

    def assets(self, *, before):
        with self._tx() as db:
            records = self._get(db, "sources", {}).values()
            eligible = (r for r in sorted(records, key=lambda x: -x["epoch"]) if r["epoch"] < before
                        and r["source"]["role"].startswith("equipment:"))
            return {r["epoch"]: {**r["source"], "opened": r["opened"], "closed": r.get("closed")}
                    for r in islice(eligible, 100)}

    def day(self, day, scope, *, db=None, alternatives=False, published=None):
        if db is None:
            with self._tx() as db:
                return self.day(day, scope, db=db, alternatives=True)
        a, b = bounds(day, self.zone)
        key = (_scope(scope), str(day), 0)
        rev, main, local, delta, curves = self._published(db, key, a) if published is None else published
        total = _asset(main)
        curve = self._curve_group(main, curves)
        if total and local.native and local.meter == main.meter:
            total["reference_epochs"] = sorted({g.series.epoch for g in local.native})
        views = [_asset(local)] if local.native else [total] if total and total["epoch"] else []
        if alternatives:
            groups = (*main.native, *local.native)
            for raw, in db.execute("SELECT payload FROM packets WHERE (scope,day,bridge)=(?,?,?)"
                                   " AND payload IS NOT NULL", key):
                groups += unpack(json.loads(raw), a)
            by_stream = {}
            for item in groups:
                if item.series.role in ("energy", "power") and item.series.origin in ("direct", "recorder", "statistics"):
                    by_stream.setdefault(item.series, set()).update(item.cells)
            views = [_asset(View(parts)) for parts in local_views(
                tuple(group(s, cells) for s, cells in by_stream.items()), (a, b))]
        if not total and not views:
            return None
        return {"start": a, "end": b, "total": total, "local": views, "pending": False, "revision": rev,
                "curve": self._curve_summary(curve, a, b) if curve else None,
                "curve_difference_kwh": delta}

    @staticmethod
    def _curve_group(view, comparative):
        return next((g for g in (*view.native, *view.alternative, *comparative)
                     if g.series.origin in ("curve", "filecurve")), None)

    @staticmethod
    def _curve_summary(curve, a, b):
        spans = coverage((curve,))
        return {"origin": "file" if curve.series.origin == "filecurve" else curve.series.source,
                "curve_quality": ("measured" if all(c.quality in ("measured", "corrected") for c in curve.cells)
                                  else "declared" if curve.series.origin == "filecurve" else "unqualified"),
                "value": _quantity(sum((c.kwh for c in curve.cells), Fraction())), "coverage": duration(spans),
                "complete": spans == ((a, b),), "points": len(curve.cells),
                "resolution_min": min(c.resolution for c in curve.cells),
                "resolution_max": max(c.resolution for c in curve.cells)}

    def curve_view(self, db, catalog, day, scope):
        a, b = bounds(day, self.zone)
        _, main, _, delta, other = self._published(db, (_scope(scope), str(day), 0), a)
        curve = self._curve_group(main, other)
        if curve is None:
            return None
        tariff = Tariffs(catalog)
        intervals = []
        boundary = self._get(db, "closed_before")
        retained = boundary is None or day >= date.fromisoformat(boundary)-timedelta(days=self.policy.half_days)
        for c in curve.cells if retained else ():
            part = value(View((Group(curve.series, (c,)),)), tariff)
            category = next(iter(part.categories)) if len(part.categories) == 1 else None
            intervals.append({"start": c.start, "end": c.end, "kwh": _quantity(c.kwh), "quality": c.quality,
                              "category": category, "watts": _quantity(c.kwh * 1000 * HOUR/(c.end-c.start)),
                              "price": (_quantity(part.justified/c.kwh) if part.justified is not None and c.kwh else None),
                              "energy": part.justified})
        return {**self._curve_summary(curve, a, b), "start": a, "end": b, "intervals": intervals,
                "used_for_tariff": curve in (*main.native, *main.alternative),
                "detail_retained": retained, "compacted": False,
                "difference_kwh": _quantity(delta)}

    def day_report(self, day, scope):
        with self._tx() as db:
            return {**(self.day(day, scope, db=db, alternatives=True) or {}), **self.detail(day, scope, db=db)}

    def detail(self, day, scope, *, db=None):
        if db is None:
            with self._tx() as db:
                return self.detail(day, scope, db=db)
        tariff_day = []
        a, b = bounds(day, TEMPO_ZONE, 6)
        if self.zone == TEMPO_ZONE:
            by_stream = {}
            for label in (day, day+timedelta(days=1)):
                for bridge in (0, 1):
                    key = (_scope(scope), str(label), bridge)
                    anchor = self._domain(key)[0]
                    _, main, local, _, _ = self._published(db, key, anchor)
                    groups = (*main.alternative, *local.alternative)
                    for raw, in db.execute("SELECT payload FROM packets WHERE (scope,day,bridge)=(?,?,?)"
                                           " AND payload IS NOT NULL", key):
                        groups += unpack(json.loads(raw), anchor)
                    for g in groups:
                        if g.series.role == "register":
                            by_stream.setdefault(g.series, set()).update(c for c in g.cells if a <= c.start < c.end <= b)
            for parts in local_views(tuple(group(s, cells) for s, cells in by_stream.items() if cells), (a, b)):
                row = _asset(View(parts))
                if row:
                    tariff_day.append({**row, "start": a, "end": b})
        return {"tariff_day": tariff_day, "half": self.half_rows(db, self._catalog(db), scope, day, None)}

    def history(self, scope, start, end):
        with self._tx() as db:
            return {str(d): self.day(d, scope, db=db) for d in days(start, end)}

    def history_range(self, scope, start, end):
        with self._tx() as db:
            a, b = bounds(start, self.zone)[0], bounds(end, self.zone)[0]
            key = _scope(scope)
            rows, references = {}, {}
            for day in days(start, end):
                label = str(day)
                published = self._published(db, (key, label, 0), bounds(day, self.zone)[0])
                view = published[1]
                references[label] = view.support, {g.series for g in view.native}
                rows[label] = self.day(day, scope, db=db, published=published)
            return {"days": rows,
                    "trans_civil": list(self.crossing_rows(db, self._catalog(db), scope, a, b, references))}

    def crossing_rows(self, db, catalog, scope, start, end, references):
        tariffs = Tariffs(catalog)
        for view in self._crossings(db, _scope(scope), start, end, references, registers=False):
            cost = value(view, tariffs, valued=scope != "site_load")
            yield {
                **_asset(view), "support": view.support, "kwh": view.kwh,
                "energy": known_spending(cost.justified, cost.estimated),
                "justified_energy": cost.justified, "estimated_energy": cost.estimated,
                "priced_kwh": cost.justified_kwh+cost.estimated_kwh,
                "unpriced_kwh": cost.unpriced_kwh, "unallocated_kwh": cost.unattributed_kwh,
                "categories_kwh": cost.categories, "category_cost": cost.category_cost or {},
                "_exact_energy": _exact_energy(cost),
            }

    def differences(self, scope, day, *, db):
        output = self._differences(db, scope, day)
        for key, row in output.items():
            if row["concordance"] != "divergent":
                continue
            run = 1
            for i in range(1, self.thresholds.consecutive):
                prior = self._differences(db, scope, day-timedelta(days=i)).get(key)
                if prior is None or prior["concordance"] != "divergent":
                    break
                run += 1
            row["divergent"] = run >= self.thresholds.consecutive
        return output

    def _differences(self, db, scope, day):
        a, b = bounds(day, self.zone)
        _, official, local, _, _ = self._published(db, (_scope(scope), str(day), 0), a)
        pairs = []
        if local.native and local.meter and official.meter == local.meter:
            pairs.append((local, official, _asset(official)["origin"]))
        primary = local if local.native else official
        for source in self.epochs_by_id.values():
            role = source["source"]["role"]
            if not role.startswith("comparison:") or source["source"]["scope"] != scope:
                continue
            _, other, _, _, _ = self._published(db, (role, str(day), 0), a)
            if other.native:
                pairs.append((primary, other, str(source["epoch"])))
        result = {}
        for first, second, name in pairs:
            if first.support != ((a, b),) or second.support != ((a, b),):
                continue
            ref = _asset(first)
            signed = second.kwh - first.kwh
            relative = (100*signed/first.kwh
                        if first.kwh >= Fraction(self.thresholds.minimum) and first.kwh else None)
            diverges = (abs(signed) > Fraction(self.thresholds.absolute) and
                        (relative is None or abs(relative) > Fraction(self.thresholds.relative)))
            result[f"{ref['epoch']}/{name}"] = {
                "signed_kwh": str(_quantity(signed)), "relative": str(_quantity(relative)) if relative is not None else None,
                "concordance": "divergent" if diverges else "concordant",
                "coverage": b-a, "reference_epoch": ref["epoch"], "divergent": False,
            }
        return result

    def _remote_epochs(self, db):
        fingerprint = self._get(db, "remote_meter")
        return tuple(epoch for epoch in self.epochs_by_id if fingerprint and
                     self._get(db, f"remote_epoch:{epoch}") == fingerprint)

    def half_rows(self, db, catalog, scope, day, now, *, expenses=False, until=None):
        a, b = bounds(day, self.zone)
        snapshot = _snapshot(db)
        key = (catalog, scope, day, now if now is not None and now < b else None, expenses)
        if until is not None:
            b = min(b, until)
        closed_before = snapshot.closed_before if snapshot else self._get(db, "closed_before")
        observed = instant(now).astimezone(self.zone).date() if now is not None else None
        floor = max(filter(None, (observed, date.fromisoformat(closed_before) if closed_before else None)),
                    default=None)
        if floor and day < floor - timedelta(days=self.policy.half_days):
            return []
        cached = snapshot.halves.get(key, {}) if snapshot else {}
        if until is None and cached.get("complete"):
            return [row.copy() for row in cached["rows"]]
        _, selected, _, _, _ = self._published(db, (_scope(scope), str(day), 0), a)
        tariffs = Tariffs(catalog)
        parts = {}
        previous = cached.get("rows", ())
        resume = min(b, cached.get("through", a))
        resume -= (resume-a) % HALF
        for g in selected.native:
            buckets = {}
            for c in g.cells:
                # Only cells wholly owned by a bin. No synthetic half-hours from stats.
                at = a + (c.start-a)//HALF*HALF
                if at >= resume and c.end <= at + HALF and (until is None or c.end <= until) and (now is None or c.end <= now):
                    buckets.setdefault(at, []).append(c)
            for at, cells in buckets.items():
                parts.setdefault(at, []).append(Group(g.series, tuple(cells)))
        output = [r.copy() for r in previous[:(resume-a)//HALF]]
        general = expenses and scope in ("grid", "grid_import", "site_load")
        for at in range(resume, b, HALF):
            view = View(tuple(parts.get(at, ())))
            end = min(at+HALF, b)
            cost = value(view, tariffs, valued=scope != "site_load", complete=view.support == ((at, end),),
                         day=day, general=general, subscription_window=(at, end))
            row = HAFinance.project(view, cost, (at, end), day, scope, tariffs)
            row["at"] = at
            if not expenses:
                row["total"] = None  # The raw history detail is not an expense series.
            output.append(row)
        if not parts and not any(row["subscription"] is not None or row["kwh"] is not None for row in output):
            return []
        if snapshot and len(snapshot.halves) < 4 and len(output) > len(previous):
            snapshot.halves[key] = {"rows": [r.copy() for r in output], "through": b, "complete": until is None}
        return output


class HAFinance(Finance):
    """Keep the catalogue editor and summaries; all energy costs come from value()."""

    def catalog(self, db):
        return self.store._catalog(db)

    def rows(self, db, catalog, scope, start, end):
        if not 0 < (end-start).days <= 3660:
            raise ValueError("Finance range out of bounds")
        tariffs = Tariffs(catalog)
        if scope.startswith("equipment:") and _snapshot(db) and (end-start).days > 1:
            # Walk one indexed cursor per branch. Missing civil days still
            # project an empty proof; never zip sparse evidence to dense dates.
            records = iter(db.execute(
                "SELECT day,revision,payload FROM days WHERE scope=? AND bridge=0 AND day>=? AND day<? ORDER BY day",
                (scope, str(start), str(end))))
            record = next(records, None)
            output = []
            for day in days(start, end):
                raw = None
                if record and record[0] == str(day):
                    raw = record[1:]
                    record = next(records, None)
                output.append(self.day_row(db, catalog, scope, day, tariffs=tariffs, packet=raw))
            return output
        return [self.day_row(db, catalog, scope, day, tariffs=tariffs) for day in days(start, end)]

    def period_summary(self, db, catalog, scope, rows, *, now=None):
        out = super().period_summary(db, catalog, scope, rows, now=now)
        if len(rows) > 1:
            a = bounds(date.fromisoformat(rows[0]["day"]), self.store.zone)[0]
            left, right = bounds(date.fromisoformat(rows[-1]["day"]), self.store.zone)
            end = min(right, now) if now is not None else right
            references = {r["day"]: (r["_support"], r["_series"]) for r in rows}
            parts = list(self.store.crossing_rows(db, catalog, scope, a, end, references))
            if parts:
                # The civil rows already carry the chosen and valued proofs.
                # Add the indivisible blocks once; completeness is metadata.
                out.update(evidence_sums((out, *parts)), trans_civil=parts, status="partial")
                out["total"] = known_spending(out["energy"], out["subscription"])
                if out["total"] is None:
                    out["status"] = "unavailable"
                support = union(chain.from_iterable(chain((r["_support"] for r in rows),
                                                          (p["support"] for p in parts))))
                through = support[-1][1]
                continuous = support == ((a, through),)
                full = continuous and through == right
                prefix = continuous and bool(rows[-1].get("open")) and left < through < right
                out["period_support_complete"] = full
                out["kwh_status"] = ("estimated" if "estimated_power" in out["qualities"] else "complete"
                                     ) if full else "provisional" if prefix else "partial"
                if (out["total"] is not None and (full or prefix)
                        and out["expected_days"] == out["subscription_complete_days"]
                        and all(r["_exact_energy"] for r in (*rows, *parts) if r["kwh"] is not None)):
                    out["status"] = "complete" if full else "provisional"
                    if prefix:
                        out.update(through=through, includes_today=True)
        if "kwh_status" not in out:
            out["kwh_status"] = period_consumption_status(rows)
        return out

    def day_row(self, db, catalog, scope, day, *, open_at=None, tariffs=None, packet=...):
        snapshot = _snapshot(db)
        rows = snapshot.rows if snapshot else None
        key = (catalog, scope, day, open_at)
        if rows is not None and key in rows:
            return rows[key].copy()
        tariffs = tariffs or Tariffs(catalog)
        published = None if packet is ... else self.store._decode(packet, bounds(day, self.store.zone)[0])
        report = self.store._report(db, _scope(scope), day, tariffs, open_at=open_at,
                                    closed_before=snapshot.closed_before if snapshot else None, published=published)
        row = self.project(report.view, report.cost, report.domain, day, scope, tariffs,
                           open_at=open_at, local=report.local, local_cost=report.local_cost)
        if rows is not None and len(rows) < 1200:
            rows[key] = row.copy()
        return row

    @staticmethod
    def project(view, cost, domain, day, scope, tariffs, *, open_at=None, local=View(), local_cost=None):
        a, b = domain
        equipment = scope.startswith("equipment:")
        asset = _asset(view) or {}
        complete = view.support == (domain,)
        conflict = cost.partition_excess_kwh
        subtotal = known_spending(cost.justified, cost.estimated)
        energy_state = ("conflict" if conflict else "unavailable" if subtotal is None
                        else "partial" if not complete or cost.unpriced_kwh
                        else "estimated" if cost.estimated is not None else "complete")
        status = ("provisional" if open_at is not None else "complete") if cost.total is not None else (
            "partial" if subtotal is not None or cost.subscription is not None else "unavailable")
        local_reference = ({"kwh": local.kwh, "energy": local_cost.justified,
                             "priced_kwh": local_cost.justified_kwh, "categories_kwh": local_cost.categories,
                             "difference_kwh": view.kwh-local.kwh if complete and view.meter
                            and view.meter == local.meter and local.support == (domain,) else None}
                           if local_cost is not None else None)
        regimes = {rate.contract.regime if rate.contract else None for _, _, rate in tariffs.slices(a, b)}
        register_groups = tuple(g for g in view.alternative if g.series.role == "register")
        index_difference = (view.kwh - sum(c.kwh for g in register_groups for c in g.cells)
                            if register_groups and view.kwh is not None else None)
        return {
            "day": str(day), "scope": scope, "equipment": equipment, "kwh": view.kwh,
            "_support": view.support, "_series": {g.series for g in view.native}, "_exact_energy": _exact_energy(cost),
            "coverage_us": asset.get("coverage", 0), "day_us": b-a,
            "direct_coverage_us": asset.get("direct_coverage", 0),
            "statistical_coverage_us": asset.get("statistical_coverage", 0),
            "power_coverage_us": asset.get("coverage", 0) if asset.get("kind") == "power" else 0,
            "origin": asset.get("origin"), "quality": asset.get("quality"), "epoch": asset.get("epoch"),
            "energy": subtotal, "energy_status": energy_state, "status": status,
            "total": known_spending(subtotal, cost.subscription),
            "justified_energy": cost.justified, "estimated_energy": cost.estimated,
            "estimated_kwh": cost.estimated_kwh, "estimation_reasons": list(cost.estimation_reasons),
            "priced_kwh": cost.justified_kwh + cost.estimated_kwh if view.native else None,
            "unpriced_kwh": cost.unpriced_kwh, "unallocated_kwh": cost.unattributed_kwh,
            "subscription": cost.subscription, "subscription_complete": equipment or cost.subscription_complete,
            "categories_kwh": cost.categories,
            "category_cost": cost.category_cost or {},
            "tariff_status": "conflict" if conflict else "unknown" if subtotal is None else
                             "known" if not cost.unpriced_kwh and cost.estimated is None else "partial",
            "tariff_conflict": {"excess_kwh": conflict} if conflict is not None else None,
            "partition_excess_kwh": conflict, "missing": list(cost.missing),
            "index_status": ("residual" if index_difference else "matched") if index_difference is not None else None,
            "index_difference_kwh": index_difference, "pending": False, "local_reference": local_reference,
            "valuation": "site_load_not_grid_import" if scope == "site_load" else
                         "equipment_at_contract_price" if equipment else "purchase",
            "regime": regimes.pop() if len(regimes) == 1 else None,
            **({"open": True, "through": view.support[-1][1] if view.support else None, "since": a}
               if open_at is not None else {}),
        }
