"""Stateless, bounded offline file preview and atomic import."""

import base64
import csv
import hashlib
import hmac
import io
import json
import re
import secrets
from datetime import datetime
from decimal import Decimal

from .curves import Interval, WIRE_CLOCK, local_stamp, normalize, quantity
from .evidence import catalog_from
from .model import TEMPO_ZONE, day_at
from .remote_curves import digest, store_curves
from .remote_sync import RemoteLedger

MAX_BYTES = 6 * 1024 * 1024
MAX_ENCODED = (MAX_BYTES + 2) // 3 * 4
MAX_ROWS = 100_000
MAX_DAYS = 3660
METER = re.compile(r"[0-9]{14}")
DECIMAL = re.compile(r"[0-9]{1,10}(?:[.,][0-9]{1,9})?")
DAILY = ("Date", "Valeur (en kWh)")
CURVE = ("Début", "Fin", "Valeur (en kW)")
DOWNLOADER = ("debut", "fin", "kW")
DOWNLOADER_NAME = re.compile(r"historique_conso_([0-9]{14})_[0-9]{4}-[0-9]{2}-[0-9]{2}\.csv")
FR_DATE = re.compile(r"[0-9]{2}/[0-9]{2}/[0-9]{4}")
FR_CLOCK = re.compile(FR_DATE.pattern + r" [0-9]{2}:[0-9]{2}:[0-9]{2}(?:[+-][0-9]{2}:[0-9]{2})?")


def _number(text):
    if not DECIMAL.fullmatch(text):
        raise ValueError("Invalid CSV value")
    return quantity(text.replace(",", "."))


def _clock(text):
    if not FR_CLOCK.fullmatch(text):
        raise ValueError("Invalid CSV timestamp")
    clock = datetime.strptime(
        text, "%d/%m/%Y %H:%M:%S" + ("%z" if len(text) > 19 else ""),
    )
    return local_stamp(clock)


def _downloader_clock(text):
    if not WIRE_CLOCK.fullmatch(text):
        raise ValueError("Invalid Conso Downloader timestamp")
    return local_stamp(datetime.fromisoformat(text))


def _decode(encoded, today, name=None):
    if not 0 < len(encoded) <= MAX_ENCODED:
        raise ValueError("CSV size")
    content = base64.b64decode(encoded, validate=True)
    if not 0 < len(content) <= MAX_BYTES:
        raise ValueError("CSV size")
    try:
        text = content.decode("utf-8-sig")
        encoding = "UTF-8"
    except UnicodeDecodeError:
        text = content.decode("cp1252")
        encoding = "Windows-1252"
    if any((ord(c) < 32 and c not in "\r\n") or 127 <= ord(c) <= 159 for c in text):
        raise ValueError("Invalid CSV characters")
    first = text.partition("\n")[0]
    sep = ";" if ";" in first else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True)
    header = tuple(next(reader, ()))
    # Support the documented two-/three-column tables, with optional explicit
    # PRM only in the Eleconomy extension (never advertised as a native export).
    has_meter = bool(header) and header[-1] == "PRM"
    fmt = header[:-1] if has_meter else header
    if fmt not in (DAILY, CURVE, DOWNLOADER):
        raise ValueError("CSV format not recognized")
    meter = None
    if fmt == DOWNLOADER:
        # The producer's payload header is identical for production and
        # consumption. Require its original consumption filename and PRM.
        original = DOWNLOADER_NAME.fullmatch(name or "")
        if original is None or has_meter or sep != ";" or encoding != "UTF-8":
            raise ValueError("Expected the original consumption CSV")
        datetime.strptime(name[-14:-4], "%Y-%m-%d")
        meter = original[1]
    rows = {}
    intervals = []
    count = 0
    for row in reader:
        count += 1
        if count > MAX_ROWS or len(row) != len(header) or any(len(field) > 64 for field in row):
            raise ValueError("Invalid CSV row")
        if has_meter:
            if not METER.fullmatch(row[-1]) or meter is not None and row[-1] != meter:
                raise ValueError("CSV meter not unique")
            meter = row.pop()
        if fmt == DAILY:
            if not FR_DATE.fullmatch(row[0]):
                raise ValueError("Invalid CSV date")
            day = datetime.strptime(row[0], "%d/%m/%Y").date()
            val = _number(row[1])
            if day in rows and val != rows[day]:
                raise ValueError("Conflicting CSV days")
            rows[day] = val
        else:
            clock = _downloader_clock if fmt == DOWNLOADER else _clock
            start, end = clock(row[0]), clock(row[1])
            if fmt == DOWNLOADER and end-start != 30*60*1_000_000:
                raise ValueError("Conso Downloader expects physical half-hours")
            intervals.append(Interval.average_power(start, end, _number(row[2]), "kW", "unqualified"))
    if intervals:
        days = normalize(intervals)
        rows = {r.day: r for r in days}
        unique = sum(len(r.intervals) for r in days)
    else:
        unique = len(rows)
    if not rows or min(rows).year < 2000 or max(rows) >= today or (max(rows)-min(rows)).days >= MAX_DAYS:
        raise ValueError("Invalid CSV history range")
    return fmt, meter, rows, count-unique, hashlib.sha256(content).hexdigest(), encoding


def _plan(db, rows, kind):
    decisions = {}
    snapshot = []
    for day, sample in sorted(rows.items()):
        label = str(day)
        own = db.execute("SELECT kwh FROM file_days WHERE day=?", (label,)).fetchone()
        file_curve = db.execute("""SELECT digest,kwh,complete FROM curve_days
                                   WHERE day=? AND origin='file'""", (label,)).fetchone()
        # Do not silently add an alternate curve to a file daily total or
        # replace any existing file proof. Gateway readings always retain priority.
        val = sample if kind == "daily" else sample.kwh
        head = db.execute("SELECT generation FROM work WHERE day=?", (label,)).fetchone()
        local = db.execute("""SELECT 1 FROM profiles JOIN epochs ON epochs.id=profiles.epoch
            WHERE day=? AND grain='day' AND epochs.role IN ('energy','power')
              AND json_extract(source,'$.scope')='grid_import' LIMIT 1""", (label,)).fetchone()
        exists = bool(local or own or file_curve)
        if own or file_curve:
            same = (own and kind == "daily" and Decimal(own[0]) == val
                    or file_curve and kind == "curve" and file_curve[0] == digest(sample))
            decision = "duplicate" if same else "conflict"
        else:
            daily = db.execute("""SELECT kwh FROM revisions WHERE day=? AND scope='grid_import'
                AND (complete=1 OR withdrawn=1) ORDER BY revision DESC LIMIT 1""", (label,)).fetchone()
            curve = db.execute("""SELECT kwh,complete FROM curve_days WHERE day=?
                ORDER BY complete DESC, received DESC, origin, revision DESC LIMIT 1""", (label,)).fetchone()
            exists = exists or bool(daily or curve)
            if daily or curve:
                known = daily[0] if daily else curve[0] if curve[1] else None
                complete = kind == "daily" or sample.complete
                decision = "redundant" if complete and known is not None and Decimal(known) == val else "conflict"
            else:
                # Local series remain distinct, even if a separate attestation
                # allows a comparison. They are never re-labelled by an import.
                decision = "new"
        decisions[day] = decision
        snapshot.append((label, head, decision, exists, bool(local)))
    return decisions, snapshot


class FileImport:
    def __init__(self):
        self._key = secrets.token_bytes(32)

    def _plan(self, store, db, rows, kind, meter, correct):
        if correct:
            raise ValueError("Corrections require the nucleus")
        return _plan(db, rows, kind)

    def _commit(self, store, db, rows, kind, now, identity, accepted, token, bound, correct, decisions):
        if not accepted:
            return
        if kind == "daily":
            db.executemany("INSERT INTO file_days VALUES (?,?,?,?)", (
                (str(d), str(rows[d]), now, identity) for d in accepted
            ))
            changed = [str(d) for d in accepted]
        else:
            changed = store_curves(store, db, (rows[d] for d in accepted), "file", now,
                                   catalog_from(db, store.zone), file_identity=identity)
        store._dirty(db, changed)

    def run(self, store, encoded, meter, configured, now, owner, receipt=None, filename=None, correct=False):
        if store.zone != TEMPO_ZONE or not METER.fullmatch(meter) or configured not in (None, meter):
            raise ValueError("File meter or scope incompatible")
        fmt, declared, rows, duplicates, fingerprint, encoding = _decode(encoded, day_at(now, store.zone), filename)
        if declared is not None and declared != meter:
            raise ValueError("File meter differs")
        kind = "daily" if fmt == DAILY else "curve"
        # A filename can be renamed; it is not an identifier embedded in the
        # data. Keep SQLite v10's user-attested classification.
        identity = "file_prm_matches" if declared and fmt != DOWNLOADER else "user_attestation"
        resolution = [p.end-p.start for r in rows.values() for p in r.intervals] if kind == "curve" else []
        with store.transaction(write=receipt is not None) as db:
            salt = store._setting(db, "remote_salt")
            bound = store._setting(db, "remote_meter")
            if bound is not None and (not salt or RemoteLedger._digest(salt, meter) != bound):
                raise ValueError("History meter differs")
            decisions, snapshot = self._plan(store, db, rows, kind, meter, correct)
            # Compare exactly what was previewed, not just the aggregate counts.
            basis = json.dumps([fingerprint, identity, owner, meter, configured, bound, snapshot, correct,
                                store._reset_state(db).get("era", 0),
                                db.execute("SELECT count(*) FROM contract_revisions").fetchone()[0],
                                db.execute("SELECT count(*) FROM tempo_revisions").fetchone()[0]],
                               separators=(",", ":")).encode()
            token = hmac.digest(self._key, basis, "sha256").hex()
            accepted = [d for d, action in decisions.items() if action == "new"]
            def energy(day):
                return rows[day] if kind == "daily" else rows[day].kwh

            result = {
                "kind": kind, "first": min(rows).isoformat(), "last": max(rows).isoformat(),
                "format": "conso_downloader" if fmt == DOWNLOADER else "enedis_table",
                "days": len(rows), "gaps": (max(rows)-min(rows)).days+1-len(rows),
                "intervals": 0 if kind == "daily" else sum(len(day.intervals) for day in rows.values()),
                "partial_days": 0 if kind == "daily" else sum(not day.complete for day in rows.values()),
                "kwh": sum((energy(d) for d in rows), Decimal(0)),
                "new_kwh": sum((energy(d) for d in accepted), Decimal(0)),
                "new_intervals": sum(len(rows[d].intervals) for d in accepted) if kind == "curve" else 0,
                "encoding": encoding,
                "identity": identity,
                "resolution_min": min(resolution, default=None), "resolution_max": max(resolution, default=None),
                "existing": sum(r[3] for r in snapshot), "local_overlap": sum(r[4] for r in snapshot),
                "conflict_days": [str(d) for d, action in decisions.items() if action == "conflict"][:20],
                "duplicate_rows": duplicates,
                **{action: sum(a == action for a in decisions.values())
                   for action in ("new", "duplicate", "redundant", "conflict")},
            }
            if receipt is None:
                return {**result, "receipt": token}
            if not hmac.compare_digest(token, receipt):
                return {"stale": True}
            if accepted and bound is None:
                salt = salt or secrets.token_hex(32)
                store._set(db, "remote_salt", salt)
                bound = RemoteLedger._digest(salt, meter)
                store._set(db, "remote_meter", bound)
            self._commit(store, db, rows, kind, now, identity, accepted, token, bound, correct, decisions)
            return {**result, "imported": len(accepted)}
