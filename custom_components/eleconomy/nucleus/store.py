"""SQLite publication of energy evidence; no dependency on the active store."""

from collections import defaultdict
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
import json
from os import link
from pathlib import Path
from secrets import token_hex
import sqlite3
from tempfile import NamedTemporaryFile
from time import perf_counter
from zoneinfo import ZoneInfo

from ..engine.model import (
    HALF, HOUR, REGIMES, SECOND, Counter, CounterCapacity, CounterWindow, Reading, Source, advance,
    bounds, day_at, measure,
)
from ..engine.tariffs import Catalog, Contract
from .proofs import (
    LOCAL, PACKED_AUTHORITY, Cell, Group, Series, View, cell, coverage, duration, gaps, group, overlaps, pack, select,
    union, unpack,
)
from .valuation import Cost, Tariffs, value

DAY = 24 * HOUR
APP_ID = 0x454C4E32
SCHEMA = """
CREATE TABLE state (key TEXT PRIMARY KEY, payload TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE days (
    scope TEXT NOT NULL, day TEXT NOT NULL, bridge INTEGER NOT NULL,
    revision INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(scope, day, bridge)
) WITHOUT ROWID;
CREATE TABLE packets (
    scope TEXT NOT NULL, day TEXT NOT NULL, bridge INTEGER NOT NULL, series TEXT NOT NULL,
    version INTEGER NOT NULL, payload TEXT, PRIMARY KEY(scope, day, bridge, series)
) WITHOUT ROWID;
CREATE INDEX packet_expiry ON packets(day) WHERE payload IS NOT NULL;
CREATE TABLE detail (at INTEGER NOT NULL, series TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
                     PRIMARY KEY (at, series, kind)) WITHOUT ROWID;
CREATE TABLE jobs (id TEXT PRIMARY KEY, plan TEXT, progress TEXT NOT NULL) WITHOUT ROWID;
"""


class Stale(ValueError):
    """Authority, correction version or an observed dependency changed."""


def dump(payload):
    return json.dumps(payload, separators=(",", ":"), sort_keys=True)


@dataclass(frozen=True)
class Change:
    scope: str
    day: date
    series: Series
    cells: tuple[Cell, ...]
    bridge: bool = False
    version: int = 0
    correction: tuple[int, int] | None = None
    physical_cut: CounterWindow | bool = False
    statistical_conflict: tuple | None = None
    observed: tuple[Cell, ...] = ()
    statistical_basis: tuple[tuple[Cell, str, str], ...] = ()
    opposed_candidates: tuple[tuple[Cell, str, str], ...] = ()

    @property
    def key(self):
        return self.scope, self.day.isoformat(), int(self.bridge)


@dataclass(frozen=True)
class Ticket:
    entry: str
    era: int
    dependencies: tuple


@dataclass(frozen=True)
class Report:
    view: View
    cost: Cost
    revision: int
    domain: tuple[int, int]
    closed: bool
    local: View
    local_cost: Cost | None
    curve_difference: Fraction | None = None

    @property
    def gaps(self):
        return tuple(gaps(self.view.support, *self.domain))

    @property
    def as_of(self):
        return self.view.support[-1][1] if self.view.support else None

    @property
    def coverage(self):
        per_quality = defaultdict(list)
        for g in self.view.native:
            for c in g.cells:
                per_quality[g.series.origin, c.quality].extend(c.support)
        return {key: duration(union(spans)) for key, spans in per_quality.items()}

    def difference(self, absolute=Fraction("0.5"), relative=Fraction("0.1"), minimum=Fraction("0.2")):
        if (not self.local.meter or self.local.meter != self.view.meter
                or self.local.support != (self.domain,) or self.view.support != (self.domain,)):
            return None
        signed = self.view.kwh - self.local.kwh
        ratio = signed / self.local.kwh if self.local.kwh >= minimum and self.local.kwh else None
        return signed, ratio, abs(signed) > absolute and (ratio is None or abs(ratio) > relative)


@dataclass(frozen=True)
class Prepared:
    entry: str
    era: int
    report: Report
    scope: str
    generation: object


class Store:
    """One entry and one new, explicitly laboratory SQLite file."""

    application_id = APP_ID
    schema = SCHEMA

    def __init__(self, path, *, zone="Europe/Paris", mode="local", sample_timing=None, reconfigure_mode=False,
                 owner=None, create=True):
        self.path = Path(path)
        self._write_uri = self.path.absolute().as_uri() + "?mode=rw"
        self.zone = ZoneInfo(zone)
        self._validate_mode(zone, mode)
        self.mode = mode
        self.sample_timing = sample_timing
        if create and not self.path.exists():
            self._create(self.path, zone, mode, owner)
        self._check_storage()
        with self._connection() as db:
            if db.execute("PRAGMA application_id").fetchone()[0] != self.application_id:
                raise ValueError("Not a laboratory nucleus database")
            if owner is not None and self._get(db, "owner") != owner:
                raise ValueError("Different entry owner")
            if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                db.execute("PRAGMA journal_mode=WAL")
            identity = self._get(db, "identity")
            if not identity or identity[0] != zone or (identity[1] != mode and not reconfigure_mode):
                raise ValueError("Different entry configuration")
            self._entry = identity[2]
        if identity[1] != mode:
            with self._tx(True) as db:
                self._authority(db, self._get(db, "era", 0))
                if self._get(db, "identity") != identity:
                    raise Stale("Configuration changed concurrently")
                self._set(db, "identity", [zone, mode, self._entry])

    @staticmethod
    def _validate_mode(zone, mode):
        if mode not in ("local", "enedis", "hybrid") or (mode != "local" and zone != "Europe/Paris"):
            raise ValueError("Invalid mode or civil zone")

    def _check_storage(self):
        """Check the winning file after creation, before opening it for writing."""

    def _create(self, path, zone, mode, owner):
        # Publish only a complete file and never replace a file another
        # process has just created. The lab filesystem must support hard links.
        with NamedTemporaryFile(prefix=".nucleus-init-", dir=path.parent, delete=False) as tmp:
            temporary = Path(tmp.name)
        try:
            db = sqlite3.connect(temporary)
            try:
                db.executescript(f"BEGIN IMMEDIATE;\n{self.schema}\nPRAGMA application_id={self.application_id};")
                self._set(db, "identity", [zone, mode, token_hex(16)])
                if owner is not None:
                    self._set(db, "owner", owner)
                self._seed(db)
                db.commit()
            finally:
                db.close()
            try:
                link(temporary, path)
            except FileExistsError:
                pass
        finally:
            temporary.unlink()

    def _seed(self, db):
        """Optional initial settings, committed before the file is published."""

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self._write_uri, uri=True, isolation_level=None, timeout=10)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            yield db
        finally:
            db.close()

    @contextmanager
    def _tx(self, write=False, *, before_commit=None, commit_guard=None, wait=True, after_rollback=None):
        with self._connection() as db:
            if not wait:
                db.execute("PRAGMA busy_timeout=0")
            t = perf_counter()
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            acquired = perf_counter()
            try:
                yield db
                if before_commit:
                    before_commit()
                with commit_guard() if commit_guard is not None else nullcontext():
                    db.commit()
            except BaseException:
                was_active = db.in_transaction
                db.rollback()
                if after_rollback is not None and was_active and not db.in_transaction:
                    after_rollback()
                raise
            finally:
                if write and self.sample_timing:
                    self.sample_timing(acquired-t, perf_counter()-acquired)

    @staticmethod
    def _get(db, key, default=None):
        row = db.execute("SELECT payload FROM state WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    @staticmethod
    def _set(db, key, value):
        db.execute("INSERT INTO state VALUES (?,?) ON CONFLICT(key) DO UPDATE SET payload=excluded.payload",
                   (key, dump(value)))

    def era(self):
        with self._tx() as db:
            return self._get(db, "era", 0)

    def _authority(self, db, era):
        if self._get(db, "era", 0) != era or self._get(db, "factory", False):
            raise Stale("Unusable authority")

    def ticket(self, changes=()):
        with self._tx() as db:
            return self._ticket(db, changes)

    def _ticket(self, db, changes):
        return Ticket(self._entry, self._get(db, "era", 0), tuple((key, self._dependencies(db, key))
                      for key in sorted(self._keys(changes))))

    @staticmethod
    def _keys(changes):
        keys = set()
        for p in changes:
            keys.add(p.key)
            if p.correction is not None and not p.bridge and p.series.origin in ("direct", "recorder"):
                keys.update((p.scope, (p.day-timedelta(days=i)).isoformat(), 1) for i in range(3))
        return keys

    @staticmethod
    def _dependencies(db, key):
        day = db.execute("SELECT revision FROM days WHERE (scope,day,bridge)=(?,?,?)", key).fetchone()
        # Candidates are merged inside the transaction, under their own
        # correction versions. Their storage expiry is not a dependency.
        return day[0] if day else 0

    def _check(self, db, ticket, changes):
        self._authority(db, ticket.era)
        if ticket.entry != self._entry or self._keys(changes) != {k for k, _ in ticket.dependencies}:
            raise Stale("Unbound preparation")
        if any(self._dependencies(db, key) != observed for key, observed in ticket.dependencies):
            raise Stale("Proof changed after preparation")

    def _domain(self, key):
        return bounds(date.fromisoformat(key[1]), self.zone)

    def _mark_cut(self, db, key, window, version):
        """One disjoint revision floor map, not a journal of past candidates."""
        old = self._get(db, key, ())
        edges = sorted({*window, *(t for a, b, _ in old for t in (a, b))})
        result = []
        cursor = 0
        for a, b in zip(edges, edges[1:]):
            while cursor < len(old) and old[cursor][1] <= a:
                cursor += 1
            previous = old[cursor][2] if cursor < len(old) and old[cursor][0] <= a else -1
            floor = max(previous, version if window[0] <= a < window[1] else -1)
            if floor < 0:
                continue
            if result and result[-1][1] == a and result[-1][2] == floor:
                result[-1] = (result[-1][0], b, floor)
            else:
                result.append((a, b, floor))
        if result != list(map(tuple, old)):
            self._set(db, key, result)

    @staticmethod
    def _cut_key(scope, day, identity):
        return "cut:" + dump((scope, day.isoformat(), identity))

    @staticmethod
    def _overlap_version(marks, support):
        return max((v for a, b, v in marks if overlaps(support, ((a, b),))), default=-1)

    def _bind_official(self, db, p):
        # Identity survives removal and candidate expiry. An absent authority
        # is also a binding, not permission to change revisions retroactively.
        key = "binding:" + dump((p.scope, p.series.key))
        incoming = [p.series.meter, p.series.authority]
        saved = self._get(db, key)
        if saved is None:
            self._set(db, key, incoming)
        elif saved != incoming:
            raise ValueError("Change official binding in a new epoch")

    def _official_change(self, db, p, old):
        """Merge an attested remote revision on its window, not on reception order."""
        key = self._cut_key(p.scope, p.day, p.series.key)
        withdrawal = self._cut_key(p.scope, p.day, ("official", p.series.meter, p.series.authority))
        marks = self._get(db, key, ())
        cuts = self._get(db, withdrawal, ()) if p.series.origin == "curve" else ()
        known = set(old.cells)
        offered = set(p.cells)
        if p.correction is None and p.version:
            raise Stale("A new official revision requires a correction window")

        incoming = []
        for c in offered:
            previous = self._overlap_version(marks, c.support)
            if p.version <= self._overlap_version(cuts, c.support) or p.version < previous:
                continue
            if p.version == previous and c not in known:
                raise Stale("Official revision already describes this support")
            incoming.append(c)
        if offered and not incoming and p.correction is None:
            raise Stale("Official proof predates a withdrawal or correction on its support")
        if p.correction is None:
            return (*old.cells, *incoming), withdrawal
        if not p.version:
            raise Stale("An official correction requires a positive revision")
        kept = []
        for c in old.cells:
            previous = self._overlap_version(marks, c.support)
            if overlaps(c.support, (p.correction,)):
                if previous < p.version:
                    continue
                if previous == p.version and c not in offered:
                    raise Stale("Contradictory replay of an official correction")
            kept.append(c)
        self._mark_cut(db, key, p.correction, p.version)
        return (*kept, *incoming), withdrawal

    def _bridge_cut(self, db, scope, series, c):
        d = day_at(c.start, self.zone)
        end = day_at(c.end-1, self.zone)
        floor = -1
        while d <= end:
            for a, b, v in self._get(db, self._cut_key(scope, d, series.key), ()):
                if overlaps(c.support, ((a, b),)):
                    floor = max(floor, v)
            d += timedelta(days=1)
        return floor

    def _published(self, db, key, anchor):
        return self._reference(db, key[0], self._stored(db, key, anchor))

    def _stored(self, db, key, anchor):
        row = db.execute("SELECT revision,payload FROM days WHERE (scope,day,bridge)=(?,?,?)", key).fetchone()
        return self._decode(row, anchor)

    @staticmethod
    def _reference_rank(groups):
        return max((2 if g.series.origin in ("direct", "recorder") and g.series.role in (
            "energy", "comparison") else int(g.series.origin != "statistics") for g in groups
            if g.series.role in ("energy", "power", "comparison")), default=0)

    def _scope_rank(self, db, scope):
        registered = self._get(db, "cut:reference:" + scope)
        if registered is not None:
            return registered
        # A c2 database can predate the scope choice. Look at its durable
        # publications, including bridges and the local reference.
        rank, = db.execute("""
            SELECT MAX(CASE WHEN json_extract(g.value,'$[0][2]') IN ('direct','recorder')
                        AND json_extract(g.value,'$[0][3]') IN ('energy','comparison') THEN 2
                        WHEN json_extract(g.value,'$[0][2]') != 'statistics' THEN 1 ELSE 0 END)
            FROM days AS d, json_each(d.payload) AS lane, json_each(lane.value) AS g
            WHERE d.scope=? AND lane.key IN (0,2)
              AND json_extract(g.value,'$[0][3]') IN ('energy','power','comparison')
        """, (scope,)).fetchone()
        return rank or 0

    @staticmethod
    def _statistical_lane(series):
        return "register:" + series.category if series.role == "register" else "general"

    def _statistical_reviews(self, db, scope):
        return self._get(db, "cut:statistics-review:" + scope, {})

    def _reference(self, db, scope, publication, *, retained=False):
        revision, main, local, delta, curve = publication
        if not any(g.series.origin == "statistics" or g.series.role == "power"
                   for view in (main, local) for g in (*view.native, *view.alternative)):
            return publication
        rank = 0 if retained else self._scope_rank(db, scope)
        contests = self._statistical_reviews(db, scope).get("lanes", {})

        def contested(g):
            return g.series.origin == "statistics" and self._statistical_lane(g.series) in contests

        def physical(view):
            groups = tuple(g for g in view.native if not (
                contested(g) or g.series.origin == "statistics" and rank or g.series.role == "power" and rank == 2))
            parts = view.alternative if groups == view.native else ()
            if any(map(contested, parts)):
                parts = ()
            return view if (groups, parts) == (view.native, view.alternative) else View(groups, parts)

        return revision, physical(main), physical(local), delta, curve

    @staticmethod
    def _decode(row, anchor):
        if not row:
            return 0, View(), View(), None, ()
        raw = json.loads(row[1])
        view = View(unpack(raw[0], anchor), unpack(raw[1], anchor))
        local = view if raw[:2] == raw[2:4] else View(
            view.native if raw[0] == raw[2] else unpack(raw[2], anchor),
            view.alternative if raw[1] == raw[3] else unpack(raw[3], anchor))
        return row[0], view, local, Fraction(raw[4]) if raw[4] is not None else None, unpack(raw[5], anchor)

    def _apply(self, db, changes, *, changed_scopes=None):
        by_day = defaultdict(list)
        for p in changes:
            by_day[p.key].append((p, False))
        if len(by_day) > 64:
            raise ValueError("Split publication into batches of at most 64 day-scopes")
        for p in changes:
            if p.correction is not None and not p.bridge and p.series.origin in ("direct", "recorder"):
                for i in range(3):
                    anchor = p.day-timedelta(days=i)
                    start, end = bounds(anchor, self.zone)
                    left, right = max(start, p.correction[0]), min(end+DAY+2*HOUR, p.correction[1])
                    if left < right:
                        bridge = Change(p.scope, anchor, p.series, (), True, p.version, (left, right))
                        by_day[bridge.key].append((bridge, True))
        changed = 0
        cutoff = self._get(db, "cutoff")
        for key, patches in sorted(by_day.items()):
            a, b = self._domain(key)
            rev, base, local, old_delta, old_curve = self._stored(db, key, a)
            retained = {g.series.key: g for g in (*base.native, *base.alternative,
                                                  *local.native, *local.alternative, *old_curve)}
            rows = {k: (v, raw) for k, v, raw in db.execute(
                "SELECT series,version,payload FROM packets WHERE (scope,day,bridge)=(?,?,?)", key)}
            candidates = dict(retained)
            initial_rows = rows.copy()
            for _, raw in rows.values():
                if raw:
                    g, = unpack(json.loads(raw), a)
                    saved = retained.get(g.series.key)
                    candidates[g.series.key] = group(g.series, (*saved.cells, *g.cells)) if saved else g
            dirty = False
            for p, dependent in patches:
                if (not p.scope or p.series.role == "period" or type(p.version) is not int or p.version < 0
                        or (p.series.origin in ("official", "curve", "file", "filecurve") and p.scope != "grid")
                        or (p.series.role == "comparison" and not p.scope.startswith("comparison:"))
                        or (p.bridge and p.series.origin not in ("direct", "recorder"))):
                    raise ValueError("Invalid input domain")
                if not p.cells and p.correction is None and not p.observed:
                    continue
                if (p.observed and not p.cells and p.correction is None
                        and any(view.alternative and any(g.series.key == p.series.key
                                                        for g in (*view.native, *view.alternative))
                                for view in (base, local))):
                    # A narrower re-read must not undo an existing attestation.
                    continue
                if p.correction is not None:
                    left, right = p.correction
                    if not a <= left < right <= b + (DAY + 2*HOUR if p.bridge else 0):
                        raise ValueError("Invalid correction window")
                for c in p.cells:
                    if (not a <= c.start < b or
                            (c.end > b if not p.bridge else not b < c.end <= b + DAY + 2*HOUR)
                            or (cutoff is not None and c.start < cutoff)
                            or (p.correction is not None and not left <= c.start < c.end <= right)):
                        raise ValueError("Proof outside admitted domain")
                    if p.bridge and p.version < self._bridge_cut(db, p.scope, p.series, c):
                        raise Stale("Bridge predates a correction on its support")
                ident = dump(p.series.key)
                version, _ = rows.get(ident, (0, None))
                old = candidates.get(p.series.key, Group(p.series, ()))
                if dependent and not any(overlaps(c.support, (p.correction,)) for c in old.cells):
                    continue
                if p.series != old.series and replace(p.series, recorder_cut=old.series.recorder_cut) != old.series:
                    raise ValueError("Change identity in a new epoch")
                if p.series.origin in ("official", "curve"):
                    self._bind_official(db, p)
                if p.series.authority:
                    kept, withdrawal = self._official_change(db, p, old)
                    if p.series.origin == "official" and not p.cells:
                        self._mark_cut(db, withdrawal, p.correction, p.version)
                        for k, g in tuple(candidates.items()):
                            if (g.series.origin != "curve" or g.series.meter != p.series.meter
                                    or g.series.authority != p.series.authority):
                                continue
                            marks = self._get(db, self._cut_key(p.scope, p.day, k), ())
                            remaining = tuple(c for c in g.cells if not overlaps(c.support, (p.correction,))
                                              or self._overlap_version(marks, c.support) > p.version)
                            if remaining:
                                candidates[k] = Group(g.series, remaining)
                            else:
                                candidates.pop(k)
                                curve_id = dump(k)
                                rows[curve_id] = (rows.get(curve_id, (0, None))[0], None)
                    fresh = group(p.series, kept)
                elif p.correction is None:
                    if p.version != version:
                        raise Stale("Incorrect source revision")
                    if p.series.origin in ("file", "filecurve") and any(
                            g.series.origin in ("file", "filecurve", "official", "curve")
                            and (g.series != p.series or p.series.origin == "file")
                            for g in candidates.values()):
                        if all(c in old.cells for c in p.cells):
                            continue
                        raise ValueError("Conflicting declaration")
                    kept = old.cells
                else:
                    if p.version <= version:
                        if p.version == version and tuple(c for c in old.cells
                                if overlaps(c.support, (p.correction,))) == tuple(sorted(set(p.cells))):
                            continue
                        raise Stale("Obsolete correction")
                    kept = tuple(c for c in old.cells if not overlaps(c.support, (p.correction,)))
                    if not p.bridge and p.series.origin in ("direct", "recorder"):
                        self._mark_cut(db, self._cut_key(p.scope, p.day, p.series.key), p.correction, p.version)
                    if p.series.origin == "direct" and not dependent:
                        point_key = self._point_key(p.scope, p.series)
                        point = self._get(db, point_key)
                        if point and left < point[1] <= right:
                            point[2] = None  # endpoint no longer a proven starting point
                            point[4] = "correction"
                            self._set(db, point_key, point)
                if not p.series.authority:
                    fresh = group(p.series, (*kept, *p.cells))
                    if (p.series.recorder_cut or old.series.recorder_cut) and kept:
                        # Re-attest retained cells only on an exact re-observation
                        # inside this cut. A partial extension cannot certify them.
                        if not set(kept).issubset(p.observed):
                            if not p.cells and p.correction is None:
                                continue
                            fresh = Group(replace(p.series, recorder_cut="separate"), fresh.cells)
                if fresh == old and p.correction is None:
                    continue
                rows[ident] = (max(version, p.version), None)
                if fresh.cells:
                    candidates[p.series.key] = fresh
                else:
                    candidates.pop(p.series.key, None)
                dirty = True
            if not dirty:
                continue
            # A bridge is anchored by its starting day and never prices that
            # civil day. Allow its whole proven support for prefix arbitration.
            selection_domain = (a, max((c.end for g in candidates.values() for c in g.cells), default=b)) if key[2] else (a, b)
            ordered = tuple(sorted(candidates.values(), key=lambda g: g.series))
            selected, comparison = select(ordered, selection_domain, self.mode, bridge=bool(key[2]))
            reference = "cut:reference:" + key[0]
            prior_rank = self._get(db, reference)
            rank = max(self._scope_rank(db, key[0]) if prior_rank is None else prior_rank,
                       self._reference_rank((*selected.native, *comparison.native)))
            if rank != prior_rank:
                self._set(db, reference, rank)
            other_curve = next((g for g in ordered if g.series.origin == "curve"
                                and coverage((g,)) == ((a, b),) and g.series.meter
                                and g.series.meter == selected.meter), None)
            delta = (selected.kwh - sum(c.kwh for c in other_curve.cells)
                     if other_curve and selected.native[0].series.origin == "official" else None)
            curve_comparison = (other_curve,) if delta is not None and other_curve not in selected.alternative else ()
            chosen = {g.series.key: set(g.cells) for g in (*selected.native, *selected.alternative,
                                                          *comparison.native, *comparison.alternative,
                                                          *curve_comparison)}
            # Only rejected evidence has a temporary payload. After expiry
            # selected groups alone still reconstruct their original streams.
            for k, g in candidates.items():
                ident = dump(k)
                version = rows.get(ident, (0, None))[0]
                extra = tuple(c for c in g.cells if c not in chosen.get(k, ()))
                rows[ident] = (version, dump(pack((Group(g.series, extra),), a)) if extra else None)
            for ident, (version, raw) in rows.items():
                previous = initial_rows.get(ident)
                if version or raw:
                    if previous != (version, raw):
                        db.execute("INSERT OR REPLACE INTO packets VALUES (?,?,?,?,?,?)",
                                   (*key, ident, version, raw))
                elif previous:
                    db.execute("DELETE FROM packets WHERE (scope,day,bridge,series)=(?,?,?,?)", (*key, ident))
            payload = dump([*(pack(g, a) for g in (selected.native, selected.alternative,
                                                    comparison.native, comparison.alternative)),
                            str(delta) if delta is not None else None, pack(curve_comparison, a)])
            if (selected, comparison, delta, curve_comparison) != (base, local, old_delta, old_curve):
                db.execute("INSERT OR REPLACE INTO days VALUES (?,?,?,?,?)", (*key, rev+1, payload))
                if changed_scopes is not None:
                    changed_scopes.add(key[0])
                changed += 1
        return changed

    def apply(self, changes, ticket, *, before_commit=None):
        changes = tuple(changes)
        with self._tx(True, before_commit=before_commit) as db:
            self._check(db, ticket, changes)
            return self._apply(db, changes)

    @staticmethod
    def _point_key(scope, s):
        return "point:" + dump((scope, s.key))

    def collect(self, observations, *, era, session, continuous=False, max_index_gap=26*HOUR,
                max_w_gap=300*SECOND, max_kw=100, before_commit=None, _db=None, core_session=None,
                core_booting=False):
        """Caller supplies a bounded batch of (scope, Series, Reading, unit[, restored])."""
        if not session or not 0 < max_index_gap <= 26*HOUR or max_w_gap <= 0 or max_kw <= 0:
            raise ValueError("Invalid acquisition policy")
        with (self._tx(True, before_commit=before_commit) if _db is None else nullcontext(_db)) as db:
            self._authority(db, era)
            cutoff = self._get(db, "cutoff")
            pending = defaultdict(list)
            for i, (scope, s, observation, unit, *rest) in enumerate(observations):
                if i >= 512:
                    raise ValueError("Split collection into smaller batches")
                if (s.origin != "direct" or s.role == "comparison" or not scope
                        or type(observation.at) is not int):
                    raise ValueError("Invalid observation")
                if (rest and rest[0]) or (cutoff is not None and observation.at < cutoff):
                    continue
                if self.mode == "enedis":
                    continue
                key = self._point_key(scope, s)
                saved = self._get(db, key)
                kind = s.role if s.role in ("period", "power") else "energy"
                if saved and saved[4] == "marker_capacity":
                    continue
                raw = None if observation.invalidate else observation.value
                if raw is not None:
                    if kind == "period":
                        if unit is not None or raw not in {c for r in REGIMES.values() for c in r.categories}:
                            raise ValueError("Invalid tariff state")
                    else:
                        raw = measure(raw, unit, kind)
                reading = Reading(observation.at, raw, observation.reset)
                if saved and observation.at <= saved[1]:
                    if kind == "energy" and not observation.invalidate:
                        self._review_late(db, scope, key, reading)
                    continue
                previous = None
                discontinuous = saved is not None and saved[0] != session and not continuous
                new_core = False
                if saved and (saved[0] == session or kind == "energy"):
                    prior = Decimal(saved[2]) if saved[2] is not None and kind != "period" else saved[2]
                    guard = None
                    rejected = ()
                    if kind == "energy":
                        if len(saved) != 8 or saved[5] != 3:
                            raise Stale("Unqualified collection checkpoint")
                        rejected = tuple(saved[7])
                        if saved[6]:
                            level, at, origin, reason = saved[6]
                            guard = Counter(Decimal(level), at, origin, reason)
                        if discontinuous:
                            prior = None
                            owner, tagged, _ = saved[0].partition(":")
                            new_core = bool(core_session is not None and (
                                owner != core_session if tagged else core_booting
                            ))
                    previous = Reading(saved[1], prior, saved[3], counter=guard, rejected_resets=rejected)
                try:
                    point, span, reason = advance(Source(s.role, s.source, s.source, kind, scope),
                                                  previous, reading, max_w_gap if kind == "power" else max_index_gap,
                                                  max_kw, new_session=new_core)
                except CounterCapacity:
                    # Preserve the last qualified frontier; only this
                    # counter is no longer admissible within the batch.
                    saved[4] = "marker_capacity"
                    self._set(db, key, saved)
                    self._review_counter(db, scope, "marker_capacity")
                    continue
                qualified = kind != "energy" or point.counter is not None and point.counter.at == point.at
                owner = saved[0] if new_core and not qualified else session
                checkpoint = [owner, point.at, str(point.value) if point.value is not None else None,
                              point.reset, reason]
                if kind == "energy":
                    c = point.counter
                    checkpoint.extend([3, [str(c.level), c.at, c.origin, c.broken] if c else None,
                                       point.rejected_resets])
                self._set(db, key, checkpoint)
                db.execute("INSERT OR REPLACE INTO detail VALUES (?,?,?,?)",
                           (reading.at, key, "raw", dump([str(reading.value), reading.reset, reason])))
                if span and span.admissible:
                    left, end = span.start, span.end
                    while left < end:
                        label = day_at(left, self.zone)
                        boundary = bounds(label, self.zone)[1]
                        stop = end if kind == "energy" and span.value else min(end, boundary)
                        amount = (Fraction(previous.value) * (stop-left) / HOUR if kind == "power"
                                  else Fraction(span.value))
                        pending[scope, label, s, stop > boundary].append(cell(
                            left, stop, amount, quality="estimated" if kind == "power" else "measured",
                            index=s.role == "energy"))
                        left = stop
            changes = []
            for (scope, label, s, bridge), cells in pending.items():
                p = Change(scope, label, s, tuple(cells), bridge)
                version = db.execute("SELECT version FROM packets WHERE (scope,day,bridge,series)=(?,?,?,?)",
                                     (*p.key, dump(s.key))).fetchone()
                revision = version[0] if version else 0
                valid = tuple(c for c in cells if not bridge or revision >= self._bridge_cut(db, scope, s, c))
                if valid:
                    changes.append(Change(scope, label, s, valid, bridge, revision))
            return self._apply(db, changes)

    def _review_late(self, db, scope, key, reading):
        """The HA adapter admits late evidence into its durable review."""

    def _review_counter(self, db, scope, reason):
        """The HA adapter exposes durable counter limitations to its readers."""

    def checkpoint(self, scope, series):
        with self._tx() as db:
            return self._get(db, self._point_key(scope, series))

    def close(self, at, *, era):
        """Record all dates now civil-closed, without synthesising any readings."""
        with self._tx(True) as db:
            self._authority(db, era)
            label = day_at(at, self.zone).isoformat()
            if label > self._get(db, "closed_before", ""):
                self._set(db, "closed_before", label)
                return True
            return False

    def boundary_needed(self, at, series):
        with self._tx() as db:
            catalog = self._catalog(db)
            if at == bounds(day_at(at, self.zone), self.zone)[0]:
                return True
            before, after = catalog.rate(at-1), catalog.rate(at)
            if series.role == "register":
                def key(rate):
                    c = rate.contract
                    return (c.regime, c.prices.get(series.category)) if c else None

                return key(before) != key(after)
            return before != after

    def set_contract(self, effective, revision, regime, payload, *, era):
        validated = Contract.parse(effective, revision, regime, payload)
        if regime == "tempo" and self.zone.key != "Europe/Paris":
            raise ValueError("Tempo requires Europe/Paris")
        with self._tx(True) as db:
            self._authority(db, era)
            rows = self._get(db, "contracts", {})
            history = rows.setdefault(str(effective), [])
            record = [validated.revision, validated.regime, payload]
            if history and revision <= history[-1][0]:
                if record == history[-1]:
                    return
                raise Stale("Obsolete catalogue revision")
            history.append(record)
            self._set(db, "contracts", rows)

    def set_color(self, day, color, *, era):
        with self._tx(True) as db:
            self._authority(db, era)
            colors = self._get(db, "colors", {})
            if color is None:
                colors.pop(day.isoformat(), None)
            else:
                colors[day.isoformat()] = color
            Catalog(self.zone, colors={day: color} if color is not None else {})
            self._set(db, "colors", colors)

    def _catalog(self, db):
        contracts = [Contract.parse(int(effective), *history[-1])
                     for effective, history in self._get(db, "contracts", {}).items()]
        colors = {date.fromisoformat(d): c for d, c in self._get(db, "colors", {}).items()}
        return Catalog(self.zone, contracts, colors)

    def live(self, scope, power, at, *, session, period=None, max_age=300*SECOND, prefer_observed=False):
        with self._tx() as db:
            def fresh(s):
                point = self._get(db, self._point_key(scope, s)) if s else None
                return point[2] if point and point[0] == session and 0 <= at-point[1] <= max_age else None

            watts = fresh(power)
            return self._catalog(db).live(at, Decimal(watts)*1000 if watts else None, fresh(period),
                                          prefer_observed=prefer_observed)

    def _catalog_stamp(self, db):
        return self._get(db, "contracts"), self._get(db, "colors")

    def _report(self, db, scope, day, tariffs, *, open_at=None, closed_before=None, published=None):
        key = (scope, day.isoformat(), 0)
        a, b = self._domain(key)
        revision, view, local, delta, _ = self._published(db, key, a) if published is None else published
        closed = key[1] < (self._get(db, "closed_before", "") if closed_before is None else closed_before)
        if open_at is not None:
            clipped = view.within(a, open_at)
            local = clipped if local is view else local.within(a, open_at)
            if clipped is not view:
                view, delta = clipped, None
        provisional = (not closed and open_at is not None and a < open_at <= b
                        and bool(view.support) and view.support == ((a, view.support[-1][1]),)
                        and view.support[-1][1] <= open_at)
        cost = value(view, tariffs, day=day, general=scope in ("grid", "site_load"), valued=scope != "site_load",
                     complete=closed and view.support == ((a, b),), provisional=provisional)
        local_cost = None
        if local.native:
            # The same immutable proof has the same valued energy. The local
            # comparison never has standing charges or a final period total.
            local_cost = (replace(cost, subscription=None, subscription_complete=False, total=None)
                          if local is view else value(local, tariffs, valued=scope != "site_load"))
        return Report(view, cost, revision, (a, b), closed, local, local_cost, delta)

    def read(self, scope, day, *, open_at=None):
        with self._tx() as db:
            return self._report(db, scope, day, Tariffs(self._catalog(db)), open_at=open_at)

    def prepared_read(self, scope, day):
        with self._tx() as db:
            generation = self._generation(scope)
            return Prepared(self._entry, self._get(db, "era", 0),
                            self._report(db, scope, day, Tariffs(self._catalog(db))), scope, generation)

    def _generation(self, scope):
        return self._entry

    def deliver(self, prepared, send):
        """Nonblocking handoff to the caller's queue, ordered against erase."""
        with self._tx(True) as db:
            if prepared.entry != self._entry or prepared.generation != self._generation(prepared.scope):
                raise Stale("Response for a different entry")
            self._authority(db, prepared.era)
            send(prepared.report)

    def window(self, scope, start, end):
        """Project the selected evidence on an exact UTC domain (e.g. 06–06)."""
        if start >= end:
            raise ValueError("Empty window")
        with self._tx() as db:
            civil, extra = self._window_views(db, scope, start, end)
            tariffs = Tariffs(self._catalog(db))
            return tuple((v, value(v, tariffs, valued=scope != "site_load")) for v in (*civil, *extra))

    def _window_views(self, db, scope, start, end):
        a, b = (day_at(t, self.zone).isoformat() for t in (start, end-1))
        rows = db.execute("SELECT day FROM days WHERE scope=? AND day BETWEEN ? AND ? AND bridge=0 ORDER BY day",
                          (scope, a, b))
        views, references = [], {}
        for label, in rows:
            left = self._domain((scope, label, 0))[0]
            _, chosen, _, _, _ = self._published(db, (scope, label, 0), left)
            references[label] = chosen.support, {g.series for g in chosen.native}
            if (projected := chosen.within(start, end)).native:
                views.append(projected)
        return views, tuple(self._crossings(db, scope, start, end, references))

    @staticmethod
    def _same_counting(left, right):
        if (left.role, left.category, left.meter) != (right.role, right.category, right.meter):
            return False
        if left.origin in LOCAL and right.origin in LOCAL:
            if (left.origin == "statistics") != (right.origin == "statistics"):
                return False
            return ((left.source, left.epoch) == (right.source, right.epoch)
                    or bool(left.meter and left.relay and left.relay == right.relay))
        # A gateway and a local epoch can only share the attested meter,
        # never the generic Local placeholder or two missing identities.
        return bool(left.meter and left.meter != "local")

    def _crossings(self, db, scope, start, end, references, *, registers=True, contained=True):
        """Check all touched days before projecting an indivisible bridge."""
        if start >= end:
            return
        a, b = (day_at(t, self.zone).isoformat() for t in (start, end-1))
        references = dict(references)
        first = (date.fromisoformat(a) - timedelta(days=2)).isoformat()
        last = (date.fromisoformat(b) + timedelta(days=2)).isoformat()
        candidates, touched = [], defaultdict(set)
        for label, in db.execute("SELECT day FROM days WHERE scope=? AND day BETWEEN ? AND ? AND bridge=1 ORDER BY day",
                                 (scope, first, last)):
            _, bridge, _, _, _ = self._published(db, (scope, label, 1), self._domain((scope, label, 1))[0])
            for g in bridge.native:
                if not registers and g.series.role == "register":
                    continue
                for c in g.cells:
                    labels = set()
                    for left, right in c.support:
                        first, last = day_at(left, self.zone), day_at(right-1, self.zone)
                        labels.update((first+timedelta(days=i)).isoformat() for i in range((last-first).days+1))
                    for day in labels - references.keys():
                        key = (scope, day, 0)
                        _, view, _, _, _ = self._published(db, key, self._domain(key)[0])
                        references[day] = view.support, {part.series for part in view.native}
                    if any(overlaps(c.support, used) or any(not self._same_counting(g.series, s) for s in series)
                           for used, series in (references[day] for day in labels)):
                        continue
                    ident = len(candidates)
                    candidates.append((bridge, g, c, labels))
                    for day in labels:
                        touched[day].add(ident)
        accepted = {}
        for i, (bridge, g, c, labels) in enumerate(candidates):
            if not (start <= c.start and c.end <= end if contained else overlaps(c.support, ((start, end),))):
                continue
            neighbors = set.union(*(touched[day] for day in labels))
            if any(j != i and (overlaps(c.support, candidates[j][2].support) or
                               not self._same_counting(g.series, candidates[j][1].series)) for j in neighbors):
                continue
            accepted.setdefault(bridge, {}).setdefault(g.series, []).append(c)
        for bridge, groups in accepted.items():
            native = tuple(Group(s, tuple(cells)) for s, cells in groups.items())
            yield bridge if native == bridge.native else View(native)

    def add_half_detail(self, at, key, amount, *, era):
        """Optional already-derived detail only; not a financial input."""
        with self._tx(True) as db:
            self._authority(db, era)
            if at % HALF or at < self._get(db, "cutoff", at):
                raise ValueError("Invalid graph detail")
            db.execute("INSERT OR REPLACE INTO detail VALUES (?,?,?,?)", (at, key, "half", str(Fraction(amount))))

    def purge(self, now, *, era, before_commit=None, limit=1024, raw_hours=72, half_days=90):
        """Drop bounded temporary batches; does not write days or read tariffs."""
        if not 0 < limit <= 4096:
            raise ValueError("Invalid purge bound")
        with self._tx(True, before_commit=before_commit) as db:
            self._authority(db, era)
            candidates_before = day_at(now-half_days*DAY, self.zone).isoformat()
            # A comparable corrective curve can still take over when a late
            # older withdrawal removes the journal. Keep only the admitted
            # current packet, not its versions or unbound temporary curves.
            packets = db.execute("SELECT scope,day,bridge,series,version FROM packets"
                                 " WHERE day<? AND payload IS NOT NULL AND series NOT LIKE '[\"statistics\",%'"
                                 " AND NOT (version>0 AND"
                                 " series LIKE '[\"curve\",%' AND"
                                 f" json_extract(payload,'$[0][0][{PACKED_AUTHORITY}]') IS NOT NULL)"
                                 " ORDER BY day LIMIT ?",
                                 (candidates_before, limit)).fetchall()
            for *key, version in packets:
                if version:
                    db.execute("UPDATE packets SET payload=NULL WHERE (scope,day,bridge,series)=(?,?,?,?)", key)
                else:
                    db.execute("DELETE FROM packets WHERE (scope,day,bridge,series)=(?,?,?,?)", key)
            n = len(packets)
            for kind, keep in (("raw", raw_hours*HOUR), ("half", half_days*DAY)):
                n += db.execute("DELETE FROM detail WHERE (at,series,kind) IN (SELECT at,series,kind "
                                "FROM detail WHERE at<? AND kind=? ORDER BY at LIMIT ?)",
                                (now-keep, kind, limit)).rowcount
            return n

    def simulate_erase(self, cutoff, *, era, factory=False, before_commit=None):
        with self._tx(True, before_commit=before_commit) as db:
            self._erase(db, cutoff, era, factory)

    def _erase(self, db, cutoff, era, factory):
        self._authority(db, era)
        db.execute("PRAGMA secure_delete=ON")
        for table in ("days", "packets", "detail", "jobs"):
            db.execute(f"DELETE FROM {table}")
        db.execute("DELETE FROM state WHERE key LIKE 'point:%' OR key LIKE 'cut:%' OR key LIKE 'binding:%'")
        if cutoff is not None:
            self._set(db, "cutoff", max(cutoff, self._get(db, "cutoff", cutoff)))
        self._set(db, "era", era+1)
        if factory:
            self._set(db, "factory", True)

    def factory_pending(self):
        with self._tx() as db:
            return self._get(db, "factory", False)
