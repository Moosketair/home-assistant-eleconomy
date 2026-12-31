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
    year = card(today.replace(month=1, day=1), today)
    year["comparison_status"] = "insufficient_current"
    return dict(day=str(today), energy=None, spending=None, day_complete=False,
                spending_yesterday=None, spending_cycle=None, spending_year=None,
                estimate=dict(month=today.strftime("%Y-%m"), amount=None, days=0),
                overview=dict(day=card(today, today), cycle=card(first, last), estimate=card(first, last), year=year))


def projection_for_day(snapshot, today, start_day):
    if snapshot.get("day") == str(today) and "overview" in snapshot:
        return snapshot
    current = empty_projection(today, start_day)
    # Between midnight and the first write, yesterday may already have a
    # whole-day total. Never carry a partial day or an older bill forward.
    if snapshot.get("day") == str(today - ONE) and snapshot.get("day_complete"):
        current["spending_yesterday"] = snapshot["spending"]
    # Keep known amounts for the same period pending the first write of the day.
    if snapshot.get("day", str(today)) < str(today) and "overview" in snapshot:
        previous_cycle = snapshot["overview"]["cycle"]
        if previous_cycle["first"] == current["overview"]["cycle"]["first"]:
            current["spending_cycle"] = previous_cycle["amount"]
            current["overview"]["cycle"] = dict(previous_cycle, comparison=None, incomplete=True)
        if snapshot["day"][:4] == current["day"][:4]:
            current["spending_year"] = snapshot.get("spending_year")
            if previous_year := snapshot["overview"].get("year"):
                current["overview"]["year"] = dict(previous_year, last=str(today), incomplete=True,
                                                    comparison=None, comparison_status="insufficient_current")
    return current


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


def year_card(today, summaries, *, today_incomplete):
    """Use stored daily amounts, aligning finished days by Paris month and day."""
    first = today.replace(month=1, day=1)
    elapsed = (today - first).days
    current = {day: row for day, row in summaries.items() if first <= day <= today}
    costs = [cost for cost, _, _ in current.values() if cost is not None]
    fees = [fee for _, fee, _ in current.values() if fee is not None]
    complete_days = sum(full for day, (_, _, full) in current.items() if day < today)
    result = card(first, today, sum(costs) if costs else None, sum(fees) if fees else None,
                  today_incomplete or complete_days < elapsed)

    pairs = []
    current_count = reference_count = aligned = 0
    for day in days_between(first, today - ONE):
        # A leap day has no same-date pair when the other year lacks that date.
        if (day.month, day.day) == (2, 29):
            continue
        previous = day.replace(year=day.year - 1)
        aligned += 1
        now_cost, now_fee, now_full = current.get(day, (None, None, False))
        old_cost, old_fee, old_full = summaries.get(previous, (None, None, False))
        current_count += now_full
        reference_count += old_full
        if now_full and old_full:
            pairs.append((previous, now_cost + now_fee - old_cost - old_fee))

    enough = max(2, aligned // 2 + 1)
    if current_count < enough:
        result["comparison_status"] = "insufficient_current"
    elif reference_count < enough:
        result["comparison_status"] = "insufficient_reference"
    elif len(pairs) < enough:
        result["comparison_status"] = "insufficient_common"
    else:
        comparison = difference(sum(delta for _, delta in pairs), 0, pairs[0][0], pairs[-1][0])
        comparison["comparable_days"] = len(pairs)
        result["comparison"] = comparison
    return result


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


def usable_comparison_sample(covered, elapsed):
    return covered >= 2 and covered * 2 > elapsed


def compare_cycle(first, today, previous, previous_last, cutoff, summaries, graph):
    if cutoff is not None:
        aligned = same_stage(previous_last, first, previous, today, cutoff, summaries, graph)
        if aligned is not None:
            return aligned, None
    # When a gap prevents the continuous comparison, pair whole days at the
    # same position in both cycles. Dropping a day always drops it on both sides.
    elapsed = (today - first).days
    until = min(previous_last, previous + timedelta(days=elapsed - 1))
    current_count = reference_count = count = current_cost = reference_cost = 0
    first_match = last_match = None
    for then in days_between(previous, until):
        current = summaries.get(first + (then - previous))
        reference = summaries.get(then)
        current_ok, reference_ok = complete(current), complete(reference)
        current_count += current_ok
        reference_count += reference_ok
        if current_ok and reference_ok:
            first_match = first_match or then
            last_match = then
            count += 1
            current_cost += current["cost"] + current["subscription"]
            reference_cost += reference["cost"] + reference["subscription"]
    if usable_comparison_sample(count, elapsed):
        comparison = difference(current_cost, reference_cost, first_match, last_match)
        comparison["comparable_days"] = count
        return comparison, None
    if not usable_comparison_sample(reference_count, elapsed):
        return None, "insufficient_reference"
    if not usable_comparison_sample(current_count, elapsed):
        return None, "insufficient_current"
    return None, "insufficient_common"


def month_projection(today, rates, summaries, *, start_day, now, graph):
    """Project the current cycle at write time using only stored measurements."""
    first, last = billing_cycle(today, start_day)
    before_first, before_last = billing_cycle(first - ONE, start_day)
    current = empty_projection(today, start_day)
    overview = current["overview"]
    overview["day"] = known_card(today, today, today, summaries, now)
    overview["cycle"] = known_card(first, today, last, summaries, now)
    # The closed bill is independent of today's coverage and the forecast.
    # A full window uses only the daily summaries already loaded for both cycles.
    previous = priced_window(before_first, before_last, summaries, graph)
    overview["cycle"]["previous_amount"] = previous
    if previous is None:
        covered = all(day in summaries and summaries[day]["seconds"] == summaries[day]["duration"]
                      for day in days_between(before_first, before_last))
        overview["cycle"]["previous_missing"] = "price" if covered else "readings"
    current["spending_cycle"] = overview["cycle"]["amount"]
    yesterday = today - ONE
    current["spending_yesterday"] = priced_window(yesterday, yesterday, summaries, graph)
    row = summaries.get(today)
    current["day_complete"] = complete(row)
    if row and row["seconds"]:
        current["energy"] = row["energy"]
        if row["subscription"] is not None and not row["unpriced"]:
            current["spending"] = row["cost"] + row["subscription"]
    cutoff = covered_through(today, row, now)
    if cutoff is not None:
        overview["day"]["comparison"] = same_stage(
            yesterday, today, yesterday, today, cutoff, summaries, graph)
    if overview["day"]["comparison"] is None:
        overview["day"]["comparison_status"] = "insufficient_reference" if cutoff else "insufficient_current"
    comparison, reason = compare_cycle(first, today, before_first, before_last, cutoff, summaries, graph)
    overview["cycle"]["comparison"] = comparison
    if reason:
        overview["cycle"]["comparison_status"] = reason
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
    if not usable_comparison_sample(len(measured), (today-first).days):
        overview["estimate"]["comparison_status"] = "insufficient_current"
        return current
    overview["estimate"]["comparison"] = difference(estimate["amount"], previous, before_first, before_last)
    if previous is None:
        overview["estimate"]["comparison_status"] = "insufficient_reference"
    return current
