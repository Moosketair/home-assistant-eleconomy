"""Consent-based Enedis curves via the existing MyElectricalData V2 wire adapter."""

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json

from ..engine.gateways import Credentials, GatewayError, MyElectricalData
from .ledger import dates
from .tariff import ONE, UNIT, bounds, civil

PAGE = 7
HORIZON = 365
IMPORT_WAIT = 12 * 3600
ROUTINE_WAIT = 24 * 3600


class Https:
    def __init__(self, hass):
        self.hass = hass

    async def get_json(self, url, *, headers, params):
        from aiohttp import ClientTimeout
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        client = async_get_clientsession(self.hass, verify_ssl=True)
        async with client.get(url, headers=headers, params=params, allow_redirects=False,
                              timeout=ClientTimeout(total=25)) as response:
            if response.status != 200:
                retry = response.headers.get("Retry-After", "")
                try:
                    wait = int(retry) if retry.isdigit() else int((
                        parsedate_to_datetime(retry) - datetime.now(timezone.utc)).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    wait = 0
                return response.status, max(0, min(30*86400, wait)), None
            body = bytearray()
            async for chunk in response.content.iter_chunked(8192):
                body.extend(chunk)
                if len(body) > 512*1024:
                    raise GatewayError("invalid_payload")
            try:
                payload = await asyncio.to_thread(json.loads, body, parse_float=Decimal)
            except (ValueError, RecursionError):
                raise GatewayError("invalid_payload") from None
            return 200, None, payload


def consent(form, previous, today):
    if form.get("consent") is not True:
        raise ValueError("consent")
    credentials = Credentials(form.get("meter"), form.get("token"))
    binding = sha256(credentials.meter.encode("ascii")).hexdigest()
    job = dict(previous) if previous.get("anchor") else dict(
        anchor=str(today), done=0, total=HORIZON, covered=0, partial=0, empty=0, energy=0, next=0)
    job.update(enabled=True, state="waiting")
    job.pop("reason", None)  # A previous refusal does not describe the new consent.
    return credentials, binding, job


def window(job, today):
    historical = job["done"] < job["total"]
    through = civil(job.get("through", job["anchor"])) - 2*ONE
    # Do not lose weeks while walking backwards or after prolonged downtime.
    # Revisit the most recent dates as well, since publication can lag.
    if (today-through).days >= PAGE:
        return through, through + timedelta(days=PAGE), False
    if historical:
        end = civil(job["anchor"]) - timedelta(days=job["done"])
        days = min(PAGE, job["total"]-job["done"])
    else:
        end, days = today, PAGE
    return end - timedelta(days=days), end, historical


async def fetch(transport, credentials, first, end, historical):
    gateway = MyElectricalData(transport, credentials)
    rows = await gateway.read("curve", first, end, historical=historical)
    by_day = {row.day: row.intervals for row in rows}
    return normalize(by_day, first, end)


def normalize(by_day, first, end):
    batches = {}
    for day in dates(first, end-ONE):
        points, issues = [], {}
        for point in by_day.get(day, ()):
            if point.quality == "estimated":
                issues["estimated"] = issues.get("estimated", 0) + 1
                continue
            if point.quality == "unqualified":
                issues["unqualified"] = issues.get("unqualified", 0) + 1
            points.append((point.start // UNIT, point.end // UNIT, round(point.kwh * UNIT)))
        if not points:
            issues["absent"] = 1
        batches[day] = (points, issues, {})
    return batches


def advance(job, batches, now, historical):
    received = sorted(str(day) for day, (points, _, _) in batches.items() if points)
    result = dict(job, state="waiting" if historical else "done", last=now, received=received,
                  reason=("backfill" if job["done"] < job["total"] else "routine") if received else "empty")
    if historical:
        for day, (points, _, _) in batches.items():
            first, end = bounds(day)
            span = sum(b-a for a, b, _ in points)
            result["covered" if span == end-first else "partial" if span else "empty"] += 1
            result["done"] += 1
            result["energy"] += sum(value for _, _, value in points)
        if result["done"] == result["total"]:
            result["state"] = "done"
    else:
        result["through"] = str(max(batches) + ONE)
        if result["done"] < result["total"]:
            result["state"] = "waiting"
    return result


async def sync(ledger, job, site, credentials, transport, today, now):
    """Charge the interval before I/O, even across cancellation or process death."""
    if (not job.get("enabled") or job["state"] in ("reauth", "forbidden")
            or now < job["next"]):
        return
    first, end, historical = window(job, today)
    job = dict(job, state="reading", reason="reading",
               next=now+(IMPORT_WAIT if job["done"] < job["total"] else ROUTINE_WAIT))
    await asyncio.to_thread(ledger.remote_state, job)
    unavailable = False
    try:
        batches = await fetch(transport, credentials, first, end, historical)
    except GatewayError as error:
        if error.code == "unavailable":
            unavailable = True
            batches = normalize({}, first, end)
        else:
            job.update(state=error.code, reason=error.code, next=max(job["next"], now+(error.retry_after or 0)))
            await asyncio.to_thread(ledger.remote_state, job)
            return
    next_job = advance(job, batches, now, historical)
    if unavailable:
        # A 404 advances the existing plan but isn't a successful reading.
        next_job.update(last=job.get("last"), received=job.get("received"), reason="unavailable")
    binding = sha256(credentials.meter.encode("ascii")).hexdigest()
    await asyncio.to_thread(ledger.ingest, site, "enedis", batches, None, next_job, binding)
