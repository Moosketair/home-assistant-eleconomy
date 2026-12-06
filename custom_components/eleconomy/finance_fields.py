"""HA-native tariff fields and lossless conversion to the existing contracts."""

from dataclasses import dataclass
from datetime import date
import json
import re

from homeassistant.helpers import selector

from .engine.evidence import catalog_from
from .engine.tariffs import Contract, ONE_DAY, date_value, windows

_MONEY = re.compile(r"(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)", re.ASCII)
_TIME = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])(?::00)?", re.ASCII)


def annual_last_day(value):
    start = date_value(value)
    year = start.year + 1
    try:
        anniversary = start.replace(year=year)
    except ValueError:
        if (start.month, start.day) != (2, 29):
            raise
        anniversary = date(year, 3, 1)
    return (anniversary - ONE_DAY).isoformat()


def money(raw):
    if not isinstance(raw, str) or len(raw) > 64:
        raise ValueError("Invalid amount")
    raw = raw.strip()
    if not _MONEY.fullmatch(raw):
        raise ValueError("Invalid amount")
    return raw.replace(",", ".")


def object_selector(key, fields, *, multiple=False, label=None, required=(), description=None):
    schema = {name: {"selector": field} for name, field in fields.items()}
    for name in (*required, *((label,) if label else ())):
        schema[name]["required"] = True
    if "include" in schema:
        schema["include"]["default"] = True
    return selector.ObjectSelector({
        "fields": schema, "multiple": multiple, "translation_key": key,
        **({"label_field": label} if label else {}),
        **({"description_field": description} if description else {}),
    })


def hour_selector():
    time = selector.TimeSelector()
    return object_selector("hc_windows", {"start": time, "end": time},
                           multiple=True, label="start", required=("end",), description="end")


def season_selector():
    return object_selector("seasons", {"day": selector.DateSelector(), "hours": hour_selector()},
                           multiple=True, label="day", required=("hours",))


def hour_string(rows):
    if not isinstance(rows, list) or len(rows) > 13:
        raise ValueError("Invalid off-peak windows")

    def clock(value):
        match = _TIME.fullmatch(value) if isinstance(value, str) else None
        if match is None:
            raise ValueError("Off-peak hours must use whole minutes")
        return ":".join(match.groups())

    if any(not isinstance(row, dict) or set(row) != {"start", "end"} for row in rows):
        raise ValueError("Invalid off-peak window")
    joined = ",".join(f"{clock(row['start'])}-{clock(row['end'])}" for row in rows)
    windows(joined)  # Existing overlap, midnight, and full-day rules.
    return joined


def month_day(raw):
    day = date.fromisoformat(raw)
    if day.isoformat() != raw:
        raise ValueError("Invalid recurring date")
    return date(2001, day.month, day.day).isoformat()[5:]


def transition_minute(raw):
    match = _TIME.fullmatch(raw) if isinstance(raw, str) else None
    if match is None:
        raise ValueError("Invalid transition time")
    hour, minute = map(int, match.groups())
    return hour*60 + minute


def seasonal_rows(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 12:
        raise ValueError("Invalid seasons")
    schedule = {}
    for row in rows:
        label = month_day(row["day"])
        hours = hour_string(row["hours"])
        if label in schedule or not hours:
            raise ValueError("Duplicate or empty season")
        schedule[label] = hours
    return schedule


def hour_rows(raw):
    """Keep the saved ordering and grouping, including overnight ranges."""
    windows(raw)
    if not raw:
        return []
    return [{"start": f"{start}:00", "end": f"{end}:00"}
            for start, end in (item.strip().split("-") for item in raw.split(","))]


@dataclass(frozen=True)
class SavedCalendar:
    contract: Contract
    daily: str | None
    seasonal: dict[str, str]
    requested_end: int | None

    def fields(self):
        fields = {
            "hc": hour_rows(self.daily),
            "seasons": [{"day": f"2001-{start}", "hours": hour_rows(hours)}
                        for start, hours in sorted(self.seasonal.items())],
        }
        if (value := self.contract.season_transition) is not None:
            fields["season_transition"] = f"{value//60:02d}:{value%60:02d}:00"
        return fields

    def preserve_unchanged(self, form):
        """Do not publish a new payload solely to reformat an existing range."""
        if windows(form.get("hc")) == self.contract.hc:
            form["hc"] = self.daily
        edited = json.loads(form.get("seasons") or "{}")
        for day in edited.keys() & self.seasonal.keys():
            if windows(edited[day]) == windows(self.seasonal[day]):
                edited[day] = self.seasonal[day]
        form["seasons"] = json.dumps(edited)
        if edited and edited == self.seasonal and "season_transition" not in form:
            form["season_uncertain"] = self.contract.season_uncertain
            if self.contract.season_transition is not None:
                form["season_transition"] = self.contract.season_transition


def contract_at(store, at):
    """Read the exact revision being corrected, regardless of its previous regime."""
    with store.transaction(write=False) as db:
        catalog = catalog_from(db, store.zone)
        contract = catalog.contract(at)
        if contract is None or contract.effective != at:
            return None
        kind, requested_end, raw = db.execute(
            """SELECT kind,requested_end,payload FROM contract_revisions
               WHERE effective=? AND contract_id=? AND revision=?""",
            (at, contract.contract_id, contract.revision),
        ).fetchone()
        if kind == "price":
            # A linked price inherits the technical calendar. Its requested
            # end is already preserved by Finance on correction.
            requested_end = None
            if contract.regime == "hphc":
                terms = catalog.technical_terms(at)
                raw, = db.execute(
                    """SELECT payload FROM contract_revisions
                       WHERE effective=? AND contract_id=? AND revision=?""",
                    (terms.effective, terms.contract_id, terms.revision),
                ).fetchone()
    payload = json.loads(raw)
    return SavedCalendar(contract, payload.get("hc"), payload.get("seasons", {}), requested_end)
