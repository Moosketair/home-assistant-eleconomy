"""Civil schedule and durable attempt claims for Enedis curves."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from hashlib import sha256

from .tariff import ONE, PARIS, bounds, civil

PAGE = 7
HORIZON = 365
IMPORT_WAIT = 12 * 3600
HISTORY_GAP = 15 * 60
# Resume a brief provider deferral without a burst if its ETA has already elapsed.
MIN_RETRY = 60
BLOCKED = {"client_required", "secret_required", "identity", "enedis_consent", "forbidden", "reauth"}


@dataclass(frozen=True)
class Attempt:
    kind: str
    first: date
    end: date

    @property
    def historical(self):
        return self.kind in ("history", "catchup")


def _at(day, hour, minute=0):
    return int(datetime.combine(day, time(hour, minute), PARIS).timestamp())


def morning_at(meter, day):
    # MyElectricalData client, MED-228, services/sync.py at b911dbf7.
    slot = int.from_bytes(sha256(meter.encode("utf-8")).digest()[:8], "big") % 6
    return _at(day, 6 + slot // 2, 30 * (slot % 2))


def new_job(today):
    return dict(anchor=str(today), done=0, total=HORIZON, covered=0, partial=0,
                empty=0, energy=0, next=0, enabled=True, state="waiting")


def _prepare(job, target):
    result = dict(job)
    if "history_next" not in result:
        # Older versions used "next" for both scopes. A quota refusal is the
        # only old state where that timestamp may contain provider timing.
        old_next = result.get("next", 0)
        result["history_next"] = old_next
        result.setdefault("not_before", old_next if result.get("state") == "limited" else 0)
    if result.get("yesterday") != str(target):
        result.update(yesterday=str(target), recent_phase="pending")
        for key in ("coverage", "retry_at", "recent_reason", "blocked_attempt"):
            result.pop(key, None)
    return result


def _candidate(job, meter, today, now):
    target = today - ONE
    tomorrow = today + ONE
    next_morning = morning_at(meter, tomorrow)
    if job["recent_phase"] == "pending":
        return Attempt("morning", target, today), morning_at(meter, today), "morning"
    if job["recent_phase"] == "retry":
        return Attempt("retry", target, today), job["retry_at"], job.get("recent_reason", "midday")

    # The historic cursor never crosses the fresh target. If a new account's
    # cursor points there, a complete recent read accounts for it separately.
    earliest = max(job["history_next"], job.get("last_recent_attempt", 0) + HISTORY_GAP)
    if max(earliest, now, job.get("not_before", 0)) < _at(tomorrow, 0):
        reason = job.get("history_reason", "backfill")
        through = civil(job.get("through", job["anchor"]))
        if through < target:
            return Attempt("catchup", through, min(through + timedelta(days=PAGE), target)), earliest, reason
        end = civil(job["anchor"]) - timedelta(days=job["done"])
        if job["done"] < job["total"] and end <= target:
            days = min(PAGE, job["total"] - job["done"])
            return Attempt("history", end - timedelta(days=days), end), earliest, reason
    return Attempt("morning", today, tomorrow), next_morning, job.get("recent_reason", "morning")


def plan(job, meter, today, now):
    """Return a display-ready copy and the one attempt currently eligible."""
    if not job.get("enabled"):
        return job, None
    result = _prepare(job, today - ONE)
    if result["state"] in BLOCKED:
        return dict(result, next=0), None
    if result["state"] == "reading":
        # The persisted claim already charged this attempt before the restart.
        interrupted = result.pop("in_flight", None)
        result.update(state="waiting")
        if interrupted in ("history", "catchup"):
            result["history_reason"] = "interrupted"
        elif interrupted in ("morning", "retry"):
            result["recent_reason"] = "interrupted"
    attempt, when, reason = _candidate(result, meter, today, now)
    hold = result.get("not_before", 0)
    if hold > now:
        resume_day = datetime.fromtimestamp(hold, PARIS).date()
        if resume_day > today:
            when = max(when, morning_at(meter, resume_day))
        if hold >= when or resume_day > today:
            reason = result.get("hold_reason", "limited")
        when = max(when, hold)
    state = reason if reason in {"limited", "temporary", "invalid_payload", "unavailable"} else "waiting"
    return dict(result, next=when, reason=reason, state=state), attempt if when <= now else None


def manual_plan(job, meter, today, now):
    """Spend the same recent attempt budget, with an optional early first read."""
    state, _ = plan(job, meter, today, now)
    if not state.get("enabled"):
        return state, None, "not_connected", None
    if state["state"] in BLOCKED:
        return state, None, "identity" if state["state"] == "reauth" else state["state"], None
    if state.get("coverage") == "complete":
        return state, None, "already_complete", None

    phase = state["recent_phase"]
    retry = state.get("retry_at", 0) if phase == "retry" else 0
    if phase == "done":
        retry = morning_at(meter, today + ONE)
    hold = state.get("not_before", 0)
    if hold > now:
        reason = state.get("hold_reason", "limited")
        return state, None, reason, max(hold, retry)
    if phase == "done" or retry > now:
        return state, None, "wait", retry
    kind = "retry" if phase == "retry" else "morning"
    return state, Attempt(kind, today - ONE, today), None, None


def start_attempt(job, attempt, meter, today, now):
    """Reserve timing before I/O, so a process restart can't repeat a slot."""
    result = dict(job)
    if attempt.historical:
        result["history_next"] = now + IMPORT_WAIT
    else:
        result["last_recent_attempt"] = now
        noon = _at(today, 12)
        if attempt.kind == "morning" and now < noon:
            result.update(recent_phase="retry", retry_at=noon, recent_reason="midday")
        else:
            result.update(recent_phase="done")
            result.pop("retry_at", None)
            result.pop("recent_reason", None)
    result["state"] = "waiting"
    result, _ = plan(result, meter, today, now)
    return dict(result, state="reading", reason="reading", in_flight=attempt.kind)


def _coverage(day, points):
    if not points:
        return "empty"
    start, stop = bounds(day)
    cursor = start
    for left, right, _ in points:
        if left != cursor or not left < right <= stop:
            return "partial"
        cursor = right
    return "complete" if cursor == stop else "partial"


def _advance(job, day, points):
    coverage = _coverage(day, points)
    job["covered" if coverage == "complete" else coverage] += 1
    job["done"] += 1
    job["energy"] += sum(value for _, _, value in points)


def finish_attempt(job, attempt, meter, today, now, *, batches=None, code=None, retry_after=None):
    """Finish a claim. Trusted, partial batches are useful without advancing a refused page."""
    result = dict(job, state="waiting")
    result.pop("in_flight", None)
    if batches is not None:
        received = sorted(str(day) for day, (points, _, _) in batches.items() if points)
        if received or code is None:
            result.update(last=now, received=received)
    if retry_after is not None:
        eta = now + max(MIN_RETRY, retry_after)
        result.update(not_before=max(result.get("not_before", 0), eta), hold_reason=code or "limited")
    elif code == "limited":
        default = _at(today, 12) if now < _at(today, 12) else morning_at(meter, today + ONE)
        result.update(not_before=max(result.get("not_before", 0), default), hold_reason=code)
    if code in BLOCKED:
        if not attempt.historical:
            result["blocked_attempt"] = attempt.kind
        return dict(result, state=code, reason=code, next=0)

    if attempt.historical:
        if code in (None, "unavailable") and batches is not None:
            if attempt.kind == "catchup":
                through = attempt.end
                if through == today - ONE and result.get("coverage") == "complete":
                    through += ONE  # The separate recent read already filled this last date.
                result["through"] = str(through)
            else:
                for day in sorted(batches):
                    _advance(result, day, batches[day][0])
            result.pop("history_reason", None)
        elif code:
            result["history_reason"] = code
    else:
        points = batches.get(attempt.first, ((), {}, {}))[0] if batches is not None else ()
        coverage = _coverage(attempt.first, points)
        result["coverage"] = coverage
        if coverage == "complete":
            result["recent_phase"] = "done"
            result.pop("recent_reason", None)
            result.pop("retry_at", None)
            if civil(result.get("through", result["anchor"])) == attempt.first:
                result["through"] = str(attempt.end)
            cursor = civil(result["anchor"]) - timedelta(days=result["done"])
            if result["done"] < result["total"] and cursor == attempt.end:
                _advance(result, attempt.first, points)
        else:
            result["recent_reason"] = code or "midday"
            if attempt.kind == "morning" and retry_after is not None:
                if result["not_before"] < _at(today + ONE, 0):
                    result.update(recent_phase="retry", retry_at=result["not_before"])

    result, _ = plan(result, meter, today, now)
    return result


def restart_after_consent(job, meter, today, now):
    """Release the refusal, not the scheduling history or provider hold."""
    result = _prepare(job, today - ONE)
    recent = result.pop("blocked_attempt", None)
    if result["state"] in BLOCKED and recent == "morning":
        result["recent_phase"] = "pending"
    elif result["state"] in BLOCKED and recent == "retry":
        result.update(recent_phase="retry", retry_at=now)
    result.update(enabled=True, state="waiting")
    return plan(result, meter, today, now)[0]
