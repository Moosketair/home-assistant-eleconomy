"""SQLite projection. One writer transaction per fetched batch, short snapshot reads."""

from contextlib import contextmanager
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import zlib

from .merge import checked, gaps, merge
from .tariff import Contract, ONE, active, bounds, civil, price_day


def encode(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def pack(data):
    return zlib.compress(encode(data).encode(), 4)


def unpack(blob):
    return json.loads(zlib.decompress(blob))


def get(db, key, default=None):
    row = db.execute("SELECT value FROM meta WHERE name=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def put(db, key, data):
    db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, encode(data)))


def dates(first, last):
    for i in range((last-first).days + 1):
        yield first + timedelta(days=i)


def history_start(today):
    return date(today.year - 1, 1, 1)


def contracts(config):
    return [Contract.parse(c) for c in config["contracts"]]


def blank():
    return dict(graph=[], overlaps=[], issues={}, devices={})


def cached(db, site, day):
    row = db.execute("SELECT detail,devices FROM days WHERE site=? AND day=?", (site, str(day))).fetchone()
    return dict(**unpack(row[0]), devices=unpack(row[1])) if row else blank()


def publish(db, site, day, detail, rates):
    raw = (p[:4] for p in detail["graph"])
    totals, detail["graph"] = price_day(day, raw, active(rates, day))
    totals["overlaps"] = len(detail["overlaps"])
    devices = detail.pop("devices")
    db.execute("INSERT OR REPLACE INTO days VALUES (?,?,?,?,?)",
               (site, str(day), pack(totals), pack(detail), pack(devices)))


def status(db):
    job = get(db, "local", {})
    remote = get(db, "remote", {})
    return dict(local=job, remote=remote, revision=get(db, "revision", 0))


def touch(db):
    put(db, "revision", get(db, "revision", 0)+1)


class Ledger:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=15)
        try:
            if not write:
                db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meta(name TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS days(
                    site TEXT, day TEXT, summary BLOB NOT NULL, detail BLOB NOT NULL,
                    devices BLOB NOT NULL, PRIMARY KEY(site,day)
                ) WITHOUT ROWID;
            """)
        db.close()

    def context(self):
        with self.connection() as db:
            return dict(config=get(db, "config"), **status(db))

    def configure(self, config, today):
        """Keep old meters isolated. Reprice existing rows without acquiring them."""
        rates = contracts(config)
        if not rates or [c.effective for c in rates] != sorted(set(c.effective for c in rates)):
            raise ValueError("contracts")
        with self.connection(True) as db:
            old = get(db, "config")
            site = config["site"]
            changed = not old or old["site"] != site
            if changed and get(db, "remote", {}).get("enabled"):
                raise ValueError("disconnect")
            if changed or old["contracts"] != config["contracts"]:
                existing = {civil(key) for key, in db.execute(
                    "SELECT day FROM days WHERE site=?", (site,))}
                for day in sorted(set(existing).union(dates(history_start(today), today))):
                    item = cached(db, site, day) if day in existing else blank()
                    publish(db, site, day, item, rates)
            put(db, "config", config)
            if changed:
                put(db, "remote", {})
            if changed or old["devices"] != config["devices"]:
                self._plan(db, today)
            touch(db)

    @staticmethod
    def _plan(db, today):
        put(db, "local", dict(anchor=str(today), done=0, total=(today-history_start(today)).days+1,
                              state="running", covered=0, partial=0, empty=0, energy=0))
        put(db, "generation", get(db, "generation", 0)+1)

    def restart(self, today):
        with self.connection(True) as db:
            if not get(db, "config"):
                raise ValueError("config")
            self._plan(db, today)
            touch(db)

    def next_local(self):
        with self.connection() as db:
            job = get(db, "local")
            if not job or job["done"] >= job["total"]:
                return None
            return (get(db, "generation"), job["done"],
                    civil(job["anchor"])-timedelta(days=job["done"]))

    def fault(self, channel, message):
        with self.connection(True) as db:
            job = get(db, channel, {})
            job["state"] = message
            put(db, channel, job)
            touch(db)

    def ingest(self, site, channel, batches, checkpoint=None, remote_after=None, binding=None, refreshed=None):
        """Atomically publish measurements, coverage, provenance and durable cursor."""
        if channel not in ("local", "enedis"):
            raise ValueError("channel")
        with self.connection(True) as db:
            config = get(db, "config")
            if config["site"] != site:
                raise ValueError("meter_changed")
            if binding and any(points for points, _, _ in batches.values()):
                key = "binding:" + site
                if get(db, key, binding) != binding:
                    raise ValueError("meter_mismatch")
                put(db, key, binding)
            job = get(db, "local")
            if checkpoint is not None and (checkpoint[:2] != (get(db, "generation"), job["done"])
                                           or list(batches) != [checkpoint[2]]
                                           or checkpoint[2] != civil(job["anchor"])-timedelta(days=job["done"])):
                raise ValueError("stale")
            rates = contracts(config)
            for day, (points, issues, devices) in batches.items():
                detail = cached(db, site, day)
                detail["graph"], detail["overlaps"] = merge(
                    day, detail["graph"], points, channel, detail["overlaps"])
                detail["issues"][channel] = issues
                if devices:
                    for key, (samples, _) in devices.items():
                        measured = checked(day, samples, "local")
                        seconds = sum(b-a for a, b, *_ in measured)
                        if seconds and seconds >= detail["devices"].get(key, [0, 0])[1]:
                            detail["devices"][key] = [sum(x[2] for x in measured), seconds]
                publish(db, site, day, detail, rates)
                if checkpoint is not None:
                    job["done"] += 1
                    left, right = bounds(day)
                    checked_rows = checked(day, points, channel)
                    coverage = sum(b-a for a, b, *_ in checked_rows)
                    job["covered" if coverage == right-left else "partial" if coverage else "empty"] += 1
                    job["energy"] += sum(value for _, _, value, _ in checked_rows)
                    job["state"] = "done" if job["done"] == job["total"] else "running"
                    put(db, "local", job)
            if remote_after is not None:
                put(db, "remote", remote_after)
            if refreshed:
                job["refreshed"] = str(refreshed)
                put(db, "local", job)
            touch(db)

    def remote_state(self, remote, binding=None):
        with self.connection(True) as db:
            config = get(db, "config")
            if not config:
                raise ValueError("config")
            if binding:
                key = "binding:" + config["site"]
                if get(db, key, binding) != binding:
                    raise ValueError("meter_mismatch")
            put(db, "remote", remote)
            touch(db)

    def report(self, first, last):
        if not 0 <= (last-first).days <= 365:
            raise ValueError("range")
        with self.connection() as db:
            config = get(db, "config")
            result = dict(config=config, **status(db))
            if config is None:
                return result
            site = config["site"]
            records = db.execute("SELECT day,summary,devices FROM days WHERE site=? AND day BETWEEN ? AND ? ORDER BY day",
                                 (site, str(first), str(last))).fetchall()
            detail = cached(db, site, first) if first == last else None
        by_day = {key: (unpack(summary), unpack(devices)) for key, summary, devices in records}
        # Only cached projections are read here. Neither a tariff nor Recorder is consulted.
        totals = dict(energy=0, priced=0, cost=0, seconds=0, local=0, enedis=0,
                      hp=0, hc=0, base=0, hp_cost=0, hc_cost=0, base_cost=0,
                      duration=0, subscription=0, unpriced=0, overlaps=0)
        rows, devices = [], {item["id"]: [0, 0] for item in config["devices"]}
        unknown = full = partial = empty = 0
        for day in dates(first, last):
            key = str(day)
            if key in by_day:
                summary, items = by_day[key]
            else:
                start, end = bounds(day)
                summary, items = dict(subscription=None, duration=end-start, seconds=0), {}
            for field in totals:
                totals[field] += summary.get(field) or 0
            unknown += summary["subscription"] is None
            seconds = summary["seconds"]
            full += seconds == summary["duration"]
            partial += 0 < seconds < summary["duration"]
            empty += not seconds
            for ident, (energy, duration) in items.items():
                if ident in devices:
                    devices[ident][0] += energy
                    devices[ident][1] += duration
            rows.append([key, summary.get("energy") if seconds else None, summary.get("cost") if
                         seconds > summary.get("unpriced", 0) else None, summary["subscription"],
                         seconds, summary["duration"], summary.get("unpriced", 0)])
        if detail is not None:
            detail["gaps"] = gaps(first, detail["graph"])
            detail.pop("devices", None)
        totals.update(unknown=unknown, full=full, partial=partial, empty=empty,
                      known=None if unknown == len(rows) and totals["unpriced"] == totals["seconds"]
                      else totals["cost"] + totals["subscription"])
        return dict(**result, totals=totals, days=rows, detail=detail, devices=devices)
