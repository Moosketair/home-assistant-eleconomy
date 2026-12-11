"""One durable progress contract for simulated imports, independent of price validity."""

from contextlib import nullcontext
from datetime import date
import json

from ..engine.model import MAX_RECORDER_DAY_SCOPES
from .proofs import union
from .store import Stale, dump
from .valuation import Tariffs

TERMINAL = ("success", "partial", "failed", "cancelled")
PHASES = ("verify", "recover", "validate", "publish", "costs", "final")


def recorder_report(details, stats):
    row = {**details, **stats}
    if stats.get("retained_first") and row["reason"] not in (
        "identity_changed", "identity_limit", "unsupported_statistics",
    ):
        row["reason"] = "partial" if stats["partial_days"] or stats["missing_days"] else "imported"
    return row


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

    def start(self, request, parameters, *, era, replaces=None, _db=None):
        """Idempotent handoff of the stable key and confirmed synthetic options."""
        with (self.store._tx(True) if _db is None else nullcontext(_db)) as db:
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

    def plan(self, request, units, *, era, today=None, reports=None, newest=False, _db=None):
        """Plan tuples are (civil date, scope, source id); today's units first."""
        rows = [[d.isoformat(), scope, source] for d, scope, source in
                sorted(set(units), key=lambda x: (x[0] != today, -x[0].toordinal() if newest else x[0].toordinal(),
                                                 x[1], x[2]))]
        with (self.store._tx(True) if _db is None else nullcontext(_db)) as db:
            self.store._authority(db, era)
            old, progress = self._load(db, request)
            if old == rows:
                return
            if old is not None or progress["status"] != "active":
                raise Stale("Import already planned or not active")
            progress["phase"] = "recover" if rows else "final"
            if reports is not None:
                progress["source_reports"] = reports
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

    def publish(self, request, start, units, ticket, *, before_commit=None, commit_guard=None, _db=None):
        """Commit outcomes, cursor and proofs together, never acknowledge before."""
        units = tuple(units)
        if not 0 < len(units) <= 64:
            raise ValueError("Invalid batch size")
        with (self.store._tx(True, before_commit=before_commit, commit_guard=commit_guard)
              if _db is None else nullcontext(_db)) as db:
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
                if outcome not in ("ok", "partial", "missing", "excluded", "duplicate", "redundant") or any(
                        (c.day.isoformat(), c.scope, c.series.source) != (day, scope, source) for c in proofs):
                    raise ValueError("Unexpected import unit")
                changes.extend(proofs)
            self.store._check(db, ticket, changes)
            self.store._apply(db, changes)
            for (day, scope, source), (proofs, outcome) in zip(plan[start:length], units):
                key = (scope, day, 0)
                anchor = self.store._domain(key)[0]
                _, chosen, local, _, _ = self.store._published(db, key, anchor)
                support = (() if p["parameters"].get("kind") == "file" and outcome in ("missing", "excluded")
                           else self._support(source, chosen, local, anchor))
                available = bool(support)
                p["published"] += int(available)
                p["issues"] += int(outcome not in ("ok", "duplicate", "redundant") or (
                    not available and outcome != "redundant"))
                outcomes = p.setdefault("outcome_counts", {})
                outcomes[outcome] = outcomes.get(outcome, 0) + 1
                p["outcomes"].append(support)
                stats = p.setdefault("report_by_source", {}).setdefault(
                    source, {"complete_days": 0, "partial_days": 0, "missing_days": 0})
                size = self.store._domain(key)[1]-anchor
                metric = ("complete_days" if support == ((0, size),) else "partial_days"
                          if available else "missing_days")
                stats[metric] += 1
                stats["first"] = min(stats.get("first", day), day)
                stats["last"] = max(stats.get("last", day), day)
                if available:
                    stats["retained_first"] = min(stats.get("retained_first", day), day)
                    stats["retained_last"] = max(stats.get("retained_last", day), day)
                    counts = "written_days" if proofs else "unchanged_days"
                    stats[counts] = stats.get(counts, 0) + 1
                if outcome == "ok" and metric == "partial_days":
                    p["issues"] += 1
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
            catalog_token = self.store._catalog_stamp(db)
            pairs = {}
            for (day, scope, source), support in zip(plan, p["outcomes"]):
                if support:
                    pairs.setdefault((day, scope), []).append((source, tuple(map(tuple, support))))
            checked = {}

            def assess(db, day, scope):
                report = self.store._report(db, scope, date.fromisoformat(day), tariffs)
                expected_units = pairs[day, scope]
                missing = reduced = 0
                for source, expected in expected_units:
                    present = self._support(source, report.view, report.local, report.domain[0])
                    if not present:
                        missing += 1
                    elif union((*expected, *present)) != present:
                        reduced += 1
                if missing == len(expected_units):
                    return report.revision, 0, False, False, missing, reduced
                local = p["parameters"].get("kind") == "recorder" and report.local_cost is not None
                view, cost = (report.local, report.local_cost) if local else (report.view, report.cost)
                grade = 2 if not missing and view.support == (report.domain,) else 1
                has_cost = cost.justified is not None or cost.estimated is not None
                return report.revision, grade, has_cost, bool(cost.unpriced_kwh), missing, reduced

            for day, scope in sorted(pairs):
                checked[day, scope] = assess(db, day, scope)
        with self.store._tx(True) as db:
            self.store._authority(db, era)
            _, again = self._load(db, request)
            if again != p or catalog_token != self.store._catalog_stamp(db):
                raise Stale("Import changed during verification")
            changed = [(day, scope) for (day, scope), assessment in checked.items()
                       if self.store._dependencies(db, (scope, day, 0)) != assessment[0]]
            # One normal collector can change every configured scope, with
            # two civil labels possible at midnight. Larger rewrites retry.
            if len(changed) > 2 * MAX_RECORDER_DAY_SCOPES:
                raise Stale("Large proof change during verification")
            for day, scope in changed:
                checked[day, scope] = assess(db, day, scope)
            available = unknown = lost = reduced = days_published = 0
            civil = {day: 0 for day, _, _ in plan}
            for (day, _scope), (_, grade, has_cost, unpriced, missing, shortened) in checked.items():
                days_published += bool(grade)
                available += has_cost
                unknown += unpriced
                lost += missing
                reduced += shortened
                civil[day] = max(civil[day], grade)
            p.update(phase="final", status="partial" if p["issues"] or lost or reduced else "success",
                     days_with_cost=available, days_with_unpriced=unknown, days_published=days_published,
                     complete_days=sum(v == 2 for v in civil.values()), partial_days=sum(v == 1 for v in civil.values()),
                     missing_days=sum(not v for v in civil.values()), source_count=len({s for _, _, s in plan}),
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

    def pending(self, request):
        with self.store._tx() as db:
            plan, p = self._load(db, request)
            return None if plan is None else plan[p["cursor"]:]

    def stop(self, request, status, *, era, _db=None):
        if status not in ("interrupted", "active", "failed", "cancelled"):
            raise ValueError("Invalid import state")
        with (self.store._tx(True) if _db is None else nullcontext(_db)) as db:
            self.store._authority(db, era)
            _, p = self._load(db, request)
            if p["status"] in TERMINAL or (status == "active" and p["status"] != "interrupted"):
                raise Stale("Invalid state transition")
            p["status"] = status
            self._save(db, request, p)
