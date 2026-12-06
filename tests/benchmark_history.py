"""Reproduce the SQLite side of a three-year import, using synthetic hourly intervals.

Run: python tests/benchmark_history.py /absolute/path/to/new-directory
Recorder query/runtime/network costs are deliberately not included.
"""

from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.eleconomy.engine.model import HOUR, TEMPO_ZONE, Source, Span, bounds
from custom_components.eleconomy.engine.store import Store


def main(path):
    path.mkdir()
    store = Store(path / "measured.sqlite", TEMPO_ZONE.key)
    store.initialize()
    start = date(2023, 1, 1)
    days, n = 1096, 33
    labels = [start + timedelta(days=index) for index in range(days)]
    now = bounds(labels[-1], TEMPO_ZONE)[1]
    store.seed_retention(now)
    sources = []
    for index in range(n):
        role = f"equipment:{index}" if index else "energy"
        sources.append(Source(role, f"sensor.meter_{index}", f"meter_{index}",
                              "energy", role if index else "grid_import", "base", "total_increasing"))
    epochs = store.configure(sources, now, now)
    since = bounds(start, TEMPO_ZONE)[0]
    job = {"id": "benchmark", "cursors": {}, "done": 0}
    largest = 0
    clock = perf_counter()
    samples = 0
    for role, epoch in epochs.items():
        for offset in range(0, days, 7):
            batch = {}
            for label in labels[offset:offset+7]:
                a, b = bounds(label, TEMPO_ZONE)
                batch[label] = tuple(Span(at, at+HOUR, Decimal(".5"), "recorder_unverified")
                                     for at in range(a, b, HOUR))
            samples += sum(map(len, batch.values()))
            job["cursors"][role] = (labels[min(days, offset+7)-1] + timedelta(days=1)).isoformat()
            job["done"] += len(batch)
            t = perf_counter()
            store.import_history_batch(epoch, batch, False, since, job)
            largest = max(largest, perf_counter() - t)
    imported = perf_counter() - clock
    clock = perf_counter()
    while store.pending(100):
        store.maintain(now)
    recalc = perf_counter() - clock
    with store.transaction(write=False) as db:
        rows = db.execute("SELECT COUNT(*) FROM profiles WHERE grain='day'").fetchone()[0]
        assert rows == days*n and not db.execute("SELECT 1 FROM profiles WHERE grain='half'").fetchone()
    print(json.dumps({"days": days, "sources": n, "hourly_intervals": samples, "daily_profiles": rows,
                      "import_s": round(imported, 3), "recalculation_s": round(recalc, 3),
                      "slowest_commit_ms": round(largest*1000), "sqlite_bytes": store.path.stat().st_size}))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
