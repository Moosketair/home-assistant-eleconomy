"""Small projections made at import time. No device interval is stored."""

from calendar import monthrange
from datetime import timedelta

from .tariff import UNIT, active, price_day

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


def empty_projection(today):
    return dict(day=str(today), energy=None, spending=None,
                estimate=dict(month=today.strftime("%Y-%m"), amount=None, days=0))


def month_projection(today, rates, summaries):
    """Use complete, fully priced closed dates. Subscription is counted once."""
    current = empty_projection(today)
    estimate = current["estimate"]
    complete = []
    for key, summary in summaries:
        if key == str(today):
            if summary["seconds"]:
                current["energy"] = summary["energy"]
            if summary["subscription"] is not None and not summary["unpriced"] and summary["seconds"]:
                current["spending"] = summary["cost"] + summary["subscription"]
        elif (summary["seconds"] == summary["duration"] and not summary["unpriced"]
              and summary["subscription"] is not None):
            complete.append(summary["cost"])
    estimate["days"] = len(complete)
    if len(complete) < 2:
        return current
    count = monthrange(today.year, today.month)[1]
    fees = 0
    start = today.replace(day=1)
    for offset in range(count):
        day = start + timedelta(days=offset)
        contract = active(rates, day)
        if contract is None:
            return current
        fees += contract.subscription(day)
    estimate["amount"] = (sum(complete) * count + len(complete) // 2) // len(complete) + fees
    return current
