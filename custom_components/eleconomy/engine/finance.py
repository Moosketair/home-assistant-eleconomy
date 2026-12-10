"""Financial reads from a single SQLite snapshot; no stale cost publication."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json
from typing import NamedTuple

from .evidence import catalog_from, unpack
from .intervals import owned_profile_cell, owns_ranges, profile_cell, union
from .model import REGIMES, ZERO, bounds, day_at
from .store import decode, dump
from .tariffs import COLORS, ONE_DAY, Contract, date_value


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


def part(slices, start, end):
    """Return one proven economic class across the interval, never by sampling its start."""
    overlapping = [r for a, b, r in slices if start < b and a < end]
    if not overlapping or not all(r.contract for r in overlapping):
        return None
    categories = {r.category for r in overlapping}
    if len(categories) != 1 or None in categories:
        return None
    prices = {r.price for r in overlapping}
    return (categories.pop(), prices.pop()) if len(prices) == 1 else (categories.pop(), None)


def _allocate(slices, cells, zero=ZERO):
    categories = defaultdict(type(zero))
    priced = zero
    cost = None
    breakdown = defaultdict(Fraction)
    for left, right, value in cells:
        rate = part(slices, left, right)
        if rate is None:
            continue
        category, price = rate
        categories[category] += value
        if price is not None:
            priced += value
            breakdown[category] += Fraction(value) * Fraction(price)
            cost = (cost or Fraction()) + Fraction(value) * Fraction(price)
    return cost, priced, dict(categories), dict(breakdown)


def _statistics_cells(db, day, epoch):
    row = db.execute("""SELECT payload FROM profiles
        WHERE day=? AND epoch=? AND origin='statistics' AND grain='day'""", (day.isoformat(), epoch)).fetchone()
    return json.loads(row[0]).get("cells", ()) if row else ()


def _mixed_statistics_cells(db, day, total):
    # The publication owns these ranges and this quantity. Re-read the same
    # support from the store so an archived block cannot accidentally be
    # split at a new tariff edge using extinct cells from the old publication.
    published = total["statistical_cells"]
    if not published:
        return ()
    owned = union((a, b) for a, b, _ in published)
    cells = _statistics_cells(db, day, total["epoch"])
    if not cells:  # pre-cell format, only an intact aggregate could be selected
        return published
    selected = [(a, b, v) for a, b, v in cells if owns_ranges(owned, [(a, b)])]
    if (union((a, b) for a, b, _ in selected) != owned or
            sum(Decimal(v) for _, _, v in selected) != sum(Decimal(v) for _, _, v in published)):
        return ()
    return selected


def _local_allocation(db, day, total, start, end, slices):
    epoch, origin = total["epoch"], total["origin"]
    kwh = Decimal(total["value"])
    left, right = start, end
    if not total["ranges_truncated"] and total["ranges"]:
        left, right = total["ranges"][0][0], total["ranges"][-1][1]
    if total["coverage"] == 0 and not (origin == "statistics" and total["ranges"]):
        return None, ZERO, {}, {}
    candidates = [_allocate(slices, [(left, right, kwh)])]
    if candidates[0][0] is not None and candidates[0][1] == kwh:
        return candidates[0]
    if origin == "mixed":
        measured = _local_allocation(db, day, total["measured"], start, end, slices)
        if recorder := total.get("recorder_prefix"):
            measured = _sum_allocations(measured, _recorder_prefix_allocation(db, day, recorder, start, end, slices))
        statistical = _allocate(slices, ((a, b, Decimal(v)) for a, b, v in _mixed_statistics_cells(db, day, total)))
        return _sum_allocations(measured, statistical)
    if origin == "statistics":
        cells = _statistics_cells(db, day, epoch)
        # No guesses from beta.4's daily sum or its older synthetic halves.
        return _allocate(slices, ((a, b, Decimal(v)) for a, b, v in cells)) if cells else candidates[0]
    args = (day.isoformat(), epoch, origin)
    for (payload,) in db.execute(
        "SELECT payload FROM finance_evidence WHERE day=? AND epoch=? AND origin=? ORDER BY basis DESC", args,
    ):
        candidate = _allocate(slices, unpack(payload).values())
        if candidate[0] is not None and candidate[1] == kwh and sum(candidate[2].values(), ZERO) == kwh:
            return candidate
        candidates.append(candidate)
    halves = []
    for (payload,) in db.execute("""SELECT payload FROM profiles
            WHERE day=? AND epoch=? AND origin=? AND grain='half'""", args):
        p = decode(payload)
        if p.covered and p.amount > ZERO:
            halves.append(profile_cell(p))
    if halves:
        candidates.append(_allocate(slices, halves))
    return max((c for c in candidates if sum(c[2].values(), ZERO) <= kwh),
                key=lambda c: (c[1], sum(c[2].values(), ZERO), c[0] is not None))


def _same_recorder_support(proof, native):
    return (list(map(tuple, proof["ranges"])) == list(map(tuple, native.get("ranges", ())))
            and Decimal(proof["value"]) == Decimal(native.get("value", 0)))


def _recorder_prefix_allocation(db, day, proof, start, end, slices):
    args = (day.isoformat(), proof["epoch"])
    row = db.execute("""SELECT payload FROM profiles WHERE day=? AND epoch=?
                         AND origin='recorder' AND grain='day'""", args).fetchone()
    native = json.loads(row[0]) if row else {}
    quantity = Decimal(proof["value"])

    # A suffix-only replay can turn the former whole Recorder day into a
    # partial contribution without changing the published prefix. Never
    # read proofs of the new whole day as if they belonged to that prefix.
    if not proof.get("partial") and _same_recorder_support(proof, native):
        return _local_allocation(db, day, proof, start, end, slices)
    # Archived monetary envelopes are alternatives for this exact prefix,
    # not ranges of observation. They can span gaps in its support.
    same_prefix = _same_recorder_support(proof, native.get("prefix", {}))
    halves = (decode(raw) for raw, in db.execute("""SELECT payload FROM profiles WHERE day=? AND epoch=?
                                                     AND origin='recorder' AND grain='half'
                                                     ORDER BY bucket""", args))
    raw_cells = native.get("recorder_cells", ())
    spans = ((a, b, v) for a, b, v in raw_cells if owns_ranges(proof["ranges"], [(a, b)]))
    if not raw_cells and same_prefix:
        spans = native.get("prefix_cells", ())
    candidates = [
        _allocate(slices, ((proof["ranges"][0][0], proof["ranges"][-1][1], quantity),)),
        _allocate(slices, ((a, b, Decimal(v)) for a, b, v in spans)),
        _allocate(slices, (cell for p in halves if (cell := owned_profile_cell(proof["ranges"], p)))),
    ]
    if same_prefix:
        candidates.append(_allocate(slices, ((a, b, Decimal(v)) for a, b, v in native.get("prefix_pricing", ()))))
    return max((c for c in candidates if sum(c[2].values(), ZERO) <= quantity),
               key=lambda c: (c[1], sum(c[2].values(), ZERO), c[0] is not None))


def _sum_allocations(first, second):
    a, b = first[0], second[0]
    costs = None if a is None and b is None else (a or Fraction()) + (b or Fraction())

    def merge(x, y):
        return {key: x.get(key, 0) + y.get(key, 0) for key in x.keys() | y.keys()}

    return costs, first[1] + second[1], merge(first[2], second[2]), merge(first[3], second[3])


def _rate_fingerprint(slices):
    return sha256(dump([
        (a, b, r.category, r.price, r.segment, (r.contract.effective, r.contract.revision) if r.contract else None)
        for a, b, r in slices
    ]).encode()).hexdigest()


def freeze_local(db, catalog, day, views, *, skip_current=False):
    """Keep enough evidence for the last published value, not new profile data."""
    start, end = bounds(day, catalog.zone)
    slices = catalog.slices(day)
    fingerprint = _rate_fingerprint(slices)
    for view in views.values():
        total = view.get("total")
        if (not total or "epoch" not in total or view.get("invalidated")
                or skip_current and (view.get("frozen_allocation") or [None])[0] == fingerprint):
            continue
        cost, priced, cats, detail = _local_allocation(db, day, total, start, end, slices)
        view["frozen_allocation"] = [fingerprint, cost, priced, cats, detail]


def _frozen_allocation(source_day, slices):
    frozen = source_day.get("frozen_allocation")
    if not frozen or frozen[0] != _rate_fingerprint(slices):
        return None
    _, cost, priced, cats, detail = frozen
    return (Fraction(cost) if cost is not None else None, Decimal(priced),
            {k: Decimal(v) for k, v in cats.items()}, {k: Fraction(v) for k, v in detail.items()})


def _decimal_allocation(allocated):
    from .curves import decimal_energy

    cost, priced, cats, detail = allocated
    return cost, decimal_energy(priced), {cat: decimal_energy(value) for cat, value in cats.items()}, detail


def _curve_allocation(db, day, curve, slices):
    from .remote_curves import archived_sets, curve_detail

    intervals, retained, compacted = curve_detail(db, day, curve)
    proof_sets = [intervals]
    if not retained or compacted:
        proof_sets.extend(archived_sets(db, day, curve))
    return _decimal_allocation(max(
        (_allocate(slices, ((p.start, p.end, p.kwh) for p in rows), Fraction()) for rows in proof_sets),
        key=lambda r: (r[1], sum(r[2].values(), Fraction()), r[0] is not None),
    ))


def day_cost(db, catalog, day, scope, *, equipment=False, source_day=None, open_at=None):
    start, end = bounds(day, catalog.zone)
    slices = catalog.slices(day)
    subscription, subscription_complete = (None, True) if equipment else catalog.subscription(day)
    result = {
        "day": day.isoformat(), "scope": scope, "equipment": equipment,
        "kwh": None, "coverage_us": 0, "day_us": end-start, "priced_kwh": None,
        "categories_kwh": {}, "category_cost": {}, "energy": None, "subscription": subscription,
        "total": None, "energy_status": "unavailable", "subscription_complete": subscription_complete,
        "status": "unavailable", "quality": None, "origin": None, "pending": False,
        "local_reference": None, "unpriced_kwh": None, "unallocated_kwh": None,
        "tariff_status": "unknown", "valuation": "equipment_at_contract_price" if equipment else "purchase",
        "regime": None, "epoch": None, "tariff_conflict": None,
        "direct_coverage_us": 0, "statistical_coverage_us": 0, "power_coverage_us": 0,
        "index_difference_kwh": None, "index_status": None,
    }
    regimes_day = {rate.contract.regime if rate.contract else None for _, _, rate in slices}
    if len(regimes_day) == 1:
        result["regime"] = next(iter(regimes_day))
    if source_day and source_day["pending"]:
        result["pending"] = True
    total = source_day.get("total") if source_day and not source_day.get("invalidated") else None
    ranges = total.get("ranges", ()) if total else ()
    continuous = False
    if open_at is not None:
        # A daily value cannot be cut at now. Require visible bounds for all
        # selected evidence before even exposing its energy subtotal.
        if total and (not ranges or total.get("ranges_truncated") or ranges[-1][1] > open_at):
            total = None
        result["open"] = True
        result["through"] = ranges[-1][1] if total else None
        result["since"] = start
        continuous = (total is not None and len(ranges) == 1 and ranges[0][0] == start
                      and total["coverage"] == ranges[0][1] - start > 0)
    if total:
        kwh = Decimal(total["value"])
        result.update(kwh=kwh, coverage_us=total["coverage"],
                      origin=total["origin"], quality=total["quality"], epoch=total.get("epoch"),
                      direct_coverage_us=total.get("direct_coverage", total["coverage"] if total["origin"] == "live" else 0),
                      statistical_coverage_us=total.get("statistical_coverage", sum(b-a for a, b in ranges)
                                                         if total["origin"] == "statistics" else 0))
        if total["quality"] == "estimated_power":
            result.update(power_coverage_us=total["coverage"], direct_coverage_us=0)
        official = total["quality"] == "consolidated" or total.get("kind") == "curve"
        proof_changed = result["pending"] and not source_day.get("_proof_current")
        frozen = _frozen_allocation(source_day, slices) if proof_changed else None
        # Official/curve corrections always invalidate the publication in the
        # same transaction. While retained, the evidence is still coherent.
        allow_finance = not proof_changed or official or frozen is not None
        if proof_changed and not official:
            allocated = frozen or (None, ZERO, {}, {})
        elif total.get("kind") == "curve":
            # Even the flat-rate shortcut uses the exact total after all
            # intervals have expired. Decimal kWh is a projection for display.
            allocated = _decimal_allocation(
                _allocate(slices, [(start, end, Fraction(total["exact"]))], Fraction()),
            )
        else:
            allocated = (_allocate(slices, [(start, end, kwh)]) if official else
                         _local_allocation(db, day, total, start, end, slices))
        proof = source_day.get("curve_proof")
        if proof and (not result["pending"] or official) and allocated[1] != kwh:
            curve_cost = _curve_allocation(db, day, proof, slices)
            if (curve_cost[1], sum(curve_cost[2].values(), ZERO)) > (
                allocated[1], sum(allocated[2].values(), ZERO),
            ):
                allocated = curve_cost
        value, priced, cats, detail = allocated
        complete_measure = total["coverage"] == end-start
        if allow_finance and kwh == ZERO and complete_measure and all(r.contract for _, _, r in slices):
            value = Fraction()  # zero consumption actually established
        elif allow_finance and kwh == ZERO and continuous and all(
                r.price is not None for a, _, r in slices if a < ranges[0][1]):
            # A covered zero costs zero even if its measurement crosses a
            # tariff boundary. Do not assign a category or infer missing kWh.
            value = Fraction()
        # Indexes may describe the primary local consumption, but never silently
        # turn independent local observations into a subset of the official total.
        index_rows = source_day["tariff_local"] if not equipment and allow_finance else {}
        references = total.get("reference_epochs") if official else None
        if references is not None:
            index_rows = {cat: row for cat, row in index_rows.items() if row["epoch"] in references}
        if index_rows:
            regimes = {row["regime"] for row in index_rows.values()}
            if len(regimes) == 1:
                regime = next(iter(regimes))
                full_domain = [[start, end]]
                complete_statistics = (
                    regime == "hphc" and not official and total.get("role") == "energy"
                    and not total.get("ranges_truncated")
                    and list(map(list, ranges)) == full_domain and (complete_measure or
                         total["coverage"] + result["statistical_coverage_us"] == end-start)
                    and all(r["origin"] == "statistics" and not r["ranges_truncated"]
                            and list(map(list, r["ranges"])) == full_domain for r in index_rows.values())
                )
                if (set(index_rows) == set(REGIMES[regime].categories)
                        and (complete_statistics or all(r["coverage"] == end-start for r in index_rows.values()))):
                    ikwh = {cat: Decimal(r["value"]) for cat, r in index_rows.items()}
                    # Indexes can be validated against a calendar that contains
                    # other categories: the measured category, not time, selects price.
                    active = [r.contract for _, _, r in slices]
                    if all(c and c.regime == regime for c in active):
                        prices = {cat: {c.prices[cat] for c in active} for cat, v in ikwh.items() if v}
                        icost = {cat: Fraction(ikwh[cat]) * Fraction(next(iter(p)))
                                 for cat, p in prices.items() if len(p) == 1 and None not in p}
                        iv = sum(icost.values(), Fraction()) if icost else None
                        ip = sum((ikwh[cat] for cat in icost), ZERO)
                        iq = sum(ikwh.values(), ZERO)
                        if official:
                            result["local_reference"] = {"kwh": iq, "priced_kwh": ip,
                                                         "categories_kwh": ikwh, "energy": iv,
                                                         "difference_kwh": kwh - iq}
                        elif complete_statistics:
                            difference = kwh-iq
                            result.update(index_difference_kwh=difference, index_kwh=iq,
                                          index_categories_kwh=ikwh,
                                          index_status="unmatched")
                            # Comparison is an admissibility check, not
                            # evidence assigning this residual to a category.
                            if ZERO <= difference <= min(Decimal(".5"), kwh * Decimal(".10")):
                                result["index_status"] = "matched" if not difference else "residual"
                                # An index set proves its own cost. Never add
                                # the total-meter allocation to it.
                                value, priced, cats, detail = iv, ip, ikwh, icost
                            else:
                                value, priced, cats, detail = None, ZERO, {}, {}
                        elif complete_measure:
                            if iq != kwh or any(cats[cat] > ikwh.get(cat, ZERO) for cat in cats):
                                result["tariff_conflict"] = {"index_kwh": iq, "index_categories_kwh": ikwh,
                                                             "index_energy": iv}
                            elif ip >= priced and (iv is not None or not kwh):
                                value, priced, cats, detail = iv if kwh else Fraction(), ip, ikwh, icost
        if official and result["local_reference"] is None and not equipment and not proof_changed:
            locals_ = [r for r in source_day["local"] if r["role"] in ("energy", "power")
                       and (references is None or r["epoch"] in references)]
            if locals_:
                local = max(locals_, key=lambda r: (r["coverage"] == end-start, r["role"] == "energy",
                                                    r["coverage"], r["epoch"]))
                local_cost, lp, lc, _ = _local_allocation(db, day, local, start, end, slices)
                lq = Decimal(local["value"])
                result["local_reference"] = {"kwh": lq, "priced_kwh": lp,
                                             "categories_kwh": lc, "energy": local_cost,
                                             "difference_kwh": kwh - lq if local["coverage"] == end-start else None}
        if kwh > ZERO and priced == ZERO:
            value = None  # a priced zero interval is not a useful expense subtotal
        energy_status = ("estimated" if total["quality"].startswith("estimated") else "complete"
                         ) if (value is not None and complete_measure and priced == kwh
                               and result["index_status"] is None) else (
                             "partial" if value is not None else "unavailable")
        result.update(energy=value, priced_kwh=priced, categories_kwh=cats, category_cost=detail,
                      energy_status=energy_status, unpriced_kwh=kwh-priced,
                      unallocated_kwh=kwh-sum(cats.values(), ZERO),
                      tariff_status=("known" if value is not None and priced == kwh
                                     and (kwh or all(r.price is not None for _, _, r in slices)) else
                                      "partial" if priced else "unknown"))
        if proof:
            result["curve_proof_origin"] = proof["origin"]
        if source_day.get("curve_difference_kwh") is not None:
            result["curve_difference_kwh"] = source_day["curve_difference_kwh"]
        if result["tariff_conflict"] is not None:
            result.update(energy_status="conflict", tariff_status="conflict")
        if scope == "site_load":
            # A solar/battery site load is not necessarily bought from the grid.
            result.update(valuation="site_load_not_grid_import", energy=None, local_reference=None,
                          energy_status="unavailable", priced_kwh=None, unpriced_kwh=None, category_cost={})
    if result["energy_status"] in ("complete", "estimated") and subscription_complete:
        result.update(total=result["energy"] + (subscription or Fraction()), status=result["energy_status"])
    elif result["energy"] is not None or subscription is not None:
        result["status"] = "partial"
    if open_at is not None:
        if (continuous and result["energy"] is not None and result["priced_kwh"] == result["kwh"]
                and result["energy_status"] != "conflict" and subscription_complete):
            result.update(total=result["energy"] + (subscription or Fraction()), status="provisional",
                          energy_status="provisional")
        else:
            result["status"] = "partial" if result["kwh"] is not None else "unavailable"
    return result


def summarize(rows):
    sums = {}
    for key in ("kwh", "priced_kwh", "unpriced_kwh", "unallocated_kwh", "energy", "subscription"):
        known = [row[key] for row in rows if row[key] is not None]
        sums[key] = sum(known) if known else None
    good = sum(r["status"] in ("complete", "estimated") for r in rows)
    complete = bool(rows) and good == len(rows)
    sums["total"] = sum(r["total"] for r in rows) if complete else None
    sums["status"] = ("estimated" if any(r["status"] == "estimated" for r in rows) else "complete"
                      ) if complete else ("partial" if sums["energy"] is not None or
                                           sums["subscription"] is not None else "unavailable")
    sums["complete_days"] = good
    sums["expected_days"] = len(rows)
    sums["energy_complete_days"] = sum(r["energy_status"] in ("complete", "estimated") for r in rows)
    sums["subscription_complete_days"] = sum(r["subscription_complete"] for r in rows)
    sums["pending_days"] = sum(r["pending"] for r in rows)
    sums["tariff_conflict_days"] = sum(r["tariff_conflict"] is not None for r in rows)
    sums["origins"] = sorted({r["origin"] for r in rows if r.get("origin") and r["kwh"] is not None})
    sums["qualities"] = sorted({r["quality"] for r in rows if r.get("quality") and r["kwh"] is not None})
    for key in ("categories_kwh", "category_cost"):
        acc = defaultdict(int)
        for r in rows:
            for cat, val in r[key].items():
                acc[cat] += val
        sums[key] = dict(acc)
    return sums


def observed_summary(closed, current):
    """Combine exact closed aggregates and one open day, never a forecast."""
    data = {**closed, "open": True, "through": current["through"],
            "closed_total": closed["total"], "includes_today": False,
            "status": "partial", "total": None,
            "origin": current["origin"], "quality": current["quality"],
            "coverage_us": current["coverage_us"], "day_us": current["day_us"],
             "direct_coverage_us": current["direct_coverage_us"],
             "power_coverage_us": current["power_coverage_us"],
            "statistical_coverage_us": current["statistical_coverage_us"]}
    for plural, key in (("origins", "origin"), ("qualities", "quality")):
        data[plural] = sorted(set(closed[plural]) | ({current[key]} if current[key] else set()))
    data["estimated"] = any(q.startswith("estimated") for q in data["qualities"])
    for key in ("kwh", "energy", "subscription", "priced_kwh", "unpriced_kwh", "unallocated_kwh"):
        known = [r[key] for r in (closed, current) if r[key] is not None]
        data[key] = sum(known) if known else None
    data["subscription_complete"] = (closed["expected_days"] == closed["subscription_complete_days"]
                                     and current["subscription_complete"])
    data["pending_days"] += int(current["pending"])
    data["subscription_complete_days"] += int(current["subscription_complete"])
    data["tariff_conflict_days"] += int(current["tariff_conflict"] is not None)
    data["expected_days"] += 1
    if data["energy"] is None and data["kwh"] is None:
        data["status"] = "unavailable"
    for key in ("categories_kwh", "category_cost"):
        data[key] = {cat: closed[key].get(cat, 0) + current[key].get(cat, 0)
                     for cat in closed[key].keys() | current[key].keys()}
    if current["status"] == "provisional" and (closed["total"] is not None or data["expected_days"] == 1):
        data.update(total=(closed["total"] or Fraction()) + current["total"],
                    status="provisional", includes_today=True)
    return data


class Finance:
    def __init__(self, store):
        self.store = store

    def day_row(self, db, catalog, scope, day, *, open_at=None):
        return day_cost(db, catalog, day, scope, equipment=scope.startswith("equipment:"),
                        source_day=self.store.day(day, scope, db=db), open_at=open_at)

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

    def rows(self, db, catalog, scope, start, end):
        if not 0 < (end-start).days <= 3660:
            raise ValueError("Finance range out of bounds")
        stable = self.store._stable_work(db)
        raw = {}
        for label, payload, generation, done in db.execute("""SELECT work.day,payload,generation,done
                    FROM work LEFT JOIN daily ON daily.day=work.day AND scope=?
                    WHERE work.day>=? AND work.day<?""", (scope, start.isoformat(), end.isoformat())):
            view = json.loads(payload) if payload else {}
            raw[label] = {**view, "pending": generation != done,
                          "_proof_current": self.store._proof_current(view, generation, stable.get(label))}
        return [day_cost(db, catalog, day, scope, equipment=scope.startswith("equipment:"),
                         source_day=raw.get(day.isoformat())) for day in days(start, end)]

    def history(self, scope, start, end, *, before_read=None):
        with self.store.transaction(write=False) as db:
            catalog = catalog_from(db, self.store.zone)
            if before_read:
                before_read()
            rows = self.rows(db, catalog, scope, start, end)
            groups = defaultdict(list)
            for row in rows:
                day = date.fromisoformat(row["day"])
                iso = day.isocalendar()
                for key in (f"{iso.year}-W{iso.week:02d}", row["day"][:7], str(day.year)):
                    groups[key].append(row)
            def projected(group, first, stop):
                summary = summarize(group)
                return (self.include_trans_civil(db, catalog, scope, first, stop, summary)
                        if hasattr(self, "include_trans_civil") else summary)
            return {"days": rows, "periods": {
                key: projected(group, date.fromisoformat(group[0]["day"]), date.fromisoformat(group[-1]["day"])+ONE_DAY)
                for key, group in groups.items()}, "summary": projected(rows, start, end)}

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
