"""One read-only valuation of selected evidence, exact until presentation."""

from bisect import bisect_left, bisect_right
from collections import defaultdict, deque
from dataclasses import dataclass, field, replace
from fractions import Fraction
from itertools import product

from ..engine.model import REGIMES, SECOND, bounds, day_at
from ..engine.tariffs import COLORS
from .proofs import QUALITIES, Cell, Group, Series, View, coverage, duration, gaps, overlaps, union

UNCERTAIN = ("estimated", "unqualified", "statistical")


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
    energy_minimum: Fraction | None = None
    energy_maximum: Fraction | None = None
    estimated_category_cost: dict | None = None
    priced_proof: tuple[Group, ...] = field(default=(), repr=False, compare=False)

    @property
    def energy_status(self):
        """Quality of the valued evidence, independently of civil coverage and fees."""
        if self.partition_excess_kwh is not None:
            return "conflict"
        if self.justified is None and self.estimated is None:
            return "unavailable"
        if self.missing or self.unpriced_kwh != 0:
            return "partial"
        if self.estimated is not None or self.estimation_reasons:
            return "estimated"
        return "complete"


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


def _calendar_categories(rate, calendar):
    if rate.contract is None:
        return (None,)
    categories = REGIMES[rate.contract.regime].categories
    if rate.category and (calendar or rate.contract.regime == "base"):
        return (rate.category,)
    if calendar and rate.segment:
        return tuple(cat for cat in categories if cat.endswith("_" + rate.segment[1]))
    return categories


def _applicable(series, rate):
    allowed = _calendar_categories(rate, series.calendar or bool(series.category))
    if series.category and rate.contract:
        return (series.category,) if series.category in allowed else ()
    return allowed


def _priced(s, c, tariffs, possible_support=None):
    rows = []
    for left, right in c.support:
        for a, b, rate in tariffs.slices(left, right):
            contract = rate.contract
            if s.category and c.kwh and not _applicable(s, rate):
                continue
            if (s.category and c.kwh and contract and possible_support is not None
                    and not overlaps(((a, b),), possible_support)):
                continue
            category = s.category or (
                rate.category if s.calendar or (contract and contract.regime == "base") else None)
            price = None
            possible = {None}
            if contract and category in REGIMES[contract.regime].categories:
                price = contract.prices.get(category)
                possible = {price}
            elif contract and category is None:
                possible = {contract.prices.get(name) for name in _calendar_categories(rate, s.calendar)}
                if len(possible) == 1:
                    price = next(iter(possible))
            rows.append((a, b, rate.contract, category, price, possible))
    return rows


def bridge_ceiling(view, tariffs, start, end):
    """Upper bound for a strict subwindow, without allocating its energy."""
    maximum = Fraction()
    for group in view.native:
        for cell in group.cells:
            support = tuple((max(a, start), min(b, end)) for a, b in cell.support if a < end and start < b)
            if not support:
                continue
            if cell.quality not in ("measured", "corrected"):
                return None
            possible = set().union(*(row[5] for row in _priced(group.series, Cell(support, cell.kwh), tariffs)))
            if not cell.kwh:
                continue
            if not possible or None in possible:
                return None
            maximum += cell.kwh * Fraction(max(possible))
    return maximum


def _proof_cells(group):
    """A deferred register has one support, but each quality retains its own kWh."""
    series, cells = group.series, group.cells
    # Explicitly attached fragments retain their own attested support, even
    # when the series does not authorize calendar-based category assignment.
    if not (series.role == "register" and not series.calendar and len(cells) > 1):
        return cells
    support = coverage((group,))
    totals = defaultdict(Fraction)
    for cell in cells:
        totals[cell.quality] += cell.kwh
    return tuple(Cell(support, kwh, quality) for quality, kwh in totals.items())


@dataclass
class _Budget:
    quantities: dict
    measured: dict
    uncertain: set

    def excess(self, *claims):
        # A model is neither a measured ceiling nor a measured demand. It
        # leaves only its own support open, including when its value is zero.
        if not self.uncertain and len(claims) == 1:
            return _quantity_shortfall(self.measured, claims[0].measured)
        required = defaultdict(Fraction)
        for claim in claims:
            for domains, kwh in claim.measured.items():
                if self.uncertain.isdisjoint(domains):
                    required[domains] += kwh
        return _quantity_shortfall(self.measured, required)


def _tariff_budget(quantities, edges, rates, colors, categories):
    measured = defaultdict(Fraction)
    estimates = defaultdict(Fraction)
    uncertain = set()
    for series, cell in quantities:
        attested = cell.quality in ("measured", "corrected")
        if attested and not cell.kwh:
            continue
        possible = set()
        for left, right in cell.support:
            for i in range(bisect_left(edges, left), min(len(rates), bisect_left(edges, right))):
                rate = rates[i]
                key = (i, series.category, series.calendar)
                if key not in categories:
                    allowed = _applicable(series, rate)
                    color = colors.get(rate.segment[0]) if rate.segment else None
                    if color:
                        allowed = tuple(cat for cat in allowed if cat.startswith(color + "_"))
                    categories[key] = tuple((i, cat) for cat in allowed)
                possible.update(categories[key])
        domains = frozenset(possible)
        if attested:
            measured[domains] += cell.kwh
        else:
            uncertain.update(domains)
            if cell.kwh:
                estimates[domains] += cell.kwh
    total = measured
    if estimates:
        total = measured.copy()
        for domains, qty in estimates.items():
            total[domains] += qty
    return _Budget(total, measured, uncertain)


def tariff_budgets(slices, *proofs):
    """Compare proofs on common time intervals, with one colour per Tempo day."""
    quantities = [tuple((g.series, c) for g in groups for c in _proof_cells(g)) for groups in proofs]
    start, end = slices[0][0], slices[-1][1]
    marks = {edge for left, right, _ in slices for edge in (left, right)}
    for proof in quantities:
        for _, cell in proof:
            marks.update(edge for left, right in cell.support for edge in (left, right) if start < edge < end)
    edges = sorted(marks)
    starts = [left for left, _, _ in slices]
    rates = [slices[bisect_right(starts, edge)-1][2] for edge in edges[:-1]]
    tempo_claims = union(span for proof in quantities for series, cell in proof
                         if cell.kwh and series.category in REGIMES["tempo"].categories for span in cell.support)
    labels = sorted({rate.segment[0] for left, right, rate in slices
                     if rate.segment and rate.category is None and overlaps(((left, right),), tempo_claims)})
    for chosen in product(COLORS, repeat=len(labels)):
        colors = dict(zip(labels, chosen))
        categories = {}
        yield tuple(_tariff_budget(proof, edges, rates, colors, categories) for proof in quantities)


def quantities_fit(available, required):
    """Check that the claims can share one budget; do not infer an allocation.

    Keys are sets of possible domains. A None budget has no domain restriction.
    Rerouting an earlier claim is allowed, but spending a budget twice is not.
    """
    return not _quantity_shortfall(available, required)


def _quantity_shortfall(available, required, *, refinement=None):
    """Optionally retain a feasible intersection for a further compatibility test.

    This witness is never used to assign a price, a quality or a time to energy.
    """
    need = sum(required.values())
    if not need or available.get(None, 0) >= need:
        if refinement is not None:
            refinement.update(available)
        return 0
    if (all(domains is not None and len(domains) <= 1 for domains in available)
            and all(len(domains) <= 1 for domains in required)):
        if refinement is not None:
            refinement.update(available)
        return sum(max(0, kwh - (available.get(domains, 0) if domains else 0))
                   for domains, kwh in required.items())
    source, sink = 0, 1
    edges = defaultdict(dict)

    def connect(left, right, capacity, used=0):
        edges[left][right] = capacity-used
        edges[right][left] = used

    budgets = [(domains, kwh) for domains, kwh in available.items() if kwh]
    by_domain = defaultdict(list)
    for i, (domains, kwh) in enumerate(budgets, start=2):
        connect(i, sink, kwh)
        for domain in (None,) if domains is None else domains:
            by_domain[domain].append(i)
    for j, (claim, kwh) in enumerate(required.items(), start=2+len(budgets)):
        if not kwh:
            continue
        candidates = set(by_domain[None])
        for domain in claim:
            candidates.update(by_domain[domain])
        remaining = kwh
        for i in candidates:
            # Start with direct matches. The same residual paths below can
            # undo them if another claim needs that capacity.
            spent = min(remaining, edges[i][sink])
            connect(j, i, kwh, spent)
            edges[i][sink] -= spent
            edges[sink][i] += spent
            remaining -= spent
        connect(source, j, kwh, kwh-remaining)
        need -= kwh-remaining
    while need:
        previous = {source: None}
        queue = deque((source,))
        while queue and sink not in previous:
            node = queue.popleft()
            for other, capacity in edges[node].items():
                if capacity > 0 and other not in previous:
                    previous[other] = node
                    queue.append(other)
        if sink not in previous:
            return need
        path = []
        node = sink
        while node != source:
            left = previous[node]
            path.append((left, node))
            node = left
        amount = min(edges[left][right] for left, right in path)
        for left, right in path:
            edges[left][right] -= amount
            edges[right][left] += amount
        need -= amount
    if refinement is not None:
        for i, (domains, _) in enumerate(budgets, start=2):
            if edges[i][sink]:
                refinement[domains] += edges[i][sink]
        for j, claim in enumerate(required, start=2+len(budgets)):
            for i in edges[j]:
                if i != source and edges[i][j]:
                    refinement[claim & budgets[i-2][0]] += edges[i][j]
    return 0


def _refine(budget, claims):
    if not claims or budget == claims:
        return budget
    witness = defaultdict(Fraction)
    if not _quantity_shortfall(budget, claims, refinement=witness):
        return witness
    return None


def _saturates(amounts, columns):
    """Can nonnegative quantities on the allowed intersections fill every row?

    Sparse rational simplex, starting with unused capacity as the basis. Maximize
    the sum of consumed capacities: equality with their sum means every margin
    is met. Bland's rule breaks both ties, including zero-length pivots.
    """
    rows = {len(columns)+i: (qty, {}) for i, qty in enumerate(amounts)}
    gain = {}
    for j, column in enumerate(columns):
        gain[j] = len(column)
        for i in column:
            rows[len(columns)+i][1][j] = Fraction(1)

    def subtract(row, pivot, factor):
        for j, coefficient in pivot.items():
            result = row.get(j, 0) - factor * coefficient
            if result:
                row[j] = result
            else:
                row.pop(j, None)

    remaining = sum(amounts)
    while remaining:
        entering = min((j for j, benefit in gain.items() if benefit > 0), default=None)
        if entering is None:
            return False
        step, leaving = min((qty / row[entering], i) for i, (qty, row) in rows.items()
                            if row.get(entering, 0) > 0)
        _, pivot = rows.pop(leaving)
        divisor = pivot.pop(entering)
        pivot[leaving] = 1
        pivot = {j: coefficient / divisor for j, coefficient in pivot.items()}
        for i, (qty, row) in rows.items():
            if entering in row:
                factor = row.pop(entering)
                subtract(row, pivot, factor)
                rows[i] = (qty - factor * step, row)
        rows[entering] = (step, pivot)
        benefit = gain.pop(entering)
        remaining -= benefit * step
        subtract(gain, pivot, benefit)
    return True


def _simultaneous_fit(pairs):
    """One variable per distinct combination of margins sharing a real slot.

    It spends one general quantity and either no branch (the residue) or one
    branch, on both of their descriptions. Never use a solution as evidence.
    """
    amounts = []

    def intersections(native, priced):
        indices = []
        for budget in (native,) if native == priced else (native, priced):
            by_slot = defaultdict(list)
            for domains, qty in budget.items():
                for slot in domains:
                    by_slot[slot].append(len(amounts))
                amounts.append(qty)
            indices.append(by_slot)
        for slot in indices[0]:
            for combination in product(*(index.get(slot, ()) for index in indices)):
                yield slot, combination

    reference = defaultdict(list)
    columns = {}
    for slot, margin in intersections(*pairs[0]):
        reference[slot].append(margin)
        columns[margin] = None
    for pair in pairs[1:]:
        for slot, member in intersections(*pair):
            for margin in reference.get(slot, ()):
                columns[margin + member] = None
    return _saturates(amounts, columns)


def _joint_fit(pairs):
    """Spend branch energy just once against BOTH descriptions of the whole."""
    whole, *branches = pairs
    reference = _refine(*whole)
    if reference is None:
        return False
    demand = defaultdict(Fraction)
    for pair in branches:
        joint = _refine(*pair)
        if joint is None:
            return False
        for domains, kwh in joint.items():
            demand[domains] += kwh
    # First reconcile each meter with itself. A successful flow on these
    # intersections is a witness; a failed one may only reject that witness.
    if quantities_fit(reference, demand):
        return True
    for side in (0, 1):
        margin = defaultdict(Fraction)
        for pair in branches:
            for domains, kwh in pair[side].items():
                margin[domains] += kwh
        if not quantities_fit(whole[side], margin):
            return False
    # No contradiction on either margin alone. Check all margins together
    # before withholding the price, even when several meters admit cycles.
    return True if _simultaneous_fit(pairs) else None


def residual_fit(slices, proofs, *, with_cost):
    """Return physical consistency and whether the priced subtraction is proved."""
    groups = []
    indices = []
    for native, priced in proofs:
        i = len(groups)
        groups.append(native)
        if priced is not native:
            groups.append(priced)
        indices.append((i, len(groups)-1))
    physical = False
    priced_fit = False
    for budgets in tariff_budgets(slices, *groups):
        reference, *branches = (budgets[i] for i, _ in indices)
        if reference.excess(*branches):
            continue
        physical = True
        if not with_cost:
            return True, None
        pairs = [(budgets[i].quantities, budgets[j].quantities) for i, j in indices]
        if all(i == j for i, j in indices) and all(b.quantities is b.measured and not b.uncertain for b in budgets):
            return True, True
        fit = _joint_fit(pairs)
        if fit:
            return True, True
        if fit is None:
            priced_fit = None
    return physical, priced_fit


def scenario_cost(mix, contract, day, tariffs, *, observed=None):
    """Value a target profile only if it can extend the admitted evidence."""
    if mix is None:
        return None, "comparable"
    support = (bounds(day, tariffs.catalog.zone),)
    if contract.regime == "tempo":
        # A historical colour is never a prediction. Reuse an HP/HC mix
        # only when the target determines one colour per occupied period.
        rates = [rate for _, _, rate in tariffs.slices(*support[0])]
        profile = defaultdict(Fraction)
        for category, kwh in mix.items():
            if not kwh:
                continue
            period = category.rsplit("_", 1)[-1]
            targets = {r.category for r in rates if r.segment and r.segment[1] == period}
            if len(targets) != 1 or None in targets:
                return None, "missing_price"
            profile[next(iter(targets))] += kwh
        mix = profile
    if observed and not _scenario_fits(mix, contract, support, tariffs, observed):
        return None, "observed_exceeds_forecast"
    groups = tuple(Group(Series("scenario", 0, role="energy" if cat == "base" else "register",
                                category="" if cat == "base" else cat, calendar=False),
                         (Cell(support, kwh, quality="estimated"),)) for cat, kwh in mix.items() if kwh)
    if not groups:
        return Fraction(), None
    cost = value(View(groups), tariffs)
    return (None, "missing_price") if cost.unpriced_kwh else (cost.estimated, None)


def _scenario_fits(mix, contract, support, tariffs, row):
    if row["pending"] or row["tariff_conflict"] is not None or row["quality"] == "estimated_power":
        return False
    if row["kwh"] is None:
        return True
    _, native, priced = row["_tariff_proofs"]
    # A linked valuation may only price part of a native block. Do not claim
    # a profile extends both unless the two descriptions coincide.
    if native != priced or "allocation" in row["estimation_reasons"]:
        return False
    remaining = sum(mix.values()) - row["kwh"]
    uncovered = tuple(gaps(row["_support"], *support[0]))
    if remaining < 0 or (remaining and not uncovered):
        return False
    if contract.regime == "base":
        return True   # the only category has the same price on the target day
    required = defaultdict(Fraction)
    if remaining:
        allowed = frozenset(rate.category for left, right in uncovered
                            for _, _, rate in tariffs.slices(left, right) if rate.category is not None)
        required[allowed] += remaining
    for group in native:
        series = group.series
        cells = _proof_cells(group)
        if series.role == "energy" and len(cells) > 1:
            cells = _priced_cells(cells, tariffs)
        for cell in cells:
            if not cell.kwh:
                continue
            valid = set()
            for left, right, _, category, _, prices in _priced(series, cell, tariffs):
                if None in prices:
                    return False
                rate = next(tariffs.slices(left, right))[2] if category is None else None
                valid.update((category,) if category else _calendar_categories(rate, True))
            required[frozenset(valid)] += cell.kwh
    return quantities_fit({frozenset({cat}): qty for cat, qty in mix.items()}, required)


def scenario_residual(row):
    """Conditional midpoint of the native blocks' actual dated cost range."""
    _, native, priced = row["_tariff_proofs"]
    lower, upper = row["energy_minimum"], row["energy_maximum"]
    if native != priced or lower is None or upper is None or row["estimated_energy"] is not None:
        return None
    return (lower + upper) / 2 - (row["energy"] or 0)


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


def _allocate(groups, tariffs, possible_support=None):
    q = eq = Fraction()
    value = estimate = None
    minimum = maximum = None
    unbounded = False
    categories = defaultdict(Fraction)
    estimated_categories = defaultdict(Fraction)
    category_cost = defaultdict(Fraction)
    estimated_category_cost = defaultdict(Fraction)
    missing, reasons = set(), set()
    for g in groups:
        s = g.series
        cells = _proof_cells(g)
        if s.role == "energy" and len(cells) > 1:
            cells = _priced_cells(cells, tariffs)
        for c in cells:
            rows = _priced(s, c, tariffs, possible_support)
            cats = {r[3] for r in rows}
            if len(cats) == 1 and None not in cats and s.role != "power":
                category = next(iter(cats))
                categories[category] += c.kwh
            prices = {r[4] for r in rows}
            possible = set().union(*(r[5] for r in rows))
            exact_price = prices and None not in prices and (len(prices) == 1 or c.kwh == 0)
            # Missing segments may contribute non-negative consumption. They
            # do not contribute a lower bound or close the upper bound.
            if c.quality in ("measured", "corrected") and s.role != "power":
                if None not in possible and possible:
                    minimum = (minimum or Fraction()) + c.kwh * Fraction(min(possible))
                    maximum = (maximum or Fraction()) + c.kwh * Fraction(max(possible))
                elif c.kwh:
                    unbounded = True
            elif c.quality != "declared" or not exact_price:
                unbounded = True
            if s.role == "power":
                # This splits the already-estimated rectangle, not a measured
                # delta. Every selected cell is a constant-power model.
                for a, b, _, category, price, _ in rows:
                    part = c.kwh * (b-a) / duration(c.support)
                    if price is None:
                        missing.add("price")
                        continue
                    eq += part
                    amount = part * Fraction(price)
                    estimate = (estimate or Fraction()) + amount
                    reasons.add("energy")
                    if category:
                        estimated_categories[category] += part
                        estimated_category_cost[category] += amount
            elif exact_price:
                part = c.kwh * Fraction(next(iter(prices)))
                if c.quality in UNCERTAIN:
                    eq += c.kwh
                    estimate = (estimate or Fraction()) + part
                    reasons.add("energy")
                    if len(cats) == 1 and None not in cats:
                        estimated_category_cost[next(iter(cats))] += part
                else:
                    q += c.kwh
                    value = (value or Fraction()) + part
                    if c.quality == "declared":
                        # The declaration fixes this expense at a unique
                        # price; it cannot bound an unpriced allocation.
                        minimum = (minimum or Fraction()) + part
                        maximum = (maximum or Fraction()) + part
                    if len(cats) == 1 and None not in cats:
                        category_cost[next(iter(cats))] += part
            elif (c.kwh and c.index and c.end-c.start <= 600 * SECOND and len(rows) == 2
                  and rows[0][2] == rows[1][2] and None not in cats and len(cats) == 2
                  and None not in prices
                  and day_at(c.start, tariffs.catalog.zone) == day_at(c.end, tariffs.catalog.zone)
                  and c.start > bounds(day_at(c.start, tariffs.catalog.zone), tariffs.catalog.zone)[0]):
                for a, b, _, category, price, _ in rows:
                    part = c.kwh * (b-a) / (c.end-c.start)
                    amount = part * Fraction(price)
                    estimate = (estimate or Fraction()) + amount
                    estimated_categories[category] += part
                    estimated_category_cost[category] += amount
                eq += c.kwh
                reasons.add("allocation")
            else:
                missing.add("price" if None in prices else "indivisible")
    return Cost(value, estimate, q, eq, None, dict(categories), dict(estimated_categories), None,
                tuple(sorted(missing)), tuple(sorted(reasons)), category_cost=dict(category_cost),
                energy_minimum=minimum, energy_maximum=None if unbounded else maximum,
                estimated_category_cost=dict(estimated_category_cost), priced_proof=groups)


def _compatible(view, tariffs):
    """Distinguish a rejected model from a contradiction established by measurements."""
    slices = tuple(tariffs.slices(view.support[0][0], view.support[-1][1]))
    excess = None
    for native, offered in tariff_budgets(slices, view.native, view.alternative):
        if quantities_fit(native.quantities, offered.quantities):
            return True, None
        mismatch = native.excess(offered)
        excess = mismatch if excess is None else min(excess, mismatch)
    return False, excess or None


def _rank(cost):
    groups = cost.priced_proof
    return (cost.justified_kwh, cost.estimated_kwh, cost.justified is not None,
            not cost.missing, cost.estimated is None, any(g.series.category for g in groups),
            min((QUALITIES.index(c.quality) for g in groups for c in g.cells), default=-1),
            -max((c.resolution for g in groups for c in g.cells), default=0),
            tuple(g.series for g in groups))


def _evidence_blocks(native, alternative, tariffs):
    """Connected components of actual supports, with one vertex per whole cell."""
    entries = []
    for side, groups in enumerate((native, alternative)):
        for group in groups:
            series = group.series
            for c in _proof_cells(group):
                # The attachment cannot consume native quantity in a tariff
                # slice that excludes its category. Keep its original proof
                # and the one vertex for its whole, possibly opaque, delta.
                support = (union((a, b) for a, b, *_ in _priced(series, c, tariffs))
                           if series.role == "partition" and series.category else c.support)
                entries.append((side, Group(series, (c,)), support))
    parents = list(range(len(entries)))

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    # Sweep intervals, not envelopes. The interval extending furthest right
    # overlaps each new arrival until a gap. All spans of a cell already
    # share one vertex, so no cut can split or duplicate its quantity.
    spans = ((a, b, i) for i, (_, _, support) in enumerate(entries) for a, b in support)
    stop = None
    for left, right, i in sorted(spans):
        if stop is not None and left < stop:
            parents[root(i)] = root(active)
        if stop is None or right > stop:
            stop, active = right, i
    blocks = defaultdict(lambda: ([], [], []))
    for i, (side, group, support) in enumerate(entries):
        block = blocks[root(i)]
        block[side].append(group)
        if side and group.cells[0].quality in ("measured", "corrected"):
            block[2].extend(support)
    return blocks.values()


def _contributions(groups):
    """Separate transferable quantities from required coverage evidence.

    Only an explicitly attached subset makes no claim to full coverage.
    Its empty fragments cannot connect proofs. A full description (native,
    reconciled curve or register set) needs every interval, including zeros.
    """
    occupied, empty = [], []
    for group in groups:
        cells = _proof_cells(group)
        if positive := tuple(c for c in cells if c.kwh):
            occupied.append(Group(group.series, positive))
        if group.series.role != "partition":
            if zeros := tuple(c for c in cells if not c.kwh):
                empty.append(Group(group.series, zeros))
    return tuple(occupied), tuple(empty)


def _select_cost(view, native, tariffs):
    """Choose one valuation per independently replaceable block of evidence."""
    alternative, empty = _contributions(view.alternative)
    if not alternative and not empty:
        return native
    occupied, native_empty = _contributions(view.native)
    retained = native_empty + empty
    # Only an attested zero excludes a revision from a deferred register.
    possible = union(span for group in view.native for c in _proof_cells(group)
                     if c.kwh or c.quality not in ("measured", "corrected") for span in c.support)
    offered = _allocate(alternative + retained, tariffs, possible)
    best = max((native, offered), key=_rank)
    if best.justified_kwh == view.kwh:
        return best
    # A linked subset can replace whole cells, never part of an opaque
    # native support. Disjoint blocks need not choose the same description.
    if any(group.series.category for group in view.native):
        return best
    blocks = _evidence_blocks(occupied, alternative, tariffs)
    if len(blocks) == 1:
        return best
    selected = []
    for original, matching, attested in blocks:
        # A subset confined to only one part of a disconnected native
        # support cannot replace that entire opaque proof in a composition.
        # It remains independently eligible as the linked option above.
        domains = coverage(original)
        attested = union(attested)
        if matching and (len(domains) == 1 or all(overlaps((span,), attested) for span in domains)):
            options = (_allocate(tuple(original), tariffs), _allocate(tuple(matching), tariffs, possible))
            selected.extend(max(options, key=_rank).priced_proof)
        else:
            selected.extend(original)
    return max((best, _allocate(tuple(selected)+retained, tariffs, possible)), key=_rank)


def value(view, tariffs, *, day=None, general=False, complete=False, provisional=False, valued=True,
          subscription_window=None):
    fixed, fixed_complete = (tariffs.catalog.subscription(day, window=subscription_window)
                             if general and day is not None else (None, False))
    if not valued:
        return Cost(None, None, Fraction(), Fraction(), view.kwh, {}, {}, view.kwh, ("scope",), (),
                    fixed, fixed_complete)
    result = native = _allocate(view.native, tariffs)
    excess = None
    if view.alternative and view.support:
        compatible, excess = _compatible(view, tariffs)
        if compatible:
            result = _select_cost(view, native, tariffs)
    q, eq = result.justified_kwh, result.estimated_kwh
    exact = result.justified
    missing = set(result.missing)
    # Even if the chosen ventilation prices only a subset, the native
    # physical reference still establishes its own floor. Never add the two.
    minimum = max((x for x in (native.energy_minimum, result.energy_minimum) if x is not None), default=None)
    kwh = view.kwh
    unknown = None if kwh is None else kwh-q-eq
    unattributed = None if kwh is None else kwh-sum(result.categories.values())
    if kwh and not q:  # no misleading zero subtotal on a positive, unpriced amount
        exact = None
    if unknown:
        missing.add("unattributed" if not missing else "incomplete")
    if excess is not None:
        missing.add("partition_conflict")
    reasons = result.estimation_reasons
    # A better breakdown may replace a model of *allocation*, never the
    # quality of the physical reference on which that breakdown depends.
    if result is not native and any(c.quality in UNCERTAIN for g in view.native for c in g.cells):
        reasons = tuple(sorted({*reasons, "energy"}))
    cost = Cost(exact, result.estimated, q, eq, unknown, result.categories, result.estimated_categories,
                unattributed, tuple(sorted(missing)), reasons, fixed, fixed_complete,
                partition_excess_kwh=excess, category_cost=result.category_cost, energy_minimum=minimum,
                energy_maximum=native.energy_maximum, estimated_category_cost=result.estimated_category_cost,
                priced_proof=result.priced_proof)
    if (complete or provisional) and (not general or fixed_complete) and cost.energy_status == "complete":
        return replace(cost, total=exact + (fixed if general else 0))
    return cost
