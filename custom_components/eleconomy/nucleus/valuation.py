"""One read-only valuation of selected evidence, exact until presentation."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction

from ..engine.model import REGIMES, SECOND, bounds, day_at
from .proofs import QUALITIES, Cell, coverage, duration


@dataclass(frozen=True)
class Cost:
    justified: Fraction | None
    estimated: Fraction | None
    justified_kwh: Fraction
    estimated_kwh: Fraction
    unpriced_kwh: Fraction | None
    categories: dict
    estimated_categories: dict
    unattributed_kwh: Fraction | None
    missing: tuple[str, ...]
    estimation_reasons: tuple[str, ...]
    subscription: Fraction | None = None
    subscription_complete: bool = False
    total: Fraction | None = None


class Tariffs:
    """Request-local slice reuse. Constructed from the unmodified pure Catalog."""

    def __init__(self, catalog):
        self.catalog = catalog
        self.windows = {}

    def slices(self, start, end):
        cursor = start
        while cursor < end:
            day = day_at(cursor, self.catalog.zone)
            if day not in self.windows:
                slices = self.catalog.slices(day)
                self.windows[day] = (tuple(b for _, b, _ in slices), slices)
            ends, slices = self.windows[day]
            i = bisect_right(ends, cursor)
            for a, b, rate in slices[i:]:
                yield max(a, cursor), min(b, end), rate
                if b >= end:
                    return
            cursor = ends[-1]


def _priced(s, c, tariffs):
    rows = []
    for left, right in c.support:
        for a, b, rate in tariffs.slices(left, right):
            contract = rate.contract
            category = s.category or (
                rate.category if s.calendar or (contract and contract.regime == "base") else None)
            price = None
            if contract and category in REGIMES[contract.regime].categories:
                price = contract.prices.get(category)
            elif contract and category is None:
                possible = {p for name, p in contract.prices.items()
                            if not (s.calendar and rate.segment) or name.endswith("_" + rate.segment[1])}
                if len(possible) == 1:
                    price = possible.pop()
            rows.append((a, b, rate.contract, category, Fraction(price) if price is not None else None))
    return rows


def _allocate(groups, tariffs):
    q = eq = Fraction()
    value = estimate = None
    categories = defaultdict(Fraction)
    estimated_categories = defaultdict(Fraction)
    missing, reasons = set(), set()
    for g in groups:
        s = g.series
        cells = g.cells
        if s.category and not s.calendar and len(cells) > 1:
            # Deferred register reports have no attested distribution within
            # the observed domain. Keep their proof; do not time the kWh by it.
            support = coverage((g,))
            cells = (Cell(support, sum(c.kwh for c in cells), cells[0].quality),)
        for c in cells:
            rows = _priced(s, c, tariffs)
            cats = {r[3] for r in rows}
            if len(cats) == 1 and None not in cats and s.role != "power":
                categories[next(iter(cats))] += c.kwh
            prices = {r[4] for r in rows}
            if s.role == "power":
                # This splits the already-estimated rectangle, not a measured
                # delta. Every selected cell is a constant-power model.
                for a, b, _, category, price in rows:
                    part = c.kwh * (b-a) / duration(c.support)
                    if price is None:
                        if part:
                            missing.add("price")
                        continue
                    eq += part
                    estimate = (estimate or Fraction()) + part * price
                    reasons.add("energy")
                    if category:
                        estimated_categories[category] += part
            elif len(prices) == 1 and None not in prices:
                part = c.kwh * next(iter(prices))
                if c.quality in ("estimated", "unqualified"):
                    eq += c.kwh
                    estimate = (estimate or Fraction()) + part
                    reasons.add("energy")
                else:
                    q += c.kwh
                    value = (value or Fraction()) + part
            elif (c.kwh and c.index and c.end-c.start <= 600 * SECOND and len(rows) == 2
                  and rows[0][2] == rows[1][2] and None not in cats and len(cats) == 2
                  and None not in prices
                  and day_at(c.start, tariffs.catalog.zone) == day_at(c.end, tariffs.catalog.zone)
                  and c.start > bounds(day_at(c.start, tariffs.catalog.zone), tariffs.catalog.zone)[0]):
                for a, b, _, category, price in rows:
                    part = c.kwh * (b-a) / (c.end-c.start)
                    estimate = (estimate or Fraction()) + part * price
                    estimated_categories[category] += part
                eq += c.kwh
                reasons.add("allocation")
            elif c.kwh:
                missing.add("price" if None in prices else "indivisible")
    return q, eq, value, estimate, dict(categories), dict(estimated_categories), missing, reasons


def value(view, tariffs, *, day=None, general=False, complete=False, provisional=False, valued=True):
    if not valued:
        return Cost(None, None, Fraction(), Fraction(), view.kwh, {}, {}, view.kwh, ("scope",), ())
    variants = [(_allocate(groups, tariffs), groups) for groups in (view.native, view.alternative) if groups]
    if not variants:
        variants = [(_allocate((), tariffs), ())]
    conflict = False
    if len(variants) == 2 and any(g.series.category for g in view.alternative):
        native_categories = variants[0][0][4]
        alternative = defaultdict(Fraction)
        for g in view.alternative:
            if g.series.category:
                alternative[g.series.category] += sum(c.kwh for c in g.cells)
        # Two different categories of the same regime denote disjoint
        # quantities. A partial partition need not assign the whole total.
        conflict = any(kwh + sum(alternative[other] for other in regime.categories if other != cat) > view.kwh
                       for cat, kwh in native_categories.items() for regime in REGIMES.values()
                       if cat in regime.categories)
        if conflict:
            variants.pop()
    result, _ = max(variants, key=lambda pair: (
        pair[0][0], any(g.series.category for g in pair[1]),
        min((QUALITIES.index(c.quality) for g in pair[1] for c in g.cells), default=-1),
        -max((c.resolution for g in pair[1] for c in g.cells), default=0),
        tuple(g.series for g in pair[1]),
    ))
    q, eq, exact, estimate, categories, estimated_cats, missing, reasons = result
    kwh = view.kwh
    unknown = None if kwh is None else kwh-q-eq
    unattributed = None if kwh is None else kwh-sum(categories.values())
    if kwh and not q:  # no misleading zero subtotal on a positive, unpriced amount
        exact = None
    if unknown:
        missing.add("unattributed" if not missing else "incomplete")
    if conflict:
        missing.add("partition_conflict")
    fixed, fixed_complete = tariffs.catalog.subscription(day) if general and day is not None else (None, False)
    total = None
    if ((complete or provisional) and exact is not None and not eq and not unknown and not conflict
            and (not general or fixed_complete)):
        total = exact + (fixed or 0)
    return Cost(exact, estimate, q, eq, unknown, categories, estimated_cats, unattributed,
                tuple(sorted(missing)), tuple(sorted(reasons)), fixed, fixed_complete, total)
