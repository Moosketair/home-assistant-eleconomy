"""All acquisition is background work. The panel only opens cached results."""

import asyncio
from contextlib import nullcontext
from datetime import datetime
import time

from ..engine.gateways import GatewayError
from .discovery import validated
from .enedis import read_attempt, sync
from .enedis_schedule import BLOCKED, manual_plan, new_job, restart_after_consent
from .file_import import prepare
from .ledger import dates, history_start
from .med_auth import Account, Session, configured_account
from .tariff import ONE, PARIS, civil


def today():
    return datetime.now(PARIS).date()


def paused_for_client(job):
    # Preserve a b3 provider deferral before replacing its state.
    prior = job.get("next", 0)
    return dict(job, state="client_required", reason="client_required", next=0,
                not_before=job.get("not_before") or (prior if job.get("state") == "limited" else 0))


def manual_result(remote, outcome, next_at=None):
    return dict(remote=remote, outcome=outcome, next=next_at)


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
        self.med = Session(ports.transport)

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
        async with self.remote_lock:
            self.med.clear()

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
            if creds and creds.binding != preview.binding:
                raise ValueError("meter_mismatch")

    async def connect(self, data, day):
        async with self.remote_lock:
            context = await asyncio.to_thread(self.ledger.context)
            if self.closed or not context["config"]:
                raise ValueError("config")
            site = context["config"]["site"]
            previous = await self.ports.load()
            candidate = configured_account(data, previous)
            await asyncio.to_thread(self.ledger.check_binding, site, candidate.binding)
            start = int(time.time())
            hold = await asyncio.to_thread(self.ledger.med_validation_hold)
            if hold.get("until", 0) > start:
                raise GatewayError(hold["reason"], hold["until"] - start)
            # Validate changes in a separate session. A rejected secret or an
            # unrelated account cannot evict the stored credentials or token.
            if candidate != previous or context["remote"].get("state") == "identity":
                trial = Session(self.ports.transport)
                try:
                    await trial.verify_meter(candidate)
                except GatewayError as error:
                    if error.code == "limited" or error.retry_after:
                        wait = error.retry_after or 300
                        await asyncio.to_thread(self.ledger.set_med_validation_hold, int(time.time()) + wait, error.code)
                        raise GatewayError(error.code, wait) from None
                    raise
            else:
                trial = self.med

            async with self.change:
                live = await asyncio.to_thread(self.ledger.context)
                if self.closed or not live["config"] or live["config"]["site"] != site:
                    raise ValueError("meter_changed")
                await asyncio.to_thread(self.ledger.check_binding, site, candidate.binding)
                job = live["remote"] or new_job(day)
                window = await asyncio.to_thread(self.ledger.enedis_window, site, day)
                job = restart_after_consent(job, candidate.meter, day, int(time.time()), window)
                if candidate != previous:
                    await self.ports.save(candidate)
                await asyncio.to_thread(self.ledger.remote_state, job, candidate.binding)
                self.med = trial
                self.remote_wake.set()
        return {"ok": True}

    async def enedis_now(self):
        if self.remote_lock.locked():
            return manual_result((await asyncio.to_thread(self.ledger.context))["remote"], "reading")
        async with self.remote_lock:
            context = await asyncio.to_thread(self.ledger.context)
            job, config = context["remote"], context["config"]
            if self.closed or not job.get("enabled") or not config:
                return manual_result(job, "not_connected")
            state = job.get("state")
            if state in BLOCKED and state != "reauth":
                return manual_result(job, state)
            account = await self.ports.load()
            if not account or not account.client_id:
                job = paused_for_client(job)
                await asyncio.to_thread(self.ledger.remote_state, job)
                return manual_result(job, "client_required")
            day, now = today(), int(time.time())
            window = await asyncio.to_thread(self.ledger.enedis_window, config["site"], day)
            current, attempt, reason, next_at = manual_plan(job, account.meter, day, now, window)
            if attempt is None:
                return manual_result(current, reason, next_at)
            final, updated, code = await read_attempt(
                self.ledger, current, attempt, config["site"], account, self.med, day, now)
            if updated:
                self.notify()
            outcome = code or {"complete": "complete", "partial": "partial", "empty": "unavailable"}[
                final.get("coverage", "empty")]
            if final.get("coverage") == "complete" and code == "partial":
                outcome = "complete"
            next_at = final.get("deferred", {}).get(str(day - ONE))
            if final.get("not_before", 0) > now:
                next_at = max(next_at or 0, final["not_before"])
            return manual_result(final, outcome, next_at)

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
        if action == "gateway_settings":
            creds = await self.ports.load()
            return dict(meter_saved=bool(creds), client_saved=bool(creds and creds.client_id),
                        secret_saved=bool(creds and creds.client_secret))
        if action == "connect":
            return await self.connect(data, now)
        if action == "enedis_now":
            return await self.enedis_now()
        if action == "comparison":
            anchor = civil(data.get("anchor"))
            comparison = await asyncio.to_thread(self.ledger.period_comparison, data.get("period"), anchor)
            return {"comparison": comparison}
        auth_lock = self.remote_lock if action in ("disconnect", "file_apply") else nullcontext()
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
                    if context["remote"].get("enabled"):
                        self.remote_wake.set()
                        info["remote"] = (await asyncio.to_thread(self.ledger.context))["remote"]
                self.forget_preview()
                if action == "file_apply":
                    return info
            elif action == "disconnect":
                await asyncio.to_thread(self.ledger.remote_state, dict(context["remote"], enabled=False, state="off"))
                await self.ports.remove()
                self.med.clear()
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

    async def remote_once(self):
        async with self.remote_lock:
            context = await asyncio.to_thread(self.ledger.context)
            job, config = context["remote"], context["config"]
            state = job.get("state")
            if self.closed or not job.get("enabled") or not config or state == "client_required":
                return
            account = await self.ports.load()
            if not account or not account.client_id:
                await asyncio.to_thread(self.ledger.remote_state, paused_for_client(job))
            elif state not in ("identity", "enedis_consent", "forbidden"):
                if await sync(self.ledger, job, config["site"], account, self.med, today(), int(time.time())):
                    self.notify()

    async def remote_loop(self):
        while not self.closed:
            self.remote_wake.clear()
            try:
                await self.remote_once()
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
        await store_gateway(self.hass, self.reference, creds.meter, creds.client_secret, client_id=creds.client_id)

    async def load(self):
        from ..gateway_secrets import load_gateway
        raw = await load_gateway(self.hass, self.reference)
        return Account.restore(raw)

    async def remove(self):
        from ..gateway_secrets import remove_gateway
        await remove_gateway(self.hass, self.reference)
