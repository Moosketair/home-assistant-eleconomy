"""HA storage and wire projections over the single nucleus reference."""

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from ctypes import CDLL, get_errno
from dataclasses import asdict, replace
from datetime import date, timedelta
from decimal import Decimal
from errno import EEXIST
from fcntl import LOCK_EX, LOCK_NB, flock
from fractions import Fraction
from functools import cached_property
from hashlib import sha256
from itertools import chain, islice
import json
from os import O_DIRECTORY, O_RDONLY, close, fsencode, fsync, open as os_open, strerror
from os.path import commonprefix, lexists
from pathlib import Path
from secrets import token_hex
from shutil import copyfile
import sqlite3
from stat import S_ISDIR, S_ISREG
from tempfile import TemporaryDirectory
from threading import Condition

from .engine.evidence import catalog_from
from .engine.finance import Finance, days, evidence_sums, known_spending, period_consumption_status, summarize
from .engine.model import (
    HALF, HOUR, TEMPO_ZONE, Counter, CounterBoundary, CounterWindow, Reading, Source,
    advance, bounds, day_at, instant,
)
from .engine.schema import CATALOG_DDL
from .nucleus.proofs import (
    Group, Series, View, cell, coverage, duration, group, local_views, overlaps, pack, select, union, unpack,
)
from .nucleus.imports import Imports, recorder_report
from .nucleus.session import Barrier, SESSION_KEY, initial_state, validate
from .nucleus.store import Change, Stale, Store, dump
from .nucleus.valuation import Tariffs, bridge_ceiling, value

_READ_ROWS = ContextVar("eleconomy_read_rows", default=None)
_WRITER = ContextVar("eleconomy_writer", default=None)
_INVALIDATIONS = ContextVar("eleconomy_invalidations", default=None)
_RECORDER_BYTES = ContextVar("eleconomy_recorder_bytes", default=None)
_RECORDER_BUDGET_KEY = "cut:recorder-proof-budget"
_RECORDER_PENDING = "cut:recorder-pending"
_PENDING_BYTES = 32768
RECORDER_PROOF_BUDGET = 16 * 1024**2


class _RecorderFull(Stale):
    """Only a refused contradiction needs a durable publication fence."""

    changes = ()
    blocked = ()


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
    estimated = any(c.quality in ("estimated", "unqualified") for g in view.native for c in g.cells)
    quality = ("estimated_power" if power else "estimated_curve" if estimated else
               "consolidated" if series.origin == "official"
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

    # ELN3 is shared by the public writer and unpublished review builds.
    # Never infer provenance from the absence of a particular decision.
    application_id = 0x454C4E37
    storage_version = 7
    filename = "nucleus-v7.sqlite"
    schema = Store.schema + ";\n".join(CATALOG_DDL) + ";\n"

    def __init__(self, path, *, entry_id, zone, mode, policy, thresholds, transitioned=False, core_session=None,
                 core_booting=False):
        self.pending_path = self.database_path(path)
        self.entry_id = entry_id
        self.policy, self.thresholds = policy, thresholds
        self._options = zone, mode
        self.transitioned = transitioned
        self.transition_seed = None
        from zoneinfo import ZoneInfo

        self.zone, self.mode = ZoneInfo(zone), mode
        self.epochs_by_id = {}
        self.pending_meter_change = None
        self.core_session = core_session
        self.core_booting = core_booting
        # A reload rotates the entry lease but does not rotate Core's identity.
        self.session = f"{core_session}:{token_hex(8)[1:]}" if core_session is not None else token_hex(16)
        self.barrier = Barrier()
        self._lease = None
        self._retired = False
        # HA's live collector and import executors share this store. SQLite's
        # busy retry alone can starve a waiting import under steady reports.
        self._writer_order = Condition()
        self._writer_next = self._writer_serving = 0

    @contextmanager
    def _tx(self, write=False, *, before_commit=None, commit_guard=None, wait=True, opening=False,
            repair_admission=False):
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
        admitted = rolled_back = False
        invalidations = set()
        reopened = set()

        def rollback_confirmed():
            nonlocal rolled_back
            rolled_back = True

        @contextmanager
        def guarded_commit():
            with commit_guard() if commit_guard else nullcontext():
                if not invalidations:
                    yield
                    return
                with self.barrier.lock:
                    self.barrier.invalidate(invalidations)
                    yield
                    for scope in reopened:
                        self.barrier.recorder.pop(scope, None)

        try:
            if self._retired or self.barrier.failed:
                raise Stale("Collection writer closed")
            with super()._tx(True, before_commit=before_commit, commit_guard=guarded_commit, wait=wait,
                             after_rollback=rollback_confirmed if repair_admission else None) as db:
                admitted = True
                state = self._session_state(db)
                if not opening and state["active"] != (self.session if self._lease else None):
                    raise Stale("Different collection session")
                token = _WRITER.set(db)
                invalidate_token = _INVALIDATIONS.set(invalidations)
                totals = []
                budget_token = _RECORDER_BYTES.set(totals)
                try:
                    yield db
                    if totals:
                        self._set(db, _RECORDER_BUDGET_KEY, totals[0])
                        if self.barrier.recorder and invalidations:
                            pending = self._get(db, _RECORDER_PENDING, {})
                            reopened.update((self.barrier.recorder.keys() & invalidations) - pending.keys())
                finally:
                    _RECORDER_BYTES.reset(budget_token)
                    _INVALIDATIONS.reset(invalidate_token)
                    _WRITER.reset(token)
        except _RecorderFull as exc:
            # The entire publication, including any job cursor, has rolled
            # back. Keep the writer turn and validate the same HA authority
            # before committing only the refusal, never a partial frontier.
            if exc.changes:
                try:
                    self._defer_recorder(exc.changes, exc.blocked, commit_guard)
                except Stale:
                    # The stale HA token cannot authorize a decision. A
                    # local suspension needs no such authority. Remember
                    # only what a fresh authorized cut will have to prove.
                    self._defer_recorder(exc.changes, exc.blocked, None, verify=True)
                    raise
                finally:
                    self.barrier.committed(exc.blocked)
            raise
        except (OSError, sqlite3.Error) as exc:
            # The non-blocking Recorder handoff retries a busy BEGIN. No
            # operation was admitted in that case, let alone lost at commit.
            code = getattr(exc, "sqlite_errorcode", 0) & 255
            busy = code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
            # A denied SQLite authorization is a refusal of this handoff.
            # An unclassified statement error may instead indicate missing
            # shared storage, even if its transaction rolled back cleanly.
            rejected = repair_admission and rolled_back and not invalidations and code == sqlite3.SQLITE_AUTH
            if self._lease and not rejected and (admitted or wait or not busy):
                self.barrier.fail()
            raise
        finally:
            with order:
                self._writer_serving += 1
                order.notify_all()

    def initialize(self, _day=None):
        self._validate_mode(*self._options)
        namespace = self.pending_path.parent
        old = str(namespace).removesuffix(".nucleus.sqlite") + ".sqlite"
        if not self.transitioned and any(lexists(old+suffix) for suffix in ("", "-wal", "-shm", "-journal")):
            raise TransitionRequired("Eleconomy v10 history is preserved; reconstruction requires N4")
        if not lexists(namespace):
            if any(lexists(str(namespace)+suffix) for suffix in ("-wal", "-shm", "-journal")):
                raise TransitionRequired("Eleconomy SQLite sidecars exist without their database; files preserved")
            if self.transitioned and self.transition_seed is None:
                raise TransitionRequired("Reconstructed Eleconomy database is missing; restore it from backup")
            namespace.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".eleconomy-init-", dir=namespace.parent) as stage:
                staged = Path(stage)
                self._create(staged/self.filename, *self._options, self.entry_id)
                self._publish_namespace(staged, namespace)
        super().__init__(self.pending_path, zone=self._options[0], mode=self._options[1], reconfigure_mode=True,
                          owner=self.entry_id, create=False)
        with self._tx() as db:
            state = self._session_state(db)
            if state["active"] is None:
                # Offline tools may inspect a clean, inactive database.
                self.barrier.open(state, self._get(db, _RECORDER_PENDING, {}))

    @classmethod
    def database_path(cls, path):
        path = Path(path)
        return path if path.name == cls.filename else path / cls.filename

    @staticmethod
    def _sync_directory(path):
        fd = os_open(path, O_RDONLY | O_DIRECTORY)
        try:
            fsync(fd)
        finally:
            close(fd)

    def _publish_namespace(self, staged, target):
        """Claim the old filename as a directory; older SQLite writers cannot open it."""
        self._sync_directory(staged)
        try:
            rename = CDLL(None, use_errno=True).renameat2
        except AttributeError:
            raise OSError("Atomic directory publication unavailable") from None
        # Linux renameat2(AT_FDCWD, source, AT_FDCWD, target, RENAME_NOREPLACE).
        if rename(-100, fsencode(staged), -100, fsencode(target), 1):
            error = get_errno()
            if error != EEXIST:
                raise OSError(error, strerror(error), target)
        self._sync_directory(target.parent)

    def _check_storage(self):
        with self.checked_storage(self.path) as db:
            if self._get(db, "owner") != self.entry_id:
                raise TransitionRequired("Eleconomy database belongs to another entry; file preserved")
            was_transitioned = bool(self._get(db, "v10_reconstruction"))
            if self.transitioned != was_transitioned and not self._get(db, "factory"):
                raise TransitionRequired("Eleconomy reconstruction marker does not match; file preserved")

    def _seed(self, db):
        db.execute(f"PRAGMA user_version={self.storage_version}")
        self._set(db, SESSION_KEY, initial_state())
        if self.transition_seed is not None:
            self.transition_seed(db)

    @classmethod
    def _session_state(cls, db):
        return validate(cls._get(db, SESSION_KEY), cls._get(db, "era", 0))

    def begin_collection(self, sources):
        """Take exclusive runtime ownership before subscribing or serving."""
        if self._lease or self._retired:
            raise Stale("Collection already started")
        self.barrier.stop()
        lease = self.path.open("rb")
        try:
            flock(lease, LOCK_EX | LOCK_NB)
            with self._tx(True, opening=True) as db:
                state = self._session_state(db)
                for scope in state["exposed"]:
                    if state["review"].get(scope) in (None, "recorder_admission"):
                        state["review"][scope] = "lost_signal"
                exposed = {self.signal_scope(src) for src in sources}
                state.update(active=self.session, exposed=sorted(exposed))
                self._set(db, SESSION_KEY, state)
                pending = self._get(db, _RECORDER_PENDING, {})
            self._lease = lease
            self.barrier.open(state, pending)
        except BaseException:
            lease.close()
            raise

    def abandon_collection(self):
        """A failed setup is not a clean drain. Leave the marker in place."""
        self.barrier.stop()
        self._retired = True
        if self._lease:
            self._lease.close()
            self._lease = None

    @staticmethod
    def signal_scope(source):
        return "comparison:base" if source.role == "tariff:base" else _source_scope(vars(source))

    def finish_collection(self):
        """Called only after listeners, writer and import tasks have drained."""
        if not self._lease:
            raise Stale("No collection session")
        self.barrier.stop()
        with self._tx(True) as db:
            state = self._session_state(db)
            if any(state["review"].get(scope) in (None, "recorder_admission") for scope in self.barrier.pending):
                raise Stale("Uncommitted collection signal")
            state.update(active=None, exposed=[])
            self._set(db, SESSION_KEY, state)
            self._retired = True
        self._lease.close()
        self._lease = None

    def finalize_unloaded(self):
        """Once Core has withdrawn the platforms, never resume a half-unloaded entry."""
        try:
            self.finish_collection()
        except (OSError, sqlite3.Error, Stale):
            self.abandon_collection()
            return False
        return True

    def _generation(self, scope):
        self.barrier.require(scope)
        return self.session, self.barrier.stamp(scope)

    def deliver(self, prepared, send):
        with self._tx(True) as db, self.barrier.lock:
            if prepared.entry != self._entry or prepared.generation != self._generation(prepared.scope):
                raise Stale("Collection changed before delivery")
            self._authority(db, prepared.era)
            send(prepared.report)

    def _review_late(self, db, scope, key, reading):
        checkpoint = self._get(db, key)
        if checkpoint[1] == reading.at:
            value = Decimal(checkpoint[2]) if checkpoint[2] is not None else None
            if (value, checkpoint[3]) == (reading.value, reading.reset):
                return
        row = db.execute("SELECT payload FROM detail WHERE at=? AND series=? AND kind='raw'",
                         (reading.at, key)).fetchone()
        if row:
            value, reset, _ = json.loads(row[0])
            if (None if value == "None" else Decimal(value)) == reading.value and reset == reading.reset:
                return
        reason = "conflict" if row or checkpoint[1] == reading.at else "late"
        self._review_counter(db, scope, reason)

    def _review_counter(self, db, scope, reason):
        self.barrier.contest(scope, reason)
        state = self._session_state(db)
        if state["review"].get(scope) in (None, "recorder_admission"):
            state["review"][scope] = reason
        self._set(db, SESSION_KEY, state)

    @classmethod
    @contextmanager
    def checked_storage(cls, path):
        """Verify both the immutable header and committed state, including WAL."""
        path = cls.database_path(path)
        namespace = path.parent
        info = namespace.lstat()
        if not S_ISDIR(info.st_mode):
            if not S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise TransitionRequired("Aliased Eleconomy database preserved")
            with namespace.open("rb") as stream:
                header = stream.read(100)
            if header[:16] == b"SQLite format 3\0" and int.from_bytes(header[68:72]) == 0x454C4E33:
                raise TransitionRequired("Cannot distinguish public beta.8 from intermediate storage; file preserved")
            raise TransitionRequired("Foreign Eleconomy database preserved; reconstruction requires N4")
        if not lexists(path):
            if any(namespace.glob("nucleus-v*.sqlite")):
                raise TransitionRequired("Unsupported Eleconomy storage format; files preserved")
            raise TransitionRequired("Eleconomy database missing from its namespace; restore it from backup")
        for suffix in ("", "-wal", "-shm", "-journal"):
            part = Path(str(path)+suffix)
            if lexists(part):
                meta = part.lstat()
                if not S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                    raise TransitionRequired("Aliased Eleconomy database preserved")
        with path.open("rb") as stream:
            header = stream.read(100)
        if (header[:16] != b"SQLite format 3\0" or int.from_bytes(header[68:72]) != cls.application_id
                or int.from_bytes(header[60:64]) != cls.storage_version):
            raise TransitionRequired("Foreign Eleconomy database preserved; reconstruction requires N4")
        try:
            with cls._preflight(path) as db:
                if (db.execute("PRAGMA application_id").fetchone()[0] != cls.application_id or
                        db.execute("PRAGMA user_version").fetchone()[0] != cls.storage_version):
                    raise TransitionRequired("Unknown Eleconomy storage version; file preserved")
                cls._session_state(db)
                yield db
        except TransitionRequired:
            raise
        except (sqlite3.Error, ValueError):
            raise TransitionRequired("Unrecognized Eleconomy session or owner; file preserved") from None

    @classmethod
    @contextmanager
    def _preflight(cls, path):
        files = [path, *(Path(str(path)+suffix) for suffix in ("-wal", "-journal"))]

        def signature(item):
            try:
                st = item.lstat()
            except FileNotFoundError:
                return None
            if not S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise TransitionRequired("Aliased Eleconomy database preserved")
            return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size

        before = [signature(f) for f in files]
        if not any(s and s[-1] for s in before[1:]):
            with cls._immutable(path) as db:
                yield db
        else:
            # Never let SQLite create a SHM or recover a journal in the
            # original directory until the actual committed state is known.
            with TemporaryDirectory(prefix="eleconomy-preflight-") as directory:
                for item, meta in zip(files, before):
                    if meta and meta[-1]:
                        copyfile(item, Path(directory) / item.name)
                db = sqlite3.connect((Path(directory)/path.name).as_uri()+"?mode=rw", uri=True)
                try:
                    db.execute("PRAGMA trusted_schema=OFF")
                    yield db
                finally:
                    db.close()
        if before != [signature(f) for f in files]:
            raise TransitionRequired("Storage changed during format verification")

    @staticmethod
    @contextmanager
    def _immutable(path):
        db = sqlite3.connect(path.absolute().as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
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

    def _stored(self, db, key, anchor):
        if _WRITER.get() is not db:
            self.barrier.require(key[0])
        snapshot = _snapshot(db)
        if snapshot is None or key[2]:
            return super()._stored(db, key, anchor)
        # A prefix comparison needs the two daily proofs again, not a year
        # of decoded cells. Keep just the last pair, including empty proofs.
        proofs = snapshot.proofs
        if key not in proofs:
            if len(proofs) >= 2:
                del proofs[next(iter(proofs))]
            proofs[key] = super()._stored(db, key, anchor)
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
            self._set_recorder_evidence(db, "recorder_history", rows)

    def _set_recorder_evidence(self, db, key, value):
        totals = _RECORDER_BYTES.get()
        if not totals:
            kept = self._get(db, _RECORDER_BUDGET_KEY)
            if kept is None:
                kept, = db.execute(
                    "SELECT COALESCE(SUM(length(CAST(key AS BLOB))+length(CAST(payload AS BLOB))),0) FROM state"
                    " WHERE key != ? AND (key GLOB 'cut:recorder-*' OR key GLOB 'cut:recorder:*'"
                    " OR key GLOB 'cut:statistics-review:*'"
                    " OR key GLOB 'binding:recorder-statistics:*' OR key='recorder_history')",
                    (_RECORDER_BUDGET_KEY,),
                ).fetchone()
            totals.append(kept)
        old = db.execute("SELECT length(CAST(key AS BLOB))+length(CAST(payload AS BLOB)) FROM state WHERE key=?",
                         (key,)).fetchone()
        payload = dump(value)
        if key == _RECORDER_PENDING:
            # Reserve once, within the same logical ceiling. At saturation
            # even a one-byte increase would prevent recording the refusal.
            payload = payload.ljust(_PENDING_BYTES)
        size = len(key.encode()) + len(payload.encode())
        total = totals[0] + size - (old[0] if old else 0)
        if total > RECORDER_PROOF_BUDGET:
            raise _RecorderFull("Recorder decision budget exceeded")
        db.execute("INSERT OR REPLACE INTO state(key,payload) VALUES (?,?)", (key, payload))
        totals[0] = total

    def configure(self, sources, now, history_by_role, confirmation, confirmed_at, blocked, proofs):
        meter_change = None
        with self._tx(True) as db:
            if self._lease and {self.signal_scope(s) for s in sources} != set(self._session_state(db)["exposed"]):
                raise Stale("Unarmed collection scope")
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
                    if source.kind == "energy" and self._ambiguous_reassignment(
                            db, source, saved.values()):
                        # Only this setup's fresh ambiguity can be resolved by
                        # the subsequent hybrid attestation. Never lift a
                        # review inherited from an earlier session.
                        if (self.mode == "hybrid" and role == "energy" and previous and previous.get("meter")
                                and self.signal_scope(source) == "grid" and "grid" not in self.barrier.review
                                and "grid" not in self._session_state(db)["review"]):
                            meter_change = previous["epoch"], n
                        self.barrier.contest(self.signal_scope(source), "identity")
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
            if self._get(db, _RECORDER_PENDING) is None:
                try:
                    self._set_recorder_evidence(db, _RECORDER_PENDING, {})
                except _RecorderFull:
                    # A previously full v7 store must retain all its evidence.
                    pass
            if self.barrier.review:
                self._bind_review(db, saved, active)
            if restrictions:
                db.execute("DELETE FROM state WHERE key='v10_source_restrictions'")
        self.epochs_by_id = {int(key): row for key, row in saved.items()}
        self.pending_meter_change = meter_change
        self.retry_recorder_decisions()
        return active

    def _ambiguous_reassignment(self, db, source, previous):
        """A different HA binding says nothing about the old physical index."""
        family = source.role.partition(":")[0]
        for record in previous:
            old = Source(**record["source"])
            # Adding an alias first and removing its predecessor later is
            # indistinguishable from an expansion on registry fields alone.
            replaces_asset = family in ("equipment", "comparison") and old.role.startswith(family + ":")
            related = (old.role == source.role or old.entity == source.entity or old.identity == source.identity
                       or replaces_asset)
            if old.kind != "energy" or not related or (old.entity, old.identity) == (source.entity, source.identity):
                continue
            scope, series = self._series(record)
            _, raw_series = self._series(record, "recorder")
            if (self._get(db, self._point_key(scope, series)) is not None
                    or self._get(db, self._boundary_key(scope, raw_series)) is not None
                    or db.execute("SELECT 1 FROM days WHERE scope=? LIMIT 1", (scope,)).fetchone()):
                return True
        return False

    def _bind_review(self, db, saved, active):
        """A renamed role or scope cannot discard an unresolved physical premise."""
        state = self._session_state(db)
        reviews = state["review"]
        reviews.update(self.barrier.review)
        while True:
            bindings = {key: set() for key in ("role", "entity", "identity")}
            for record in saved.values():
                source = Source(**record["source"])
                if reviews.get(self.signal_scope(source)) not in (None, "recorder_admission"):
                    for field, names in bindings.items():
                        names.add(getattr(source, field))
            dependent = set()
            for epoch in active.values():
                source = Source(**saved[str(epoch)]["source"])
                if any(getattr(source, key) in values for key, values in bindings.items()):
                    dependent.add(self.signal_scope(source))
            additional = {s for s in dependent if reviews.get(s) in (None, "recorder_admission")}
            if not additional:
                break
            for scope in additional:
                self.barrier.contest(scope, "identity")
                reviews[scope] = "identity"
        if reviews:
            self._set(db, SESSION_KEY, state)

    def series(self, epoch, origin="direct"):
        return self._series(self.epochs_by_id[epoch], origin)

    @staticmethod
    def _series(record, origin="direct"):
        src = record["source"]
        role = src["role"]
        category = role.partition(":")[2] if role.startswith("tariff:") else ""
        if category and category != "base":
            kind = "register"
        elif role.startswith("comparison:") and src["kind"] == "energy":
            # Separate scope, kept for comparison only at presentation.
            kind = "energy"
        else:
            kind = src["kind"]
        meter = record.get("meter", "local" if role in ("energy", "power") or category else "")
        # A redundant Base register cannot replace or count alongside the general.
        scope = "comparison:base" if category == "base" else _source_scope(src)
        return scope, Series(role, record["epoch"], origin, kind, category if kind == "register" else "",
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

    def ingest(self, events, *, before_commit=None):
        with self._tx(True, before_commit=before_commit) as db:
            return self._ingest(db, events)

    def _ingest(self, db, events):
        era = self._get(db, "era", 0)
        self._authority(db, era)
        active = self._get(db, "active_sources", {})
        exposed = set(self._session_state(db)["exposed"]) if self._lease else None
        with self.barrier.lock:
            if self.barrier.review:
                state = self._session_state(db)
                state["review"].update(self.barrier.review)
                self._set(db, SESSION_KEY, state)
        observations = []
        blocked, temperatures, colors = {}, [], {}
        for epoch, reading in events:
            record = self.epochs_by_id[epoch]
            src = record["source"]
            if active.get(src["role"]) != epoch:
                raise Stale("Inactive collection epoch")
            if record.get("prior_role") and reading.at < record["opened"] and not reading.invalidate:
                continue
            if reading.invalidate:
                blocked[epoch] = reading.at
            scope, s = self.series(epoch) if src["kind"] != "temperature" else (_source_scope(src), None)
            if exposed is not None and scope not in exposed:
                raise Stale("Unarmed collection scope")
            if scope in self.barrier.review:
                continue
            if src["kind"] == "temperature":
                temperatures.append((epoch, reading))
                continue
            if src["regime"] == "tempo" and src["kind"] == "period" and reading.value:
                colors[day_at(reading.at, TEMPO_ZONE, 6)] = reading.value.partition("_")[0]
            unit = {"energy": "kWh", "power": "kW", "period": None}[src["kind"]]
            observations.append((scope, s, reading, unit))
        # Bound each publication to at most 64 day-scopes, including bridges.
        count = sum(self.collect(observations[i:i+16], era=era, session=self.session, _db=db,
                                  max_index_gap=self.policy.energy_gap, max_w_gap=self.policy.power_gap,
                                  max_kw=self.policy.max_kw, core_session=self.core_session, core_booting=self.core_booting)
                    for i in range(0, len(observations), 16))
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

    def _apply(self, db, changes):
        decisions = tuple(c for c in changes if c.statistical_conflict or c.opposed_candidates
                          or isinstance(c.physical_cut, CounterWindow) and c.physical_cut.opposed)
        affected = self._affected_recorder(db, decisions) if decisions else set()
        try:
            if self.barrier.recorder or self.barrier.admission_only:
                scopes = {c.scope for c in changes if c.series.origin in ("recorder", "statistics")}
                if scopes & self.barrier.admission_only:
                    raise _RecorderFull("Recorder admission budget exhausted")
                if waiting := scopes & self.barrier.recorder.keys():
                    self._revalidate_recorder(db, waiting, decisions)
            return self._apply_changes(db, changes)
        except _RecorderFull as exc:
            if not exc.changes:
                exc.changes = decisions
                # Close before rollback, including the interval between the
                # refused transaction and the durable refusal.
                exc.blocked = affected
                for scope in exc.blocked:
                    self.barrier.signal(scope)
            raise

    def _apply_changes(self, db, changes):
        if self.barrier.review:
            if any(c.scope in self.barrier.review and c.series.origin != "direct" for c in changes):
                raise Stale("Publication requires independent requalification")
            changes = [c for c in changes if c.scope not in self.barrier.review]
        admitted = []
        conflicts = []
        blocked = set()
        switches = set()
        opposed_days = {}
        for change in changes:
            if change.opposed_candidates:
                opposed_days.setdefault((change.series.epoch, change.day), []).extend(change.opposed_candidates)
                continue
            if change.statistical_conflict is not None:
                conflicts.append(change)
                blocked.add((change.scope, self._statistical_lane(change.series)))
                continue
            if change.cells and self._reference_rank((Group(change.series, change.cells),)):
                switches.add(change.scope)
            if change.physical_cut:
                if (change.series.origin != "recorder" or change.series.role not in ("energy", "register")
                        or change.bridge or change.correction is not None):
                    raise ValueError("Invalid physical Recorder cut")
                if isinstance(change.physical_cut, CounterWindow):
                    if not self._admit_counter_boundary(db, change):
                        continue
                    for hour, _ in change.physical_cut.opposed:
                        for t in (hour, hour+1):
                            opposed_days.setdefault((change.series.epoch, day_at(t*HOUR, self.zone)), [])
                else:
                    # A span submitted without a physical frontier cannot
                    # widen an already evaluated date or carry its proof forward.
                    key = "cut:recorder:" + dump((change.scope, str(change.day), change.series.key))
                    boundary = self._counter_boundary(db, self._boundary_key(change.scope, change.series))
                    if (boundary and change.day <= boundary.day) or self._get(db, key) is not None:
                        continue
                    self._set_recorder_evidence(db, key, self._get(db, "era", 0))
            admitted.append(change)
        admitted = [c for c in admitted if c.series.origin != "statistics" or (
            (c.scope, self._statistical_lane(c.series)) not in blocked and
            self._statistical_lane(c.series) not in self._statistical_reviews(db, c.scope).get("lanes", {}))]
        previous = {scope: self._scope_rank(db, scope) for scope in switches}
        changed_scopes = set()
        changed = super()._apply(db, admitted, changed_scopes=changed_scopes)
        for change in admitted:
            if change.statistical_basis:
                key = self._statistical_basis_key(change.series.epoch, change.day)
                basis = self._statistical_bases(db, key)
                basis.update((c.start//HOUR, (left, right)) for c, left, right in change.statistical_basis)
                self._set_recorder_evidence(db, key, self._pack_statistical_bases(basis))
        if changed:
            # Fence prepared reads at commit, including same-rank additions.
            _INVALIDATIONS.get().update(c.scope for c in admitted
                                        if c.scope in changed_scopes and c.series.origin in ("recorder", "statistics"))
        retired = {}
        if opposed_days:
            withdrawn, retired = self._withdraw_opposed_statistics(db, opposed_days)
            changed += withdrawn
        # A positive raw decision takes precedence over a competing
        # statistical update. It must not contest the entire lane and hide
        # its unaffected neighbours.
        for change in conflicts:
            if removed := retired.get((change.series.epoch, change.day)):
                old, new, _ = change.statistical_conflict
                version, _, _ = self._series_evidence(db, change)
                change = replace(change, version=version)
                if old in removed:
                    if change.statistical_basis:
                        replacement = replace(change, cells=(new,), statistical_conflict=None)
                        # The outer publication has already revalidated all
                        # decisions under its transaction and commit guard.
                        changed += self._apply_changes(db, (replacement,))
                    continue
            # A sibling lane can advance the day revision in this transaction.
            if self._contest_statistics(db, change):
                changed = changed or 1
        _INVALIDATIONS.get().update(scope for scope, rank in previous.items() if self._scope_rank(db, scope) != rank)
        return changed

    def _contest_statistics(self, db, change):
        old, new, signature = change.statistical_conflict
        version, stored, published = self._series_evidence(db, change)
        if (change.series.origin != "statistics" or change.bridge or change.cells or old not in stored
                or old.support != new.support or old == new or version != change.version):
            raise Stale("Statistical publication changed before review")
        key = "cut:statistics-review:" + change.scope
        saved = self._statistical_reviews(db, change.scope) or {"lanes": {}}
        lane = self._statistical_lane(change.series)
        current = saved["lanes"].get(lane, {})
        if current.get("status") == "withdrawn":
            return
        proof = {"version": 1, "era": self._get(db, "era", 0), "scope": change.scope,
                 "day": str(change.day), "revision": self._dependencies(db, change.key),
                 "series_version": version, "signature": signature,
                 "published": pack((Group(published, (old,)),), 0),
                 "observed": pack((Group(change.series, (new,)),), 0)}
        digest = sha256(dump(proof).encode()).hexdigest()
        if current.get("id") != digest:
            saved["lanes"][lane] = {"id": digest, "status": "contested", **proof}
            saved["latest"] = lane
            self._set_recorder_evidence(db, key, saved)
            _INVALIDATIONS.get().add(change.scope)
            return True

    def statistical_reviews(self, scope):
        with self._tx() as db:
            reviews = self._statistical_reviews(db, _scope(scope))
            if reviews:
                # Keep the existing receipt fields for a single review.
                return {**reviews["lanes"][reviews["latest"]], "reviews": list(reviews["lanes"].values())}

    def withdraw_statistics(self, scope, receipt):
        """Acknowledge this exact conflict and retire its statistical alternative."""
        scope = _scope(scope)
        key = "cut:statistics-review:" + scope
        with self._tx(True) as db:
            reviews = self._statistical_reviews(db, scope)
            review = next((r for r in reviews.get("lanes", {}).values() if r["id"] == receipt), None)
            if review is None:
                raise Stale("Review has changed")
            self._authority(db, review["era"])
            if review["status"] == "withdrawn":
                return review
            proof = {name: data for name, data in review.items() if name not in ("id", "status")}
            if sha256(dump(proof).encode()).hexdigest() != receipt:
                raise Stale("Review certificate changed")
            day = date.fromisoformat(review["day"])
            published, = unpack(review["published"], 0)
            change = Change(scope, day, published.series, ())
            version, stored, series = self._series_evidence(db, change)
            if (series != published.series or version != review["series_version"] or not set(published.cells).issubset(stored)
                    or review["revision"] != self._dependencies(db, change.key)):
                raise Stale("Statistical proof changed")
            review["status"] = "withdrawn"
            self._set_recorder_evidence(db, key, reviews)
            _INVALIDATIONS.get().add(scope)
            return review

    @staticmethod
    def _boundary_key(scope, series):
        return "cut:recorder-boundary:" + dump((scope, series.key))

    @classmethod
    def _counter_boundary(cls, db, key):
        raw = cls._get(db, key)
        if raw is None:
            return None
        day, at, value, reset, counter, rejected, *tail = raw
        if counter is not None:
            level, at_level, origin, reason = counter
            counter = Counter(Decimal(level), at_level, origin, reason)
        return CounterBoundary(date.fromisoformat(day),
                               Reading(at, Decimal(value) if value is not None else None, reset,
                                        counter=counter, rejected_resets=tuple(rejected)),
                               tuple((h, Decimal(q)) for h, q in tail[0]) if tail else (),
                               tuple(Decimal(q) for q in tail[1]) if len(tail) > 1 else ())

    def recorder_boundary(self, epoch):
        scope, series = self.series(epoch, "recorder")
        with self._tx() as db:
            return self._counter_boundary(db, self._boundary_key(scope, series))

    @staticmethod
    def _opposed_key(epoch, day):
        return f"cut:recorder-opposed:{epoch}:{day}"

    @staticmethod
    def _statistical_basis_key(epoch, day):
        return f"binding:recorder-statistics:{epoch}:{day}"

    def _statistical_bases(self, db, key):
        stored = self._get(db, key)
        if stored is None:
            return {}
        first, samples, *prefix = stored
        stem = prefix[0] if prefix else ""
        basis, previous = {}, None
        for offset, sample in enumerate(samples):
            if isinstance(sample, list):
                left, right = sample
                previous = stem+right
                basis[first+offset] = (stem+left, previous)
            elif sample is not None:
                right = stem+sample
                basis[first+offset] = (previous, right)
                previous = right
            else:
                previous = None
        return basis

    @staticmethod
    def _pack_statistical_bases(basis):
        # Adjacent statistics from the same observation reuse their common
        # endpoint. Independent cuts and gaps still keep both exact premises.
        first = min(basis)
        stem = commonprefix([value for pair in basis.values() for value in pair])
        prefix = len(stem)
        samples, previous = [], None
        for hour in range(first, max(basis)+1):
            left, right = basis.get(hour, (None, None))
            if left is None:
                samples.append(None)
            elif left == previous:
                samples.append(right[prefix:])
            else:
                samples.append([left[prefix:], right[prefix:]])
            previous = right
        return [first, samples, stem] if stem else [first, samples]

    @staticmethod
    def _opposed_cell(c, basis, levels):
        hour = c.start//HOUR
        return any(Decimal(level) == Decimal(denied)
                   for stamp, level in zip((str(hour-1), str(hour)), basis, strict=True)
                   for denied in HAStore._opposed_levels(levels.get(stamp, ())))

    @staticmethod
    def _opposed_levels(levels):
        return (levels,) if isinstance(levels, str) else levels

    def _affected_recorder(self, db, decisions):
        """A veto for future admissions need not suspend a different publication."""
        affected = set()
        days = {}
        for change in decisions:
            epoch = change.series.epoch
            if change.statistical_conflict:
                affected.add(change.scope)
            elif change.opposed_candidates:
                days.setdefault((epoch, change.day), ({}, []))[1].extend(change.opposed_candidates)
            else:
                for hour, level in change.physical_cut.opposed:
                    for t in (hour, hour+1):
                        key = epoch, day_at(t*HOUR, self.zone)
                        days.setdefault(key, ({}, []))[0].setdefault(str(hour), set()).add(level)
        for (epoch, day), (extra, observed) in days.items():
            scope, series = self.series(epoch, "statistics")
            _, prior, _ = self._series_evidence(db, Change(scope, day, series, ()))
            if any(self._opposed_statistics(db, epoch, day, prior, observed, extra)):
                affected.add(scope)
        return affected

    def _opposed_statistics(self, db, epoch, day, prior, observed, extra=None):
        levels = self._get(db, self._opposed_key(epoch, day), {})
        for hour, added in (extra or {}).items():
            levels[hour] = (*self._opposed_levels(levels.get(hour, ())), *added)
        basis = self._statistical_bases(db, self._statistical_basis_key(epoch, day))
        # A matching quantity in a v7 packet does not identify its original
        # endpoints. Keep such cells under review, not as refuted proofs.
        unresolved = {c for c, *pair in observed if self._opposed_cell(c, pair, levels)}
        excluded = {
            c for c in prior if (pair := basis.get(c.start//HOUR)) and self._opposed_cell(c, pair, levels)
        }
        held = {c for c in prior if c in unresolved and c.start//HOUR not in basis}
        return excluded, held

    def _withdraw_opposed_statistics(self, db, days):
        """Retain the refuted cells as provenance, outside both selection inputs."""
        corrections = []
        retired = {}
        for (epoch, day), observed in sorted(days.items()):
            scope, series = self.series(epoch, "statistics")
            change = Change(scope, day, series, ())
            version, prior, retained = self._series_evidence(db, change)
            excluded, held = self._opposed_statistics(db, epoch, day, prior, observed)
            if not (excluded or held):
                continue
            retired[epoch, day] = excluded | held
            start, end = self._domain(change.key)
            for kind, evidence in (("refuted", excluded), ("unqualified", held)):
                if evidence:
                    key = f"cut:recorder-{kind}:{epoch}:{day}"
                    proofs = unpack(self._get(db, key, []), start)
                    proof = group(retained, evidence)
                    if proof not in proofs:
                        self._set_recorder_evidence(db, key, pack((*proofs, proof), start))
            corrections.append(replace(change, series=retained, version=version+1, correction=(start, end),
                                        cells=tuple(c for c in prior if c not in excluded and c not in held)))
        _INVALIDATIONS.get().update(c.scope for c in corrections)
        return super()._apply(db, corrections), retired

    def _admit_counter_boundary(self, db, change):
        cut = change.physical_cut
        key = self._boundary_key(change.scope, change.series)
        current = self._counter_boundary(db, key)
        if current and (change.day < current.day or change.day == current.day and not current.pending):
            return False
        if cut.predecessor != current:
            raise Stale("Recorder counter frontier changed before publication")
        point = cut.closing.point
        _, end = self._domain(change.key)
        if cut.closing.day != change.day or point.at > end or (current and point.at < current.point.at):
            raise ValueError("Invalid Recorder counter frontier")
        guard = point.counter
        counter = [str(guard.level), guard.at, guard.origin, guard.broken] if guard else None
        record = [str(change.day), point.at, str(point.value) if point.value is not None else None,
                  point.reset, counter, point.rejected_resets]
        if cut.closing.pending:
            record.append([[h, str(q)] for h, q in cut.closing.pending])
            if cut.closing.qualified:
                record.append([str(q) for q in cut.closing.qualified])
        self._set_recorder_evidence(db, key, record)
        self._record_oppositions(db, change.series.epoch, cut.opposed)
        return True

    def _record_oppositions(self, db, epoch, rejected):
        # HA labels a delta by its second index. A rejected final index
        # therefore also constrains the following civil day's first hour.
        days = {}
        for hour, level in rejected:
            for day in {day_at(t*HOUR, self.zone) for t in (hour, hour+1)}:
                days.setdefault(day, {}).setdefault(str(hour), set()).add(str(level))
        for day, added in days.items():
            key = self._opposed_key(epoch, day)
            opposed = self._get(db, key, {})
            for hour, levels in added.items():
                opposed[hour] = sorted(levels.union(self._opposed_levels(opposed.get(hour, ()))))
            self._set_recorder_evidence(db, key, opposed)
        return days

    @staticmethod
    def _decision(change):
        """Only negative evidence survives a refused publication. No new kWh."""
        if change.statistical_conflict:
            old, new, signature = change.statistical_conflict
            data = ["contest", pack([Group(change.series, (c,)) for c in (old, new)], 0), signature]
        elif change.opposed_candidates:
            cells, pairs = zip(*[(c, [left, right]) for c, left, right in change.opposed_candidates])
            data = ["check", pack((Group(change.series, cells),), 0), pairs]
        else:
            data = ["reject", [[h, str(q)] for h, q in change.physical_cut.opposed]]
        return [change.series.epoch, str(change.day), *data]

    def _revalidate_recorder(self, db, scopes, decisions):
        pending = self._get(db, _RECORDER_PENDING)
        for scope in scopes:
            expected = pending[scope][1]
            supplied = {self._verification(c) for c in decisions if c.scope == scope}
            if any(row[2] != "verify" or row[3] not in supplied for row in expected):
                raise _RecorderFull("Recorder decision budget pending")
            del pending[scope]
        self._set_recorder_evidence(db, _RECORDER_PENDING, pending)
        _INVALIDATIONS.get().update(scopes)

    @classmethod
    def _verification(cls, change):
        return sha256(dump(cls._decision(change)).encode()).hexdigest()

    def _defer_recorder(self, changes, affected, commit_guard, *, verify=False):
        scopes = {c.scope for c in changes}
        fallback = set()

        @contextmanager
        def guarded():
            with commit_guard() if commit_guard else nullcontext(), self.barrier.lock:
                yield
                for scope in scopes - fallback:
                    self.barrier.recorder[scope] = pending[scope][0]
                self.barrier.admission_only.update(fallback - affected)
                for scope in fallback & affected:
                    self.barrier.contest(scope, "recorder_capacity")

        try:
            with super()._tx(True, commit_guard=guarded) as db:
                state = self._session_state(db)
                if state["active"] != (self.session if self._lease else None):
                    raise Stale("Different collection session")
                pending = self._get(db, _RECORDER_PENDING)
                for change in changes:
                    scope = change.scope
                    if pending is None:
                        fallback.add(scope)
                        continue
                    entry = pending.setdefault(scope, [False, []])
                    entry[0] |= scope in affected
                    rows = entry[1]
                    digest = self._verification(change)
                    check = [change.series.epoch, str(change.day), "verify", digest]
                    decision = check if verify else self._decision(change)
                    if not verify and check in rows:
                        rows.remove(check)
                    if decision not in rows:
                        rows.append(decision)
                        if len(dump(pending)) > _PENDING_BYTES:
                            rows.pop()
                            if not rows:
                                del pending[scope]
                            fallback.add(scope)
                if pending is not None:
                    db.execute("UPDATE state SET payload=? WHERE key=?",
                               (dump(pending).ljust(_PENDING_BYTES), _RECORDER_PENDING))
                if fallback:
                    # Preserve every existing veto even on an already full
                    # legacy entry or if the reserved refusal space is full.
                    for scope in fallback:
                        if state["review"].get(scope) in (None, "recorder_admission"):
                            state["review"][scope] = ("recorder_capacity" if scope in affected
                                                      else "recorder_admission")
                    self._set(db, SESSION_KEY, state)
        except (OSError, sqlite3.Error):
            self.barrier.fail()
            raise

    def retry_recorder_decisions(self):
        """Requalify each scope independently, even if HA has since purged it."""
        if not self.barrier.recorder:
            return
        with self.barrier.lock:
            scopes = self.barrier.recorder.keys() - self.barrier.review.keys()
        for scope in scopes:
            @contextmanager
            def release():
                with self.barrier.lock:
                    yield
                    self.barrier.recorder.pop(scope, None)

            try:
                with self._tx(True, commit_guard=release) as db:
                    pending = self._get(db, _RECORDER_PENDING, {})
                    if entry := pending.pop(scope, None):
                        blocked, rows = entry
                        if any(row[2] == "verify" for row in rows):
                            raise _RecorderFull("Recorder authority verification pending")
                        self._resolve_recorder(db, scope, rows)
                        self._set_recorder_evidence(db, _RECORDER_PENDING, pending)
                        if blocked:
                            _INVALIDATIONS.get().add(scope)
            except _RecorderFull:
                continue

    def _resolve_recorder(self, db, scope, rows):
        days, conflicts = {}, []
        for epoch, label, kind, payload, *extra in rows:
            day = date.fromisoformat(label)
            if self.series(epoch)[0] != scope:
                raise Stale("Different Recorder scope")
            if kind == "reject":
                for affected in self._record_oppositions(db, epoch, payload):
                    days.setdefault((epoch, affected), [])
            elif kind == "check":
                observed, = unpack(payload, 0)
                days.setdefault((epoch, day), []).extend(
                    (c, *pair) for c, pair in zip(observed.cells, extra[0], strict=True))
            elif kind == "contest":
                old, new = unpack(payload, 0)
                conflicts.append(Change(scope, day, old.series, (),
                                        statistical_conflict=(old.cells[0], new.cells[0], extra[0])))
            else:
                raise Stale("Unknown Recorder decision")
        _, removed = self._withdraw_opposed_statistics(db, days)
        for change in conflicts:
            if change.statistical_conflict[0] not in removed.get((change.series.epoch, change.day), ()):
                version, _, _ = self._series_evidence(db, change)
                self._contest_statistics(db, replace(change, version=version))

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

    def _recorder_changes(self, db, epoch, day, results, correct, *, physical_cut=False):
        if self.barrier.recorder_excluded(self.series(epoch)[0]):
            return []
        a, b = bounds(day, self.zone)
        floor = self._get(db, "cutoff", 0)
        changes = []
        candidates = dict(results)
        physical_cut = physical_cut or getattr(results, "physical_cut", False)
        if inputs := getattr(results, "statistical_inputs", ()):
            candidates["statistics"] = inputs
        if physical_cut:
            candidates.setdefault("recorder", ())
        for origin, spans in candidates.items():
            scope, s = self.series(epoch, origin)
            cells = tuple(cell(p.start, p.end, p.value,
                               quality="statistical" if origin == "statistics" else
                               "estimated" if s.role == "power" else "measured",
                               step=HOUR if origin == "statistics" else 0,
                               index=origin == "recorder" and s.role == "energy")
                          for p in spans if p.admissible and max(a, floor) <= p.start < p.end <= b)
            seals_counter = (physical_cut or bool(cells)) if origin == "recorder" and s.role in (
                "energy", "register") else False
            if not cells and not seals_counter:
                continue
            cut = getattr(results, "recorder_cut", "") if scope in ("grid", "site_load") else ""
            if cut:
                s = replace(s, recorder_cut=cut)
            levels = getattr(results, "levels", {}) if origin == "statistics" else {}
            if levels:
                # Only a mixed cut with actual raw evidence can settle a
                # pending rejection. This also covers later statistics-only
                # rechecks of cells omitted by the historical retry.
                if isinstance(physical_cut, CounterWindow):
                    boundary = physical_cut.closing
                else:
                    recorder_scope, recorder_series = self.series(epoch, "recorder")
                    boundary = self._counter_boundary(db, self._boundary_key(recorder_scope, recorder_series))
                if boundary and boundary.pending:
                    pending = set(boundary.pending)
                    denied = {h for h, level in levels.items() if (h, level) in pending}
                    cells = tuple(c for c in cells if c.start//HOUR not in denied and c.start//HOUR-1 not in denied)
                    if not cells:
                        continue
                opposed = self._get(db, self._opposed_key(epoch, day), {})
                if isinstance(physical_cut, CounterWindow) and physical_cut.opposed:
                    for hour, level in physical_cut.opposed:
                        key = str(hour)
                        opposed[key] = (*self._opposed_levels(opposed.get(key, ())), str(level))
                if opposed:
                    bases = tuple((c, *self._level_basis(c, levels)) for c in cells)
                    denied = tuple((c, left, right) for c, left, right in bases
                                   if self._opposed_cell(c, (left, right), opposed))
                    if denied:
                        changes.append(Change(scope, day, s, (), opposed_candidates=denied))
                        excluded = {c for c, _, _ in denied}
                        cells = tuple(c for c in cells if c not in excluded)
                        if not cells:
                            continue
            change = Change(scope, day, s, cells, physical_cut=seals_counter)
            version, prior, retained = self._series_evidence(db, change)
            if origin == "statistics" and cells == prior and retained == s:
                continue
            fresh = tuple(c for c in cells if not any(overlaps(c.support, p.support) for p in prior))
            recertify = cut and cut != "separate" and prior and cells and (fresh or retained != s)
            if fresh or seals_counter or recertify:
                basis = tuple((c, *self._level_basis(c, levels)) for c in fresh) if levels else ()
                changes.append(replace(change, cells=fresh, version=version, observed=cells if recertify else (),
                                       statistical_basis=basis))
            if origin == "statistics" and (signature := getattr(results, "signature", None)):
                previous = {c.support: c for c in prior}
                conflict = next((c for c in cells if c.support in previous and c != previous[c.support]), None)
                if conflict is not None:
                    changes.append(replace(change, cells=(), version=version,
                                            statistical_basis=((conflict, *self._level_basis(conflict, levels)),)
                                            if levels else (),
                                            statistical_conflict=(previous[conflict.support], conflict, signature)))
        return changes

    @staticmethod
    def _level_basis(c, levels):
        hour = c.start//HOUR
        return str(levels[hour-1]), str(levels[hour])

    def series_cells(self, db, change):
        version, cells, _ = self._series_evidence(db, change)
        return version, cells

    def _series_evidence(self, db, change):
        ident = change.series.key
        a = self._domain(change.key)[0]
        _, main, local, _, curves = self._stored(db, change.key, a)
        selected = (*main.native, *main.alternative, *local.native, *local.alternative, *curves)
        version, raw = db.execute(
            "SELECT version,payload FROM packets WHERE (scope,day,bridge,series)=(?,?,?,?)",
            (*change.key, dump(ident))).fetchone() or (0, None)
        candidates = unpack(json.loads(raw), a) if raw else ()
        groups = [g for g in (*selected, *candidates) if g.series.key == ident]
        found = {c for g in groups for c in g.cells}
        return version, tuple(sorted(found)), groups[0].series if groups else None

    def import_day(self, epoch, day, origin, spans, tariff=False, *, bootstrap_since=0, commit_guard=None,
                   physical_cut=False):
        if tariff:
            return 0
        with self._tx(True, commit_guard=commit_guard) as db:
            self._authority(db, self._get(db, "era", 0))
            samples = [p for p in spans if p.start >= bootstrap_since]
            return self._apply(db, self._recorder_changes(db, epoch, day, {origin: samples}, False,
                                                          physical_cut=physical_cut))

    def import_window(self, epoch, day, window, *, commit_guard):
        return self.import_windows(day, [(epoch, window)], commit_guard=commit_guard)

    def import_windows(self, day, windows, *, commit_guard):
        self.retry_recorder_decisions()
        with self._tx(True, commit_guard=commit_guard) as db:
            self._authority(db, self._get(db, "era", 0))
            return self._apply(db, [change for epoch, window in windows
                                    for change in self._recorder_changes(db, epoch, day, window, False)])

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
                db.execute("DELETE FROM state WHERE key NOT IN ('identity','owner','factory','era','cutoff',?)",
                           (SESSION_KEY,))
            info = {"at": at, "operation": operation, "era": era+1, "retired": retired, "rebuild": rebuild}
            self._set(db, "ha_reset", info)
            return info

    def _erase(self, db, cutoff, era, factory):
        state = self._session_state(db)
        super()._erase(db, cutoff, era, factory)
        state["era"] = era + 1
        self._set(db, SESSION_KEY, state)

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
            if self.barrier.stamp(_scope(scope)) is None:
                return {"pending": True, "total": None, "local": []}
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
            review = self._statistical_reviews(db, key[0]).get("lanes", {}).get("general")
            _, saved, saved_local, _, _ = self._stored(db, key, a)
            groups = (*saved.native, *saved_local.native)
            for raw, in db.execute("SELECT payload FROM packets WHERE (scope,day,bridge)=(?,?,?)"
                                   " AND payload IS NOT NULL", key):
                groups += unpack(json.loads(raw), a)
            by_stream = {}
            for item in groups:
                if item.series.role in ("energy", "power") and item.series.origin in ("direct", "recorder", "statistics"):
                    by_stream.setdefault(item.series, set()).update(item.cells)
            views = [_asset(View(parts)) for parts in local_views(
                tuple(group(s, cells) for s, cells in by_stream.items()), (a, b))]
            for view in views:
                if view["origin"] == "statistics":
                    view["selection"] = (review["status"] if review else
                                         "reference" if total and total["origin"] == "statistics" else "alternative")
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
            contests = self._statistical_reviews(db, _scope(scope)).get("lanes", {})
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
                        if g.series.role == "register" and (g.series.origin != "statistics"
                                or self._statistical_lane(g.series) not in contests):
                            by_stream.setdefault(replace(g.series, recorder_cut=""), set()).update(
                                c for c in g.cells if a <= c.start < c.end <= b)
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
                rows[label] = self.day(day, scope, db=db, published=published, alternatives=True)
            catalog = self._catalog(db)
            return {"days": rows, "trans_civil": list(self.crossing_rows(db, catalog, scope, a, b, references)),
                    "statistical_reference": self.statistical_reference(db, catalog, scope, start, end)}

    def statistical_reference(self, db, catalog, scope, start, end, *, open_at=None, observe=None,
                              display_only=False):
        """One autonomous estimated view. Its rows never enter the primary period."""
        key_scope = _scope(scope)
        contests = self._statistical_reviews(db, key_scope).get("lanes", {})
        if review := contests.get("general"):
            return {"status": review["status"]}
        tariffs = Tariffs(catalog)
        rows = []
        dated = []
        latest = None
        covered = 0
        previous_shape = previous_cost = None
        for day in days(start, end):
            key = (key_scope, str(day), 0)
            a, b = self._domain(key)
            _, saved, local, _, _ = self._stored(db, key, a)
            if observe is not None:
                # Project the two independent views while this day's packet
                # is still in the transaction's two-entry read cache.
                observe(day, tariffs)
            extras = tuple(g for raw, in db.execute(
                "SELECT payload FROM packets WHERE (scope,day,bridge)=(?,?,?)"
                " AND series LIKE '[\"statistics\",%' AND payload IS NOT NULL", key) for g in unpack(json.loads(raw), a))
            groups = (*saved.native, *saved.alternative, *local.native, *local.alternative, *extras)
            # A closed, wholly statistical selection with no other candidates
            # already is the autonomous view. Reuse only this snapshot's proof.
            if (not contests and not extras and not local.native and not local.alternative
                    and (open_at is None or b <= open_at)
                    and all(g.series.origin == "statistics" for g in groups)):
                view = saved
            else:
                by_series = {}
                for g in groups:
                    if g.series.origin == "statistics" and self._statistical_lane(g.series) not in contests:
                        by_series.setdefault(g.series, set()).update(c for c in g.cells
                                                                     if open_at is None or c.end <= open_at)
                offered = tuple(group(s, cells) for s, cells in by_series.items() if cells)
                view, _ = select(offered, (a, b), "local")
            if view.native:
                latest = view.support[-1][1]
                covered += duration(view.support)
            shape = self._statistical_cost_shape(view, tariffs, a, b) if display_only and view.native else None
            if shape is not None and shape == previous_shape:
                cost = previous_cost
            else:
                cost = value(view, tariffs, valued=scope != "site_load")
                if shape is not None:
                    previous_shape, previous_cost = shape, replace(cost, priced_proof=())
            row = HAFinance.project(view, cost, (a, b), day, scope, tariffs)
            if display_only:
                # This display-only alternative never contributes to the
                # primary tariff proofs. Release its cells before the next day.
                row.pop("_tariff_proofs")
            rows.append(row)
            if view.native:
                dated.append(row)
        if latest is not None:
            data = summarize(rows)
            full = covered == bounds(end, self.zone)[0] - bounds(start, self.zone)[0]
            if full and all(r["energy_status"] in ("complete", "estimated") for r in rows):
                data["status"] = "estimated"
            return {**data, "nature": "estimated", "start": str(start), "end_exclusive": str(end), "days": dated,
                    "through": latest, "coverage_us": covered, "coverage": "complete" if full else "partial"}

    @staticmethod
    def _statistical_cost_shape(view, tariffs, start, end):
        """Only reuse display costs for identical day-relative cells and tariffs."""
        rates = tuple((a-start, b-start, rate) for a, b, rate in tariffs.slices(start, end))
        groups = (*view.native, *view.alternative)
        if (any(rate.segment is not None for _, _, rate in rates)
                or any(g.series.role not in ("energy", "register") for g in groups)
                or any(c.index or len(c.support) != 1 or not start <= c.start < c.end <= end
                       for g in groups for c in g.cells)):
            return None
        # A linked cut was already checked by selection. Keep the identities
        # and member order; only the day-specific cut identifier is irrelevant
        # to valuing this already selected projection.
        proof = tuple((replace(g.series, recorder_cut=""),
                       tuple((c.start-start, c.end-start, c.kwh, c.quality, c.step) for c in g.cells))
                      for g in groups)
        return rates, len(view.native), proof

    def crossing_rows(self, db, catalog, scope, start, end, references, *, boundaries=None):
        tariffs = Tariffs(catalog)
        for view in self._crossings(db, _scope(scope), start, end, references, registers=False,
                                    contained=boundaries is None):
            if not start <= view.support[0][0] or view.support[-1][1] > end:
                outside = View(tuple(Group(g.series, cells) for g in view.native if (
                    cells := tuple(c for c in g.cells if c.start < start or c.end > end))))
                boundaries.append({"scope": scope, "_series": {g.series for g in outside.native},
                                   "support": outside.support, "kwh_minimum": Fraction(),
                                   "kwh_maximum": outside.kwh,
                                   "energy_minimum": Fraction() if scope != "site_load" else None,
                                   "energy_maximum": bridge_ceiling(outside, tariffs, start, end)
                                   if scope != "site_load" else None})
                view = View(tuple(Group(g.series, cells) for g in view.native if (
                    cells := tuple(c for c in g.cells if start <= c.start and c.end <= end))))
                if not view.native:
                    continue
            cost = value(view, tariffs, valued=scope != "site_load")
            yield {
                **_asset(view), "support": view.support, "kwh": view.kwh,
                "_series": {g.series for g in view.native},
                "energy": known_spending(cost.justified, cost.estimated),
                "justified_energy": cost.justified, "estimated_energy": cost.estimated,
                "estimated_kwh": cost.estimated_kwh,
                "priced_kwh": cost.justified_kwh+cost.estimated_kwh,
                "unpriced_kwh": cost.unpriced_kwh, "unallocated_kwh": cost.unattributed_kwh,
                "categories_kwh": cost.categories, "category_cost": cost.category_cost or {},
                "_energy_evidence": cost.energy_status,
                "energy_minimum": cost.energy_minimum,
                "energy_maximum": cost.energy_maximum,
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
        if rows:
            a = bounds(date.fromisoformat(rows[0]["day"]), self.store.zone)[0]
            left, right = bounds(date.fromisoformat(rows[-1]["day"]), self.store.zone)
            end = min(right, now) if now is not None else right
            references = {r["day"]: (r["_support"], r["_series"]) for r in rows}
            boundaries = []
            parts = list(self.store.crossing_rows(db, catalog, scope, a, end, references, boundaries=boundaries))
            if boundaries:
                out["boundary_bridges"] = boundaries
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
                states = {r["_energy_evidence"] for r in (*rows, *parts) if r["kwh"] is not None}
                # The period may be exact without closing either civil day.
                # Preserve the two complete-day counters from the civil rows.
                qualities = set(out["qualities"]) | {p["quality"] for p in parts}
                out["qualities"] = sorted(qualities)
                out["kwh_status"] = ("estimated" if any(q.startswith("estimated") or q in ("recorder_unverified", "mixed")
                                                        for q in qualities) else "complete"
                                       ) if full else "provisional" if prefix else "partial"
                # A bridge repairs time coverage only. It cannot close a day,
                # supply a price or change the quality of another contribution.
                closed_before = self.store._get(db, "closed_before", "")
                settled = rows[-1]["day"] < closed_before if full else rows[-1]["day"] <= closed_before
                if (states and states <= {"complete", "estimated"} and settled and (full or prefix)
                        and not out["pending_days"]
                        and out["expected_days"] == out["subscription_complete_days"]):
                    out["status"] = "estimated" if "estimated" in states else "complete" if full else "provisional"
                    if prefix:
                        out.update(through=through, includes_today=True)
        if "kwh_status" not in out:
            out["kwh_status"] = period_consumption_status(rows)
        if out.get("period_support_complete") or (rows and all(
                r["_support"] == (bounds(date.fromisoformat(r["day"]), self.store.zone),) for r in rows)):
            maxima = [r["energy_maximum"] for r in (*rows, *out.get("trans_civil", ())) if r["kwh"] is not None]
            out["energy_maximum"] = sum(maxima) if maxima and None not in maxima else None
        else:
            out["energy_maximum"] = None
        return out

    def day_row(self, db, catalog, scope, day, *, open_at=None, tariffs=None, packet=...):
        self.store.barrier.require(_scope(scope))
        snapshot = _snapshot(db)
        rows = snapshot.rows if snapshot else None
        key = (catalog, scope, day, open_at)
        if rows is not None and key in rows:
            return rows[key].copy()
        tariffs = tariffs or Tariffs(catalog)
        published = None if packet is ... else self.store._reference(
            db, _scope(scope), self.store._decode(packet, bounds(day, self.store.zone)[0]))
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
        proof_state = cost.energy_status
        energy_state = ("partial" if not complete and proof_state in ("complete", "estimated") else proof_state)
        status = ("provisional" if open_at is not None else "complete") if cost.total is not None else (
             "estimated" if energy_state == "estimated" and asset.get("quality") != "estimated_power"
             and (equipment or cost.subscription_complete) else
            "partial" if subtotal is not None or cost.subscription is not None else "unavailable")
        local_reference = ({"kwh": local.kwh, "energy": local_cost.justified,
                             "priced_kwh": local_cost.justified_kwh, "categories_kwh": local_cost.categories,
                             "difference_kwh": view.kwh-local.kwh if complete and view.meter
                            and view.meter == local.meter and local.support == (domain,) else None}
                           if local_cost is not None else None)
        slices = tuple(tariffs.slices(a, b))
        regimes = {rate.contract.regime if rate.contract else None for _, _, rate in slices}
        register_groups = tuple(g for g in view.alternative if g.series.role == "register")
        index_difference = (view.kwh - sum(c.kwh for g in register_groups for c in g.cells)
                            if register_groups and view.kwh is not None else None)
        return {
            "day": str(day), "scope": scope, "equipment": equipment, "kwh": view.kwh,
            "_support": view.support, "_series": {g.series for g in view.native}, "_energy_evidence": proof_state,
            "_tariff_proofs": (slices, view.native, cost.priced_proof or view.native) if view.native else None,
            "coverage_us": asset.get("coverage", 0), "day_us": b-a,
            "direct_coverage_us": asset.get("direct_coverage", 0),
            "statistical_coverage_us": asset.get("statistical_coverage", 0),
            "power_coverage_us": asset.get("coverage", 0) if asset.get("kind") == "power" else 0,
            "origin": asset.get("origin"), "quality": asset.get("quality"), "epoch": asset.get("epoch"),
            "energy": subtotal, "energy_status": energy_state, "status": status,
            "total": known_spending(subtotal, cost.subscription),
            "justified_energy": cost.justified, "estimated_energy": cost.estimated,
            "energy_minimum": cost.energy_minimum, "energy_maximum": cost.energy_maximum,
            "estimated_kwh": cost.estimated_kwh if view.native else None, "estimation_reasons": list(cost.estimation_reasons),
            "priced_kwh": cost.justified_kwh + cost.estimated_kwh if view.native else None,
            "unpriced_kwh": cost.unpriced_kwh, "unallocated_kwh": cost.unattributed_kwh,
            "subscription": cost.subscription, "subscription_complete": equipment or cost.subscription_complete,
            "categories_kwh": cost.categories,
            "category_cost": cost.category_cost or {},
            "estimated_category_cost": cost.estimated_category_cost or {},
            "tariff_status": "conflict" if conflict else "unknown" if subtotal is None else
                             "known" if proof_state == "complete" else "partial",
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
