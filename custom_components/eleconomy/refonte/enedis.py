"""Read qualified curves through the MyElectricalData V2 public API."""

import asyncio
from datetime import datetime
from decimal import Decimal
import json
import time

from ..engine.curves import parse_v2_curve
from ..engine.gateways import Credentials, GatewayError, MyElectricalData
from .enedis_schedule import finish_attempt, plan, start_attempt
from .ledger import dates, official_window
from .med_auth import provider_wait, retry_delay
from .tariff import ONE, PARIS, UNIT

USER_AGENT = "Eleconomy (github.com/Moosketair/home-assistant-eleconomy)"
ERRORS = {
    "RATE_LIMIT_EXCEEDED": "limited", "ENEDIS_RATE_LIMITED": "limited",
    "ENEDIS_ACCESS_DENIED": "enedis_consent", "ACCESS_DENIED": "forbidden",
    "ENEDIS_ERROR": "temporary", "ENEDIS_UNAVAILABLE": "temporary",
    "NO_DATA": "unavailable", "DATE_TOO_OLD": "unavailable", "ADAM-ERR0123": "unavailable",
}


class Https:
    def __init__(self, hass):
        self.hass = hass

    async def get_json(self, url, *, headers, params):
        return await self._request("GET", url, headers=headers, params=params)

    async def post_token(self, url, fields):
        return await self._request("POST", url, data=fields)

    async def _request(self, method, url, *, headers=None, **options):
        from aiohttp import ClientTimeout
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        client = async_get_clientsession(self.hass, verify_ssl=True)
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT, **(headers or {})}
        async with client.request(method, url, headers=headers, allow_redirects=False,
                                  timeout=ClientTimeout(total=25), **options) as response:
            wait = retry_delay(response.headers.get("Retry-After"), time.time())
            data = bytearray()
            async for chunk in response.content.iter_chunked(8192):
                data.extend(chunk)
                if len(data) > 512*1024:
                    if response.status != 200:
                        return response.status, wait, None
                    raise GatewayError("invalid_payload", wait)
            try:
                payload = await asyncio.to_thread(json.loads, data, parse_float=Decimal)
            except (ValueError, RecursionError):
                if response.status == 200:
                    raise GatewayError("invalid_payload", wait) from None
                payload = None
            return response.status, wait, payload


async def fetch(session, account, first, end, historical):
    # Reuse the qualified curve endpoint and wire options. Authentication uses
    # the OAuth token, never the saved client secret as a Bearer value.
    token = await session.authorization(account)
    api = MyElectricalData(session.transport, Credentials(account.meter, token))
    url, params, headers = api.request(str(first), str(end), "curve", historical)
    status, wait, payload = await session.get(account, url, params=params, headers=headers)
    return await asyncio.to_thread(curves, account.meter, first, end, status, wait, payload, session.clock())


def curves(meter, first, end, status, wait, payload, now):
    response = payload if isinstance(payload, dict) else {}
    error = response.get("error")
    error = error if isinstance(error, dict) else {}
    code = error.get("code")
    code = code if isinstance(code, str) else None
    wait = provider_wait(wait, response, now)
    if status == 200 and response.get("success") is True and (not response.get("error") or code == "PARTIAL_DATA"):
        try:
            rows = parse_v2_curve(response["data"], meter, first, end, med=True)
        except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
            raise GatewayError("invalid_payload", wait) from None
        batches = normalize({row.day: row.intervals for row in rows}, first, end)
        return batches, ("limited" if wait is not None else "partial") if code == "PARTIAL_DATA" else None, wait
    if status == 429:
        raise GatewayError("limited", wait)
    if code in ("NO_DATA", "DATE_TOO_OLD", "ADAM-ERR0123"):
        return normalize({}, first, end), "unavailable", wait
    if code in ERRORS:
        raise GatewayError(ERRORS[code], wait)
    if status == 403:
        raise GatewayError("forbidden", wait)
    if status == 404:
        raise GatewayError("unavailable", wait)
    raise GatewayError("temporary" if 500 <= status < 600 else "invalid_payload", wait)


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


async def sync(ledger, job, site, account, session, today, now):
    """Persist the chosen slot before I/O, and commit its data and state together."""
    window = await asyncio.to_thread(ledger.enedis_window, site, today)
    updated, attempt = plan(job, account.meter, today, now, window)
    if attempt is None:
        if updated != job:
            await asyncio.to_thread(ledger.remote_state, updated, account.binding)
        return False
    _, batches, _ = await read_attempt(ledger, updated, attempt, site, account, session, today, now)
    return batches


async def read_attempt(ledger, job, attempt, site, account, session, today, now):
    """Shared claim and commit for scheduled and user-requested reads."""
    started = start_attempt(job, attempt, account.meter, today, now)
    await asyncio.to_thread(ledger.remote_state, started, account.binding)
    batches, code, wait = None, None, None
    try:
        batches, code, wait = await fetch(session, account, attempt.first, attempt.end, False)
    except GatewayError as error:
        code, wait = error.code, error.retry_after
    finished_at = max(now, int(session.clock()))
    finished_day = datetime.fromtimestamp(finished_at, PARIS).date()

    def settle(db):
        return finish_attempt(started, attempt, account.meter, finished_day, finished_at,
                              official_window(db, site, finished_day), batches=batches,
                              code=code, retry_after=wait)

    final = await asyncio.to_thread(ledger.ingest, site, "enedis", batches or {},
                                    remote_after=settle, binding=account.binding)
    return final, bool(batches), code
