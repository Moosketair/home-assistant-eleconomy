"""One read-only valuation of selected evidence, exact until presentation."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction

from ..engine.model import REGIMES, SECOND, bounds, day_at
from .proofs import QUALITIES, Cell, coverage, duration, overlaps, union

UNCERTAIN = ("estimated", "unqualified")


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
    partition_excess_kwh: Fraction | None = None
    category_cost: dict | None = None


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


def _priced_cells(cells, tariffs):
    """Combine contiguous energy only inside one unchanged tariff slice.

    Never split a cell, cross a revision, change its quality or coalesce
    competing claims. The original cells still determine coverage and rank.
    """
    start = stop = 0
    i = 0
    while i < len(cells):
        begin = i
        first = cells[i]
        i += 1
        left, right = first.start, first.end
        if len(first.support) != 1:
            yield first
            continue
        if not start <= left < stop:
            day = day_at(left, tariffs.catalog.zone)
            start, stop, _ = next(row for row in tariffs.catalog.slices(day) if row[0] <= left < row[1])
        repeated = True
        while i < len(cells) and right < stop:
            c = cells[i]
            if (c.start != right or c.end > stop or len(c.support) != 1
                    or c.quality != first.quality):
                break
            repeated = repeated and c.kwh is first.kwh
            right = c.end
            i += 1
        if right == first.end:
            yield first
        else:
            quantity = first.kwh * (i-begin) if repeated else sum(c.kwh for c in cells[begin:i])
            if quantity <= 10**12:
                yield Cell(((left, right),), quantity, first.quality)
            else:
                yield from cells[begin:i]


def _allocate(groups, tariffs, *, compare):
    q = eq = Fraction()
    value = estimate = None
    categories = defaultdict(Fraction)
    estimated_categories = defaultdict(Fraction)
    category_cost = defaultdict(Fraction)
    attested = defaultdict(Fraction)
    supports = []
    missing, reasons = set(), set()
    for g in groups:
        s = g.series
        cells = g.cells
        deferred = s.category and not s.calendar and len(cells) > 1
        proved = None
        if deferred:
            # Deferred register reports have no attested distribution within
            # the observed domain. Keep their proof; do not time the kWh by it.
            support = coverage((g,))
            proved = sum((c.kwh for c in cells if c.quality not in UNCERTAIN), Fraction())
            quality = "estimated" if any(c.quality in UNCERTAIN for c in cells) else cells[0].quality
            cells = (Cell(support, sum(c.kwh for c in cells), quality),)
        elif not compare and s.role == "energy" and len(cells) > 1:
            cells = _priced_cells(cells, tariffs)
        for c in cells:
            rows = _priced(s, c, tariffs)
            cats = {r[3] for r in rows}
            known = proved if deferred else (c.kwh if c.quality not in UNCERTAIN else None)
            if len(cats) == 1 and None not in cats and s.role != "power":
                category = next(iter(cats))
                categories[category] += c.kwh
                if compare and known is not None:
                    attested[category] += known
            if compare and s.role != "power" and known is not None:
                supports.append((c.support, known, s.category))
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
            elif None not in prices and (len(prices) == 1 or c.kwh == 0):
                part = c.kwh * next(iter(prices))
                if c.quality in UNCERTAIN:
                    eq += c.kwh
                    estimate = (estimate or Fraction()) + part
                    reasons.add("energy")
                else:
                    q += c.kwh
                    value = (value or Fraction()) + part
                    if len(cats) == 1 and None not in cats:
                        category_cost[next(iter(cats))] += part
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
    return (q, eq, value, estimate, dict(categories), dict(estimated_categories), missing, reasons,
            dict(category_cost), (attested, supports))


def _support_excess(claims, reference):
    """Compare claims sharing the same measured budget without splitting cells."""
    cells = tuple((support, kwh) for support, kwh, category in reference if not category)
    covered = union(span for support, _ in cells for span in support)
    excess = Fraction()
    if not covered:
        return excess
    demand = defaultdict(Fraction)
    for support, kwh, _ in claims:
        if kwh and union((*covered, *support)) == covered:
            cover = frozenset(i for i, (spans, _) in enumerate(cells) if overlaps(support, spans))
            demand[cover] += kwh
    for cover, quantity in demand.items():
        # A narrower claim also spends this budget. Only examine covers
        # actually needed by a claim; never search combinations of partitions.
        used = quantity if len(cover) == 1 else sum(q for required, q in demand.items() if required <= cover)
        cap = sum(cells[i][1] for i in cover)
        excess = max(excess, used-cap)
    return excess


def value(view, tariffs, *, day=None, general=False, complete=False, provisional=False, valued=True,
          subscription_window=None):
    fixed, fixed_complete = (tariffs.catalog.subscription(day, window=subscription_window)
                             if general and day is not None else (None, False))
    if not valued:
        return Cost(None, None, Fraction(), Fraction(), view.kwh, {}, {}, view.kwh, ("scope",), (),
                    fixed, fixed_complete)
    variants = [(_allocate(groups, tariffs, compare=bool(view.alternative)), groups)
                for groups in (view.native, view.alternative) if groups]
    if not variants:
        variants = [(_allocate((), tariffs, compare=False), ())]
    excess = None
    if len(variants) == 2:
        native_categories, native_support = variants[0][0][-1]
        alternative, alt_support = variants[1][0][-1]
        # A category contributes its strongest lower bound, not the sum of
        # two claims to the same kWh. Distinct categories are disjoint only
        # within the same regime. This check is not a new allocation.
        bound = max(sum(max(native_categories.get(cat, 0), alternative.get(cat, 0)) for cat in regime.categories)
                    for regime in REGIMES.values())
        # The alternative can be only a subset. Its missing energy cannot
        # serve as an upper bound on the native reference.
        register_claim = (sum((c.kwh for g in view.alternative for c in g.cells), Fraction())
                          if all(g.series.role == "register" for g in view.alternative) else Fraction())
        excess = max(max(bound, register_claim)-view.kwh, _support_excess(alt_support, native_support)) or None
        if excess is not None:
            variants.pop()
    result, _ = variants[0] if len(variants) == 1 else max(variants, key=lambda pair: (
        pair[0][0], any(g.series.category for g in pair[1]),
        min((QUALITIES.index(c.quality) for g in pair[1] for c in g.cells), default=-1),
        -max((c.resolution for g in pair[1] for c in g.cells), default=0),
        tuple(g.series for g in pair[1]),
    ))
    q, eq, exact, estimate, categories, estimated_cats, missing, reasons, category_cost, _ = result
    kwh = view.kwh
    unknown = None if kwh is None else kwh-q-eq
    unattributed = None if kwh is None else kwh-sum(categories.values())
    if kwh and not q:  # no misleading zero subtotal on a positive, unpriced amount
        exact = None
    if unknown:
        missing.add("unattributed" if not missing else "incomplete")
    if excess is not None:
        missing.add("partition_conflict")
    total = None
    if ((complete or provisional) and exact is not None and not eq and not unknown and excess is None
            and (not general or fixed_complete)):
        total = exact + (fixed or 0)
    return Cost(exact, estimate, q, eq, unknown, categories, estimated_cats, unattributed,
                tuple(sorted(missing)), tuple(sorted(reasons)), fixed, fixed_complete, total, excess, category_cost)
