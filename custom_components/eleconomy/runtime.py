"""HA orchestration, bounded backpressure, direct capture and Recorder replay."""

import asyncio
from collections import deque
from dataclasses import asdict
from datetime import timedelta
from decimal import Decimal
from functools import partial
import logging
import sqlite3

from homeassistant.core import HassJob, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event, async_track_state_report_event
from homeassistant.util import dt as dt_util

from .engine.finance import Finance
from .automatic_rates import read_publication
from .engine.model import HOUR, TEMPO_ZONE, Reading, Source, Thresholds, bounds, day_at, instant, stamp
from .engine.periods import RECENT_REPORT, valid_until
from .engine.store import Policy, Store
from .finance_flow import graph_source_terms, saved_payment_plan
from .gateway_secrets import load_gateway, remove_gateway
from .history import replay
from .incarnations import incarnations
from .recorder_port import fetch
from .remote_port import RemoteSync, tempo_schedule
from .sources import reading, recorder_identity_since, registry_identity

_LOGGER = logging.getLogger(__name__)
QUEUE_SIZE = 8192
BATCH_SIZE = 512
INTERVAL = 30


class Runtime:
    def __init__(self, hass, entry, path):
        self.hass = hass
        self.entry = entry
        config = entry.options or entry.data
        self.sources = {src["entity"]: Source(**src) for src in config["sources"]}
        self.scope = config["scope"]
        self.history_days = config["history_days"]
        self.history_request = config.get("history_request")
        self.offpeak_method = config.get("offpeak_method")
        self.period_reports = {}
        self.history_status = {}
        self.history_task = None
        self.recorder_replay_lock = asyncio.Lock()
        self.confirmation = config.get("confirmation", "")
        self.confirmed_at = config.get("confirmed_at", {})
        self.proofs = config.get("incarnations", {})
        self.incarnations = incarnations(hass)
        self.watches = {name: self.incarnations.watch(name) for name, src in self.sources.items()
                        if src.identity.startswith("unregistered:")}
        self.store = Store(
            path, hass.config.time_zone, config.get("mode", "local"), managed=True, policy=Policy(
                config["raw_hours"], config["half_days"],
                int(config["energy_gap_minutes"] * HOUR / 60),
                int(config["power_gap_minutes"] * HOUR / 60), Decimal(str(config["max_kw"])),
            ), thresholds=Thresholds(
                Decimal(str(config["absolute"])), Decimal(str(config["relative"])),
                Decimal(str(config["minimum"])), config["consecutive"],
            ),
        )
        self.remote_config = config.get("remote") if self.store.mode != "local" else None
        self.retired_gateway = config.get("retired_gateway")
        self.remote = None
        self.finance = Finance(self.store)
        self.tempo_auto = config.get("tempo_auto", False)
        self.tempo_task = None
        self.automatic_rate = config.get("automatic_rate")
        self.rate_status = "manual" if not self.automatic_rate else "unavailable"
        self.rate_lock = asyncio.Lock()
        from .engine.file_import import FileImport
        self.file_import = FileImport()
        self.file_lock = asyncio.Lock()
        self.finance_command = config.get("finance_command")
        self._finance_snapshot = config, saved_payment_plan(config)
        self.equipment_graph = config.get("equipment_graph", {})
        self.equipment_aliases = config.get("equipment_aliases", {})
        self.graph_epochs = {}
        self.current_graph_terms = {}
        self.epochs = {}
        self.queue = deque()
        self.wake = asyncio.Event()
        self.stopping = asyncio.Event()
        self.unsub = []
        self.latest_power = None
        self.invalid = set()
        self.invalid_since = {}
        self.failed = False
        self.recorder_failed = False
        self.overflow = False
        self.worker = self.importer = None
        self.tick = True

    @staticmethod
    def now():
        return stamp(dt_util.utcnow())

    @property
    def finance_plan(self):
        # A failed device reload can leave this runtime active. A payment edit
        # is independent of the collection subscriptions; never serve or save
        # a plan from before the latest committed options.
        config = self.entry.options or self.entry.data
        if config is not self._finance_snapshot[0]:
            self._finance_snapshot = config, saved_payment_plan(config)
        return self._finance_snapshot[1]

    def replacement_since(self, source):
        config = self.entry.options or self.entry.data
        replacements = config.get("history_replacements")
        if replacements is not None:
            return replacements.get(source.identity, 0)
        # The first unpublished R1 candidate stored the restriction only on
        # its pending request. It can only tighten the matching roles.
        request = config.get("history_request") or {}
        return request.get("replacement_since", 0) if source.role in request.get("roles", ()) else 0

    @property
    def configured_history_request(self):
        return (self.entry.options or self.entry.data).get("history_request")

    async def start(self):
        self.incarnations.configured = self.watches
        now = self.now()
        await self.hass.async_add_executor_job(self.store.initialize, str(day_at(now, self.store.zone)))
        if self.remote_config:
            data = await load_gateway(self.hass, self.remote_config["credential_id"])
            if data is not None:
                self.remote = RemoteSync(self, {**self.remote_config, **data})
        if self.remote:
            await self.remote.start()
        if self.retired_gateway and self.retired_gateway != (self.remote_config or {}).get("credential_id"):
            await remove_gateway(self.hass, self.retired_gateway)
        if self.finance_command:
            await self.hass.async_add_executor_job(self.finance.apply, self.finance_command)
        history_start = now - ((self.history_days + 1) * 24 * HOUR if self.history_days else 0)
        history_by_role = {
            source.role: max(history_start, recorder_identity_since(self.hass, source) or now,
                             self.replacement_since(source))
            for source in self.sources.values()
        }
        self.epochs = await self.hass.async_add_executor_job(
            self.store.configure, tuple(self.sources.values()), now, history_by_role, self.confirmation,
            self.confirmed_at, {self.sources[name].role: max(now, watch.changed_at)
                                for name, watch in self.watches.items() if not self._proof_matches(name)},
            self.proofs,
        )
        suspended = await self.hass.async_add_executor_job(self.store.suspensions)
        self.invalid_since = {entity: suspended[src.role] for entity, src in self.sources.items()
                              if src.role in suspended}
        self.invalid = set(self.invalid_since)
        for entity, source in self.sources.items():
            if not self._identity_matches(source):
                self._invalidate(entity, now)
        if self.remote and self.store.mode == "hybrid":
            await self.hass.async_add_executor_job(self.remote.ledger.attest_epochs, self.remote.credentials.meter, [
                self.epochs[src.role] for src in self.sources.values()
                if src.entity not in self.invalid and (src.role in ("energy", "power") or src.role.startswith("tariff:"))
            ])
        if graph_id := self.equipment_graph.get("attestation"):
            self.current_graph_terms = graph_source_terms(
                self.equipment_graph, [asdict(src) for src in self.sources.values()], self.proofs,
            )
            mapping = {}
            if self.current_graph_terms == self.equipment_graph["source_terms"] and self._graph_sources_safe():
                for role, (_, _, _, scope, _, _) in self.current_graph_terms.items():
                    mapping.setdefault(scope, []).append(self.epochs[role])
                for epochs in mapping.values():
                    epochs.sort()
            self.graph_epochs = await self.hass.async_add_executor_job(
                self.finance.graph_binding, graph_id, mapping,
            )
        self.subscribe()

    @callback
    def subscribe(self):
        self.stopping.clear()
        # The monitor survives reload and records removals during the executor
        # calls above. Recheck and attach callbacks before enabling collection.
        listeners = []
        for name, watch in self.watches.items():
            if not self._proof_matches(name):
                at = watch.changed_at if watch.changed_at >= 0 else self.now()
                if name not in self.invalid or watch.changed_at >= 0:
                    self._invalidate(name, at)
            notify = partial(self._invalidate, name)
            watch.listeners.add(notify)
            listeners.append(partial(watch.listeners.discard, notify))
        tracked = self.sources if self.store.mode != "enedis" else {}
        self.unsub = [
            *listeners,
            async_track_state_change_event(self.hass, tracked, self._capture),
            async_track_state_report_event(self.hass, tracked, self._capture),
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_update),
            self.hass.async_add_shutdown_job(HassJob(self._shutdown)),
        ]
        self.worker = self.entry.async_create_background_task(self.hass, self._run(), "Eleconomy writer")
        if self.history_days and tracked and "recorder" in self.hass.config.components:
            self.importer = self.entry.async_create_background_task(self.hass, self._import(), "Eleconomy Recorder")
        self.history_task = None
        requested = self.configured_history_request
        if requested and self.history_request == requested:
            self.history_task = self.entry.async_create_background_task(
                self.hass, replay(self, self.history_request), "Eleconomy historical statistics",
            )
        elif requested:
            # Unload failed and this runtime resumed collection. A fresh setup
            # must attach the new request to its configured sources. Do not
            # resume the old proof or overwrite its durable cursor.
            self.history_status = {"id": requested["id"], "status": "paused"}
        if self.remote:
            self.remote.subscribe()
        if self.tempo_auto:
            self.tempo_task = self.entry.async_create_background_task(
                self.hass, tempo_schedule(self), "Eleconomy Tempo calendar",
            )

    @callback
    def _identity_matches(self, source):
        try:
            return registry_identity(self.hass, source.entity) == source.identity
        except ValueError:
            return False

    @callback
    def _proof_matches(self, entity):
        return self.watches[entity].proof == self.proofs.get(self.sources[entity].role)

    @callback
    def _registry_update(self, event):
        for entity in (event.data.get("entity_id"), event.data.get("old_entity_id")):
            if entity in self.sources and entity not in self.watches and not self._identity_matches(self.sources[entity]):
                self._invalidate(entity, stamp(event.time_fired))

    @callback
    def _invalidate(self, entity, at):
        if at > self.invalid_since.get(entity, -1):
            self.invalid.add(entity)
            self.invalid_since[entity] = at
            self._enqueue(entity, Reading(at, None, invalidate=True))

    @callback
    def _capture(self, event):
        entity = event.data["entity_id"]
        source = self.sources[entity]
        new_state = event.data["new_state"]
        if entity in self.watches:
            if new_state is None:
                return  # the independently subscribed incarnation monitor fences the epoch
            if not self._proof_matches(entity):
                return  # never accept a replacement, even if its removal marker is not committed yet
        at = stamp(event.data.get("last_reported") or event.time_fired)
        now = self.now()
        if at > now + 2 * HOUR // 60:
            self._enqueue(entity, Reading(now, None))
            return
        if entity in self.invalid:
            return
        if not self._identity_matches(source):
            self._invalidate(entity, at)
            return
        point = reading(new_state, source, at)
        if source.kind == "period":
            # Use canonical HA timestamps rather than a second synthetic report
            # at the writer tick. Don't bridge reload/startup or restored states.
            if new_state is not None:
                self.period_reports[entity] = at
            else:
                self.period_reports.pop(entity, None)
            if point.value is not None:
                changed = stamp(new_state.last_changed)
                if (at < changed or at >= valid_until(source.regime, point.value, changed)
                        or (source.regime == "tempo" and not self._tempo_signal(new_state, point, at))):
                    point = Reading(at, None)
                else:
                    point = Reading(at, point.value, reset=f"period:{changed}")
        self._enqueue(entity, point)

    @staticmethod
    def _tempo_signal(state, point, now):
        if not point.value or state is None:
            return False
        tariff_day = day_at(now, TEMPO_ZONE, 6)
        hour = instant(now).astimezone(TEMPO_ZONE).hour
        return (stamp(state.last_changed) >= bounds(tariff_day, TEMPO_ZONE, 6)[0]
                and point.value.endswith("_hp" if 6 <= hour < 22 else "_hc"))

    def period_status(self, source, now):
        state = self.hass.states.get(source.entity)
        at = stamp(state.last_reported) if state else None
        changed = stamp(state.last_changed) if state else None
        validity = "unavailable"
        category = None
        if (source.entity in self.invalid or not self._identity_matches(source) or
                (source.entity in self.watches and not self._proof_matches(source.entity))):
            validity = "identity_changed"
        elif state is None or state.state == "unavailable":
            pass
        elif state.state == "unknown":
            validity = "unknown"
        elif state.attributes.get("restored") or self.period_reports.get(source.entity) != at:
            validity = "awaiting_report"
        else:
            point = reading(state, source, at)
            if point.value is None:
                validity = "unmapped"
            elif (not changed <= at <= now < valid_until(source.regime, point.value, changed)
                    or (source.regime == "tempo" and not self._tempo_signal(state, point, now))):
                validity = "expired"
            else:
                category = point.value
                validity = "reported" if now-at <= RECENT_REPORT else "persistent"
        return {"category": category, "period_status": validity,
                "last_report": at, "last_change": changed}

    def active_period_status(self, now):
        source = next((s for s in self.sources.values() if s.role == "period"), None)
        return self.period_status(source, now) if source else {"category": None, "period_status": "not_configured"}

    def active_period(self, now):
        return self.active_period_status(now)["category"]

    def _graph_sources_safe(self):
        for entity, *_ in self.current_graph_terms.values():
            if entity in self.invalid or not self._identity_matches(self.sources[entity]):
                return False
            if entity in self.watches and not self._proof_matches(entity):
                return False
        return True

    def active_equipment_graph(self):
        graph = self.equipment_graph
        active = {}
        for role, (_, _, _, scope, _, _) in self.current_graph_terms.items():
            active.setdefault(scope, []).append(self.epochs[role])
        for epochs in active.values():
            epochs.sort()
        if (not self.graph_epochs or self.graph_epochs != active or not self._graph_sources_safe()
                or self.current_graph_terms != graph.get("source_terms")):
            return {**graph, "disjoint": False}, {}
        return graph, self.graph_epochs

    @callback
    def _enqueue(self, entity, point):
        source = self.sources[entity]
        if len(self.queue) >= QUEUE_SIZE:
            if not self.overflow:
                _LOGGER.warning("Eleconomy collection queue overflowed; uncommitted samples discarded")
            self.overflow = True
            self.queue.clear()
            self.queue.extend((self.epochs[selected.role], Reading(
                self.invalid_since.get(name, point.at), None, invalidate=name in self.invalid,
            )) for name, selected in self.sources.items())
            self.latest_power = None
        else:
            self.queue.append((self.epochs[source.role], point))
            if source.role == "power":
                self.latest_power = (point if point.value is not None
                                     and point.value <= self.store.policy.max_kw else None)
        self.wake.set()

    def active_power(self):
        point = self.latest_power
        if point and not self.stopping.is_set() and 0 <= self.now() - point.at <= self.store.policy.power_gap:
            return {"value": str(point.value * 1000), "unit": "W", "quality": "instantaneous",
                    "observed_at": point.at}
        return None

    def _error(self):
        if not self.failed:
            _LOGGER.error("Eleconomy storage operation failed; the work will be retried")
        self.failed = True

    async def _run(self):
        # Keep a failed batch at the head until it can be committed or unload is refused.
        pending = []
        next_tick = 0.0
        while True:
            if not self.queue and not pending and not self.tick and not self.stopping.is_set():
                self.wake.clear()
                try:
                    async with asyncio.timeout(INTERVAL):
                        await self.wake.wait()
                except TimeoutError:
                    pass
            now = self.hass.loop.time()
            try:
                if not pending:
                    pending = [self.queue.popleft() for _ in range(min(BATCH_SIZE, len(self.queue)))]
                if pending:
                    await self.hass.async_add_executor_job(self.store.ingest, pending)
                    pending = []
            except (OSError, sqlite3.Error, ValueError):
                self._error()
                if self.stopping.is_set():
                    self.queue.extendleft(reversed(pending))
                    return False
                try:
                    async with asyncio.timeout(2):
                        await self.stopping.wait()
                except TimeoutError:
                    pass
                continue
            if self.tick or now >= next_tick or self.stopping.is_set():
                self.tick = False
                next_tick = now + INTERVAL
                try:
                    await self.hass.async_add_executor_job(self.store.maintain, self.now())
                except (OSError, sqlite3.Error, ValueError):
                    self._error()
                else:
                    self.failed = False
                if self.automatic_rate and not self.stopping.is_set():
                    try:
                        publication = read_publication(self.hass, self.automatic_rate, self.store.zone, self.now())
                        async with self.rate_lock:
                            accepted = False
                            if not self.stopping.is_set():
                                accepted = await self.hass.async_add_executor_job(
                                    self.finance.apply_publication, publication,
                                )
                    except (KeyError, TypeError, ArithmeticError, ValueError, OSError, sqlite3.Error):
                        self.rate_status = "unavailable"
                    else:
                        self.rate_status = "available" if accepted else "refused"
            if self.stopping.is_set() and not self.queue:
                return True

    async def _import(self):
        from homeassistant.components.recorder import get_instance

        try:
            instance = get_instance(self.hass)
        except KeyError:
            self.recorder_failed = True
            return
        full = True
        while not self.stopping.is_set():
            end = day_at(self.now(), self.store.zone)
            tempo_end = day_at(self.now(), TEMPO_ZONE, 6)
            failed = False
            for offset in range(1, (self.history_days if full else min(3, self.history_days)) + 1):
                day = end - timedelta(days=offset)
                for entity, source in self.sources.items():
                    if self.stopping.is_set():
                        return
                    try:
                        windows = [(day, self.store.zone, False)]
                        if source.regime == "tempo" and source.kind == "energy":
                            windows.append((tempo_end - timedelta(days=offset), TEMPO_ZONE, True))
                        for label, zone, tariff in windows:
                            async with self.recorder_replay_lock:
                                if self.stopping.is_set():
                                    return
                                registered = recorder_identity_since(self.hass, source)
                                if entity in self.invalid or registered is None:
                                    break
                                replacement = self.replacement_since(source)
                                since = max(registered, replacement)
                                results = await instance.async_add_executor_job(
                                    fetch, self.hass, source, self.store.policy, label, zone,
                                    not instance.auto_purge or offset <= instance.keep_days + 1, since, tariff,
                                )
                                if self.stopping.is_set():
                                    return
                                if (entity in self.invalid or recorder_identity_since(self.hass, source) != registered
                                        or self.replacement_since(source) != replacement):
                                    break
                                for origin, spans in results.items():
                                    await self.commit_history(
                                        partial(self.store.import_day, self.epochs[source.role], label, origin, spans,
                                                tariff, bootstrap_since=since),
                                    )
                    except Exception:  # Recorder is optional, including on unsupported Core versions.
                        failed = True
            if failed and not self.recorder_failed:
                _LOGGER.warning("Some Eleconomy Recorder reads could not be imported")
            self.recorder_failed = failed
            full = failed  # retry an interrupted import; snapshots are idempotent
            self.tick = True
            self.wake.set()
            try:
                async with asyncio.timeout(6 * 3600):
                    await self.stopping.wait()
            except TimeoutError:
                pass

    async def commit_history(self, operation, *args):
        """Do not release the enclosing replay lock until the executor has finished writing."""
        future = self.hass.async_add_executor_job(operation, *args)
        cancelled = False
        while True:
            try:
                value = await asyncio.shield(future)
                break
            except asyncio.CancelledError:
                # The executor cannot be cancelled mid-transaction. Another
                # attempt (or unload) must not overtake this commit.
                if future.cancelled():
                    raise
                cancelled = True
        if cancelled:
            raise asyncio.CancelledError
        return value

    async def _shutdown(self):
        # Core enumerates its shutdown jobs before cancelling background tasks.
        # Yield before stop() removes this registration from that list.
        await asyncio.sleep(0)
        if not await self.stop():
            _LOGGER.error("Eleconomy could not flush remaining samples before Home Assistant shutdown")

    async def stop(self):
        for unsubscribe in self.unsub:
            unsubscribe()
        self.unsub.clear()
        self.stopping.set()
        self.wake.set()
        if self.importer:
            await asyncio.gather(self.importer, return_exceptions=True)
        if self.history_task:
            await asyncio.gather(self.history_task, return_exceptions=True)
        if self.remote:
            await self.remote.stop()
        if self.tempo_task:
            await self.tempo_task
        async with self.rate_lock:
            pass
        return await self.worker

    async def diagnostic(self):
        try:
            database = await self.hass.async_add_executor_job(self.store.diagnostics)
        except (OSError, sqlite3.Error, ValueError):
            database = {"storage_read_failed": True}
        return {"mode": self.store.mode, "storage_error": self.failed,
                "recorder_error": self.recorder_failed, "overflow": self.overflow,
                "source_needs_reconfirmation": bool(self.invalid), **database}
