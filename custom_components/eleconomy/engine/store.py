"""Dedicated SQLite store. Connections belong to a call, not to an asyncio loop."""

from collections import defaultdict
from contextlib import contextmanager, closing, nullcontext
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import groupby
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from time import monotonic
from typing import Iterable
from zoneinfo import ZoneInfo

from .evidence import add_evidence, catalog_from, evidence_row, observe_tempo, pack, span_evidence
from .intervals import (
    compact, compact_pricing, owned_profile_cell, profile_cell, recorder_before_live, recorder_prefix,
    recorder_prefix_digest, supplement, union,
)
from .model import (
    HALF, HOUR, REGIMES, TEMPO_ZONE, ZERO, Profile, Reading, Source, Span, Thresholds,
    advance, bounds, compare, day_at, fragments, number,
)
from .periods import RECENT_REPORT, valid_until
from .provider import OfficialDay
from .schema import APPLICATION_ID, CREATE_SCHEMA, CURVE_COLUMNS, SCHEMA, TABLES
from .remote_curves import archive_and_purge, candidates as curve_candidates, preferred as preferred_curve

ORIGINS = {"live": 3, "recorder": 2, "statistics": 1}
MAX_API_RANGES = 64
# A rollback journal ending in this magic may refer to other database files
# via a super-journal. Eleconomy never uses cross-database transactions.
JOURNAL_MAGIC = bytes.fromhex("d9d505f920a163d7")


def dump(value) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, default=str)


def decode(payload: str) -> Profile:
    row = json.loads(payload)
    return Profile(Decimal(row["value"]), [tuple(r) for r in row["ranges"]], row["quality"])


def encode(profile: Profile) -> str:
    return dump(asdict(profile))


def pack_statistics(profile, cells, *, archived=False):
    return dump({**asdict(profile), "cells": cells, "archived": archived})


def publication(payload, pending):
    row = json.loads(payload) if payload else {}
    if row.get("invalidated"):
        row = {}
    row.pop("frozen_allocation", None)
    row.pop("_proof_current", None)
    row.pop("_proof_generation", None)
    return {**row, "pending": bool(pending)}


@dataclass(frozen=True)
class Policy:
    raw_hours: int = 72
    half_days: int = 90
    energy_gap: int = HALF
    power_gap: int = HOUR // 12
    max_kw: Decimal = Decimal("100")

    def __post_init__(self):
        if (not 1 <= self.raw_hours <= 8760 or not 1 <= self.half_days <= 3650
                or not 0 < self.energy_gap <= 24 * HOUR
                or not 0 < self.power_gap <= HOUR or not self.max_kw.is_finite()
                or not 0 < self.max_kw <= 10000
                or max(self.energy_gap, self.power_gap) > self.raw_hours * HOUR):
            raise ValueError("Invalid collection policy")


class IncompatibleSchema(ValueError):
    """The file is not an Eleconomy schema this build can use."""


def _incompatible_schema(version):
    if 1 <= version < SCHEMA:
        return IncompatibleSchema(f"Incompatible Eleconomy development database v{version}; expected v{SCHEMA}. File preserved.")
    if version > SCHEMA:
        return IncompatibleSchema(f"SQLite schema v{version} newer than Eleconomy v{SCHEMA}. File preserved.")
    return IncompatibleSchema("Unrecognized Eleconomy database. File preserved.")


class Store:
    def __init__(self, path: Path, zone: str, mode: str = "local",
                 policy: Policy = Policy(), thresholds: Thresholds = Thresholds(), *, managed=False):
        if mode not in ("local", "enedis", "hybrid"):
            raise ValueError("Invalid mode")
        self.path = Path(path)
        self.zone = ZoneInfo(zone)
        self.mode = mode
        self.policy = policy
        self.thresholds = thresholds
        self.managed = managed

    def _connect(self, path=None):
        db = sqlite3.connect(self.path if path is None else path, isolation_level=None, timeout=10)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
        except BaseException:
            db.close()
            raise
        return db

    @contextmanager
    def transaction(self, *, write: bool = True):
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @staticmethod
    def _schema_version(db):
        version, = db.execute("PRAGMA user_version").fetchone()
        appid, = db.execute("PRAGMA application_id").fetchone()
        tables = {name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if version == SCHEMA and appid == APPLICATION_ID and TABLES <= tables:
            columns = {row[1] for row in db.execute("PRAGMA table_xinfo(curve_days)")}
            if columns == CURVE_COLUMNS:
                return version
        raise _incompatible_schema(version)

    @classmethod
    def _checked_schema(cls, db):
        cls._schema_version(db)
        if (db.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
            raise ValueError("Invalid database")

    def _startup_schema(self):
        # Inspect existing files read-only, before changing their journal mode.
        try:
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)) as db:
                db.execute("BEGIN")
                self._checked_schema(db)
                return
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_READONLY_ROLLBACK:
                raise
        # A hot rollback journal can contain the committed version of page 1.
        # Do not trust the markers in the main file until SQLite has recovered
        # a private copy. In particular uncommitted version markers cannot license a
        # write to an incompatible original file.
        journal = self.path.with_name(self.path.name + "-journal")
        def fingerprint():
            return tuple((s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
                         for s in (self.path.stat(), journal.stat()))
        before = fingerprint()
        with tempfile.TemporaryDirectory(prefix=".recovery-", dir=self.path.parent) as directory:
            copy = Path(directory) / "probe.sqlite"
            shutil.copyfile(self.path, copy)
            copy_journal = copy.with_name(copy.name + "-journal")
            shutil.copyfile(journal, copy_journal)
            with copy_journal.open("rb") as file:
                file.seek(-len(JOURNAL_MAGIC), os.SEEK_END)
                if file.read() == JOURNAL_MAGIC:
                    raise IncompatibleSchema("Unsupported SQLite super-journal. Files preserved.")
            if fingerprint() != before:
                raise OSError("SQLite changed during recovery verification; retry")
            with closing(self._connect(copy)) as db:
                db.execute("BEGIN")
                self._checked_schema(db)
        if fingerprint() != before:
            raise OSError("SQLite changed during recovery verification; retry")
        with self.transaction(write=False) as db:
            self._checked_schema(db)

    @staticmethod
    def _has_sidecars(path):
        return any(os.path.lexists(f"{path}{suffix}") for suffix in ("-wal", "-shm", "-journal"))

    @staticmethod
    def _publish_file(temporary, destination):
        with temporary.open("rb") as file:
            os.fsync(file.fileno())
        os.link(temporary, destination)  # atomically publish, never replace an existing file
        fd = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _create_if_missing(self, mode_day):
        if os.path.lexists(self.path):
            return False
        if self._has_sidecars(self.path):
            if os.path.lexists(self.path):
                return False
            raise IncompatibleSchema("SQLite sidecars exist without their database. Files preserved.")
        # Do not expose a blank or half-created main file during first startup.
        # A hard interruption only leaves private staging files, never a v0
        # file at the definitive path that would need ambiguous recovery.
        fd, name = tempfile.mkstemp(prefix=".new-", suffix=".sqlite", dir=self.path.parent)
        os.close(fd)
        path = Path(name)
        try:
            with closing(self._connect(path)) as db:
                db.execute("BEGIN IMMEDIATE")
                for sql in CREATE_SCHEMA:
                    db.execute(sql)
                db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                db.execute(f"PRAGMA user_version={SCHEMA}")
                self._initialize_settings(db, mode_day)
                db.commit()
            self.verify(path)
            if self._has_sidecars(self.path):
                if os.path.lexists(self.path):
                    return False
                raise IncompatibleSchema("SQLite sidecars exist without their database. Files preserved.")
            try:
                self._publish_file(path, self.path)
            except FileExistsError:
                return False
            return True
        finally:
            path.unlink(missing_ok=True)

    def _initialize_settings(self, db, mode_day):
        for key, value in (("zone", self.zone.key), ("mode", self.mode)):
            stored = self._setting(db, key)
            if stored == value:
                continue
            if key == "mode" and self.managed and mode_day:
                self._set(db, "mode_day", mode_day)
                self._dirty(db, (r[0] for r in db.execute(
                    "SELECT day FROM work WHERE day>=?", (mode_day,)).fetchall()))
            elif stored is not None:
                raise ValueError("Existing store uses another timezone or mode")
            self._set(db, key, value)
        rules = dump(asdict(self.thresholds))
        if self._setting(db, "thresholds") != rules:
            self._set(db, "thresholds", rules)
            self._dirty(db, (r[0] for r in db.execute("SELECT day FROM work").fetchall()))

    def initialize(self, mode_day=None) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not self._create_if_missing(mode_day):
            self._startup_schema()
            with self.transaction() as db:
                self._schema_version(db)
                self._initialize_settings(db, mode_day)
        with closing(self._connect()) as db:
            if db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise ValueError("WAL not supported by this database location")

    def seed_retention(self, now):
        # Bound older statistical proof from the first import batch; the
        # worker subsequently advances this floor only when purging.
        with self.transaction() as db:
            if self._setting(db, "half_floor") is None:
                self._set(db, "half_floor", (day_at(now, self.zone)-timedelta(days=self.policy.half_days)).isoformat())
            if self._setting(db, "recorder_proof_floor") is None:
                self._set(db, "recorder_proof_floor", day_at(now-self.policy.raw_hours*HOUR, self.zone).isoformat())

    @staticmethod
    def _setting(db, key: str) -> str | None:
        row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def _set(db, key: str, value: str) -> None:
        db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))

    @staticmethod
    def _dirty(db, days: Iterable[str], *, preserve=False) -> None:
        labels = [(day,) for day in sorted(set(days))]
        if not preserve:
            # Keep the prior materialization internally for generation checks
            # and diagnostics; it is no longer a usable publication.
            db.executemany("UPDATE daily SET payload=json_set(payload,'$.invalidated',1) WHERE day=?", labels)
            db.executemany("DELETE FROM differences WHERE day=?", labels)
        db.executemany(
            """INSERT INTO work(day,generation) VALUES (?,1)
               ON CONFLICT(day) DO UPDATE SET generation=generation+1""",
            labels,
        )

    def _dirty_equivalent_proof(self, db, days) -> None:
        """Queue new representations, without promoting a stale publication."""
        labels = sorted(set(days))
        if not labels:
            return
        manual = self._stable_work(db)
        db.executemany("""UPDATE daily
            SET payload=json_set(payload,'$._proof_generation',
                                (SELECT generation+1 FROM work WHERE day=daily.day))
            WHERE day=? AND json_extract(payload,'$.invalidated') IS NOT 1
            AND EXISTS (SELECT 1 FROM work WHERE day=daily.day AND (
                generation=done OR generation=? OR generation=json_extract(daily.payload,'$._proof_generation')
            ))""", ((day, manual.get(day)) for day in labels))
        self._dirty(db, labels, preserve=True)

    @staticmethod
    def _health(db, reason: str) -> None:
        db.execute(
            """INSERT INTO health VALUES (?,1)
               ON CONFLICT(reason) DO UPDATE SET count=count+1""", (reason,),
        )

    def configure(self, sources: Iterable[Source], now: int, history_start: int | dict[str, int],
                  confirmation: str = "", confirmed_at: dict[str, int] | None = None,
                  blocked_at: dict[str, int] | None = None,
                  incarnations: dict[str, str] | None = None) -> dict[str, int]:
        """Open new epochs on role/identity/semantics changes and break restart gaps."""
        selected = {source.role: dump(asdict(source)) for source in sources}
        blocked_at = blocked_at or {}
        incarnations = incarnations or {}
        with self.transaction() as db:
            rows = db.execute(
                "SELECT role,id,source,confirmation,suspended FROM epochs WHERE closed IS NULL",
            ).fetchall()
            previous = {role: (epoch, payload, approved, suspended)
                        for role, epoch, payload, approved, suspended in rows}
            suspended_entities = {}
            for _, (_, payload, _, suspended) in previous.items():
                if suspended is not None:
                    name = json.loads(payload)["entity"]
                    suspended_entities[name] = max(suspended, suspended_entities.get(name, suspended))
            result = {}
            unchanged = set()
            invalidated = False
            for role, (epoch, payload, approved, suspended) in previous.items():
                point = db.execute("SELECT at FROM checkpoint WHERE epoch=?", (epoch,)).fetchone()
                if point and point[0] > now:
                    raise ValueError("Clock precedes last checkpoint")
                if role in blocked_at and selected.get(role) == payload:
                    barrier = max(blocked_at[role], suspended if suspended is not None else -1)
                    db.execute("UPDATE epochs SET suspended=? WHERE id=?", (barrier, epoch))
                    invalidated |= suspended != barrier
                    unchanged.add(role)
                    continue
                authorized = (bool(confirmation) and approved != confirmation
                              and suspended is not None
                              and (confirmed_at or {}).get(role, -1) > suspended)
                proof = incarnations.get(role)
                # The observer also sees disappearances when no writer is
                # attached. A fresh confirmation then has a different proof
                # even if the previous epoch was never marked suspended.
                changed_incarnation = (proof is not None
                                       and proof != self._setting(db, f"incarnation:{epoch}"))
                if selected.get(role) == payload and (
                    (suspended is None and not changed_incarnation) or (suspended is not None and not authorized)
                ):
                    unchanged.add(role)
                else:
                    invalidated = True
                    db.execute("UPDATE epochs SET closed=? WHERE id=?", (now, epoch))
                    db.execute("DELETE FROM checkpoint WHERE epoch=?", (epoch,))
                    db.execute("DELETE FROM settings WHERE key=?", (f"incarnation:{epoch}",))
            for role, payload in selected.items():
                if role in unchanged:
                    epoch = previous[role][0]
                    if previous[role][3] is None and role not in blocked_at:
                        db.execute("UPDATE epochs SET confirmation=? WHERE id=?", (confirmation, epoch))
                else:
                    # History may predate the integration once, never a later role assignment.
                    first_setup = self._setting(db, "configured") is None
                    earliest = history_start.get(role, now) if isinstance(history_start, dict) else history_start
                    prior_suspension = suspended_entities.get(json.loads(payload)["entity"])
                    if (confirmation and prior_suspension is not None
                            and (confirmed_at or {}).get(role, -1) > prior_suspension):
                        prior_suspension = None
                    if role in blocked_at:
                        prior_suspension = max(blocked_at[role], prior_suspension or -1)
                    epoch = db.execute(
                        "INSERT INTO epochs(source,role,opened,confirmation,suspended) VALUES (?,?,?,?,?)",
                        (payload, role, min(now, earliest) if first_setup else now, confirmation, prior_suspension),
                    ).lastrowid
                    if prior_suspension is None and role in incarnations:
                        self._set(db, f"incarnation:{epoch}", incarnations[role])
                    if first_setup and prior_suspension is None and role not in incarnations:
                        self._set(db, f"history_bootstrap:{epoch}", "1")
                result[role] = epoch
                db.execute("INSERT OR REPLACE INTO checkpoint VALUES (?,?,NULL,NULL)", (epoch, now))
            self._set(db, "configured", "1")
            if invalidated or (previous and selected.keys() != previous.keys()):
                self._invalidate_existing(db, (day_at(now, self.zone).isoformat(),))
        return result

    def suspended_roles(self) -> set[str]:
        return set(self.suspensions())

    def suspensions(self) -> dict[str, int]:
        with self.transaction(write=False) as db:
            return dict(db.execute(
                "SELECT role,suspended FROM epochs WHERE closed IS NULL AND suspended IS NOT NULL",
            ))

    def _get_epoch(self, db, epoch: int):
        row = db.execute("SELECT source,opened,closed,suspended FROM epochs WHERE id=?", (epoch,)).fetchone()
        if row is None:
            raise ValueError("Unknown source epoch")
        return Source(**json.loads(row[0])), *row[1:]

    def _profiles(self, span: Span, regime: str, grains=("day", "half", "tariff")):
        for grain in grains:
            if grain == "tariff" and regime != "tempo":
                continue  # in Base and HP/HC the date equals the civil date
            hour = REGIMES[regime].tariff_hour if grain == "tariff" else 0
            zone = TEMPO_ZONE if grain == "tariff" else self.zone
            for day, bucket, part in fragments(span, zone, half=grain == "half", hour=hour):
                yield day, grain, bucket, part

    def _checkpoint(self, db, epoch: int, source: Source) -> Reading | None:
        row = db.execute("SELECT at,value,reset FROM checkpoint WHERE epoch=?", (epoch,)).fetchone()
        if row is None:
            return None
        at, value, reset = row
        if value is not None and source.kind != "period":
            value = Decimal(value)
        return Reading(at, value, reset)

    def _gap(self, source: Source) -> int:
        if source.kind == "period":
            # Duration evidence is anchored by reports on both sides. A
            # retained HA state alone isn't historical coverage.
            return RECENT_REPORT
        return self.policy.energy_gap if source.kind == "energy" else self.policy.power_gap

    def ingest(self, events: Iterable[tuple[int, Reading]]) -> None:
        """Atomic checkpoint + compact accumulators + generation; no event journal."""
        with self.transaction() as db:
            profiles = {}
            evidence = {}
            catalog = None
            states = {}
            days = set()
            invalidated = set()
            floor = self._setting(db, "half_floor")
            for epoch, reading in events:
                if epoch not in states:
                    source, opened, closed, suspended = self._get_epoch(db, epoch)
                    states[epoch] = source, opened, closed, suspended, self._checkpoint(db, epoch, source)
                source, opened, closed, suspended, previous = states[epoch]
                if closed is not None:
                    continue
                if reading.invalidate:
                    at = max(reading.at, opened, previous.at if previous else opened)
                    if suspended is not None and at <= suspended:
                        continue
                    db.execute("UPDATE epochs SET suspended=? WHERE id=?", (at, epoch))
                    states[epoch] = source, opened, closed, at, Reading(at, None)
                    self._health(db, "source_needs_reconfirmation")
                    invalidated.add(day_at(at, self.zone).isoformat())
                    continue
                if suspended is not None:
                    continue
                if reading.at < opened or (previous and reading.at <= previous.at):
                    continue
                upcoming, span, reason = advance(source, previous, reading, self._gap(source), self.policy.max_kw)
                states[epoch] = source, opened, closed, suspended, upcoming
                if (source.kind == "period" and source.regime == "tempo"
                        and reading.reset and (reading.reset == "tempo_color" or reading.reset.startswith("period:"))
                        and reading.value in REGIMES["tempo"].categories
                        and observe_tempo(db, day_at(reading.at, TEMPO_ZONE, 6), reading.value.split("_")[0],
                                          f"ha_period_epoch:{epoch}")):
                    catalog = None
                if reason:
                    self._health(db, reason)
                    day = day_at(reading.at, self.zone).isoformat()
                    db.execute(
                        """INSERT INTO bucket_quality VALUES (?,?,?,1)
                           ON CONFLICT(day,epoch,reason) DO UPDATE SET count=count+1""",
                        (day, epoch, reason),
                    )
                if (source.kind == "period" and previous and previous.value in REGIMES[source.regime].categories
                         and reading.value is not None and reading.at - previous.at <= self._gap(source)):
                    changed = (int(previous.reset.removeprefix("period:"))
                               if previous.reset and previous.reset.startswith("period:") else previous.at)
                    if reading.at <= valid_until(source.regime, previous.value, changed):
                        at = previous.at
                        hour = REGIMES[source.regime].tariff_hour
                        zone = TEMPO_ZONE if source.regime == "tempo" else self.zone
                        while at < reading.at:
                            day = day_at(at, zone, hour)
                            _, end = bounds(day, zone, hour)
                            end = min(end, reading.at)
                            db.execute(
                                """INSERT INTO tariff_periods VALUES (?,?,?,?) ON CONFLICT(day,epoch,category)
                                   DO UPDATE SET duration=duration+excluded.duration""",
                                (day.isoformat(), epoch, previous.value, end - at),
                            )
                            at = end
                if span is None:
                    continue
                found_civil = False
                for day, grain, bucket, part in self._profiles(span, source.regime):
                    found_civil |= grain == "day"
                    if grain == "half" and floor is not None and day < floor:
                        continue
                    key = day, grain, epoch, "live", bucket
                    if key not in profiles:
                        stored = db.execute(
                            """SELECT payload FROM profiles
                               WHERE day=? AND grain=? AND epoch=? AND origin=? AND bucket=?""", key,
                        ).fetchone()
                        profiles[key] = decode(stored[0]) if stored else Profile()
                    profiles[key].add(part)
                    if grain == "day":
                        days.add(day)
                        if source.kind in ("energy", "power") and not source.role.startswith(("tariff:", "comparison:")):
                            if catalog is None:
                                catalog = catalog_from(db, self.zone)
                            if catalog.contracts:
                                key_fin = day, epoch, "live", "spans"
                                if key_fin not in evidence:
                                    evidence[key_fin] = evidence_row(db, *key_fin)
                                span_evidence(evidence[key_fin], catalog, date.fromisoformat(day), part)
                if not found_civil:
                    self._health(db, "unallocatable_civil_boundary")
                    # Preserve the measured delta at its actual coarse resolution.
                    # It is never assigned to either day nor included twice.
                    db.execute("INSERT INTO unallocated VALUES (?,?,?,?,?,?)", (
                        epoch, day_at(span.start, self.zone).isoformat(),
                        day_at(span.end - 1, self.zone).isoformat(), span.start, span.end, str(span.value),
                    ))
            self._freeze_before_proof_change(db, days - invalidated, catalog)
            db.executemany(
                "INSERT OR REPLACE INTO profiles VALUES (?,?,?,?,?,?)",
                (key + (encode(profile),) for key, profile in profiles.items()),
            )
            db.executemany("INSERT OR REPLACE INTO finance_evidence VALUES (?,?,?,?,?)",
                           (key + (pack(groups),) for key, groups in evidence.items() if groups))
            db.executemany(
                "INSERT OR REPLACE INTO checkpoint VALUES (?,?,?,?)",
                ((ep, point.at, None if point.value is None else str(point.value), point.reset)
                 for ep, (_, _, closed, _, point) in states.items() if closed is None and point is not None),
            )
            self._dirty(db, days - invalidated, preserve=True)
            self._dirty(db, days & invalidated)
            self._invalidate_existing(db, invalidated - days)

    def _invalidate_existing(self, db, labels):
        self._dirty(db, (label for label in labels if db.execute(
            "SELECT 1 FROM work WHERE day=?", (label,),
        ).fetchone()))

    def history_fence(self, epoch, since):
        """Only sources selected on first setup can be backdated explicitly."""
        with self.transaction(write=False) as db:
            _, opened, closed, suspended = self._get_epoch(db, epoch)
            if closed is not None or suspended is not None:
                return None
            return since if self._setting(db, f"history_bootstrap:{epoch}") else max(opened, since)

    def reset_state(self):
        with self.transaction(write=False) as db:
            return self._reset_state(db)

    @classmethod
    def _reset_state(cls, db):
        return json.loads(cls._setting(db, "maintenance_reset") or "{}")

    def erase_energy(self, at, operation, retired_request=None, rebuild=None):
        """Erase only this database's product data; fence all in-flight generations."""
        if operation not in ("erase_now", "erase_rebuild", "factory"):
            raise ValueError("Invalid maintenance operation")
        with self.transaction() as db:
            db.execute("PRAGMA secure_delete=ON")
            previous = self._reset_state(db)
            for table in (
                "curve_detail", "curve_days", "file_days", "index_readings", "official_origins", "revisions",
                "differences", "daily", "work", "profiles", "historical_changes", "finance_evidence",
                "unallocated", "checkpoint", "health", "bucket_quality", "tariff_periods",
            ):
                db.execute(f"DELETE FROM {table}")
            db.execute("DELETE FROM tempo_revisions WHERE origin IS NOT 'manual'")
            db.execute("""DELETE FROM settings WHERE key GLOB 'cursor:*' OR key GLOB 'history_continuity:*'
                OR key IN ('ha_history_job','tempo_history','maintenance_rebuild','last_publication')""")
            for key, raw in db.execute("SELECT key,value FROM settings WHERE key GLOB 'remote_state:*'").fetchall():
                state = json.loads(raw)
                keep = {k: state[k] for k in ("next", "serial", "credential_id", "identity") if k in state}
                keep["serial"] = keep.get("serial", 0) + 1
                self._set(db, key, dump(keep))
            if operation == "factory":
                for table in ("epochs", "contract_revisions", "contracts", "tempo_revisions", "finance_commands", "settings"):
                    db.execute(f"DELETE FROM {table}")
            else:
                # Break every direct interval at the cut, including on reload.
                db.execute("INSERT INTO checkpoint SELECT id,?,NULL,NULL FROM epochs WHERE closed IS NULL", (at,))
            result = {"era": previous.get("era", 0) + 1, "at": at, "operation": operation,
                      "retired": retired_request, "rebuild": rebuild}
            self._set(db, "maintenance_reset", dump(result))
            return result

    def _automatic_floor(self, db):
        reset = self._reset_state(db)
        return reset["at"] if reset.get("operation") in ("erase_now", "factory") else 0

    def history_progress(self, progress=None):
        with self.transaction(write=progress is not None) as db:
            if progress is not None:
                if self._reset_state(db).get("retired") == progress.get("id") and progress.get("id") is not None:
                    return {}
                self._set(db, "ha_history_job", dump(progress))
                return progress
            return json.loads(self._setting(db, "ha_history_job") or "{}")

    def import_history_batch(self, epoch, batches, tariff, since, progress, continuity=None):
        """One short transaction for up to a week and its durable resume cursor."""
        if len(batches) > 7:
            raise ValueError("Historical batch too large")
        with self.transaction() as db:
            if self._reset_state(db).get("retired") == progress["id"]:
                raise ValueError("Retired history request")
            attested = False
            outcomes = {}
            for label, spans in sorted(batches.items()):
                applied = self.import_day(epoch, label, "statistics", spans, tariff, bootstrap_since=since,
                                          _db=db, _outcomes=outcomes)
                if applied and continuity and any(span.start < continuity["binding"][2] for span in spans):
                    attested = True
            if attested:
                # Attestation survives later jobs; it is not measurement
                # verification and does not change the stored energy origin.
                self._set(db, f"history_continuity:{epoch}:{progress['id']}", dump(continuity))
            key = f"{epoch}:{6 if tariff else 0}"
            if report := progress.get("sources", {}).get(key):
                report = {**report}
                for day, (status, kwh) in sorted(outcomes.items()):
                    counter = f"{status}_days"
                    report[counter] = report.get(counter, 0) + 1
                    if status in ("written", "unchanged"):
                        report["retained_first"] = report.get("retained_first") or day
                        report["retained_last"] = day
                        report["retained_kwh"] = str(Decimal(report.get("retained_kwh", 0)) + kwh)
                if report.get("rejected_days"):
                    report["reason"] = ("rejected_snapshot" if not report.get("retained_first") else
                                        "partial" if report["reason"] in ("imported", "partial") else report["reason"])
                progress = {**progress, "sources": {**progress["sources"], key: report}}
            self._set(db, "ha_history_job", dump(progress))
            return progress

    def finish_history(self, request_id, status):
        """Only change the status of the latest durable progress for this job."""
        with self.transaction() as db:
            job = json.loads(self._setting(db, "ha_history_job") or "{}")
            if job.get("id") != request_id:
                return {"status": status}
            job["status"] = status
            self._set(db, "ha_history_job", dump(job))
            return job

    def import_day(self, epoch: int, day: date, origin: str, spans: Iterable[Span],
                   tariff: bool = False, *, bootstrap_since: int | None = None, _db=None, _outcomes=None) -> bool:
        """Atomically replace a non-empty historical snapshot for one epoch/day/origin."""
        if origin not in ("recorder", "statistics"):
            raise ValueError("Not a historical origin")
        label = day.isoformat()
        start, end = bounds(day, TEMPO_ZONE, 6) if tariff else bounds(day, self.zone)
        main_grain = "tariff" if tariff else "day"

        def finish(status, value=None):
            if _outcomes is not None:
                _outcomes[label] = status, value
            return status == "written"

        with self.transaction() if _db is None else nullcontext(_db) as db:
            source, opened, closed, suspended = self._get_epoch(db, epoch)
            if suspended is not None or (tariff and source.regime != "tempo"):
                return finish("rejected")
            bootstrap = (bootstrap_since is not None and closed is None
                         and not source.identity.startswith("unregistered:")
                         and self._setting(db, f"history_bootstrap:{epoch}") is not None)
            limit = bootstrap_since if bootstrap else opened
            if _db is None:
                limit = max(limit, self._automatic_floor(db))
            floor = self._setting(db, "half_floor")
            existing_half = db.execute(
                "SELECT 1 FROM profiles WHERE day=? AND epoch=? AND origin=? AND grain='half' LIMIT 1",
                (label, epoch, origin),
            ).fetchone()
            if tariff:
                grains = ("tariff",)
            elif origin == "statistics":
                grains = ("day",)  # HA's sum is hourly, not two observed half-hours.
            else:
                grains = ("day", "half") if floor is None or label >= floor or existing_half else ("day",)
            profiles = {}
            evidence = {}
            cells = []
            raw = []
            raw_floor = self._setting(db, "recorder_proof_floor")
            recorder_energy = origin == "recorder" and not tariff and source.kind == "energy"
            live = (db.execute("""SELECT payload FROM profiles WHERE day=? AND epoch=?
                AND origin='live' AND grain='day'""", (label, epoch)).fetchone()
                if recorder_energy else None)
            first_live = decode(live[0]).ranges[0][0] if live else None
            catalog = (catalog_from(db, self.zone) if not tariff and origin == "recorder"
                       and source.kind in ("energy", "power")
                       and not source.role.startswith(("tariff:", "comparison:")) else None)
            last = start
            first = None
            for span in spans:
                if not max(start, limit) <= span.start < span.end <= min(end, end if closed is None else closed):
                    continue
                if span.start < last or (origin == "statistics") != (span.quality == "recorder_unverified"):
                    raise ValueError("Overlapping spans or inconsistent provenance")
                last = span.end
                first = span.start if first is None else first
                for _, grain, bucket, part in self._profiles(span, source.regime, grains):
                    profiles.setdefault((grain, bucket), Profile()).add(part)
                    if grain == "day" and origin == "statistics":
                        cells.append((part.start, part.end, part.value))
                    if grain == "day" and recorder_energy:
                        raw.append((part.start, part.end, part.value))
                    if grain == "day" and catalog and catalog.contracts:
                        span_evidence(evidence, catalog, day, part)
            if not profiles:
                return finish("rejected")  # an empty/failed Recorder read is not a withdrawal
            updates = {key: encode(value) for key, value in profiles.items()}
            if cells:
                # Old periods keep just economically homogeneous blocks and
                # the boundaries needed for the non-overlapping supplement.
                archived = floor is not None and label < floor
                if archived:
                    cells = self._compact_statistics(db, label, epoch, cells)
                updates[(main_grain, start)] = pack_statistics(
                    profiles[(main_grain, start)], cells, archived=archived,
                )
            elif raw and (raw_floor is None or label >= raw_floor):
                # Direct collection can start after this Recorder write. Keep
                # bounded native deltas (no HA states) in the recent window.
                updates[(main_grain, start)] = dump({**asdict(profiles[(main_grain, start)]), "recorder_cells": raw})
            elif raw and first_live is not None:
                updates[(main_grain, start)] = self._archive_recorder_profile(
                    profiles[(main_grain, start)], raw, first_live, catalog.slices(day) if catalog else (),
                )
            grain_filter = ("grain='tariff'" if tariff else "grain='day'" if origin == "statistics"
                            else "grain IN ('day','half')")
            existing = {(grain, bucket): payload for grain, bucket, payload in db.execute(
                f"SELECT grain,bucket,payload FROM profiles WHERE day=? AND epoch=? AND origin=? AND {grain_filter}",
                (label, epoch, origin),
            )}
            key_fin = label, epoch, origin, "spans"
            previous_evidence = evidence_row(db, *key_fin) if catalog else {}
            retained_value = profiles[(main_grain, start)].value if _outcomes is not None else None
            main_key = main_grain, start
            old_day, new_day = existing.get(main_key), updates.get(main_key)
            before, after = json.loads(old_day or "{}"), json.loads(new_day or "{}")
            # The full Recorder day can grow after the direct starts. After
            # raw expiry, compare the exact deltas retained *in the prefix*,
            # not its possibly identical coarse total and coverage.
            identity = before.get("prefix_digest")
            same_prefix = recorder_energy and identity is not None and after.get("prefix_digest") == identity
            if same_prefix and "prefix_pricing" in before:
                # Previously owned halves are still admissible alternatives
                # for the same prefix; the replay need not retain them again.
                after["prefix_pricing"] = before["prefix_pricing"]
                updates[main_key] = new_day = dump(after)
            if existing == updates:
                archived_halves = evidence_row(db, label, epoch, origin, "halves") if catalog else {}
                if catalog and catalog.contracts and (evidence != previous_evidence or archived_halves):
                    # The totals can be identical even when the candidate's
                    # distribution changed. This verified replay supersedes it.
                    db.execute("DELETE FROM finance_evidence WHERE day=? AND epoch=? AND origin=?", key_fin[:3])
                    if evidence:
                        db.execute("INSERT INTO finance_evidence VALUES (?,?,?,?,?)", (*key_fin, pack(evidence)))
                    state = db.execute("SELECT generation=done FROM work WHERE day=?", (label,)).fetchone()
                    if same_prefix:
                        self._dirty_equivalent_proof(db, (label,))
                    elif state == (1,):
                        # The energy projection is unchanged. Replace the
                        # frozen allocation atomically with the new proof.
                        from .finance import freeze_local

                        views = {scope: json.loads(raw) for scope, raw in db.execute(
                            "SELECT scope,payload FROM daily WHERE day=? AND scope=?", (label, source.scope),
                        )}
                        freeze_local(db, catalog, day, views)
                        db.executemany("UPDATE daily SET payload=? WHERE day=? AND scope=?",
                                       ((dump(value), label, scope) for scope, value in views.items()))
                    else:
                        self._dirty(db, (label,))
                    return finish("written", retained_value)
                return finish("unchanged", retained_value)
            if old_day and (not new_day or any(
                not any(a <= left and right <= b for a, b in decode(new_day).ranges)
                for left, right in decode(old_day).ranges
            )):
                self._health(db, "historical_snapshot_reduced")
                return finish("rejected")
            if old_day and decode(old_day) != decode(new_day):
                # Store the superseded aggregate, not a second copy of the input states.
                db.execute("""INSERT INTO historical_changes(day,epoch,origin,previous,updated,grain)
                               VALUES (?,?,?,?,?,?)""",
                           (label, epoch, origin, encode(decode(old_day)), encode(decode(new_day)), main_grain))
            add_only = not tariff and any(
                old and len(new) > len(old) and new[:len(old)] == old
                for key in ("cells", "recorder_cells")
                if (old := before.get(key)) and (new := after.get(key))
            )
            preserves = old_day is None or add_only or same_prefix
            if preserves and not same_prefix:
                self._freeze_before_proof_change(db, (label,), catalog)
            if bootstrap and first is not None and first < opened:
                db.execute("UPDATE epochs SET opened=? WHERE id=?", (first, epoch))
            db.execute(f"DELETE FROM profiles WHERE day=? AND epoch=? AND origin=? AND {grain_filter}",
                       (label, epoch, origin))
            db.executemany(
                "INSERT INTO profiles VALUES (?,?,?,?,?,?)",
                ((label, grain, epoch, origin, bucket, payload) for (grain, bucket), payload in updates.items()),
            )
            if not tariff:
                db.execute("DELETE FROM finance_evidence WHERE day=? AND epoch=? AND origin=?", key_fin[:3])
                if evidence:
                    db.execute("INSERT INTO finance_evidence VALUES (?,?,?,?,?)", (*key_fin, pack(evidence)))
            if same_prefix:
                self._dirty_equivalent_proof(db, (label,))
            else:
                self._dirty(db, (label,), preserve=preserves)
            return finish("written", retained_value)

    def apply_official(self, rows: Iterable[OfficialDay], *, cursor_key: str = "",
                       after: int = 0, cursor: int = 0) -> int:
        """Retain ordered revisions, reject conflicting content, and CAS the cursor."""
        if self.mode == "local":
            raise ValueError("Official records are not enabled in local mode")
        changed = 0
        with self.transaction() as db:
            if cursor_key:
                if cursor < after or int(self._setting(db, f"cursor:{cursor_key}") or 0) != after:
                    return 0
            for item in rows:
                if ((item.start, item.end) != bounds(item.day, self.zone) or not item.scope
                        or item.revision < 1 or (item.withdrawn and (item.complete or item.kwh is not None))
                        or (item.complete and item.kwh is None)):
                    raise ValueError("Invalid official record")
                value = None if item.kwh is None else number(item.kwh)
                if value is not None and value < 0:
                    raise ValueError("Invalid official energy")
                day = item.day.isoformat()
                if item.start < self._automatic_floor(db):
                    continue
                params = day, item.scope
                same = db.execute(
                    "SELECT kwh,complete,withdrawn FROM revisions WHERE day=? AND scope=? AND revision=?",
                    params + (item.revision,),
                ).fetchone()
                if same:
                    if (None if same[0] is None else Decimal(same[0]), *same[1:]) != (
                        value, item.complete, item.withdrawn,
                    ):
                        raise ValueError("Conflicting official revision")
                    continue
                latest, accepted = db.execute(
                    """SELECT max(revision),max(CASE WHEN complete=1 OR withdrawn=1 THEN revision END)
                       FROM revisions WHERE day=? AND scope=?""", params,
                ).fetchone()
                db.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?)",
                           params + (item.revision, None if value is None else str(value),
                                     item.complete, item.withdrawn))
                if (latest is None or item.revision > latest or
                        ((item.complete or item.withdrawn) and (accepted is None or item.revision > accepted))):
                    self._dirty(db, (day,))
                    changed += 1
            if cursor_key:
                self._set(db, f"cursor:{cursor_key}", str(cursor))
        return changed

    def import_official(self, provider, key: str, scope: str, start: date, end: date, as_of: int,
                        limit: int = 100) -> int:
        # A cursor is scoped to the provider, physical perimeter and query window.
        key = dump((key, scope, start.isoformat(), end.isoformat()))
        with self.transaction(write=False) as db:
            after = int(self._setting(db, f"cursor:{key}") or 0)
        cursor, rows = provider.read(scope, start, end, as_of, after, limit)
        return self.apply_official(rows, cursor_key=key, after=after, cursor=cursor)

    def pending(self, limit: int = 100, *, first: str | None = None) -> list[str]:
        if not 1 <= limit <= 1000:
            raise ValueError("Invalid work limit")
        with self.transaction(write=False) as db:
            head = (db.execute("SELECT day FROM work WHERE day=? AND done<generation", (first,)).fetchall()
                    if first else [])
            tail = db.execute(
                "SELECT day FROM work WHERE done<generation AND day IS NOT ? ORDER BY day LIMIT ?",
                (first, limit-len(head)),
            )
            return [day for day, in [*head, *tail]]

    def recalculate(self, day: str, before_publish=None) -> bool:
        bounds_day = bounds(date.fromisoformat(day), self.zone)
        with self.transaction(write=False) as db:
            reset = self._setting(db, "maintenance_reset")
            state = db.execute("SELECT generation,done FROM work WHERE day=?", (day,)).fetchone()
            if state is None or state[0] == state[1]:
                return False
            generation = state[0]
            raw = db.execute(
                """SELECT epoch,source,origin,payload FROM profiles JOIN epochs ON epochs.id=profiles.epoch
                   WHERE day=? AND grain='day'""", (day,),
            ).fetchall()
            official = db.execute(
                """SELECT r.scope,r.revision,r.kwh,r.complete,r.withdrawn,
                          a.revision,a.kwh,a.withdrawn,ro.origin,ao.origin FROM revisions AS r
                   LEFT JOIN revisions AS a ON a.day=r.day AND a.scope=r.scope AND a.revision=(
                       SELECT max(revision) FROM revisions
                       WHERE day=r.day AND scope=r.scope AND (complete=1 OR withdrawn=1)
                   )
                   LEFT JOIN official_origins ro ON (ro.day,ro.scope,ro.revision)=(r.day,r.scope,r.revision)
                   LEFT JOIN official_origins ao ON (ao.day,ao.scope,ao.revision)=(a.day,a.scope,a.revision)
                   WHERE r.day=? AND r.revision=(
                       SELECT max(revision) FROM revisions WHERE day=r.day AND scope=r.scope
                   )""",
                (day,),
            ).fetchall()
            settings = json.loads(self._setting(db, "thresholds"))
            rules = Thresholds(Decimal(settings["absolute"]), Decimal(settings["relative"]),
                               Decimal(settings["minimum"]), settings["consecutive"])
            mode = self.mode
            mode_day = self._setting(db, "mode_day")
            curves = curve_candidates(db, day)
            imported = db.execute("SELECT kwh,identity FROM file_days WHERE day=?", (day,)).fetchone()
            remote_epochs = self._remote_epochs(db) if curves or imported or any(row[-1] for row in official) else ()
            if self.managed and mode_day:
                if mode == "enedis" and day < mode_day:
                    mode = "hybrid"
            views, differences = self._calculate(bounds_day, raw, official, rules, mode, self.managed, remote_epochs,
                                                 curves, imported)
            # Freeze only the allocation from this input snapshot. While live
            # data are appended, read paths must not use new proof for old kWh.
            if mode != "enedis":
                from .finance import freeze_local

                catalog = catalog_from(db, self.zone)
                if catalog.contracts:
                    freeze_local(db, catalog, date.fromisoformat(day), views)
        if before_publish is not None:
            before_publish()
        with self.transaction() as db:
            # The check, publication and acknowledgement are one writer transaction.
            if (self._setting(db, "maintenance_reset") != reset
                    or db.execute("SELECT generation,done FROM work WHERE day=?", (day,)).fetchone() != state):
                return False
            db.execute("DELETE FROM daily WHERE day=?", (day,))
            db.execute("DELETE FROM differences WHERE day=?", (day,))
            db.executemany("INSERT INTO daily VALUES (?,?,?)",
                           ((day, scope, dump(payload)) for scope, payload in views.items()))
            db.executemany("INSERT INTO differences VALUES (?,?,?,?,?)",
                           ((day, scope, pair, dump(payload), payload["concordance"] == "divergent")
                            for scope, pair, payload in differences))
            db.execute("UPDATE work SET done=? WHERE day=?", (generation, day))
        return True

    def queue_recalculation(self, start, end, at):
        """Mark already recorded days only. No imports and no source mutations."""
        with self.transaction() as db:
            job = self._maintenance_status(db)
            if job.get("status") == "running":
                return job
            args = (start or "", end or "9999")
            stable = dict(db.execute(
                "SELECT day,generation+1 FROM work WHERE day>=? AND day<? AND done=generation", args,
            ))
            asked = db.execute("SELECT count(*) FROM work WHERE day>=? AND day<?", args).fetchone()[0]
            # Existing work already fulfils this request. Advancing its
            # generation would detach storage-only proof from the publication.
            db.execute("UPDATE work SET generation=generation+1 WHERE day>=? AND day<? AND done=generation", args)
            job = {"start": start, "end": end, "requested_at": at, "scheduled_days": asked, "unchanged": stable}
            if not asked:
                job["completed_at"] = at
            self._set(db, "maintenance_rebuild", dump(job))
            return self._maintenance_status(db)

    def _maintenance_status(self, db):
        job = json.loads(self._setting(db, "maintenance_rebuild") or "{}")
        job.pop("unchanged", None)
        global_pending = db.execute("SELECT count(*) FROM work WHERE done<generation").fetchone()[0]
        if job:
            job["remaining_days"] = 0 if job.get("completed_at") else db.execute(
                "SELECT count(*) FROM work WHERE done<generation AND day>=? AND day<?",
                (job["start"] or "", job["end"] or "9999"),
            ).fetchone()[0]
            job["status"] = "running" if job["remaining_days"] else "complete"
        return {"status": "idle", **job, "recalculation_pending_days": global_pending,
                "last_publication": int(self._setting(db, "last_publication") or 0) or None}

    def maintenance_status(self):
        with self.transaction(write=False) as db:
            return self._maintenance_status(db)

    def _stable_work(self, db):
        return json.loads(self._setting(db, "maintenance_rebuild") or "{}").get("unchanged", {})

    @staticmethod
    def _proof_current(view, generation, manual):
        return generation == manual or generation == view.get("_proof_generation")

    def _freeze_before_proof_change(self, db, labels, catalog):
        """Snapshot price under the current tariff, before a preserving transition.

        A projection already pending after an acquisition cannot be repriced
        against that acquisition. Its existing fingerprint remains authoritative.
        """
        if not labels:
            return
        stable = self._stable_work(db)
        for label in labels:
            state = db.execute("SELECT generation,done FROM work WHERE day=?", (label,)).fetchone()
            if state is None:
                continue
            if catalog is None:
                catalog = catalog_from(db, self.zone)
            if not catalog.contracts:
                return
            from .finance import freeze_local

            rows = dict(db.execute("SELECT scope,payload FROM daily WHERE day=?", (label,)))
            views = {scope: json.loads(value) for scope, value in rows.items()}
            if state[0] != state[1]:
                views = {scope: view for scope, view in views.items()
                         if self._proof_current(view, state[0], stable.get(label))}
            # A replay can restore a finer alternative for the same selected
            # deltas. A matching tariff fingerprint alone does not capture it.
            recheck = any(view.get("_proof_generation") == state[0] for view in views.values())
            freeze_local(db, catalog, date.fromisoformat(label), views, skip_current=not recheck)
            db.executemany("UPDATE daily SET payload=? WHERE day=? AND scope=?",
                           ((packed, label, scope) for scope, value in views.items()
                            if (packed := dump(value)) != rows[scope]))

    @staticmethod
    def _calculate(day_bounds, raw, official, rules, mode, managed=False, remote_epochs=(),
                   curves=(), imported=None):
        start, end = day_bounds
        duration = end - start
        grouped = defaultdict(dict)
        for epoch, src, origin, payload in raw:
            p = decode(payload)
            grouped[(epoch, src)][origin] = p, (json.loads(payload) if origin != "live" else {})
        scopes = defaultdict(list)
        for (epoch, payload), alternatives in grouped.items():
            src = Source(**json.loads(payload))
            origin = max(alternatives, key=ORIGINS.get)
            p, _ = alternatives[origin]
            stats = alternatives.get("statistics")
            backfill = None
            partial_recorder = False
            if origin == "live" and src.kind == "energy" and "recorder" in alternatives:
                recorder, raw = alternatives["recorder"]
                backfill, partial_recorder = recorder_before_live(recorder, raw, p.ranges[0][0])
            proven_ranges = union([*p.ranges, *(backfill.ranges if backfill else ())])
            # A different epoch, scope or sensor is never a supplement.
            cells, stat_ranges, extra = supplement(
                Profile(ranges=proven_ranges) if origin != "statistics" else None, stats[0], stats[1].get("cells", ()),
            ) if (
                stats and src.kind == "energy" and p.covered < duration) else ([], [], ZERO)
            ranges = union([*proven_ranges, *stat_ranges])
            row = {
                "role": src.role, "epoch": epoch, "kind": src.kind, "origin": origin,
                "regime": src.regime,
                "quality": p.quality, "value": str(p.amount), "coverage": p.covered,
                "ranges": ranges[:MAX_API_RANGES], "ranges_truncated": len(ranges) > MAX_API_RANGES,
                "alternatives": sorted(alternatives),
                "direct_coverage": p.covered if origin == "live" else 0,
                "statistical_coverage": sum(b-a for a, b in stat_ranges),
            }
            if (cells or backfill) and origin != "statistics":
                row.update(origin="mixed", quality="mixed_unverified" if cells else p.quality,
                           value=str(p.amount + extra + (backfill.amount if backfill else ZERO)),
                           coverage=p.covered + (backfill.covered if backfill else 0),
                           measured={**row, "ranges": p.ranges[:MAX_API_RANGES],
                                     "ranges_truncated": len(p.ranges) > MAX_API_RANGES},
                           statistical_cells=cells)
                if backfill:
                    row["recorder_prefix"] = {
                        "epoch": epoch, "origin": "recorder", "ranges": backfill.ranges,
                        "coverage": backfill.covered, "ranges_truncated": False, "value": str(backfill.amount),
                        "partial": partial_recorder,
                    }
            scopes[src.scope].append(row)
        remotes = {row[0]: row[1:] for row in official}
        views, differences = {}, []
        external = {"grid_import"} if curves or imported else set()
        for scope in sorted(scopes.keys() | remotes.keys() | external):
            local = scopes[scope]
            primary = "energy" if any(r["role"] == "energy" for r in local) else "power"
            candidates = [r for r in local if r["role"] in ("energy", "power")
                          or r["role"].startswith("equipment:")]
            best = max(candidates, key=lambda r: (r["coverage"] + r["statistical_coverage"] == duration,
                       r["role"] == primary, r["coverage"] + r["statistical_coverage"], r["epoch"]), default=None)
            remote = remotes.get(scope)
            official_valid = remote and remote[4] is not None and not remote[6] and remote[5] is not None
            curve = preferred_curve(curves) if scope == "grid_import" else None
            selected = None
            total = None
            if official_valid and (mode != "local" or (managed and remote[8])):
                total = {"value": remote[5], "origin": remote[8] or "enedis_simulated",
                          "quality": "consolidated", "revision": remote[4], "coverage": duration,
                          "reference_epochs": sorted(remote_epochs) if remote[8] else None}
            else:
                local_best = best if mode != "enedis" or scope.startswith("equipment:") else None
                file_kwh = imported[0] if imported and scope == "grid_import" else None
                withdrawn = remote and remote[4] is not None and remote[6]
                if (curve and curve["complete"] and (not withdrawn or curve["origin"] == "file")
                        and curve["origin"] != "file" and curve["curve_quality"] in ("measured", "corrected")):
                    selected = curve
                elif local_best and local_best["coverage"] == duration:
                    total = local_best
                elif curve and curve["complete"] and (not withdrawn or curve["origin"] == "file"):
                    selected = curve
                elif file_kwh is not None:
                    total = {"value": file_kwh, "origin": "file_daily", "quality": "consolidated",
                             "coverage": duration, "reference_epochs": sorted(remote_epochs),
                             "file_identity": imported[1]}
                elif curve and not withdrawn and (local_best is None or curve["coverage"] > local_best["coverage"]):
                    selected = curve
                else:
                    total = local_best
                if selected:
                    total = {**selected, "origin": selected["origin"] + "_curve", "kind": "curve",
                             "reference_epochs": sorted(remote_epochs),
                             "quality": ("estimated_curve" if selected["curve_quality"] in ("estimated", "unqualified")
                                         else "consolidated")}
            # Keep the independent daily total and the candidate curve separately.
            # A user import is never assumed to be the source of a gateway total.
            proof = selected
            delta = None
            if official_valid and remote[8] and curve and curve["origin"] != "file" and curve["complete"]:
                from fractions import Fraction
                from .curves import decimal_energy

                delta = decimal_energy(Fraction(remote[5]) - Fraction(curve["exact"]))
                if not delta and curve["curve_quality"] in ("measured", "corrected"):
                    proof = curve
            tariff = [r for r in local if r["role"].startswith("tariff:")]
            # Independent per-category details never become children of the official total.
            detail = {}
            for row in sorted(tariff, key=lambda r: (r["coverage"], r["epoch"])):
                detail[row["role"].split(":", 1)[1]] = row
            # Equal temporal proof alone must not combine indexes from two
            # contradictory epochs of the same role.
            if len(detail) != len(tariff):
                detail = {}
            residual = None
            regimes = {row["regime"] for row in detail.values()}
            remote_aligned = official_valid and (not remote[8] or all(r["epoch"] in remote_epochs for r in detail.values()))
            if (remote_aligned and len(regimes) == 1
                    and set(detail) == set(REGIMES[next(iter(regimes))].categories)
                    and all(row["coverage"] == duration for row in detail.values())):
                residual = Decimal(remote[5]) - sum(Decimal(row["value"]) for row in detail.values())
            views[scope] = {
                "start": start, "end": end, "total": total, "local": local,
                "tariff_local": detail, "tariff_difference_kwh": residual,
                "curve": curve, "curve_proof": proof,
                "curve_difference_kwh": None if delta is None else str(delta),
                "official": None if remote is None else {
                    "origin": remote[7] or "enedis_simulated", "revision": remote[0], "kwh": remote[1],
                    "complete": bool(remote[2]), "withdrawn": bool(remote[3]),
                    "accepted_revision": remote[4], "accepted_withdrawn": bool(remote[6]),
                },
            }
            if best and best["coverage"] == duration:
                ref = Decimal(best["value"])
                peers = [(str(r["epoch"]), Decimal(r["value"])) for r in local
                         if r["coverage"] == duration and r["epoch"] != best["epoch"]
                         and (r["role"].startswith("comparison:")
                              or (r["role"] in ("energy", "power") and r["role"] != best["role"]))]
                if official_valid and (not remote[8] or best["epoch"] in remote_epochs):
                    peers.append((remote[8] or "enedis_simulated", Decimal(remote[5])))
                elif selected and selected["complete"] and best["epoch"] in remote_epochs:
                    peers.append((selected["origin"] + "_curve", Decimal(selected["value"])))
                differences.extend((scope, f'{best["epoch"]}/{pid}', {
                    **compare(ref, value, rules), "coverage": duration,
                    "reference_epoch": best["epoch"], "reference_kwh": str(ref), "other_kwh": str(value),
                }) for pid, value in peers)
        return views, differences

    @classmethod
    def _remote_epochs(cls, db):
        meter = cls._setting(db, "remote_meter")
        if meter is None:
            return set()
        return {int(key.split(":")[1]) for key, in db.execute(
            "SELECT key FROM settings WHERE key GLOB 'remote_epoch:*' AND value=?", (meter,),
        )}

    def maintain(self, now: int, limit: int = 100, *, published=None) -> tuple[int, int]:
        # Reserve one slot for the civil day in progress. The oldest jobs
        # still get every other slot even under continuous direct collection.
        first = day_at(now, self.zone).isoformat() if limit > 1 else None
        done = [day for day in self.pending(limit, first=first) if self.recalculate(day)]
        if done:
            with self.transaction() as db:
                self._set(db, "last_publication", str(now))
                job = json.loads(self._setting(db, "maintenance_rebuild") or "{}")
                if job and not job.get("completed_at") and not db.execute(
                    "SELECT 1 FROM work WHERE done<generation AND day>=? AND day<? LIMIT 1",
                    (job["start"] or "", job["end"] or "9999"),
                ).fetchone():
                    job.pop("unchanged", None)
                    self._set(db, "maintenance_rebuild", dump({**job, "completed_at": now}))
        if published is not None:
            published.extend(done)
        return len(done), self.purge(now)

    def _compact_statistics(self, db, label, epoch, cells, catalog=None):
        profiles = dict(db.execute(
            """SELECT origin,payload FROM profiles WHERE day=? AND epoch=? AND grain='day'
               AND origin IN ('live','recorder')""", (label, epoch),
        ))
        ranges = decode(profiles["live"]).ranges if "live" in profiles else []
        if raw := profiles.get("recorder"):
            recorder = decode(raw)
            prefix = recorder_before_live(recorder, json.loads(raw), ranges[0][0])[0] if ranges else recorder
            if prefix:
                ranges = union([*ranges, *prefix.ranges])
        catalog = catalog or catalog_from(db, self.zone)
        return compact(cells, catalog.slices(date.fromisoformat(label)), ranges)

    @staticmethod
    def _archive_recorder_profile(profile, cells, until, slices):
        prefix, selected = recorder_prefix(cells, until)
        retained = {**asdict(profile), "prefix_digest": recorder_prefix_digest(selected)}
        if selected:
            retained.update(prefix=asdict(prefix), prefix_cells=compact_pricing(selected, slices))
        return dump(retained)

    def purge(self, now: int) -> int:
        floor = (day_at(now, self.zone) - timedelta(days=self.policy.half_days)).isoformat()
        raw_floor = now - self.policy.raw_hours * HOUR
        with self.transaction() as db:
            # Dirtiness must be checked under the writer lock, as must the durable daily row.
            eligible = """ FROM profiles AS p WHERE grain='half' AND day<?
                   AND EXISTS (SELECT 1 FROM work WHERE day=p.day AND done=generation)
                   AND EXISTS (SELECT 1 FROM profiles AS d WHERE d.day=p.day AND d.grain='day'
                               AND d.epoch=p.epoch AND d.origin=p.origin)
                   AND EXISTS (SELECT 1 FROM daily JOIN epochs AS e ON e.id=p.epoch
                                WHERE day=p.day AND scope=json_extract(e.source,'$.scope'))"""
            catalog = catalog_from(db, self.zone)
            previous_floor = self._setting(db, "half_floor")
            compactable = db.execute(
                """SELECT day,epoch,bucket,payload FROM profiles
                   WHERE day>=? AND day<? AND grain='day' AND origin='statistics'
                   AND json_extract(payload,'$.archived')=0""", (previous_floor or "", floor),
            ).fetchall() if previous_floor is None or previous_floor < floor else ()
            proof_floor = day_at(raw_floor, self.zone).isoformat()
            previous_proof = self._setting(db, "recorder_proof_floor")
            if previous_proof is None or previous_proof < proof_floor:
                for day, epoch, bucket, payload, live in db.execute(
                    """SELECT r.day,r.epoch,r.bucket,r.payload,l.payload FROM profiles AS r
                       LEFT JOIN profiles AS l ON (l.day,l.epoch,l.grain,l.bucket)=(r.day,r.epoch,r.grain,r.bucket)
                         AND l.origin='live'
                       WHERE r.day>=? AND r.day<? AND r.grain='day' AND r.origin='recorder'
                         AND json_type(r.payload,'$.recorder_cells')='array'""", (previous_proof or "", proof_floor),
                ).fetchall():
                    profile = decode(payload)
                    archived = (self._archive_recorder_profile(
                        profile, json.loads(payload)["recorder_cells"], decode(live).ranges[0][0],
                        catalog.slices(date.fromisoformat(day)),
                    ) if live else encode(profile))
                    db.execute("UPDATE profiles SET payload=? WHERE day=? AND grain='day' AND epoch=? "
                               "AND origin='recorder' AND bucket=?", (archived, day, epoch, bucket))
                self._set(db, "recorder_proof_floor", proof_floor)
            republish = set()
            for day, epoch, bucket, payload in compactable:
                original = json.loads(payload)["cells"]
                cells = self._compact_statistics(db, day, epoch, original, catalog)
                db.execute("UPDATE profiles SET payload=? WHERE day=? AND grain='day' AND epoch=? "
                           "AND origin='statistics' AND bucket=?",
                           (pack_statistics(decode(payload), cells, archived=True), day, epoch, bucket))
                if len(cells) < len(original):
                    republish.add(day)
            if catalog.contracts:
                profiles = db.execute("SELECT p.day,p.epoch,p.origin,p.payload" + eligible + """
                    AND EXISTS (SELECT 1 FROM epochs WHERE id=p.epoch
                        AND json_extract(source,'$.kind') IN ('energy','power')
                        AND json_extract(source,'$.role') NOT LIKE 'comparison:%'
                        AND json_extract(source,'$.role') NOT LIKE 'tariff:%')
                    ORDER BY p.day,p.epoch,p.origin,p.bucket""", (floor,))

                def archive():
                    for key, rows in groupby(profiles, lambda row: row[:3]):
                        group = {}
                        slices = catalog.slices(date.fromisoformat(key[0]))
                        if len(slices) == 1 and not slices[0][2].segment:
                            continue  # daily profile suffices, no duplicate monetary evidence
                        prefix = []
                        coarse = None
                        if key[2] == "recorder":
                            raw = db.execute("""SELECT bucket,payload FROM profiles WHERE day=? AND epoch=?
                                                AND origin='recorder' AND grain='day'""", key[:2]).fetchone()
                            if raw:
                                coarse = json.loads(raw[1])
                        prefix_ranges = (coarse or {}).get("prefix", {}).get("ranges", ())
                        for _, _, _, payload in rows:
                            profile = decode(payload)
                            if profile.covered and profile.amount > ZERO:
                                add_evidence(group, slices, *profile_cell(profile))
                            if cell := owned_profile_cell(prefix_ranges, profile):
                                prefix.append(cell)
                        if prefix:
                            # The whole Recorder archive may include discarded
                            # overlaps. Keep a second proof only for the actual
                            # selected prefix, compacted at economic boundaries.
                            coarse["prefix_pricing"] = compact_pricing(prefix, slices)
                            db.execute("""UPDATE profiles SET payload=? WHERE day=? AND epoch=?
                                          AND origin='recorder' AND grain='day' AND bucket=?""",
                                       (dump(coarse), *key[:2], raw[0]))
                        if group and group != evidence_row(db, *key, "spans"):
                            yield (*key, "halves", pack(group))

                db.executemany("INSERT OR REPLACE INTO finance_evidence VALUES (?,?,?,?,?)",
                               archive())
            deleted = db.execute("DELETE" + eligible, (floor,)).rowcount
            deleted += archive_and_purge(db, catalog, floor, raw_floor)
            self._dirty_equivalent_proof(db, republish)
            self._set(db, "half_floor", max(floor, self._setting(db, "half_floor") or floor))
            # Never drop the watermark. An idle checkpoint is no longer a usable reading.
            db.execute("UPDATE checkpoint SET value=NULL,reset=NULL WHERE at<? AND value IS NOT NULL",
                       (raw_floor,))
        return deleted

    def day(self, day: date, scope: str, *, db=None) -> dict | None:
        with self.transaction(write=False) if db is None else nullcontext(db) as db:
            row = db.execute(
                   """SELECT payload,generation,done FROM work LEFT JOIN daily
                   ON daily.day=work.day AND daily.scope=? WHERE work.day=?""",
                (scope, day.isoformat()),
            ).fetchone()
            if row is None or (row[0] is None and row[1] == row[2]):
                return None
            published = {**(json.loads(row[0]) if row[0] else {}), "pending": row[1] != row[2]}
            if published["pending"] and self._proof_current(published, row[1], self._stable_work(db).get(day.isoformat())):
                published["_proof_current"] = True
            return published

    def history(self, scope: str, start: date, end: date) -> dict[str, dict]:
        if not 0 < (end - start).days <= 3660:
            raise ValueError("History range out of bounds")
        with self.transaction(write=False) as db:
            return {day: publication(payload, pending)
                    for day, payload, pending in db.execute(
                        """SELECT d.day,payload,generation<>done FROM daily AS d JOIN work AS w ON d.day=w.day
                           WHERE scope=? AND d.day>=? AND d.day<? ORDER BY d.day""",
                        (scope, start.isoformat(), end.isoformat()),
                    )}

    def totals(self, scope: str, start: date, end: date) -> dict:
        """Civil periods are calculated from durable days; never disguise a subtotal."""
        rows = self.history(scope, start, end)
        totals = defaultdict(lambda: {"covered_kwh": ZERO, "complete_days": 0, "expected_days": 0})
        for offset in range((end - start).days):
            day = start + timedelta(days=offset)
            row = rows.get(day.isoformat())
            for key in (day.isoformat()[:7], str(day.year)):
                item = totals[key]
                item["expected_days"] += 1
                if row and row.get("total"):
                    total = row["total"]
                    if total["coverage"] == row["end"] - row["start"]:
                        item["covered_kwh"] += Decimal(total["value"])
                        item["complete_days"] += 1
        return {key: {**item, "covered_kwh": item["covered_kwh"] if item["complete_days"] else None,
                      "complete": item["complete_days"] == item["expected_days"]}
                for key, item in totals.items()}

    def differences(self, scope: str, day: date, *, db=None) -> dict[str, dict]:
        with self.transaction(write=False) if db is None else nullcontext(db) as db:
            start = (day - timedelta(days=29)).isoformat()
            rows = db.execute(
                """SELECT d.day,pair,payload,generation=done FROM differences AS d JOIN work AS w ON d.day=w.day
                   WHERE scope=? AND d.day>=? AND d.day<=? ORDER BY d.day DESC""",
                (scope, start, day.isoformat()),
            )
            by_key = {(label, pair): json.loads(payload) for label, pair, payload, clean in rows if clean}
            result = {}
            for (label, pair), payload in by_key.items():
                if label != day.isoformat():
                    continue
                needed = payload["thresholds"]["consecutive"]
                payload["persistent"] = all(
                    by_key.get(((day - timedelta(days=i)).isoformat(), pair), {}).get("concordance") == "divergent"
                    for i in range(needed)
                )
                result[pair] = payload
            return result

    def assets(self, *, before: int = 2**63 - 1) -> dict[int, dict]:
        """Only for the administrator's bounded history surface."""
        with self.transaction(write=False) as db:
            return {epoch: {**json.loads(source), "opened": opened, "closed": closed}
                    for epoch, source, opened, closed in db.execute(
                        "SELECT id,source,opened,closed FROM epochs WHERE id<? ORDER BY id DESC LIMIT 100",
                        (before,))}

    def detail(self, day: date, scope: str, *, db=None) -> dict:
        with self.transaction(write=False) if db is None else nullcontext(db) as db:
            label = day.isoformat()
            out = {"half": [], "tariff_day": [], "tariff_periods": [], "quality": []}
            for epoch, grain, origin, bucket, payload, source in db.execute(
                """SELECT epoch,grain,origin,bucket,payload,source FROM profiles
                   JOIN epochs ON epochs.id=profiles.epoch WHERE day=? AND grain IN ('half','tariff')
                     AND NOT (grain='half' AND origin='statistics')
                   ORDER BY bucket,epoch,origin""", (label,),
            ):
                if json.loads(source)["scope"] == scope:
                    p = decode(payload)
                    out["half" if grain == "half" else "tariff_day"].append({
                        "epoch": epoch, "origin": origin, "start": bucket,
                        "value": str(p.amount), "quality": p.quality, "coverage": p.covered,
                    })
            for table, key in (("tariff_periods", "tariff_periods"), ("bucket_quality", "quality")):
                out[key] = [row[:-1] for row in db.execute(
                    f"""SELECT epoch,{('category,duration' if table == 'tariff_periods' else 'reason,count')},source
                        FROM {table} JOIN epochs ON epochs.id={table}.epoch WHERE day=?""", (label,),
                ) if json.loads(row[-1])["scope"] == scope]
            out["historical_corrections"] = [dict(epoch=epoch, origin=origin, grain=grain,
                                                  previous=str(decode(before).amount),
                                                  updated=str(decode(after).amount))
                for epoch, origin, grain, before, after in db.execute(
                    """SELECT epoch,origin,grain,previous,updated FROM historical_changes
                       JOIN epochs ON epochs.id=historical_changes.epoch
                        WHERE day=? AND json_extract(source,'$.scope')=?
                       ORDER BY historical_changes.id DESC LIMIT 100""",
                    (label, scope),
                )]
            out["unallocated_civil_boundaries"] = [dict(epoch=epoch, start=start, end=end,
                                                       value=kwh, origin="live")
                for epoch, start, end, kwh in db.execute(
                    """SELECT epoch,start,end,measured_kwh FROM unallocated JOIN epochs ON epochs.id=unallocated.epoch
                       WHERE (civil_left=? OR civil_right=?) AND json_extract(source,'$.scope')=? ORDER BY start""",
                    (label, label, scope),
                )]
            return out

    def day_report(self, day: date, scope: str) -> dict:
        with self.transaction(write=False) as db:
            raw = self.day(day, scope, db=db)
            public = publication(dump(raw), raw["pending"]) if raw else None
            return {"day": public, "differences": self.differences(scope, day, db=db),
                    "detail": self.detail(day, scope, db=db)}

    def diagnostics(self) -> dict:
        with self.transaction(write=False) as db:
            job = self._maintenance_status(db)
            return {"schema": SCHEMA, "recalculation_pending": job["recalculation_pending_days"] > 0,
                    "recalculation_pending_days": job["recalculation_pending_days"],
                    "maintenance_status": job["status"], "last_publication": job["last_publication"],
                     "history_correction_needs_review": db.execute(
                        "SELECT EXISTS(SELECT 1 FROM health WHERE reason='historical_snapshot_reduced')",
                      ).fetchone()[0] == 1}

    def diagnostic_integrity(self) -> dict:
        """Bound a read-only quick check; report status, never SQLite details."""
        with self.transaction(write=False) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            pages = db.execute("PRAGMA page_count").fetchone()[0]
            size = pages * db.execute("PRAGMA page_size").fetchone()[0]
            until = monotonic() + 0.25
            db.set_progress_handler(lambda: int(monotonic() > until), 2000)
            try:
                status = "ok" if db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",) else "check_needed"
            except sqlite3.OperationalError as err:
                if getattr(err, "sqlite_errorcode", None) != sqlite3.SQLITE_INTERRUPT:
                    raise
                status = "not_completed"
            finally:
                db.set_progress_handler(None, 0)
        return {"schema": version, "database_bytes": size, "sqlite_version": sqlite3.sqlite_version,
                "quick_check": status}

    @classmethod
    def verify(cls, path: Path) -> None:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            cls._schema_version(db)
            if (db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                    or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
                raise ValueError("Invalid SQLite snapshot")

    def _copy(self, destination: Path) -> None:
        if os.path.lexists(destination) or self._has_sidecars(destination):
            raise FileExistsError(destination)
        fd, temporary = tempfile.mkstemp(prefix=".snapshot-", dir=destination.parent)
        os.close(fd)
        tmp = Path(temporary)
        try:
            with (closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as source,
                  closing(sqlite3.connect(tmp)) as target):
                source.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")
            self.verify(tmp)
            self._publish_file(tmp, destination)
        finally:
            tmp.unlink(missing_ok=True)

    def backup(self, destination: Path) -> None:
        self._copy(Path(destination))

    @classmethod
    def restore(cls, snapshot: Path, destination: Path) -> None:
        destination = Path(destination)
        cls.verify(snapshot)
        cls(snapshot, "UTC")._copy(destination)
