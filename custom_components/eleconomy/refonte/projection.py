"""Small projections made at import time. No device interval is stored."""

from calendar import monthrange
from datetime import date, datetime, timedelta

from .tariff import ONE, PARIS, UNIT, active, bounds, price_day

# energy, coverage, known energy cost, unpriced seconds, HP/HC energy, HP/HC cost
EMPTY_DEVICE = (0, 0, None, 0, 0, 0, 0, 0)


def device_day(day, measured, rate):
    totals, _ = price_day(day, measured, rate)
    return [totals["energy"], totals["seconds"],
            totals["cost"] if totals["seconds"] > totals["unpriced"] else None,
            totals["unpriced"], totals["hp"], totals["hc"], totals["hp_cost"], totals["hc_cost"]]


def device_fields(row):
    # A 0.2.0b1 aggregate only contains kWh and elapsed seconds.
    if len(row) == 2:
        return [row[0], row[1], None, row[1], 0, 0, 0, 0]
    return row


def correct_device(row, previous, rate):
    """Reuse measured bands only while their calendar still applies."""
    energy, seconds, _, unpriced, hp, hc, *_ = device_fields(row)
    if previous == rate:
        return row
    if rate and rate.hc is None:
        return [energy, seconds, (energy * rate.hp + UNIT // 2) // UNIT, 0, 0, 0, 0, 0]
    if (not rate or not previous or previous.hc is None or
            previous.slots != rate.slots or unpriced == seconds):
        return [energy, seconds]  # The original time distribution is unavailable.
    hp_cost = (hp * rate.hp + UNIT // 2) // UNIT
    cost = (hp * rate.hp + hc * rate.hc + UNIT // 2) // UNIT
    return [energy, seconds, cost, unpriced, hp, hc, hp_cost, cost - hp_cost]


def add_device(accumulator, row):
    # Keep this hot path small for a year of daily device aggregates.
    energy, seconds, cost, unpriced, hp, hc, hp_cost, hc_cost = device_fields(row)
    accumulator[0] += energy
    accumulator[1] += seconds
    if cost is not None:
        accumulator[2] = (accumulator[2] or 0) + cost
    accumulator[3] += unpriced
    accumulator[4] += hp
    accumulator[5] += hc
    accumulator[6] += hp_cost
    accumulator[7] += hc_cost


def cycle_start(day, start_day, offset=0):
    month_index = day.year * 12 + day.month - 1 + offset
    year, month = divmod(month_index, 12)
    month += 1
    return date(year, month, min(start_day, monthrange(year, month)[1]))


def billing_cycle(day, start_day):
    first = cycle_start(day, start_day)
    if first > day:
        first = cycle_start(day, start_day, -1)
    return first, cycle_start(first, start_day, 1) - ONE


def days_between(first, last):
    return (first + timedelta(days=i) for i in range((last-first).days + 1))


def card(first, last, cost=None, subscription=None, incomplete=False):
    amount = None if cost is None and subscription is None else (cost or 0) + (subscription or 0)
    return dict(first=str(first), last=str(last), amount=amount, cost=cost,
                subscription=subscription, incomplete=incomplete, comparison=None)


def empty_projection(today, start_day=1):
    first, last = billing_cycle(today, start_day)
    return dict(day=str(today), energy=None, spending=None,
                estimate=dict(month=today.strftime("%Y-%m"), amount=None, days=0),
                overview=dict(day=card(today, today), cycle=card(first, last), estimate=card(first, last)))


def known_card(first, through, last, summaries, now):
    costs, fees = [], []
    incomplete = False
    for day in days_between(first, through):
        row = summaries.get(day, {})
        start, stop = bounds(day)
        elapsed = max(0, min(stop, now) - start)
        seconds, unpriced = row.get("seconds", 0), row.get("unpriced", 0)
        subscription = row.get("subscription")
        if seconds > unpriced:
            costs.append(row["cost"])
        if subscription is not None:
            fees.append(subscription)
        incomplete |= seconds < elapsed or unpriced > 0 or subscription is None
    return card(first, last, sum(costs) if costs else None, sum(fees) if fees else None, incomplete)


def complete(row):
    return bool(row and row["seconds"] == row["duration"] and row["unpriced"] == 0
                and row["subscription"] is not None)


def covered_through(day, row, now):
    """Return the end of today's contiguous, priced series, if available."""
    start, end = bounds(day)
    if not row or row.get("subscription") is None or row["unpriced"]:
        return None
    observed = row["observed"]
    if start < observed <= min(end, now) and row["seconds"] == observed - start:
        return observed
    return None


def priced_window(first, last, summaries, graph, cutoff=None):
    """Use stored prices and require every compared instant to be covered."""
    total = 0
    for day in days_between(first, last):
        row = summaries.get(day)
        if cutoff is not None and day == last:
            start, end = bounds(day)
            if not row or row["subscription"] is None or not start < cutoff <= end:
                return None
            if covered_through(day, row, cutoff) == cutoff:
                return total + row["cost"] + row["subscription"]
            if cutoff == end and complete(row):
                return total + row["cost"] + row["subscription"]
            if set(row.get("sources", ())) & {"daily", "xlsx_daily"}:
                return None  # The underlying raw series did not win this day.
            cursor = start
            part = row["subscription"]
            for left, right, _, _, _, cost in graph(day):
                if cursor == cutoff:
                    break
                if left != cursor or right > cutoff or cost is None:
                    return None
                cursor = right
                part += cost
            return total + part if cursor == cutoff else None
        if not complete(row):
            return None
        total += row["cost"] + row["subscription"]
    return total


def difference(amount, previous, first, last, at=None):
    if amount is None or previous is None:
        return None
    return dict(delta=amount-previous, first=str(first), last=str(last), at=at)


def same_stage(previous_last, first, previous, last, cutoff, summaries, graph):
    target = previous + (last - first)
    if target > previous_last:
        return None  # The previous period ends before this stage.
    clock = datetime.fromtimestamp(cutoff, PARIS)
    # A midnight cutoff is the *end* of the selected day. Do not silently use
    # midnight of the reference day, or reuse a day with different DST elapsed time.
    start, end = bounds(last)
    other_start, other_end = bounds(target)
    if cutoff == end:
        other_cutoff = other_end
        at = None
    else:
        local = clock.replace(year=target.year, month=target.month, day=target.day)
        other_cutoff = int(local.timestamp())
        at = clock.strftime("%H:%M")
    if (cutoff-start != other_cutoff-other_start or
            cutoff-bounds(first)[0] != other_cutoff-bounds(previous)[0]):
        return None
    this_cost = priced_window(first, last, summaries, graph, cutoff)
    other_cost = priced_window(previous, target, summaries, graph, other_cutoff)
    return difference(this_cost, other_cost, previous, target, at)


def month_projection(today, rates, summaries, *, start_day, now, graph):
    """Project the current cycle at write time using only stored measurements."""
    first, last = billing_cycle(today, start_day)
    before_first, before_last = billing_cycle(first - ONE, start_day)
    current = empty_projection(today, start_day)
    overview = current["overview"]
    overview["day"] = known_card(today, today, today, summaries, now)
    overview["cycle"] = known_card(first, today, last, summaries, now)
    row = summaries.get(today)
    if row and row["seconds"]:
        current["energy"] = row["energy"]
        if row["subscription"] is not None and not row["unpriced"]:
            current["spending"] = row["cost"] + row["subscription"]
    if cutoff := covered_through(today, row, now):
        yesterday = today - ONE
        overview["day"]["comparison"] = same_stage(
            yesterday, today, yesterday, today, cutoff, summaries, graph)
        overview["cycle"]["comparison"] = same_stage(
            before_last, first, before_first, today, cutoff, summaries, graph)
    measured = [summaries[day]["cost"] for day in days_between(first, today - ONE)
                if complete(summaries.get(day))]
    estimate = current["estimate"]
    estimate["days"] = len(measured)
    if len(measured) < 2:
        return current
    fees = 0
    for day in days_between(first, last):
        contract = active(rates, day)
        if contract is None:
            return current
        fees += contract.subscription(day)
    count = (last-first).days + 1
    forecast = (sum(measured) * count + len(measured) // 2) // len(measured)
    # Display a total still attainable when today's measured spending alone
    # has already taken the cycle beyond the daily-average forecast.
    cost = max(forecast, overview["cycle"]["cost"] or 0)
    overview["estimate"] = card(first, last, cost, fees)
    estimate["amount"] = overview["estimate"]["amount"]
    if len(measured) == (today-first).days:
        previous = priced_window(before_first, before_last, summaries, graph)
        overview["estimate"]["comparison"] = difference(estimate["amount"], previous, before_first, before_last)
    return current
