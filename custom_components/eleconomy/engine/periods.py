"""Temporal meaning of a categorical tariff report, not a power sample."""

from .model import HOUR, TEMPO_ZONE, instant, stamp

# Independent of the configured gap for numerical power. The allowances
# include a repeated autumn hour and clock/schedule variation; they are not
# a calendar, a guarantee of transport health or an estimate of energy.
HP_LIMIT = 18 * HOUR
HC_LIMIT = 10 * HOUR
RECENT_REPORT = HOUR // 12


def valid_until(regime, category, since):
    if regime == "hphc":
        return since + (HC_LIMIT if category == "hc" else HP_LIMIT)
    if regime == "tempo":
        local = instant(since).astimezone(TEMPO_ZONE)
        if category.endswith("_hp") and 6 <= local.hour < 22:
            return stamp(local.replace(hour=22, minute=0, second=0, microsecond=0))
        if category.endswith("_hc") and not 6 <= local.hour < 22:
            boundary = instant(since + 8 * HOUR).astimezone(TEMPO_ZONE) if local.hour >= 22 else local
            return stamp(boundary.replace(hour=6, minute=0, second=0, microsecond=0))
    return since
