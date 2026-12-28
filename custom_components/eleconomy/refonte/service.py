"""All acquisition is background work. The panel only opens cached results."""

import asyncio
from contextlib import nullcontext
from datetime import datetime
from hashlib import sha256
import time

from ..engine.gateways import Credentials
from .discovery import validated
from .enedis import consent, sync
from .file_import import prepare
from .ledger import dates, history_start
from .tariff import ONE, PARIS, civil


def today():
    return datetime.now(PARIS).date()


class Service:
    def __init__(self, ledger, ports):
        self.ledger, self.ports = ledger, ports
        self.change = asyncio.Lock()
        self.remote_lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.remote_wake = asyncio.Event()
        self.closed = False
        self.tasks = []
        self.pending = None
        self.expiry = None
        self.on_projection = None

    async def start(self, spawn):
        await asyncio.to_thread(self.ledger.initialize)
        self.tasks = [spawn(self.local_loop(), "Eleconomy Recorder"),
                      spawn(self.remote_loop(), "Eleconomy Enedis")]

    async def stop(self):
        self.closed = True
        self.forget_preview()
        self.wake.set()
        self.remote_wake.set()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    def forget_preview(self):
        self.pending = None
        if self.expiry:
            self.expiry.cancel()
            self.expiry = None

    def notify(self):
        if self.on_projection and not self.closed:
            self.on_projection()

    async def check_meter(self, preview, remote):
        if not preview.binding:
            return
        await asyncio.to_thread(self.ledger.check_binding, preview.site, preview.binding)
        if remote.get("enabled"):
            creds = await self.ports.load()
            if creds and sha256(creds.meter.encode("ascii")).hexdigest() != preview.binding:
                raise ValueError("meter_mismatch")

    async def request(self, data, *, user_id=None):
        if self.closed or not isinstance(data, dict):
            raise ValueError("unavailable")
        action = data.get("action")
        now = today()
        if action == "open":
            first, last = (civil(data.get(k) or str(now)) for k in ("first", "last"))
            if first < history_start(now) or last > now:
                raise ValueError("range")
            report = await asyncio.to_thread(self.ledger.report, first, last)
            report.update(today=str(now), earliest=str(history_start(now)), demo=self.ports.demo)
            if not report["config"]:
                report["catalog"] = await self.ports.catalog()
            return report
        if action == "settings":
            return dict(catalog=await self.ports.catalog(), **await asyncio.to_thread(self.ledger.context))
        if action == "comparison":
            anchor = civil(data.get("anchor"))
            comparison = await asyncio.to_thread(self.ledger.period_comparison, data.get("period"), anchor)
            return {"comparison": comparison}
        auth_lock = self.remote_lock if action in ("connect", "disconnect") else nullcontext()
        async with auth_lock, self.change:
            if self.closed:
                raise ValueError("unavailable")
            context = await asyncio.to_thread(self.ledger.context)
            current = context["config"]
            if action == "save":
                config = validated(data.get("form"), await self.ports.catalog(), current)
                await asyncio.to_thread(self.ledger.configure, config, now)
                self.forget_preview()
                self.notify()
                self.wake.set()
            elif not current:
                raise ValueError("config")
            elif action == "restart":
                await asyncio.to_thread(self.ledger.restart, now)
                self.wake.set()
            elif action == "file_preview":
                preview = await asyncio.to_thread(prepare, data, current["site"], user_id, int(time.time()))
                await self.check_meter(preview, context["remote"])
                if self.closed:
                    raise ValueError("unavailable")
                self.forget_preview()
                self.pending = preview
                self.expiry = asyncio.get_running_loop().call_later(600, self.forget_preview)
                return preview.public()
            elif action in ("file_apply", "file_cancel"):
                preview = self.pending
                if (not preview or preview.user_id != user_id or preview.site != current["site"]
                        or preview.token != data.get("preview")):
                    raise ValueError("expired")
                if action == "file_apply":
                    if data.get("confirmed") is not True:
                        raise ValueError("confirmation")
                    await self.check_meter(preview, context["remote"])
                    info = dict(preview.summary, at=int(time.time()))
                    await asyncio.to_thread(self.ledger.ingest, preview.site, info["format"], preview.batches,
                                            file_info=info, binding=preview.binding)
                    self.notify()
                self.forget_preview()
                if action == "file_apply":
                    return info
            elif action == "connect":
                creds, binding, job = consent(data, context["remote"], now)
                # Disable while credentials change. No new request before both stores agree.
                await asyncio.to_thread(self.ledger.remote_state, dict(job, enabled=False), binding)
                await self.ports.save(creds)
                await asyncio.to_thread(self.ledger.remote_state, job)
                self.remote_wake.set()
            elif action == "disconnect":
                await asyncio.to_thread(self.ledger.remote_state, dict(context["remote"], enabled=False, state="off"))
                await self.ports.remove()
            else:
                raise ValueError("action")
        return {"ok": True}

    async def local_day(self, config, day, checkpoint=None, refreshed=None):
        sources = {d["id"]: d["unit"] for d in config["devices"]}
        sources[config["energy"]] = config["unit"]
        values = await self.ports.read(day, sources, config)
        points, issues = values.pop(config["energy"])
        async with self.change:
            if not self.closed:
                projected = await asyncio.to_thread(self.ledger.ingest, config["site"], "local",
                                                    {day: (points, issues, values)}, checkpoint, refreshed=refreshed)
                if projected:
                    self.notify()

    async def local_loop(self):
        refresh_at = 0
        while not self.closed:
            self.wake.clear()
            delay = 300
            try:
                context = await asyncio.to_thread(self.ledger.context)
                if config := context["config"]:
                    checkpoint = await asyncio.to_thread(self.ledger.next_local)
                    if checkpoint:
                        await self.local_day(config, checkpoint[2], checkpoint)
                        await asyncio.sleep(.025)
                        continue
                    if time.monotonic() >= refresh_at:
                        day = today()
                        job = context["local"]
                        first = max(history_start(day), min(day-ONE, civil(job.get("refreshed", job["anchor"]))))
                        await self.local_day(config, day)
                        for target in dates(first, day-ONE):
                            if self.closed or self.wake.is_set():
                                break
                            await self.local_day(config, target, refreshed=target+ONE)
                        refresh_at = time.monotonic() + 300
                        if context["local"]["state"] == "error":
                            await asyncio.to_thread(self.ledger.fault, "local", "done")
                    delay = max(1, refresh_at-time.monotonic())
            except Exception:
                # A failed group is retried at the same cursor. Never log raw states.
                if self.wake.is_set():
                    continue
                await asyncio.to_thread(self.ledger.fault, "local", "error")
                delay = 60
            if not self.closed:
                await pause(self.wake, delay)

    async def remote_loop(self):
        while not self.closed:
            self.remote_wake.clear()
            try:
                async with self.remote_lock:
                    context = await asyncio.to_thread(self.ledger.context)
                    job = context["remote"]
                    if job.get("enabled") and job["state"] not in ("reauth", "forbidden"):
                        now = int(time.time())
                        if now >= job["next"]:
                            creds = await self.ports.load()
                            if creds is None:
                                await asyncio.to_thread(self.ledger.fault, "remote", "reauth")
                            else:
                                await sync(self.ledger, job, context["config"]["site"], creds,
                                           self.ports.transport, today(), now)
                                self.notify()
                        elif job["state"] == "reading":
                            await asyncio.to_thread(self.ledger.fault, "remote", "interrupted")
            except Exception:
                await asyncio.to_thread(self.ledger.fault, "remote", "error")
            if not self.closed:
                await pause(self.remote_wake, 60)


async def pause(event, delay):
    try:
        async with asyncio.timeout(delay):
            await event.wait()
    except TimeoutError:
        pass


class HomeAssistantPorts:
    demo = False

    def __init__(self, hass, reference):
        from .enedis import Https

        self.hass = hass
        self.reference = reference
        self.transport = Https(hass)

    async def catalog(self):
        from .discovery import catalog_from_ha
        return await catalog_from_ha(self.hass)

    async def read(self, day, sources, config):
        from homeassistant.helpers import entity_registry as er
        from .recorder import read_day

        entity = er.async_get(self.hass).async_get(config["energy"])
        if (entity.id if entity else config["energy"]) != config["site"]:
            raise ValueError("meter_changed")
        return await read_day(self.hass, day, sources)

    async def save(self, creds):
        from ..gateway_secrets import store_gateway
        await store_gateway(self.hass, self.reference, creds.meter, creds.bearer)

    async def load(self):
        from ..gateway_secrets import load_gateway
        raw = await load_gateway(self.hass, self.reference)
        return Credentials(**raw) if raw else None

    async def remove(self):
        from ..gateway_secrets import remove_gateway
        await remove_gateway(self.hass, self.reference)
