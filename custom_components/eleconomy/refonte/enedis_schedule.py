"""One rolling week of closed Paris days. Only attempt times are scheduling state."""

from dataclasses import dataclass
from datetime import date, datetime, time
from hashlib import sha256

from .tariff import ONE, PARIS, bounds

HORIZON = 7  # Also the maximum number of days in one curve request.
BLOCK_GAP = 15 * 60
BLOCKED = {"client_required", "secret_required", "identity", "enedis_consent", "forbidden", "reauth"}


@dataclass(frozen=True)
class Attempt:
    first: date
    end: date

    def days(self):
        return [str(self.first + i * ONE) for i in range((self.end - self.first).days)]


def _at(day, hour, minute=0):
    return int(datetime.combine(day, time(hour, minute), PARIS).timestamp())


def morning_at(meter, day):
    # MyElectricalData client, MED-228, services/sync.py at b911dbf7.
    slot = int.from_bytes(sha256(meter.encode("utf-8")).digest()[:8], "big") % 6
    return _at(day, 6 + slot // 2, 30 * (slot % 2))


def new_job(today):
    return dict(enabled=True, state="waiting", next=0, anchor=str(today))


def coverage_window(today, summaries):
    """Use retained sources and duration, independent of price, kWh and file spans."""
    result = {}
    for i in range(HORIZON, 0, -1):
        day = today - i * ONE
        row = summaries.get(day, {})
        sources = set(row.get("sources", ()))
        official = sources & {"enedis", "csv", "xlsx", "daily", "xlsx_daily"}
        start, stop = bounds(day)
        if official and official == sources and row.get("seconds") == stop - start:
            result[day] = "complete"
        else:
            result[day] = "partial" if official else "empty"
    return result


def recent_summary(today, window):
    return dict(first=str(today - HORIZON * ONE), last=str(today - ONE), total=HORIZON,
                complete=sum(v == "complete" for v in window.values()),
                partial=sum(v == "partial" for v in window.values()))


def with_coverage(job, today, window):
    return dict(job, recent=recent_summary(today, window), yesterday=str(today - ONE),
                coverage=window[today - ONE])


def _prepare(job, meter, today, now, window):
    result = with_coverage(job, today, window)
    # The old 365-day cursor and history_next are inert. Migrate only a real
    # provider hold and any already claimed slot for the current yesterday.
    deferred = dict(job.get("deferred", {}))
    if "deferred" not in job:
        if job.get("state") == "limited" and not job.get("not_before"):
            result["not_before"] = job.get("next", 0)
        if (result.get("not_before") and result["not_before"] <= now
                and max(job.get("last", 0), job.get("last_recent_attempt", 0)) >= result["not_before"]):
            # b8 could leave a past deadline in the job after a later read.
            result.pop("not_before")
            result.pop("hold_reason", None)
        if (job.get("yesterday") == str(today - ONE) and not result.get("not_before")
                and not job.get("blocked_attempt")):
            if job.get("recent_phase") == "retry":
                deferred[job["yesterday"]] = job.get("retry_at", 0)
            elif job.get("recent_phase") == "done" and job.get("coverage") != "complete":
                deferred[job["yesterday"]] = morning_at(meter, today + ONE)
        for key in ("recent_phase", "recent_reason", "retry_at", "blocked_attempt"):
            result.pop(key, None)
    if result.get("state") == "reading":
        result.update(state="waiting", last_issue="interrupted")
        result.pop("in_flight", None)
    missing = [d for d in window if window[d] != "complete"]
    result["deferred"] = {str(d): deferred[str(d)] for d in missing if deferred.get(str(d), 0) > now}
    return result, missing


def plan(job, meter, today, now, window):
    """Select only the newest contiguous block of due, non-official days."""
    if not job.get("enabled"):
        return job, None
    result, missing = _prepare(job, meter, today, now, window)
    if result["state"] in BLOCKED:
        return dict(result, next=0), None

    hold = result.get("not_before", 0)
    tomorrow = morning_at(meter, today + ONE)
    if not missing:
        if hold <= now:
            result.pop("not_before", None)
            result.pop("hold_reason", None)
        result.pop("last_issue", None)
        if hold < _at(today + ONE, 0):
            return dict(result, state="waiting", reason="morning", next=tomorrow), None
    if hold > now:
        reason = result.get("hold_reason", "limited")
        if reason in BLOCKED:
            reason = "limited"  # A previous consent refusal was already cleared.
            result["hold_reason"] = reason
        return dict(result, state=reason, reason=reason, next=hold), None

    # An unconsumed supplier deadline opens the rolling window immediately,
    # including before the morning slot after one or more date changes.
    slot = 0 if result.get("resumed") == str(today) else morning_at(meter, today)
    start = hold or max(slot, result.get("block_after", 0))
    dates = {d: max(start, result["deferred"].get(str(d), 0)) for d in missing}
    when = min(dates.values())
    if when > now:
        reason = result.get("last_issue") or ("morning" if when == morning_at(meter, today) else "catchup")
        state = reason if reason in {"temporary", "invalid_payload", "unavailable"} else "waiting"
        return dict(result, state=state, reason=reason, next=when), None
    last = max(d for d in dates if dates[d] <= now)
    first = last
    while first - ONE in dates and dates[first - ONE] <= now:
        first -= ONE
    return dict(result, state="waiting", reason="catchup", next=when), Attempt(first, last + ONE)


def manual_plan(job, meter, today, now, window):
    """A manual read may precede the morning slot, but only for yesterday."""
    state, _ = plan(job, meter, today, now, window)
    if not state.get("enabled"):
        return state, None, "not_connected", None
    if state["state"] in BLOCKED:
        return state, None, "identity" if state["state"] == "reauth" else state["state"], None
    if state["coverage"] == "complete":
        return state, None, "already_complete", None
    retry = state["deferred"].get(str(today - ONE), 0)
    hold = state.get("not_before", 0)
    if hold > now:
        return state, None, state.get("hold_reason", "limited"), max(hold, retry)
    if retry > now:
        return state, None, "wait", retry
    return state, Attempt(today - ONE, today), None, None


def start_attempt(job, attempt, meter, today, now):
    """Claim every requested date before I/O, including across a restart."""
    if not today - HORIZON * ONE <= attempt.first < attempt.end <= today:
        raise ValueError("range")
    noon = _at(today, 12)
    until = noon if now < noon else morning_at(meter, today + ONE)
    dates = attempt.days()
    result = dict(job, state="reading", reason="reading", next=0, in_flight=dates,
                  block_after=now + BLOCK_GAP, deferred={**job["deferred"], **dict.fromkeys(dates, until)})
    if job.get("not_before"):
        result["resumed"] = str(today)
    for key in ("not_before", "hold_reason", "last_issue"):
        result.pop(key, None)
    return result


def finish_attempt(job, attempt, meter, today, now, window, *, batches=None, code=None, retry_after=None):
    """Settle using the merged coverage, never the number of dates requested."""
    result = dict(job, state="waiting", deferred=dict(job["deferred"]))
    result.pop("in_flight", None)
    received = sorted(str(day) for day, (points, _, _) in (batches or {}).items() if points)
    if received:
        result.update(last=now, received=received)
    claimed = attempt.days()
    local_retry = result["deferred"][claimed[0]]
    if retry_after and retry_after > 0:
        reason = code if code in {"temporary", "invalid_payload", "unavailable"} else "limited"
        result.update(not_before=now + retry_after, hold_reason=reason)
        # Replace our local slot by the supplier's own resumption time.
        for day in claimed:
            result["deferred"].pop(day)
    elif code == "limited":
        result.update(not_before=local_retry, hold_reason=code)
    if code in BLOCKED:
        for day in claimed:
            result["deferred"].pop(day, None)
        return with_coverage(dict(result, state=code, reason=code, next=0), today, window)

    if code in {"temporary", "invalid_payload"} and not retry_after:
        result["block_after"] = local_retry
    if any(attempt.first <= d < attempt.end and c != "complete" for d, c in window.items()):
        result["last_issue"] = code or ("partial" if received else "empty")
    return plan(result, meter, today, now, window)[0]


def restart_after_consent(job, meter, today, now, window):
    """Release the refusal, not a provider hold."""
    result = dict(job, enabled=True, state="waiting")
    return plan(result, meter, today, now, window)[0]
