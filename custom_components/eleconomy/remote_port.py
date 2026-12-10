"""HA async HTTPS and synchronization lifecycle. No raw wire data escapes."""

import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import sqlite3
from decimal import Decimal

from aiohttp import ClientTimeout
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .engine.gateways import Credentials, GatewayError
from .engine.remote_sync import GATEWAYS
from .nucleus_remote import NucleusLedger
from .engine.tempo_feed import HISTORY_URL, TODAY_URL, historical, published


class HATransport:
    def __init__(self, hass):
        self._hass = hass

    async def get_json(self, url, *, headers, params):
        session = async_get_clientsession(self._hass, verify_ssl=True)
        async with session.get(url, headers=headers, params=params,
                               allow_redirects=False, timeout=ClientTimeout(total=20)) as response:
            wait = response.headers.get("Retry-After")
            delay = None
            if wait:
                try:
                    delay = (int(wait) if wait.isascii() and wait.isdigit() else
                             int((parsedate_to_datetime(wait) - datetime.now(timezone.utc)).total_seconds()))
                    delay = max(0, min(delay, 30*86400))
                except (ValueError, OverflowError, TypeError):
                    pass
            if response.status != 200:
                return response.status, delay, None
            chunks = bytearray()
            async for chunk in response.content.iter_chunked(8192):
                chunks.extend(chunk)
                if len(chunks) > 512*1024:
                    raise GatewayError("invalid_payload")
            try:
                return response.status, delay, await self._hass.async_add_executor_job(_json, chunks)
            except (ValueError, RecursionError):
                raise GatewayError("invalid_payload") from None


class RemoteSync:
    def __init__(self, runtime, config):
        self.runtime = runtime
        self.ledger = NucleusLedger(runtime.store, config["gateway"], config["history"])
        self.credentials = Credentials(config["meter"], config["bearer"])
        self.credential_id = config["credential_id"]
        self.provider = GATEWAYS[self.ledger.gateway](HATransport(runtime.hass), self.credentials)
        self.lock = asyncio.Lock()
        self.task = None
        self.failed = False
        self.superseded = False

    async def start(self):
        await self.runtime.hass.async_add_executor_job(
            self.ledger.activate, self.credentials.meter, self.credential_id,
        )

    def subscribe(self):
        self.task = self.runtime.entry.async_create_background_task(
            self.runtime.hass, self._schedule(), "Eleconomy remote synchronization",
        )

    async def _schedule(self):
        while not self.runtime.stopping.is_set():
            await self.sync()
            try:
                async with asyncio.timeout(3600):
                    await self.runtime.stopping.wait()
            except TimeoutError:
                continue

    async def sync(self, kind=None):
        rt = self.runtime
        if self.superseded or self.lock.locked() or rt.stopping.is_set():
            return
        async with self.lock:
            if self.superseded or rt.stopping.is_set():
                return
            execute = rt.hass.async_add_executor_job
            try:
                if kind:
                    await execute(self.ledger.request_optional, kind)
                window = await execute(self.ledger.reserve, rt.now())
                if window is None:
                    # A published import may still need verification after a
                    # competing edit. Retrying must not consume a gateway slot.
                    await rt.refresh_imports()
                    return
                if rt.stopping.is_set():
                    return
                rt.notify("import")
                try:
                    rows = await self.provider.read(window.kind, window.start, window.end, historical=window.backfill)
                except GatewayError as err:
                    # The reservation already charged this request. Preserve a
                    # refusal/Retry-After even while unload drains the transport.
                    # The ledger fences stale replies by the durable reservation.
                    await execute(self.ledger.fail, window, err.code, rt.now(), err.retry_after)
                    await rt.refresh_imports()
                    rt.notify("import")
                else:
                    if not rt.stopping.is_set() and await execute(
                        self.ledger.complete, window, rows, rt.now(), self.credentials.meter,
                    ):
                        rt.notify("days")
                        await rt.refresh_imports()
                self.failed = False
            except (OSError, sqlite3.Error, ValueError):
                self.failed = True

    async def status(self):
        state = await self.runtime.hass.async_add_executor_job(self.ledger.status)
        return {**state, "busy": self.lock.locked(), "error": "storage" if self.failed else state["error"]}

    async def stop(self):
        if self.task:
            await self.task
        async with self.lock:
            pass  # drain a manual synchronization before a new runtime starts


def _json(body):
    return json.loads(body, parse_float=Decimal)


async def tempo_schedule(runtime):
    execute = runtime.hass.async_add_executor_job
    transport = HATransport(runtime.hass)
    while not runtime.stopping.is_set():
        try:
            now = runtime.now()
            import_history = await execute(runtime.finance.tempo_reserve, now)
            if import_history is not None and not runtime.stopping.is_set():
                status, _, payload = await transport.get_json(TODAY_URL, headers={}, params={})
                if status == 200:
                    colors = published(payload, now)
                    if not runtime.stopping.is_set():
                        await execute(runtime.finance.tempo_feed, colors, False)
                if import_history and not runtime.stopping.is_set():
                    session = async_get_clientsession(runtime.hass, verify_ssl=True)
                    async with session.get(HISTORY_URL, allow_redirects=False,
                                           timeout=ClientTimeout(total=20)) as response:
                        if response.status == 200:
                            body = bytearray()
                            async for chunk in response.content.iter_chunked(8192):
                                body.extend(chunk)
                                if len(body) > 512*1024:
                                    raise ValueError
                            colors = await execute(historical, body.decode("utf-8-sig"), runtime.now())
                            if colors and not runtime.stopping.is_set():
                                await execute(runtime.finance.tempo_feed, colors, True)
        except Exception:
            # Optional feed: keep the previously verified dated colors.
            pass
        try:
            async with asyncio.timeout(3600):
                await runtime.stopping.wait()
        except TimeoutError:
            continue
