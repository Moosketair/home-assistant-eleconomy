"""Lab only: python -B -m tests.benchmark_nucleus_n2 [--days 302|1096]."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import platform
import sqlite3
import tempfile
from threading import Event, Lock
from time import perf_counter

from custom_components.eleconomy.engine.model import HOUR, SECOND, Reading, bounds
from custom_components.eleconomy.nucleus.imports import Imports
from custom_components.eleconomy.nucleus.proofs import Series, cell
from custom_components.eleconomy.nucleus.store import Change, Store


class BenchStore(Store):
    trace = None
    read_rows = 0
    write_rows = 0
    vm_steps = 0

    @contextmanager
    def _connection(self):
        with super()._connection() as db:
            if self.trace is None:
                yield db
            else:
                db.set_trace_callback(self.trace.append)

                def row(_, values):
                    self.read_rows += 1
                    return values

                def step():
                    self.vm_steps += 1
                    return 0

                db.row_factory = row
                db.set_progress_handler(step, 1)
                try:
                    yield db
                finally:
                    self.write_rows += db.total_changes

    def profile(self, action):
        self.trace = []
        self.read_rows = self.write_rows = self.vm_steps = 0
        t = perf_counter()
        try:
            action()
            return {"statements": len(self.trace), "returned_rows": self.read_rows,
                    "changed_rows": self.write_rows, "vm_steps": self.vm_steps,
                    "instrumented_ms": round(1000*(perf_counter()-t), 3),
                    "sql_references_history": any("BETWEEN" in sql for sql in self.trace)}
        finally:
            self.trace = None


def quantiles(values):
    values = sorted(t * 1000 for t in values)
    return {f"p{p}_ms": round(values[min(len(values)-1, len(values)*p//100)], 3)
            for p in (50, 95, 99, 100)}


def bench(path, days, count):
    current = date(2026, 12, 1)
    labels = [current - timedelta(days=i) for i in range(days, 0, -1)]
    waits, locks = [], []
    gate = Lock()
    wal = path.with_name(path.name + "-wal")
    peak_wal = 0

    def timing(wait, held):
        nonlocal peak_wal
        with gate:
            waits.append(wait)
            locks.append(held)
            try:
                peak_wal = max(peak_wal, wal.stat().st_size)
            except FileNotFoundError:
                pass

    store = BenchStore(path, sample_timing=timing)
    today, _ = bounds(current, store.zone)
    store.set_contract(bounds(labels[0], store.zone)[0], 1, "hphc", {
        "supplier": "Fixture", "prices": {"hp": ".20", "hc": ".10"}, "monthly": "31", "hc": "22:00-06:00",
    }, era=0)
    store.close(today, era=0)
    scopes = ["grid" if i == 0 or days == 302 and i <= 2 else f"equipment:{i}" for i in range(count)]
    sources = [Series(f"series{i}", 1, "statistics", meter="lab", role="register" if days == 302 and i in (1, 2)
                      else "energy", category=("hp" if i == 1 else "hc") if days == 302 and i in (1, 2) else "",
                      calendar=not (days == 302 and i in (1, 2))) for i in range(count)]
    live = Series("series0", 1, meter="lab")
    report_latencies = []
    ready = Event()
    imported = Event()
    live_during = 0

    def acquire():
        nonlocal live_during
        ready.wait()
        for i in range(296):
            t = perf_counter()
            store.collect([("grid", live, Reading(today + i*30*SECOND, 100+Decimal(i)/1000), "kWh")],
                          era=0, session="bench")
            report_latencies.append(perf_counter()-t)
            live_during += not imported.is_set()

    def nominal(i):
        return store.profile(lambda: store.collect(
            [("equipment:canary", Series("canary", 1), Reading(today+i*HOUR, i), "kWh")],
            era=0, session="bench"))

    def footprint(db):
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        return {"sqlite_bytes": path.stat().st_size, "wal_after_checkpoint_bytes": wal.stat().st_size,
                "pages": db.execute("PRAGMA page_count").fetchone()[0],
                "day_rows": db.execute("SELECT COUNT(*) FROM days").fetchone()[0],
                "candidate_payload_rows": db.execute("SELECT COUNT(payload) FROM packets").fetchone()[0]}

    nominal(0)  # seed before testing nominal work at both depths
    nominal_before = nominal(1)
    samples = 0
    jobs = Imports(store)
    with store._connection() as keeper, ThreadPoolExecutor(max_workers=1) as pool:
        keeper.execute("SELECT COUNT(*) FROM days").fetchone()
        collector = pool.submit(acquire)
        start = perf_counter()
        try:
            for index, (scope, series) in enumerate(zip(scopes, sources)):
                request = str(index)
                jobs.start(request, {}, era=0)
                jobs.plan(request, [(day, scope, series.source) for day in labels], era=0)
                for offset in range(0, days, 7):
                    changes = []
                    for label in labels[offset:offset+7]:
                        a, b = bounds(label, store.zone)
                        rows = tuple(cell(t, t+HOUR,
                                          "0.25" if not series.category or
                                          (series.category == "hc") == ((t-a)//HOUR not in range(6, 22)) else "0",
                                          quality="statistical") for t in range(a, b, HOUR))
                        samples += len(rows)
                        changes.append(Change(scope, label, series, rows))
                    jobs.publish(request, offset, [((p,), "ok") for p in changes], store.ticket(changes))
                    ready.set()
            publication = perf_counter()-start
        finally:
            imported.set()
            ready.set()
        collector.result()
        assert store.read("grid", current).view.kwh == Decimal(".295")
        nominal_after = nominal(2)
        verify_start = perf_counter()
        for i in range(count):
            jobs.verify(str(i), era=0)
        verified = perf_counter()-verify_start
        initial = footprint(keeper)
        latencies = {}
        for width in (1, 7, 30, 365):
            start_day = current-timedelta(days=min(days, width))
            left = bounds(start_day, store.zone)[0]
            cold, warm = [], []
            for scope in ("grid", scopes[-1]):
                t = perf_counter()
                fresh = Store(path)
                assert fresh.window(scope, left, today)
                cold.append(perf_counter()-t)
                for _ in range(8):
                    t = perf_counter()
                    assert store.window(scope, left, today)
                    warm.append(perf_counter()-t)
            latencies[str(width)] = {"cold": quantiles(cold), "warm": quantiles(warm)}
        after = {}
        for elapsed in (3, 91):
            start = perf_counter()
            removed = 0
            while n := store.purge(today+elapsed*24*HOUR, era=0):
                removed += n
            after[str(elapsed)] = footprint(keeper) | {"removed_rows": removed,
                                                       "purge_s": round(perf_counter()-start, 4)}
        a = bounds(labels[0], store.zone)[0]
        before = store.read("grid", labels[0])
        target = Change("grid", labels[0], live, (cell(a, a+HOUR, "0.5"),))
        store.apply((target,), store.ticket((target,)))
        after_old_merge = store.read("grid", labels[0])
        assert after_old_merge.view.kwh - before.view.kwh == cell(a, a+HOUR, "0.25").kwh
        power = Series("watts", 1, role="power")
        store.collect([("equipment:watts", power, Reading(today, 900), "W")], era=0, session="bench")
        work = {"W": store.profile(lambda: store.collect(
            [("equipment:watts", power, Reading(today+60*SECOND, 900), "W")], era=0, session="bench"))}
        work["close"] = store.profile(lambda: store.close(today+26*HOUR, era=0))
        corrected = Change(scopes[-1], labels[0], sources[-1],
                           (cell(a, a+HOUR, "0.5", quality="statistical"),),
                           version=1, correction=(a, a+HOUR))
        ticket = store.ticket((corrected,))
        work["correction"] = store.profile(lambda: store.apply((corrected,), ticket))
        jobs.start("trace", {}, era=0)
        planned = [(d, "equipment:trace", "trace") for d in labels[:7]]
        jobs.plan("trace", planned, era=0)
        proof = Series("trace", 1, "statistics")
        changes = [Change(s, d, proof, (cell(bounds(d, store.zone)[0], bounds(d, store.zone)[1],
                                             1, quality="statistical"),)) for d, s, _ in planned]
        ticket = store.ticket(changes)
        work["import_7"] = store.profile(lambda: jobs.publish("trace", 0, [((p,), "ok") for p in changes], ticket))
        search = keeper.execute("EXPLAIN QUERY PLAN SELECT payload FROM days "
                                "WHERE (scope,day,bridge)=(?,?,?)", ("grid", labels[0].isoformat(), 0)).fetchone()[-1]
    assert nominal_before["statements"] == nominal_after["statements"]
    return {
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "days": days, "sources": count, "native_hours": samples, "batches_per_source": (days+6)//7,
        "publication_s": round(publication, 3), "verification_s": round(verified, 3),
        "source_days_per_s": round(days*count/publication, 1), "live_cycles_during_publication": live_during,
        "live": quantiles(report_latencies), "write_wait": quantiles(waits), "write_held_including_commit": quantiles(locks),
        "nominal_before": nominal_before, "nominal_after": nominal_after, "window_reads": latencies,
        "sqlite_before_purge": initial, "sqlite_after_purge": after, "peak_sampled_wal_bytes": peak_wal,
        "operation_counts": work, "day_access_plan": search,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, choices=(302, 1096))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="eleconomy-n2-", dir="/tmp/opencode") as tmp:
        for days, sources in ((302, 22), (1096, 33)):
            if args.days in (None, days):
                print(json.dumps(bench(Path(tmp) / f"{days}.sqlite", days, sources), sort_keys=True), flush=True)
