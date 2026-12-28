"""Short-lived preview for one administrator. Nothing is written before confirmation."""

from base64 import b64decode
from binascii import Error as Base64Error
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
import secrets

from .csv_enedis import MAX_CSV_BYTES, parse_csv
from .ledger import history_start
from .tariff import ONE, PARIS
from .xlsx_enedis import xlsx_to_csv

MAX_BODY = 4 * ((MAX_CSV_BYTES + 2) // 3) + 256


class FileProblem(Exception):
    """User-facing file error without a filename, PRM or input row."""


def ranges(days):
    result = []
    previous = None
    for date in sorted(days):
        if previous is not None and date == previous + ONE:
            result[-1][1] = str(date)
        else:
            result.append([str(date), str(date)])
        previous = date
    return result


@dataclass(repr=False)
class Preview:
    site: str
    user_id: str | None
    summary: dict
    batches: dict
    binding: str | None
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))

    def public(self):
        return dict(preview=self.token, identified=bool(self.binding), **self.summary)


def prepare(data, site, user_id, now):
    encoded = data.get("content")
    if not isinstance(encoded, str) or not 0 < len(encoded) < MAX_BODY:
        raise FileProblem("Choisissez un fichier non vide de 8 Mio maximum.")
    try:
        payload = b64decode(encoded, validate=True)
    except (ValueError, Base64Error):
        raise FileProblem("Lecture impossible. Sélectionnez à nouveau l’export Enedis.") from None
    if len(payload) > MAX_CSV_BYTES:
        raise FileProblem("Le fichier dépasse 8 Mio.")
    kind = "xlsx" if payload.startswith(b"PK\x03\x04") else "csv"
    today = datetime.fromtimestamp(now, PARIS).date()
    try:
        table = xlsx_to_csv(payload) if kind == "xlsx" else payload
        parsed = parse_csv(table, first=history_start(today), last=today, now=now)
    except ValueError as exc:
        # The two readers expose only constant validation messages.
        raise FileProblem(str(exc)) from None
    binding = sha256(parsed.prm.encode("ascii")).hexdigest() if parsed.prm else None
    summary = dict(parsed.summary, format=kind, days=len(parsed.days), ranges=ranges(parsed.days))
    return Preview(site, user_id, summary, {day: (values, {}, {}) for day, values in parsed.days.items()}, binding)
