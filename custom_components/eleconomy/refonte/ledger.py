"""SQLite projection. One writer transaction per fetched batch, short snapshot reads."""

from contextlib import contextmanager
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
import time
import zlib

from .enedis_schedule import HORIZON, coverage_window, recent_summary
from .merge import checked, gaps, merge
from .projection import (EMPTY_DEVICE, add_device, billing_cycle, complete, correct_device,
                         covered_through, device_day, difference, month_projection,
                         priced_window, projection_for_day, same_stage, year_card)
from .tariff import Contract, ONE, PARIS, active, bounds, civil, price_day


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


def daily_summaries(db, site, first, last):
    rows = db.execute("SELECT day,summary FROM days WHERE site=? AND day BETWEEN ? AND ?",
                      (site, str(first), str(last)))
    return {civil(key): unpack(data) for key, data in rows}


def official_window(db, site, today):
    return coverage_window(today, daily_summaries(db, site, today - HORIZON * ONE, today - ONE))


def day_spending_fields(summary):
    cost = summary["cost"] if summary["seconds"] > summary.get("unpriced", 0) else None
    return cost, summary["subscription"], complete(summary)


def stored_graph(db, site, day):
    row = db.execute("SELECT detail FROM days WHERE site=? AND day=?", (site, str(day))).fetchone()
    return unpack(row[0])["graph"] if row else ()


def blank():
    return dict(graph=[], overlaps=[], issues={}, devices={})


def cached(db, site, day):
    row = db.execute("SELECT detail,devices FROM days WHERE site=? AND day=?", (site, str(day))).fetchone()
    return dict(**unpack(row[0]), devices=unpack(row[1])) if row else blank()


def publish(db, site, day, detail, rates):
    # Keep one detailed series. A daily file value is a single scalar fallback
    # until Enedis curves cover the full civil day. Never invent hourly kWh.
    raw = [p[:4] for p in detail["graph"]]
    left, right = bounds(day)
    if "daily" in detail and sum(b-a for a, b, _, s in raw if s != "local") < right-left:
        value, source = detail["daily"]
        detail["graph"] = raw
        totals, _ = price_day(day, [(left, right, value, source)], active(rates, day))
        totals.update(sources=[source], overlaps=int(bool(raw)))
    else:
        totals, detail["graph"] = price_day(day, raw, active(rates, day))
        totals.update(sources=sorted({p[3] for p in raw}), overlaps=len(detail["overlaps"]))
    devices = detail.pop("devices")
    db.execute("INSERT OR REPLACE INTO days VALUES (?,?,?,?,?)",
               (site, str(day), pack(totals), pack(detail), pack(devices)))
    cost, fee, finished = day_spending_fields(totals)
    if cost is None and fee is None:
        db.execute("DELETE FROM day_spending WHERE site=? AND day=?", (site, str(day)))
    else:
        db.execute("INSERT OR REPLACE INTO day_spending VALUES (?,?,?,?,?)",
                   (site, str(day), cost, fee, finished))


def status(db, config):
    job = get(db, "local", {})
    remote = get(db, "remote", {})
    return dict(local=job, remote=remote, revision=get(db, "revision", 0),
                csv=get(db, "file:" + config["site"]) if config else None)


def touch(db):
    put(db, "revision", get(db, "revision", 0)+1)


class Ledger:
    def __init__(self, path, *, clock=time.time):
        self.path = Path(path)
        self.clock = clock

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
                CREATE TABLE IF NOT EXISTS day_spending(
                    site TEXT NOT NULL, day TEXT NOT NULL, cost INTEGER,
                    subscription INTEGER, complete INTEGER NOT NULL,
                    PRIMARY KEY(site,day)
                ) WITHOUT ROWID;
            """)
        db.close()
        # Refresh the cached projections without rewriting existing readings or settings.
        with self.connection(True) as db:
            if config := get(db, "config"):
                # Backfill both compared years from b4 summaries. The bounded rebuild
                # also reconciles writes made by an older version after rollback.
                site = config["site"]
                today = datetime.fromtimestamp(self.clock(), PARIS).date()
                summaries = daily_summaries(db, site, history_start(today), date(today.year, 12, 31))
                remote = get(db, "remote", {})
                if remote.get("enabled"):
                    remote["recent"] = recent_summary(today, coverage_window(today, summaries))
                    put(db, "remote", remote)
                db.execute("DELETE FROM day_spending WHERE site=?", (site,))
                for day, summary in summaries.items():
                    cost, fee, finished = day_spending_fields(summary)
                    if cost is not None or fee is not None:
                        db.execute("INSERT INTO day_spending VALUES (?,?,?,?,?)", (site, str(day), cost, fee, finished))
                self._project(db, config, contracts(config))

    def _project(self, db, config, rates, changed=None):
        now = int(self.clock()) // 300 * 300
        today = datetime.fromtimestamp(now, PARIS).date()
        start_day = config.get("cycle_day", 1)
        first, _ = billing_cycle(today, start_day)
        previous, _ = billing_cycle(first - ONE, start_day)
        year_first = date(today.year, 1, 1)
        current = get(db, "projection", {})
        year = current.get("overview", {}).get("year")
        refresh = changed is None or current.get("day") != str(today) or year is None
        cycle_changed = refresh or any(previous <= day <= today for day in changed)
        year_changed = refresh or any(
            year_first <= day <= today or
            (day.year == today.year - 1 and (day.month, day.day) < (today.month, today.day))
            for day in changed)
        if not (cycle_changed or year_changed):
            return False
        site = config["site"]
        if cycle_changed:
            summaries = daily_summaries(db, site, previous, today)
            graphs = {}

            def graph(day):
                if day not in graphs:
                    graphs[day] = stored_graph(db, site, day)
                return graphs[day]

            current = month_projection(today, rates, summaries, start_day=start_day, now=now, graph=graph)
        if year_changed:
            # One compact row per day. No usage series or compressed summary is needed here.
            rows = db.execute("SELECT day,cost,subscription,complete FROM day_spending "
                              "WHERE site=? AND day BETWEEN ? AND ?", (site, str(history_start(today)), str(today)))
            summary = {date.fromisoformat(day): (cost, fee, finished) for day, cost, fee, finished in rows}
            year = year_card(today, summary, today_incomplete=current["overview"]["day"]["incomplete"])
        current["overview"]["year"] = year
        current["spending_year"] = year["amount"]
        put(db, "projection", current)
        return True

    def projection(self):
        with self.connection() as db:
            current = get(db, "projection", {})
            config = get(db, "config", {})
        today = datetime.fromtimestamp(self.clock(), PARIS).date()
        return projection_for_day(current, today, config.get("cycle_day", 1))

    def period_comparison(self, period, anchor):
        """Calculate week/year comparison on explicit request, without Recorder."""
        now = int(self.clock()) // 300 * 300
        today = datetime.fromtimestamp(now, PARIS).date()
        if period == "Semaine":
            first = anchor - timedelta(days=anchor.weekday())
            last = first + timedelta(days=6)
            previous = first - timedelta(days=7)
        elif period == "Année":
            first, last = date(anchor.year, 1, 1), date(anchor.year, 12, 31)
            previous = date(anchor.year-1, 1, 1)
        else:
            raise ValueError("range")
        if anchor > today or previous < history_start(today):
            return None
        through = min(today, last)
        with self.connection() as db:
            config = get(db, "config")
            if not config:
                return None
            site = config["site"]
            summaries = daily_summaries(db, site, previous, through)

            def graph(day):
                return stored_graph(db, site, day)

            if last >= today:
                cutoff = covered_through(today, summaries.get(today), now)
                return (same_stage(first - ONE, first, previous, today, cutoff, summaries, graph)
                        if cutoff else None)
            this_cost = priced_window(first, last, summaries, graph)
            previous_cost = priced_window(previous, first - ONE, summaries, graph)
            return difference(this_cost, previous_cost, previous, first - ONE)

    def context(self):
        with self.connection() as db:
            config = get(db, "config")
            return dict(config=config, **status(db, config))

    def enedis_window(self, site, today):
        with self.connection() as db:
            return official_window(db, site, today)

    def check_binding(self, site, binding):
        with self.connection() as db:
            if binding and get(db, "binding:" + site, binding) != binding:
                raise ValueError("meter_mismatch")

    def med_validation_hold(self):
        with self.connection() as db:
            return get(db, "med_validation_hold", {})

    def set_med_validation_hold(self, until, reason):
        # A manual OAuth/ownership check must not change the active import.
        with self.connection(True) as db:
            put(db, "med_validation_hold", dict(until=until, reason=reason))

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
                old_rates = contracts(old) if not changed else [
                    Contract.parse(c) for c in get(db, "rates:" + site, [])]
                existing = {civil(key) for key, in db.execute(
                    "SELECT day FROM days WHERE site=?", (site,))}
                for day in sorted(set(existing).union(dates(history_start(today), today))):
                    item = cached(db, site, day) if day in existing else blank()
                    if item["devices"]:
                        previous, current = active(old_rates, day), active(rates, day)
                        item["devices"] = {k: correct_device(v, previous, current)
                                           for k, v in item["devices"].items()}
                    publish(db, site, day, item, rates)
                put(db, "rates:" + site, config["contracts"])
            put(db, "config", config)
            if changed:
                put(db, "remote", {})
            if changed or old["devices"] != config["devices"]:
                self._plan(db, today)
            self._project(db, config, rates)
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
            if channel == "remote":
                job["reason"] = message
            put(db, channel, job)
            touch(db)

    def ingest(self, site, channel, batches, checkpoint=None, remote_after=None, binding=None,
               refreshed=None, file_info=None):
        """Atomically publish measurements, coverage, provenance and durable cursor."""
        if channel not in ("local", "enedis", "csv", "xlsx"):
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
                if file_info and file_info["daily"]:
                    start, end = bounds(day)
                    if (len(points) != 1 or tuple(points[0][:2]) != (start, end)
                            or type(points[0][2]) is not int or not 0 <= points[0][2] <= 10**12):
                        raise ValueError("interval")
                    detail["daily"] = [points[0][2], "daily" if channel == "csv" else "xlsx_daily"]
                else:
                    detail["graph"], detail["overlaps"] = merge(
                        day, detail["graph"], points, channel, detail["overlaps"])
                if issues or channel in detail["issues"]:
                    detail["issues"][channel] = issues
                if devices:
                    rate = active(rates, day)
                    for key, (samples, _) in devices.items():
                        measured = checked(day, samples, "local")
                        seconds = sum(b-a for a, b, *_ in measured)
                        if seconds and seconds >= detail["devices"].get(key, [0, 0])[1]:
                            detail["devices"][key] = device_day(day, measured, rate)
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
            # A MED completion must see the merged summaries and commit the
            # next slot in the same transaction, including partial responses.
            settle = callable(remote_after)
            if settle:
                remote_after = remote_after(db)
            if remote_after is not None:
                put(db, "remote", remote_after)
            if file_info is not None:
                put(db, "file:" + site, file_info)
                remote = get(db, "remote", {})
                if remote.get("enabled"):
                    today = datetime.fromtimestamp(self.clock(), PARIS).date()
                    remote["recent"] = recent_summary(today, official_window(db, site, today))
                    put(db, "remote", remote)
            if channel == "local":
                job["last"] = int(self.clock())
                job["received"] = sorted(str(day) for day, (points, _, _) in batches.items() if points)
                put(db, "local", job)
            if refreshed:
                job["refreshed"] = str(refreshed)
                put(db, "local", job)
            projected = self._project(db, config, rates, batches)
            touch(db)
            return remote_after if settle else projected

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
        now = int(self.clock())
        today = datetime.fromtimestamp(now, PARIS).date()
        with self.connection() as db:
            config = get(db, "config")
            result = dict(config=config, **status(db, config))
            if config is None:
                return result
            site = config["site"]
            snapshot = projection_for_day(get(db, "projection", {}), today, config.get("cycle_day", 1))
            result.update(estimate=snapshot["estimate"], overview=snapshot["overview"],
                          spending_yesterday=snapshot.get("spending_yesterday"))
            records = db.execute("SELECT day,summary,devices FROM days WHERE site=? AND day BETWEEN ? AND ? ORDER BY day",
                                 (site, str(first), str(last))).fetchall()
            detail = cached(db, site, first) if first == last else None
        by_day = {key: (unpack(summary), unpack(devices)) for key, summary, devices in records}
        # Only cached projections are read here. Neither a tariff nor Recorder is consulted.
        totals = dict(energy=0, priced=0, cost=0, seconds=0, local=0, enedis=0,
                      hp=0, hc=0, base=0, hp_cost=0, hc_cost=0, base_cost=0,
                      duration=0, subscription=0, unpriced=0, overlaps=0, elapsed=0)
        rows, devices = [], {item["id"]: list(EMPTY_DEVICE) for item in config["devices"]}
        unknown = full = partial = empty = 0
        for day in dates(first, last):
            key = str(day)
            start, end = bounds(day)
            elapsed = max(0, min(end, now // 300 * 300) - start)
            if key in by_day:
                summary, items = by_day[key]
            else:
                summary, items = dict(subscription=None, duration=end-start, seconds=0), {}
            for field in totals:
                totals[field] += summary.get(field) or 0
            totals["elapsed"] += elapsed
            unknown += summary["subscription"] is None
            seconds = summary["seconds"]
            full += 0 < elapsed <= seconds
            partial += 0 < seconds < elapsed
            empty += elapsed > 0 and not seconds
            for ident, values in items.items():
                if ident in devices:
                    add_device(devices[ident], values)
            sources = summary.get("sources")
            if sources is None:
                # b1 recorded the two amounts, not a list of source labels.
                sources = ([s for s in ("local", "enedis") if summary.get(s)]
                           if detail is None else sorted({p[3] for p in detail["graph"]}))
            bands = {name: summary.get(name, 0) for name in
                     ("hp", "hc", "base", "hp_cost", "hc_cost", "base_cost")}
            bands.update(sources=sources, start=start, elapsed=elapsed)
            rows.append([key, summary.get("energy") if seconds else None, summary.get("cost") if
                         seconds > summary.get("unpriced", 0) else None, summary["subscription"],
                         seconds, summary["duration"], summary.get("unpriced", 0), bands])
        if detail is not None:
            if sources in (["daily"], ["xlsx_daily"]):
                # Display a single, unallocated daily amount. Don't expose a
                # discarded local curve as if it described the retained kWh.
                local = [p for p in detail["graph"] if p[3] == "local"]
                diff = (sum(x[2] for x in local) - summary["energy"]
                        if sum(x[1]-x[0] for x in local) == end-start else None)
                detail["overlaps"] = [[start, sources, diff]] if local else []
                detail["graph"] = [[start, end, summary["energy"], sources[0],
                                    None if summary["unpriced"] else "base", rows[0][2]]]
            detail.pop("daily", None)
            detail["gaps"] = gaps(first, detail["graph"])
            detail.pop("devices", None)
        totals.update(unknown=unknown, full=full, partial=partial, empty=empty,
                      known=None if unknown == len(rows) and totals["unpriced"] == totals["seconds"]
                      else totals["cost"] + totals["subscription"])
        return dict(**result, totals=totals, days=rows, detail=detail, devices=devices)
