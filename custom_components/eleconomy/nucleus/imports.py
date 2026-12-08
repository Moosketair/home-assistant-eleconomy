"""One durable progress contract for simulated imports, independent of price validity."""

from datetime import date
import json

from .proofs import union
from .store import Stale, dump
from .valuation import Tariffs

TERMINAL = ("success", "partial", "failed", "cancelled")
PHASES = ("verify", "recover", "validate", "publish", "costs", "final")


class Imports:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def _load(db, request):
        row = db.execute("SELECT plan,progress FROM jobs WHERE id=?", (request,)).fetchone()
        if row is None:
            raise Stale("Unknown import")
        return (json.loads(row[0]) if row[0] is not None else None, json.loads(row[1]))

    @staticmethod
    def _save(db, request, progress):
        db.execute("UPDATE jobs SET progress=? WHERE id=?", (dump(progress), request))

    @staticmethod
    def _support(source, chosen, local, anchor):
        return union((a-anchor, b-anchor) for g in (*chosen.native, *chosen.alternative,
                                                    *local.native, *local.alternative)
                     if g.series.source == source for c in g.cells for a, b in c.support)

    def start(self, request, parameters, *, era, replaces=None):
        """Idempotent handoff of the stable key and confirmed synthetic options."""
        with self.store._tx(True) as db:
            self.store._authority(db, era)
            initial = {"phase": "verify", "status": "active", "cursor": 0, "issues": 0,
                       "published": 0, "outcomes": [], "parameters": parameters}
            existing = db.execute("SELECT progress FROM jobs WHERE id=?", (request,)).fetchone()
            if existing and json.loads(existing[0])["parameters"] != parameters:
                raise Stale("Different parameters for this request")
            if existing:
                return
            if replaces:
                _, old = self._load(db, replaces)
                if old["status"] not in TERMINAL:
                    old["status"] = "cancelled"
                    self._save(db, replaces, old)
            db.execute("INSERT INTO jobs VALUES (?,NULL,?)", (request, dump(initial)))

    def plan(self, request, units, *, era, today=None):
        """Plan tuples are (civil date, scope, source id); today's units first."""
        rows = [[d.isoformat(), scope, source] for d, scope, source in
                sorted(set(units), key=lambda x: (x[0] != today, *x))]
        with self.store._tx(True) as db:
            self.store._authority(db, era)
            old, progress = self._load(db, request)
            if old == rows:
                return
            if old is not None or progress["status"] != "active":
                raise Stale("Import already planned or not active")
            progress["phase"] = "recover" if rows else "final"
            db.execute("UPDATE jobs SET plan=?,progress=? WHERE id=?", (dump(rows), dump(progress), request))

    def phase(self, request, phase, *, era):
        if phase not in ("recover", "validate", "publish"):
            raise ValueError("Invalid preparation phase")
        with self.store._tx(True) as db:
            self.store._authority(db, era)
            plan, progress = self._load(db, request)
            if plan is None or progress["cursor"] >= len(plan) or progress["status"] != "active":
                raise Stale("No import unit to prepare")
            progress["phase"] = phase
            self._save(db, request, progress)

    def publish(self, request, start, units, ticket, *, before_commit=None):
        """Commit outcomes, cursor and proofs together, never acknowledge before."""
        units = tuple(units)
        if not 0 < len(units) <= 64:
            raise ValueError("Invalid batch size")
        with self.store._tx(True, before_commit=before_commit) as db:
            self.store._authority(db, ticket.era)
            plan, p = self._load(db, request)
            length = start + len(units)
            if not 0 <= start < length <= len(plan or ()):
                raise Stale("Invalid cursor")
            if ticket.entry != self.store._entry or p["status"] in ("failed", "cancelled"):
                raise Stale("Obsolete import authority")
            if length <= p["cursor"]:
                return False
            if p["status"] != "active" or start != p["cursor"]:
                raise Stale("Not current import work")
            changes = []
            for (day, scope, source), (proofs, outcome) in zip(plan[start:length], units):
                if outcome not in ("ok", "partial", "missing", "excluded") or any(
                        (c.day.isoformat(), c.scope, c.series.source) != (day, scope, source) for c in proofs):
                    raise ValueError("Unexpected import unit")
                changes.extend(proofs)
            self.store._check(db, ticket, changes)
            self.store._apply(db, changes)
            for (day, scope, source), (_, outcome) in zip(plan[start:length], units):
                key = (scope, day, 0)
                anchor = self.store._domain(key)[0]
                _, chosen, local, _, _ = self.store._published(db, key, anchor)
                support = self._support(source, chosen, local, anchor)
                available = bool(support)
                p["published"] += int(available)
                p["issues"] += int(outcome != "ok" or not available)
                p["outcomes"].append(support)
            p["cursor"] = length
            p["phase"] = "costs" if length == len(plan) else "recover"
            self._save(db, request, p)
            return True

    def verify(self, request, *, era):
        """Re-read public energy and costs before a terminal state is possible."""
        with self.store._tx() as db:
            self.store._authority(db, era)
            plan, p = self._load(db, request)
            if p["status"] in ("success", "partial"):
                return
            if plan is None or p["cursor"] != len(plan) or p["status"] != "active":
                raise Stale("Publication is not complete")
            tariffs = Tariffs(self.store._catalog(db))
            catalog_token = (self.store._get(db, "contracts"), self.store._get(db, "colors"))
            pairs = {}
            for (day, scope, source), support in zip(plan, p["outcomes"]):
                if support:
                    pairs.setdefault((day, scope), []).append((source, tuple(map(tuple, support))))
            available = unknown = lost = reduced = days_published = 0
            checked = {}
            for day, scope in sorted(pairs):
                report = self.store._report(db, scope, date.fromisoformat(day), tariffs)
                checked[scope, day, 0] = report.revision
                missing = 0
                for source, expected in pairs[day, scope]:
                    present = self._support(source, report.view, report.local, report.domain[0])
                    if not present:
                        missing += 1
                    elif union((*expected, *present)) != present:
                        reduced += 1
                lost += missing
                if missing == len(pairs[day, scope]):
                    continue
                days_published += 1
                available += report.cost.justified is not None or report.cost.estimated is not None
                unknown += bool(report.cost.unpriced_kwh)
        with self.store._tx(True) as db:
            self.store._authority(db, era)
            _, again = self._load(db, request)
            if (again != p or catalog_token != (self.store._get(db, "contracts"), self.store._get(db, "colors"))
                    or any(self.store._dependencies(db, key) != rev for key, rev in checked.items())):
                raise Stale("Import changed during verification")
            p.update(phase="final", status="partial" if p["issues"] or lost or reduced else "success",
                     days_with_cost=available, days_with_unpriced=unknown, days_published=days_published,
                     still_published=p["published"]-lost, withdrawn_after_publication=lost,
                     support_reduced_after_publication=reduced, outcomes=[])
            self._save(db, request, p)

    def status(self, request):
        with self.store._tx() as db:
            plan, p = self._load(db, request)
            total = len(plan) if plan is not None else None
            percent = (100 if p["status"] in ("partial", "success") else
                       min(99, 100*p["cursor"]//total) if total else None)
            return {k: v for k, v in p.items() if k != "outcomes"} | {"total": total, "percent": percent}

    def stop(self, request, status, *, era):
        if status not in ("interrupted", "active", "failed", "cancelled"):
            raise ValueError("Invalid import state")
        with self.store._tx(True) as db:
            self.store._authority(db, era)
            _, p = self._load(db, request)
            if p["status"] in TERMINAL or (status == "active" and p["status"] != "interrupted"):
                raise Stale("Invalid state transition")
            p["status"] = status
            self._save(db, request, p)
