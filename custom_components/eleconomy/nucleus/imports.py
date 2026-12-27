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
    if (stats.get("retained_first") or stats.get("withdrawn_days")) and row["reason"] not in (
        "identity_changed", "identity_limit", "unsupported_statistics",
    ):
        row["reason"] = "partial" if stats["partial_days"] or stats["missing_days"] else "imported"
    return row


class Imports:
    def __init__(self, store):
        self.store = store
        self.publication_changed = False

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

    def _publication(self, db, key, anchor, progress):
        if progress["parameters"].get("kind") == "recorder":
            # Retained history can be an independent estimated reference
            # even after a physical reference takes precedence for totals.
            return self.store._reference(db, key[0], self.store._stored(db, key, anchor), retained=True)
        return self.store._published(db, key, anchor)

    def _reference_stamp(self, db, scope):
        return (self.store._get(db, "cut:reference:" + scope),
                self.store._get(db, "cut:statistics-review:" + scope))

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

    def plan(self, request, units, *, era, today=None, reports=None, newest=False, _db=None, statistics_before=None):
        """Plan tuples are (civil date, scope, source id); today's units first."""
        def order(unit):
            day, scope, source = unit
            ordinal = day.toordinal()
            if statistics_before and day < statistics_before and day != today:
                # Short runs per scope share a prefix within one snapshot.
                # Keep linked lanes adjacent and rotate through all scopes.
                return (True, ordinal//8*8, scope, ordinal, source)
            return (day != today, -ordinal if newest else ordinal, scope, ordinal, source)

        rows = [[d.isoformat(), scope, source] for d, scope, source in sorted(set(units), key=order)]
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
                if outcome not in ("ok", "partial", "missing", "excluded", "duplicate", "redundant",
                                   "snapshot_timeout") or any(
                        (c.day.isoformat(), c.scope, c.series.source) != (day, scope, source) for c in proofs):
                    raise ValueError("Unexpected import unit")
                changes.extend(proofs)
            self.store._check(db, ticket, changes)
            changed = self.store._apply(db, changes)
            last_key = None
            for (day, scope, source), (proofs, outcome) in zip(plan[start:length], units):
                key = (scope, day, 0)
                if key != last_key:
                    anchor, end = self.store._domain(key)
                    _, chosen, local, _, _ = self._publication(db, key, anchor, p)
                    last_key = key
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
                if outcome == "snapshot_timeout":
                    stats.setdefault("snapshot_timeout_days", []).append(day)
                size = end-anchor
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
        self.publication_changed |= bool(changed)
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
            references = {scope: self._reference_stamp(db, scope) for scope in {s for _, s in pairs}}

            def assess(db, day, scope):
                key = (scope, day, 0)
                published = self._publication(db, key, self.store._domain(key)[0], p)
                report = self.store._report(db, scope, date.fromisoformat(day), tariffs, published=published)
                expected_units = pairs[day, scope]
                missing = reduced = 0
                source_grades = {}
                size = report.domain[1] - report.domain[0]
                for source, expected in expected_units:
                    present = self._support(source, report.view, report.local, report.domain[0])
                    source_grades[source] = 2 if present == ((0, size),) else int(bool(present))
                    if not present:
                        missing += 1
                    elif union((*expected, *present)) != present:
                        reduced += 1
                if missing == len(expected_units):
                    return report.revision, 0, False, False, missing, reduced, source_grades
                local = p["parameters"].get("kind") == "recorder" and report.local_cost is not None
                view, cost = (report.local, report.local_cost) if local else (report.view, report.cost)
                grade = 2 if not missing and view.support == (report.domain,) else 1
                has_cost = cost.justified is not None or cost.estimated is not None
                return report.revision, grade, has_cost, bool(cost.unpriced_kwh), missing, reduced, source_grades

            for day, scope in sorted(pairs):
                checked[day, scope] = assess(db, day, scope)
        with self.store._tx(True) as db:
            self.store._authority(db, era)
            _, again = self._load(db, request)
            if again != p or catalog_token != self.store._catalog_stamp(db):
                raise Stale("Import changed during verification")
            changed_scopes = {scope for scope, stamp in references.items()
                              if self._reference_stamp(db, scope) != stamp}
            changed = [(day, scope) for (day, scope), assessment in checked.items()
                       if scope in changed_scopes or
                       self.store._dependencies(db, (scope, day, 0)) != assessment[0]]
            # One normal collector can change every configured scope, with
            # two civil labels possible at midnight. Larger rewrites retry.
            if len(changed) > 2 * MAX_RECORDER_DAY_SCOPES:
                raise Stale("Large proof change during verification")
            for day, scope in changed:
                checked[day, scope] = assess(db, day, scope)
            available = unknown = lost = reduced = days_published = 0
            civil = {day: 0 for day, _, _ in plan}
            for (day, _scope), (_, grade, has_cost, unpriced, missing, shortened, _) in checked.items():
                days_published += bool(grade)
                available += has_cost
                unknown += unpriced
                lost += missing
                reduced += shortened
                civil[day] = max(civil[day], grade)
            self._final_source_reports(p, plan, checked)
            p.update(phase="final", status="partial" if p["issues"] or lost or reduced else "success",
                     days_with_cost=available, days_with_unpriced=unknown, days_published=days_published,
                     complete_days=sum(v == 2 for v in civil.values()), partial_days=sum(v == 1 for v in civil.values()),
                     missing_days=sum(not v for v in civil.values()), source_count=len({s for _, _, s in plan}),
                     still_published=p["published"]-lost, withdrawn_after_publication=lost,
                     support_reduced_after_publication=reduced, outcomes=[])
            self._save(db, request, p)

    @staticmethod
    def _final_source_reports(progress, plan, checked):
        stats = progress.get("report_by_source", {})
        for row in stats.values():
            row.update(complete_days=0, partial_days=0, missing_days=0, withdrawn_days=0)
            row.pop("retained_first", None)
            row.pop("retained_last", None)
        for (day, scope, source), original in zip(plan, progress["outcomes"]):
            assessment = checked.get((day, scope))
            grade = assessment[6].get(source, 0) if assessment else 0
            row = stats[source]
            row[("missing_days", "partial_days", "complete_days")[grade]] += 1
            if grade:
                row["retained_first"] = min(day, row.get("retained_first", day))
                row["retained_last"] = max(day, row.get("retained_last", day))
            elif original:
                row["withdrawn_days"] += 1

    def status(self, request):
        with self.store._tx() as db:
            row = db.execute("SELECT json_array_length(plan),json_remove(progress,'$.outcomes')"
                             " FROM jobs WHERE id=?", (request,)).fetchone()
            if row is None:
                raise Stale("Unknown import")
            total, raw = row
            p = json.loads(raw)
            percent = (100 if p["status"] in ("partial", "success") else
                       min(99, 100*p["cursor"]//total) if total else None)
            return p | {"total": total, "percent": percent}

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
