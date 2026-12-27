"""Catalogue edits and shared summaries of values computed at read time."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from fractions import Fraction
import json
from typing import NamedTuple

from .evidence import catalog_from
from .model import day_at
from .tariffs import COLORS, ONE_DAY, Contract, date_value


def dump(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, default=str)


def rounded(value):
    """Centime, ties away from zero, with exact rational arithmetic."""
    if value is None:
        return None
    scaled = abs(Fraction(value)) * 100
    cents, remainder = divmod(scaled.numerator, scaled.denominator)
    if 2 * remainder >= scaled.denominator:
        cents += 1
    if value < 0:
        cents = -cents
    return format(Decimal(cents).scaleb(-2), ".2f")


def days(start, end):
    return (start + ONE_DAY * index for index in range((end - start).days))


class TariffRevision(NamedTuple):
    revision: int
    contract_id: int
    contract_start: int
    kind: str
    action: str | None
    regime: str
    requested_end: int | None
    ceiling: int | None
    payload: str


_REVISION_COLUMNS = "revision,contract_id,contract_start,kind,action,regime,requested_end,ceiling,payload"


def _latest_tariff(db, at, contract_id=None):
    where, params = ("effective=?", (at,)) if contract_id is None else (
        "effective=? AND contract_id=?", (at, contract_id))
    row = db.execute(f"""SELECT {_REVISION_COLUMNS} FROM contract_revisions
        WHERE {where} ORDER BY revision DESC LIMIT 1""", params).fetchone()
    return TariffRevision(*row) if row else None


def _resolved_at(catalog, at):
    contract = catalog.contract(at)
    return contract if contract is not None and contract.effective == at else None


def _insert_tariff(db, at, row):
    db.execute(f"""INSERT INTO contract_revisions (effective,{_REVISION_COLUMNS})
        VALUES (?,?,?,?,?,?,?,?,?,?)""", (at, *row))


def _new_contract(db, at):
    return db.execute("INSERT INTO contracts (started_at) VALUES (?)", (at,)).lastrowid


def _terms(contract):
    return contract.supplier, contract.offer, contract.regime


def _parse_revision(at, row):
    return Contract.parse(at, row.revision, row.regime, {**json.loads(row.payload), "end": row.requested_end})


def _without_schedule(payload):
    return {key: value for key, value in payload.items()
            if key not in ("hc", "seasons", "season_transition", "season_uncertain")}


def evidence_sums(rows):
    sums = {}
    for key in ("kwh", "priced_kwh", "unpriced_kwh", "unallocated_kwh", "energy", "subscription",
                "justified_energy", "estimated_energy", "estimated_kwh", "energy_minimum"):
        known = [row[key] for row in rows if row.get(key) is not None]
        sums[key] = sum(known) if known else None
    for key in ("categories_kwh", "category_cost"):
        acc = defaultdict(int)
        for r in rows:
            for cat, val in r[key].items():
                acc[cat] += val
        sums[key] = dict(acc)
    return sums


def known_spending(energy, subscription):
    """Known subtotal only. Neither its presence nor its sign proves completeness."""
    known = [amount for amount in (energy, subscription) if amount is not None]
    return sum(known) if known else None


def _combined_status(states, amount):
    """Combine the quality of every required contribution, including zeros."""
    states = set(states)
    if amount is None:
        return "unavailable"
    if not states or states - {"complete", "estimated", "provisional"}:
        return "partial"
    if "estimated" in states:
        return "estimated"
    return "provisional" if "provisional" in states else "complete"


def summarize(rows):
    sums = evidence_sums(rows)
    sums["total"] = known_spending(sums["energy"], sums["subscription"])
    sums["status"] = _combined_status((r["status"] for r in rows), sums["total"])
    sums["complete_days"] = sum(r["status"] == "complete" for r in rows)
    sums["expected_days"] = len(rows)
    sums["energy_complete_days"] = sum(r["energy_status"] == "complete" for r in rows)
    sums["subscription_complete_days"] = sum(r["subscription_complete"] for r in rows)
    sums["pending_days"] = sum(r["pending"] for r in rows)
    sums["tariff_conflict_days"] = sum(r["tariff_conflict"] is not None for r in rows)
    sums["origins"] = sorted({r["origin"] for r in rows if r.get("origin") and r["kwh"] is not None})
    sums["qualities"] = sorted({r["quality"] for r in rows if r.get("quality") and r["kwh"] is not None})
    return sums


def combine_periods(members):
    """Reduce disjoint branch summaries on the same calendar support."""
    if len(members) == 1:
        return members[0].copy()
    sums = evidence_sums(members)
    sums["total"] = known_spending(sums["energy"], sums["subscription"])
    days = members[0]["expected_days"]
    sums["expected_days"] = days
    for field in ("complete_days", "energy_complete_days", "subscription_complete_days"):
        # Without requiring a day-by-day assignment, only the intersection
        # guaranteed by these coverages can be reported.
        sums[field] = max(0, days - sum(days - m[field] for m in members))
    for field in ("pending_days", "tariff_conflict_days"):
        sums[field] = min(days, sum(m[field] for m in members))
    for field in ("origins", "qualities"):
        sums[field] = sorted({item for member in members for item in member[field]})
    for field, amount in (("status", "total"), ("kwh_status", "kwh")):
        sums[field] = _combined_status((m.get(field, "partial") for m in members), sums[amount])
    maxima = [member["energy_maximum"] for member in members]
    sums["energy_maximum"] = sum(maxima) if None not in maxima else None
    for field in ("trans_civil", "boundary_bridges"):
        if parts := [part for member in members for part in member.get(field, ())]:
            sums[field] = parts
    return sums


def observed_summary(closed, current):
    """Combine exact closed aggregates and one open day, never a forecast."""
    data = {**closed, "open": True, "through": current["through"],
            "closed_total": closed["total"], "includes_today": current["total"] is not None,
            "status": "partial", "total": None,
            "origin": current["origin"], "quality": current["quality"],
            "coverage_us": current["coverage_us"], "day_us": current["day_us"],
             "direct_coverage_us": current["direct_coverage_us"],
             "power_coverage_us": current["power_coverage_us"],
            "statistical_coverage_us": current["statistical_coverage_us"]}
    for plural, key in (("origins", "origin"), ("qualities", "quality")):
        data[plural] = sorted(set(closed[plural]) | ({current[key]} if current[key] else set()))
    data.update(evidence_sums((closed, current)))
    data["estimated"] = (data["estimated_energy"] is not None or
                         any(q.startswith("estimated") or q in ("mixed", "recorder_unverified")
                             for q in data["qualities"]))
    data["total"] = known_spending(data["energy"], data["subscription"])
    data["subscription_complete"] = (closed["expected_days"] == closed["subscription_complete_days"]
                                     and current["subscription_complete"])
    data["pending_days"] += int(current["pending"])
    data["subscription_complete_days"] += int(current["subscription_complete"])
    data["tariff_conflict_days"] += int(current["tariff_conflict"] is not None)
    data["expected_days"] += 1
    states = [current["status"]]
    if closed["expected_days"]:
        states.append(closed["status"])
    data["status"] = _combined_status(states, data["total"])
    return data


def consumption_status(row):
    """Coverage of kWh is independent of prices and subscription."""
    if row["kwh"] is None:
        return "pending" if row.get("pending") else "unavailable"
    covered = row["coverage_us"] + row.get("statistical_coverage_us", 0)
    if row.get("open") and row["through"] is not None and covered == row["through"] - row["since"] > 0:
        return "provisional"
    if covered != row["day_us"]:
        return "partial"
    return "estimated" if (row.get("quality") or "") in ("recorder_unverified", "mixed") or (
        row.get("quality") or "").startswith("estimated") else "complete"


def period_consumption_status(rows):
    statuses = {consumption_status(row) for row in rows}
    if all(row["kwh"] is None for row in rows):
        return "pending" if "pending" in statuses else "unavailable"
    if statuses - {"estimated", "complete", "provisional"}:
        return "partial"
    if "provisional" in statuses:
        return "provisional"
    return "estimated" if "estimated" in statuses else "complete"


class Finance:
    def __init__(self, store):
        self.store = store

    def period_summary(self, db, catalog, scope, rows, *, now=None):
        return (observed_summary(summarize(rows[:-1]), rows[-1])
                if rows and rows[-1].get("open") else summarize(rows))

    def apply(self, command, expected_contract=None):
        """Idempotent local configuration edit; history is append-only."""
        with self.store.transaction() as db:
            if db.execute("SELECT 1 FROM finance_commands WHERE id=?", (command["id"],)).fetchone():
                return False
            row = command.get("contract")
            if row:
                self._put_contract(db, row, expected_contract)
            for label, color in command.get("colors", {}).items():
                self._put_color(db, date_value(label), color, "manual", correct=command.get("correct_colors", False))
            db.execute("INSERT INTO finance_commands VALUES (?)", (command["id"],))
            return True

    def _put_contract(self, db, row, expected=None):
        at, regime, payload = row["effective"], row["regime"], row["payload"]
        head = _latest_tariff(db, at)
        catalog = catalog_from(db, self.store.zone) if head else None
        base = _resolved_at(catalog, at) if catalog else None
        previous = _latest_tariff(db, at, base.contract_id) if base is not None else None
        active = previous is not None
        revision = head.revision + 1 if head else 1
        requested = Contract.parse(at, revision, regime, payload)
        requested_end = requested.end
        payload = {key: value for key, value in payload.items() if key != "end"}
        kind, ceiling, dependency = "contract", None, None
        if active and row.get("correct"):
            kind = previous.kind
            if kind == "price":
                if (_terms(requested), requested.hc, requested.seasons, requested.season_transition,
                        requested.season_uncertain) != (_terms(base), base.hc, base.seasons,
                                                      base.season_transition, base.season_uncertain):
                    raise ValueError("Correct the linked contract to change its technical terms")
                if base.end is not None and requested_end is not None and requested_end > base.end:
                    raise ValueError("Price correction exceeds its effective end")
                if requested_end is None:
                    requested_end = previous.requested_end
                ceiling = min((stop for stop in (base.end, requested_end) if stop is not None), default=None)
                dependency = base
                payload = _without_schedule(payload)
        packed = dump(payload)
        validation = (head, previous, regime, requested_end, ceiling, packed, dependency)
        if expected is not None and validation != expected:
            raise ValueError("Tariff has changed since validation")
        if active and (previous.kind, previous.regime, previous.requested_end, previous.ceiling, previous.payload) == (
            kind, regime, requested_end, ceiling, packed
        ):
            return validation
        if active != bool(row.get("correct")):
            raise ValueError("An existing effective date requires explicit correction")
        ident, started = (previous.contract_id, previous.contract_start) if active else (_new_contract(db, at), at)
        _insert_tariff(db, at, TariffRevision(revision, ident, started, kind, "correct" if active else None,
                                             regime, requested_end, ceiling, packed))
        return validation

    @staticmethod
    def _put_color(db, day, color, origin, *, correct=False):
        if color is not None and color not in COLORS:
            raise ValueError("Unknown Tempo color")
        label = day.isoformat()
        old = db.execute("""SELECT revision,color,origin FROM tempo_revisions WHERE day=?
            ORDER BY revision DESC LIMIT 1""", (label,)).fetchone()
        if old and old[1] == color and (old[2] == origin or origin != "manual"):
            return
        if old and origin == "jour_tempo" and old[2] == "manual":
            return
        # The administrator's dated input is authoritative over observed HA
        # signals, including a signal committed between validation and reload.
        # Changing a previously recorded manual value still requires consent.
        if old and old[1] != color and not correct and old[2] == "manual":
            if origin != "manual":
                return
            raise ValueError("Existing Tempo day requires explicit correction")
        db.execute("INSERT INTO tempo_revisions VALUES (?,?,?,?)",
                   (label, old[0] + 1 if old else 1, color, origin))

    def observe_color(self, day, color, origin):
        with self.store.transaction() as db:
            self._put_color(db, day, color, origin)

    def tempo_reserve(self, now):
        with self.store.transaction() as db:
            previous = int(self.store._setting(db, "tempo_next") or 0)
            if now < previous:
                return None
            self.store._set(db, "tempo_next", str(now + 4*60*60*1_000_000))
            return not bool(self.store._setting(db, "tempo_history"))

    def tempo_feed(self, colors, historical):
        with self.store.transaction() as db:
            for day, color in sorted(colors.items()):
                self._put_color(db, day, color, "jour_tempo")
            if historical:
                self.store._set(db, "tempo_history", "done")

    def graph_binding(self, graph_id, scopes):
        """Bind one explicit graph attestation to the then-active source epochs."""
        key = f"finance_graph_binding:{graph_id}"
        with self.store.transaction() as db:
            payload = self.store._setting(db, key)
            if payload is None:
                self.store._set(db, key, dump(scopes))
                return scopes
            return json.loads(payload)

    def validate(self, command):
        """Check a native form and return the contract state to guard its commit."""
        with self.store.transaction() as db:
            db.execute("SAVEPOINT validate")
            try:
                expected = None
                if command.get("contract"):
                    expected = self._put_contract(db, command["contract"])
                for label, color in command.get("colors", {}).items():
                    self._put_color(db, date_value(label), color, "manual",
                                    correct=command.get("correct_colors", False))
                return expected
            finally:
                db.execute("ROLLBACK TO validate")
                db.execute("RELEASE validate")

    def edit_tariff(self, action, at, expected, fields, confirmed, now):
        """One atomic manual edit; never remove earlier revisions."""
        with self.store.transaction() as db:
            catalog = catalog_from(db, self.store.zone)
            current = catalog.rate(now).contract
            head = _latest_tariff(db, at)
            resolved = _resolved_at(catalog, at)
            row = _latest_tariff(db, at, resolved.contract_id) if resolved is not None else head
            future = at > now
            past_day = day_at(at, self.store.zone) < day_at(now, self.store.zone)
            if past_day and not confirmed:
                raise ValueError("Confirm retroactive recalculation")
            selected = None
            revision = head.revision + 1 if head else 1
            if action in ("cancel", "reschedule", "correct"):
                if not row or row.action == "cancel" or [at, row.revision] != expected:
                    raise ValueError("Tariff has changed")
                if future != (action != "correct"):
                    raise ValueError("Wrong tariff action for date")
                if action == "cancel":
                    if fields:
                        raise ValueError("Cancel takes no fields")
                    _insert_tariff(db, at, row._replace(revision=revision, action="cancel"))
                    return {"effective": at, "revision": revision}
                source = row
                if source.kind == "price":
                    selected = resolved
                    if selected is None:
                        raise ValueError("Cannot change prices of a tariff excluded by its contract")
            else:
                active_key = [current.effective, current.revision] if current else []
                if expected != active_key or resolved is not None:
                    raise ValueError("Tariff has changed or date is already used")
                if action == "prices":
                    if current is None or catalog.rate(at).contract != current:
                        raise ValueError("Price edits cannot cross a contract boundary")
                    source = _latest_tariff(db, current.effective, current.contract_id)
                    selected = current
                elif action == "contract":
                    source = None
                else:
                    raise ValueError("Unknown tariff action")
            if action != "contract" and fields.keys() - {"prices", "monthly"}:
                raise ValueError("Unexpected contract fields")
            regime = source.regime if source else fields.get("regime")
            payload = json.loads(source.payload) if source else {}
            requested_end = source.requested_end if source else None
            kind = "price" if selected is not None else "contract"
            ceiling = selected.end if selected is not None else None
            if kind == "price":
                payload = _without_schedule(payload)
            for key in ("supplier", "offer", "monthly", "hc", "seasons"):
                if key in fields:
                    payload[key] = fields[key]
            if "monthly" in fields:
                payload.pop("annual", None)
            if "hc" in fields or "seasons" in fields:
                payload.pop("season_transition", None)
                payload.pop("season_uncertain", None)
            old_prices = payload.get("prices", {})
            prices = fields.get("prices", {})
            payload["prices"] = {**old_prices, **prices}
            payload["price_origins"] = {**payload.get("price_origins", {}),
                                        **{cat: {"kind":"manual"} for cat in prices}}
            contract = Contract.parse(at, revision, regime, {**payload, "end": requested_end})
            if contract.monthly is None or any(price is None for price in contract.prices.values()):
                raise ValueError("Complete tax-inclusive tariff required")
            if action == "contract" and any(c.effective > at and (c.supplier,c.offer,c.regime) !=
                                             (contract.supplier,contract.offer,contract.regime)
                                             for c in catalog.contracts if c.effective > now):
                raise ValueError("Conflicting future contract must be cancelled first")
            if action == "contract":
                ident, started = _new_contract(db, at), at
            else:
                ident, started = source.contract_id, source.contract_start
            _insert_tariff(db, at, TariffRevision(revision, ident, started, kind, action, regime,
                                                 requested_end, ceiling, dump(payload)))
            return {"effective": at, "revision": revision}

    def apply_publication(self, publication):
        at, end, supplier, regime, prices, monthly = publication
        if type(at) is not int or type(end) is not int or end <= at:
            return False
        with self.store.transaction() as db:
            catalog = catalog_from(db, self.store.zone)
            active = _resolved_at(catalog, at)
            if active is not None:
                row = _latest_tariff(db, at, active.contract_id)
                # Compare the received publication, not its derived bounds.
                return (row.action == "automatic" and
                        (row.requested_end, active.supplier, active.regime, active.prices, active.monthly)
                        == (end, supplier, regime, prices, monthly))
            # Only update the opted-in, dated commercial terms of the same
            # contract; never infer a contract switch from an entity.
            terms = catalog.technical_terms(at)
            if not terms or terms.effective == at or (terms.supplier, terms.regime) != (supplier, regime):
                return False
            if terms.end is not None and end > terms.end:
                return False
            if any(at <= c.effective < end for c in catalog.contracts):
                return False
            # A manual edit or cancellation for this contract owns its date.
            # Under another contract, only genuinely different publications
            # may reuse it: the v1 HA payload has no publication identifier.
            if _latest_tariff(db, at, terms.contract_id) is not None:
                return False
            head = _latest_tariff(db, at)
            if head:
                for prior in db.execute(f"""SELECT {_REVISION_COLUMNS} FROM contract_revisions
                    WHERE effective=? AND action='automatic'""", (at,)):
                    record = TariffRevision(*prior)
                    c = _parse_revision(at, record)
                    if (record.requested_end, c.supplier, c.regime, c.prices, c.monthly) == (
                        end, supplier, regime, prices, monthly
                    ):
                        return False
            payload = {"supplier": supplier, "offer": terms.offer, "monthly": str(monthly),
                       "prices": {cat: str(price) for cat, price in prices.items()},
                       "price_origins": {cat: {"kind": "ha_publication"} for cat in prices}}
            revision = head.revision + 1 if head else 1
            c = Contract.parse(at, revision, regime, {**payload, "end": end})
            if c.monthly is None or any(price is None for price in c.prices.values()):
                return False
            _insert_tariff(db, at, TariffRevision(revision, terms.contract_id, terms.effective, "price", "automatic",
                                                 regime, end, None, dump(payload)))
            return True

    def history(self, scope, start, end, *, before_read=None, open_at=None):
        with self.store.transaction(write=False) as db:
            catalog = catalog_from(db, self.store.zone)
            if before_read:
                before_read()
            rows = self.rows(db, catalog, scope, start, end)
            if open_at is not None and end == day_at(open_at, self.store.zone) + ONE_DAY:
                rows[-1] = self.day_row(db, catalog, scope, end - ONE_DAY, open_at=open_at)
            groups = defaultdict(list)
            for row in rows:
                day = date.fromisoformat(row["day"])
                iso = day.isocalendar()
                for key in (f"{iso.year}-W{iso.week:02d}", row["day"][:7], str(day.year)):
                    groups[key].append(row)
            return {"days": rows, "periods": {
                 key: self.period_summary(db, catalog, scope, group, now=open_at) for key, group in groups.items()},
                "summary": self.period_summary(db, catalog, scope, rows, now=open_at),
                "statistical_reference": self.store.statistical_reference(db, catalog, scope, start, end,
                                                                          open_at=open_at)}

    def live(self, at, watts, observed=None):
        with self.store.transaction(write=False) as db:
            return catalog_from(db, self.store.zone).live(at, watts, observed)

    def revisions(self, contract_cursor=None, color_cursor=None):
        with self.store.transaction(write=False) as db:
            contracts = []
            catalog = catalog_from(db, self.store.zone)
            effective = {c.effective: c for c in catalog.contracts}
            for at, *values in db.execute(f"""SELECT effective,{_REVISION_COLUMNS} FROM contract_revisions
                WHERE (effective,revision)<(?,?) ORDER BY effective DESC,revision DESC LIMIT 101""",
                contract_cursor or (2**63-1, 2**63-1)):
                rev = TariffRevision(*values)
                end = rev.ceiling if rev.ceiling is not None else rev.requested_end
                row = {**json.loads(rev.payload), "effective": at, "revision": rev.revision,
                       "regime": rev.regime, "action": rev.action, "contract_id": rev.contract_id,
                       "kind": rev.kind, "requested_end": rev.requested_end, "end": end}
                resolved = effective.get(at)
                if rev.kind == "price" and resolved is not None:
                    row["editable"] = resolved.revision == rev.revision
                if rev.kind == "price" and resolved is not None and row["editable"]:
                    row["effective_end"] = resolved.end
                    if resolved.end != end:
                        row["automatic_status"] = "bounded"
                elif rev.kind == "price" and rev.action != "cancel":
                    row["automatic_status"] = "excluded"
                contracts.append(row)
            colors = [{"day": day, "revision": rev, "color": color, "origin": origin}
                      for day, rev, color, origin in db.execute("""SELECT day,revision,color,origin
                          FROM tempo_revisions WHERE (day,revision)<(?,?)
                          ORDER BY day DESC, revision DESC LIMIT 101""", color_cursor or ("9999", 2**63-1))]
        return {
            "contracts": contracts[:100], "colors": colors[:100],
            "next_contract": [contracts[99]["effective"], contracts[99]["revision"]] if len(contracts) > 100 else None,
            "next_color": [colors[99]["day"], colors[99]["revision"]] if len(colors) > 100 else None,
        }
