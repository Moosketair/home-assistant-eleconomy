"""HA orchestration, bounded backpressure, direct capture and Recorder replay."""

import asyncio
from collections import deque
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
import logging
from secrets import token_hex
import sqlite3
from threading import Lock
from time import monotonic

from homeassistant.core import CoreState, HassJob, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event, async_track_state_report_event
from homeassistant.util import dt as dt_util

from .automatic_rates import read_publication
from .engine.model import HOUR, TEMPO_ZONE, Policy, Reading, Source, Thresholds, bounds, day_at, instant, stamp
from .engine.periods import RECENT_REPORT, valid_until
from .finance_flow import graph_source_terms, saved_payment_plan
from .gateway_secrets import load_gateway, remove_gateway
from .history import history_request, matches_history, repair_series, review_series
from .incarnations import incarnations
from .nucleus_ha import HAFinance, HAStore, WriterBusy
from .nucleus_file import NucleusFile
from .nucleus.imports import Imports
from .nucleus_recorder import committed_repair, prepare_history, queue_repair, replay, start_repair
from .nucleus.store import Stale, dump
from .recorder_port import SeriesChanged, fetch, fetch_batch, fetch_current, statistics_stamps
from .remote_port import RemoteSync, tempo_schedule
from .sources import reading, recorder_identity_binding, recorder_identity_since, registry_identity

_LOGGER = logging.getLogger(__name__)
QUEUE_SIZE = 8192
BATCH_SIZE = 512
INTERVAL = 30
CURRENT_RECOVERY_INTERVAL = 15 * 60
CLOSED_RECHECK_INTERVAL = 10 * 60
MAX_RECHECK_STAMPS = 65_536  # only digests, never retained Recorder rows
REPAIR_TIMEOUT = 5
UPDATE_EVENT = "eleconomy_update"


class FactoryResetPending(Exception):
    """A committed tombstone must finish removal before an entry can run."""


class Runtime:
    def __init__(self, hass, entry, path):
        self.hass = hass
        self.entry = entry
        config = entry.options or entry.data
        self._repair_config = self._repair_settings(config)
        self.sources = {src["entity"]: Source(**src) for src in config["sources"]}
        self.scope = config["scope"]
        self.history_days = config["history_days"]
        self.history_request = config.get("history_request")
        self.initial_history = None
        self.history_reset = {}
        self.offpeak_method = config.get("offpeak_method")
        self.period_reports = {}
        self.history_status = {}
        self.history_task = None
        self.recorder_replay_lock = asyncio.Lock()
        self._recorder_identity_lock = Lock()
        self._recorder_generations = {}
        self.recorder_history = {}
        self._closed_request = None
        self._closed_stamps = {}
        self.recorder_history_dirty = False
        self._recorder_history_lock = asyncio.Lock()
        self.confirmation = config.get("confirmation", "")
        self.confirmed_at = config.get("confirmed_at", {})
        self.proofs = config.get("incarnations", {})
        self.incarnations = incarnations(hass)
        self.watches = {name: self.incarnations.watch(name) for name, src in self.sources.items()
                        if src.identity.startswith("unregistered:")}
        mode = config.get("mode", "local")
        _, zone, policy = self._repair_config
        self.store = HAStore(
            path, entry_id=entry.entry_id, zone=zone, mode=mode, policy=policy, thresholds=Thresholds(
                Decimal(str(config["absolute"])), Decimal(str(config["relative"])),
                Decimal(str(config["minimum"])), config["consecutive"],
            ), transitioned=entry.data.get("v10_transition") is True,
            core_session=hass.data.setdefault("eleconomy.core_session", token_hex(8)),
            core_booting=hass.state in (CoreState.not_running, CoreState.starting),
        )
        self.remote_config = config.get("remote") if self.store.mode != "local" else None
        self.retired_gateway = config.get("retired_gateway")
        self.remote = None
        self.finance = HAFinance(self.store)
        self.tempo_auto = config.get("tempo_auto", False)
        self.tempo_task = None
        self.automatic_rate = config.get("automatic_rate")
        self.rate_status = "manual" if not self.automatic_rate else "unavailable"
        self.rate_publication = None
        self.rate_lock = asyncio.Lock()
        self.ui_workers = asyncio.Semaphore(2)
        self.ui_pending = 0
        self.ui_generation = 0
        self.file_import = NucleusFile()
        self.file_lock = asyncio.Lock()
        self.finance_command = config.get("finance_command")
        self._finance_snapshot = config, saved_payment_plan(config)
        self.equipment_graph = config.get("equipment_graph", {})
        self.equipment_aliases = config.get("equipment_aliases", {})
        self.graph_epochs = {}
        self.current_graph_terms = {}
        self.epochs = {}
        self.queue = deque()
        self._last_event = {}
        self.wake = asyncio.Event()
        self.stopping = asyncio.Event()
        self.maintenance_lock = asyncio.Lock()
        self.maintenance_confirmation = None
        self.factory_pending = False
        self.unsub = []
        self.latest_power = None
        self.invalid = set()
        self.invalid_since = {}
        self.failed = False
        self.recorder_failed = False
        self.current_recorder_failed = False
        self.recorder_raw_limited = set()
        self.recalculation_failures = 0
        self.overflow = False
        self.worker = self.importer = self.current_importer = None
        self.tick = True
        self.update_timer = None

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
        current = (self.entry.options or self.entry.data).get("history_request")
        if current and current["id"] != self.history_reset.get("retired"):
            return current
        return self.history_reset.get("rebuild") if self.history_reset else self.initial_history

    def replay_ready(self):
        """A first legacy launch has no loaded job yet. An admitted job must match its mirror."""
        configured = self.configured_history_request
        if self.history_request is None:
            return configured is None or "admission" not in configured
        return self.history_request == configured

    def _save_repair(self, request):
        config = self.entry.options or self.entry.data
        replacements = request["admission"]["replacements"]
        self.hass.config_entries.async_update_entry(self.entry, options={
            **config, "history_request": request,
            **({"history_replacements": replacements} if replacements else {}),
        })
        self.history_request = request

    def _repair_settings(self, config):
        source_keys = ("sources", "mode", "scope", "regime", "confirmation", "confirmed_at", "incarnations", "history_days")
        zone = (TEMPO_ZONE.key if config.get("mode", "local") != "local" or config.get("regime") == "tempo"
                else self.hass.config.time_zone)
        return dump([config.get(key) for key in source_keys]), zone, Policy(
            config["raw_hours"], config["half_days"], int(config["energy_gap_minutes"] * HOUR / 60),
            int(config["power_gap_minutes"] * HOUR / 60), Decimal(str(config["max_kw"])),
        )

    def matches_repair_config(self):
        try:
            settings = self.entry.options or self.entry.data
            return (self._repair_config == self._repair_settings(settings)
                    and self._repair_config[1:] == (self.store.zone.key, self.store.policy)
                    and self.history_days == settings["history_days"]
                    and self.store.mode == settings.get("mode", "local"))
        except (KeyError, TypeError, ValueError, ArithmeticError):
            return False

    async def admit_repair(self, request, review, recorded, confirm):
        """Caller holds setup and replay locks; SQLite is the handoff authority."""
        config = self.entry.options or self.entry.data
        replacements = dict(config.get("history_replacements", {}))
        for source in self.sources.values():
            new = request.get("replacement_since", 0) if source.role in request["roles"] else 0
            if fence := max(self.replacement_since(source), new):
                replacements[source.identity] = fence
        request["admission"] = {
            "previous": (config.get("history_request") or {}).get("id"),
            "replacements": replacements,
            "series": {name: repair_series(row) for name, row in recorded.items()},
        }
        caller = asyncio.current_task()
        deadline = monotonic() + REPAIR_TIMEOUT
        expected = review_series(recorded)

        async def decide():
            return await confirm() and not caller.cancelling() and monotonic() < deadline

        def accepted():
            # A committed handoff outranks stale HA options even if mirroring
            # fails. Until reconciliation no old replay or review is valid.
            self.history_request = request
            try:
                self._save_repair(request)
            except (OSError, sqlite3.Error, ValueError, RuntimeError):
                self.history_status = {"id": request["id"], "status": "paused"}
                _LOGGER.error("Recorder repair committed; reload Eleconomy to recover its options")
                return
            self.history_status = {"id": request["id"], "status": "active"}
            self._launch_replay(self.history_task)
            self.notify("import")

        operation = partial(start_repair, self.hass, review, request, expected, decide, deadline)
        while monotonic() < deadline:
            completion = queue_repair(self.hass, review.recorder, operation)
            timer = self.hass.loop.call_later(deadline - monotonic(), completion.cancel)
            try:
                await self._finish_history_write(asyncio.wrap_future(completion), accepted)
                return
            except asyncio.CancelledError:
                if completion.cancelled() and not caller.cancelling():
                    raise Stale("Recorder queue unavailable before admission") from None
                raise
            except (Stale, sqlite3.OperationalError) as exc:
                if caller.cancelling():
                    raise asyncio.CancelledError from None
                if (not isinstance(exc, WriterBusy) and (getattr(exc, "sqlite_errorcode", 0) & 255)
                        not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)):
                    raise
                await asyncio.sleep(.02)
            finally:
                timer.cancel()
        raise Stale("History writer unavailable before admission")

    def _launch_replay(self, previous=None):
        request = self.history_request

        async def run():
            if previous is not None:
                await asyncio.gather(previous, return_exceptions=True)
            await replay(self, request)

        self.history_task = self.entry.async_create_background_task(self.hass, run(), "Eleconomy historical statistics")

    async def start(self):
        self.incarnations.configured = self.watches
        now = self.now()
        await self.hass.async_add_executor_job(self.store.initialize, str(day_at(now, self.store.zone)))
        self.history_reset = await self.hass.async_add_executor_job(self.store.reset_state)
        if self.history_reset.get("operation") == "factory":
            raise FactoryResetPending
        await self.hass.async_add_executor_job(self.store.begin_collection, tuple(self.sources.values()))
        try:
            await self._start_collection(now)
        except BaseException:
            await self.hass.async_add_executor_job(self.store.abandon_collection)
            raise

    async def _start_collection(self, now):
        configured = (self.history_request or {}).get("id")
        if recovered := await self.hass.async_add_executor_job(committed_repair, self.store, configured):
            self._save_repair(recovered)
        await self.hass.async_add_executor_job(partial(self.store.close, now,
                                                       era=self.history_reset.get("era", 0)))
        if self.history_days and not self.history_reset and not self.history_request and self.store.mode != "enedis":
            self.initial_history = await self.hass.async_add_executor_job(
                self.store.initial_history, day_at(now, self.store.zone), self.history_days)
        self.history_request = self.configured_history_request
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
        await self.refresh_imports()
        history_start = (now - (self.history_days + 1) * 24 * HOUR if self.history_days else
                         bounds(day_at(now, self.store.zone), self.store.zone)[0])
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
        if "recorder" in self.hass.config.components and self.store.mode != "enedis":
            unsubscribe = self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_update)
            try:
                await prepare_history(self)
            finally:
                unsubscribe()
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
        for entity, source in tracked.items():
            epoch = str(self.epochs[source.role])
            if (prior := self.recorder_history.get(epoch)) is None:
                continue
            binding = recorder_identity_binding(self.hass, source)
            if entity in self.invalid or binding is None or list(binding[:2]) != prior["binding"][:2]:
                self.recorder_history.pop(epoch)
                self.recorder_history_dirty = True
            elif list(binding) != prior["binding"]:
                # We were not watching during the failed unload or cut.
                # Tighten time, but never forget the series of this epoch.
                self._set_recorder_history(epoch, {**prior, "binding": list(binding), "since": binding[2],
                                                   "kind": "registry_boundary"})
        self.unsub = [
            *listeners,
            async_track_state_change_event(self.hass, tracked, self._capture),
            async_track_state_report_event(self.hass, tracked, self._capture),
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_update),
            self.hass.async_add_shutdown_job(HassJob(self._shutdown)),
        ]
        self.worker = self.entry.async_create_background_task(self.hass, self._run(), "Eleconomy writer")
        if tracked and "recorder" in self.hass.config.components:
            if any(source.kind == "energy" for source in tracked.values()):
                self.current_importer = self.entry.async_create_background_task(
                    self.hass, self._import_current(), "Eleconomy current-day recovery",
                )
        self.history_task = None
        requested = self.configured_history_request
        if requested and self.history_request == requested:
            self._launch_replay()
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
            if entity in self.sources and entity not in self.watches:
                source = self.sources[entity]
                with self._recorder_identity_lock:
                    self._recorder_generations[entity] = self.recorder_generation(entity) + 1
                at = stamp(event.time_fired)
                changes = set(event.data.get("changes", ()))
                if (event.data["action"] == "remove" or "old_entity_id" in event.data
                        or not self._identity_matches(source)
                        or changes & {"device_id", "unique_id", "config_entry_id", "config_subentry_id", "disabled_by"}):
                    self._invalidate(entity, at)
                epoch = str(self.epochs[source.role])
                if (prior := self.recorder_history.get(epoch)) is None:
                    continue
                binding = recorder_identity_binding(self.hass, source)
                previous = prior["binding"]
                if (entity not in self.invalid and event.data["action"] == "update" and "old_entity_id" not in event.data
                        and changes and changes <= {"name", "icon", "labels", "aliases", "area_id"}
                        and binding and list(binding[:2]) == previous[:2] and previous[2] < binding[2] <= at):
                    self._set_recorder_history(epoch, {**prior, "binding": list(binding)})
                elif entity not in self.invalid and binding and list(binding[:2]) == previous[:2]:
                    self._set_recorder_history(epoch, {**prior, "binding": list(binding), "since": binding[2],
                                                       "kind": "registry_boundary"})
                else:
                    self.recorder_history.pop(epoch, None)
                    self.recorder_history_dirty = True
                    self.wake.set()

    def remember_recorder(self, source, binding, signature, since, kind):
        epoch = self.epochs[source.role]
        row = {"entity": source.entity, "epoch": epoch, "binding": list(binding),
               "series": signature, "since": since, "kind": kind}
        prior = self.recorder_history.get(str(epoch))
        if (prior and not prior.get("series_changed") and row["binding"] == prior["binding"]
                and signature == prior["series"] and prior["since"] <= since):
            return
        self._set_recorder_history(str(epoch), row)

    def mark_recorder_series_changed(self, source, binding):
        epoch = str(self.epochs[source.role])
        with self._recorder_identity_lock:
            row = self.recorder_history.get(epoch)
            if row and row["binding"] == list(binding) and not row.get("series_changed"):
                entity = source.entity
                self._recorder_generations[entity] = self.recorder_generation(entity) + 1
                self._set_recorder_history(epoch, {**row, "series_changed": True})

    def _set_recorder_history(self, key, row):
        if row != self.recorder_history.get(key):
            self.recorder_history[key] = row
            self.recorder_history_dirty = True
            self.wake.set()

    async def pin_recorder_window(self, source, binding, signature):
        """Persist the identity of the first statistical read before its publication."""
        if signature is None:
            return True
        prior = self.recorder_history.get(str(self.epochs[source.role]))
        if prior:
            if (prior["binding"] != list(binding) or prior.get("series_changed")
                    or prior["series"] != signature):
                if prior["series"] != signature:
                    self.mark_recorder_series_changed(source, binding)
                return False
        else:
            self.remember_recorder(source, binding, signature, binding[2], "registry_boundary")
        # A concurrent worker may already be flushing this snapshot. Wait for
        # it even if that worker has cleared the dirty flag.
        await self.persist_recorder_history()
        return True

    async def persist_recorder_history(self):
        async with self._recorder_history_lock:
            if self.recorder_history_dirty:
                self.recorder_history_dirty = False
                try:
                    await self.commit_history(self.store.save_recorder_history, dict(self.recorder_history),
                                              self.history_reset.get("era", 0))
                except (OSError, sqlite3.Error, ValueError):
                    self.recorder_history_dirty = True
                    self.wake.set()
                    raise

    @callback
    def _invalidate(self, entity, at):
        if at > self.invalid_since.get(entity, -1):
            with self._recorder_identity_lock:
                self.invalid.add(entity)
                self.invalid_since[entity] = at
                self._recorder_generations[entity] = self.recorder_generation(entity) + 1
            self._enqueue(entity, Reading(at, None, invalidate=True))
            self.notify("proof")

    def recorder_generation(self, entity):
        return self._recorder_generations.get(entity, 0)

    @contextmanager
    def recorder_commit_guard(self, tokens):
        # Executor holds this guard only across the final SQLite commit,
        # never during recovery, proof preparation or writer admission.
        barrier = self.store.barrier
        with self._recorder_identity_lock, barrier.lock:
            if self.stopping.is_set() or any(
                entity in self.invalid or generation != self.recorder_generation(entity) or
                self.store.signal_scope(self.sources[entity]) in barrier.review
                for entity, generation in tokens
            ):
                raise Stale("Recorder authority changed before commit")
            if barrier.failed or barrier.closed:
                raise Stale("Collection closed before Recorder commit")
            yield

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
        scope = self.store.signal_scope(source)
        previous = self._last_event.get(entity)
        significant = point.invalidate or source.kind == "energy" and (
            previous is None or point.at <= previous.at or point.value is None or
            previous.value is not None and point.value < previous.value or point.reset != previous.reset)
        if significant:
            self.store.barrier.signal(scope)
        if previous is None or point.at > previous.at:
            self._last_event[entity] = point
        if len(self.queue) >= QUEUE_SIZE:
            if not self.overflow:
                _LOGGER.warning("Eleconomy collection queue overflowed; uncommitted samples discarded")
            self.overflow = True
            for epoch, _, signal in self.queue:
                lost = self.store.epochs_by_id[epoch]["source"]
                self.store.barrier.contest(self.store.signal_scope(Source(**lost)), "overflow")
            self.store.barrier.contest(scope, "overflow")
            self.queue.clear()
            self.queue.extend((self.epochs[selected.role], Reading(
                self.invalid_since.get(name, point.at), None, invalidate=name in self.invalid,
            ), None) for name, selected in self.sources.items())
            self.latest_power = None
            self.notify("proof")
        else:
            self.queue.append((self.epochs[source.role], point, scope if significant else None))
            if source.role == "power":
                self.latest_power = (point if point.value is not None
                                     and point.value <= self.store.policy.max_kw else None)
        self.wake.set()
        if source.role in ("power", "period") or point.invalidate:
            self.notify("live")

    @callback
    def notify(self, kind, *, scoped=False, **metadata):
        if self.stopping.is_set():
            return
        if not scoped and (kind in ("proof", "plan") or kind == "days" and not metadata.get("days")):
            self.ui_generation += 1
        if kind != "live":
            # Private invalidation hints must not themselves feed Recorder.
            async_dispatcher_send(self.hass, UPDATE_EVENT, {"entry_id": self.entry.entry_id, "kind": kind, **metadata})
        elif self.update_timer is None:
            self.update_timer = self.hass.loop.call_later(1, self._publish_live)

    @callback
    def _publish_live(self):
        self.update_timer = None
        if not self.stopping.is_set():
            async_dispatcher_send(self.hass, UPDATE_EVENT, {"entry_id": self.entry.entry_id, "kind": "live"})

    def active_power(self):
        point = self.latest_power
        if (point and not self.stopping.is_set() and self.admission(self.scope) is not None
                and 0 <= self.now() - point.at <= self.store.policy.power_gap):
            return {"value": str(point.value * 1000), "unit": "W", "quality": "instantaneous",
                    "observed_at": point.at}
        return None

    def admission(self, scope=None):
        return self.store.barrier.stamp("grid" if scope == "grid_import" else scope)

    def admitted(self, stamp, scope=None):
        return stamp is not None and stamp == self.admission(scope)

    def _error(self):
        if not self.failed:
            _LOGGER.error("Eleconomy storage operation failed")
            self.notify("proof")
        self.failed = True

    async def _run(self):
        # Keep a failed batch at the head until it can be committed or unload is refused.
        pending = []
        next_tick = 0.0
        while True:
            if (not self.queue and not pending and not self.tick
                    and not self.recorder_history_dirty and not self.stopping.is_set()):
                self.wake.clear()
                try:
                    async with asyncio.timeout(INTERVAL):
                        await self.wake.wait()
                except TimeoutError:
                    pass
            now = self.hass.loop.time()
            try:
                if self.recorder_history_dirty:
                    await self.persist_recorder_history()
                if not pending:
                    pending = [self.queue.popleft() for _ in range(min(BATCH_SIZE, len(self.queue)))]
                if pending:
                    batch = [(epoch, point) for epoch, point, _ in pending]
                    changed = await self.hass.async_add_executor_job(self.store.ingest, batch)
                    signals = [scope for _, _, scope in pending if scope]
                    self.store.barrier.committed(signals)
                    if signals and self.store.barrier.review:
                        self.notify("proof")
                    if changed:
                        self.notify("live")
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
                published = []
                try:
                    await self.hass.async_add_executor_job(partial(self.store.maintain, self.now(), published=published))
                except (OSError, sqlite3.Error, ValueError):
                    self._error()
                    self.recalculation_failures += 1
                else:
                    self.failed = False
                if published:
                    self.notify("days", days=published)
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
                        if accepted and self.rate_publication != publication:
                            self.rate_publication = publication
                            self.notify("plan")
            if self.stopping.is_set() and not self.queue and not self.recorder_history_dirty:
                return True

    async def _recover_window(self, instance, source, day, zone, tariff, raw, *, until=None, linked=(), recheck=None):
        async with self.recorder_replay_lock:
            if recheck is not None and self.configured_history_request != recheck:
                return
            requests, lanes = [], []
            for lane in (source, *linked):
                entity = lane.entity
                if (self.stopping.is_set() or entity in self.invalid or not self.replay_ready()
                        or self.store.barrier.recorder_excluded(self.store.signal_scope(lane))):
                    continue
                binding = recorder_identity_binding(self.hass, lane)
                if binding is None:
                    continue
                token = (entity, self.recorder_generation(entity))
                replacement = self.replacement_since(lane)
                epoch = self.epochs[lane.role]
                row = self.recorder_history.get(str(epoch))
                row = row if row and row["binding"] == list(binding) else None
                if row and row.get("series_changed"):
                    continue
                expected = {"expected_series": row["series"]} if row else {}
                boundary = binding[2]
                if recheck is not None:
                    if not row or not matches_history(row, lane, epoch, binding, row["series"]):
                        continue
                    boundary = row["since"]
                    expected["fingerprint"] = True
                since = await self.hass.async_add_executor_job(self.store.history_fence, epoch,
                                                               max(boundary, replacement))
                if raw or until is not None:
                    expected["load_counter_boundary"] = partial(self.store.recorder_boundary, epoch)
                args = (self.hass, lane, self.store.policy, day, zone, raw, since)
                requests.append((fetch, (*args, tariff), expected) if until is None else
                                (fetch_current, (*args, until), expected))
                lanes.append((lane, epoch, binding, replacement, token))
            if not requests:
                return
            if len(requests) > 1:
                answers = await instance.async_add_executor_job(fetch_batch, self.hass, requests)
            else:
                reader, args, expected = requests[0]
                try:
                    answers = [await instance.async_add_executor_job(partial(reader, *args, **expected))]
                except SeriesChanged as err:
                    answers = [err]
            windows, tokens, stamps = [], [], {}
            for (lane, epoch, binding, replacement, token), result in zip(lanes, answers, strict=True):
                if (self.stopping.is_set() or lane.entity in self.invalid
                        or recorder_identity_binding(self.hass, lane) != binding
                        or self.replacement_since(lane) != replacement):
                    continue
                if isinstance(result, SeriesChanged):
                    if result.present:
                        self.mark_recorder_series_changed(lane, binding)
                    continue
                if raw:
                    if getattr(result, "raw_limited", False):
                        self.recorder_raw_limited.add(lane.role)
                    else:
                        self.recorder_raw_limited.discard(lane.role)
                if result and not await self.pin_recorder_window(lane, binding, getattr(result, "signature", None)):
                    continue
                if recheck is not None and result.statistics_stamp is not None:
                    stamps[lane.role, day] = result.statistics_stamp, token[1]
                if not tariff and (result or getattr(result, "physical_cut", False)
                                   or getattr(result, "statistical_inputs", ())):
                    windows.append((epoch, result))
                    tokens.append(token)
            if windows and (recheck is None or self.configured_history_request == recheck):
                guard = partial(self.recorder_commit_guard, tuple(tokens))
                operation = (partial(self.store.import_windows, day, windows, commit_guard=guard) if linked else
                             partial(self.store.import_window, windows[0][0], day, windows[0][1], commit_guard=guard))
                changed = await self.commit_history(operation)
                if changed:
                    self.notify("days", scoped=True)
            if recheck is not None and self.configured_history_request == recheck:
                for key, fingerprint in stamps.items():
                    if key in self._closed_stamps or len(self._closed_stamps) < MAX_RECHECK_STAMPS:
                        self._closed_stamps[key] = fingerprint

    async def _recheck_closed(self, instance, groups, today, *, changed_only=False):
        """Revisit retained ranges of the completed request without moving its cursor."""
        request = self.configured_history_request
        if not request or not self.replay_ready():
            return
        try:
            status = await self.hass.async_add_executor_job(Imports(self.store).status, request["id"])
        except Stale:
            return  # First setup: the initial importer still owns this work.
        params = status["parameters"]
        if (status["status"] not in ("success", "partial") or params.get("kind") != "recorder"
                or params["request"] != request):
            return
        ranges = {}
        fences = {}
        for role, details in status.get("report_by_source", {}).items():
            if (details.get("retained_first") and role in self.epochs
                    and params["epochs"].get(role) == self.epochs[role]):
                epoch = self.epochs[role]
                row = self.recorder_history.get(str(epoch))
                if row and not row.get("series_changed"):
                    ranges[role] = (date.fromisoformat(details["retained_first"]),
                                    date.fromisoformat(details["retained_last"]))
                    fences[role] = row["since"]
        if not ranges:
            return
        authority = request["id"], self.history_reset.get("era", 0)
        if self._closed_request != authority:
            self._closed_stamps.clear()
            self._closed_request = authority
        if changed_only:
            for lanes in groups.values():
                for lane in lanes:
                    if lane.role in fences:
                        fences[lane.role] = await self.hass.async_add_executor_job(
                            self.store.history_fence, self.epochs[lane.role],
                            max(fences[lane.role], self.replacement_since(lane)))
        failed = False
        for batch in self._closed_batches(groups, ranges, today):
            if self.stopping.is_set() or self.configured_history_request != request:
                return
            observed = {}
            if changed_only:
                windows = [(lane, day, fences[lane.role]) for day, lanes in batch for lane in lanes]
                try:
                    observed = await instance.async_add_executor_job(
                        statistics_stamps, self.hass, windows, self.store.zone)
                except (ValueError, OSError, sqlite3.Error):
                    failed = True
                    continue
            for day, lanes in batch:
                if changed_only and all(
                    self._closed_stamps.get((lane.role, day)) ==
                    (observed[lane.role, day], self.recorder_generation(lane.entity))
                    for lane in lanes
                ):
                    continue
                try:
                    await self._recover_window(instance, lanes[0], day, self.store.zone, False, False,
                                               linked=lanes[1:], recheck=request)
                except (ValueError, OSError, sqlite3.Error):
                    failed = True
        if failed:
            raise Stale("Incomplete closed-day recheck")

    @staticmethod
    def _closed_batches(groups, ranges, today):
        # Walk dates across scopes so a busy source never owns the whole sweep.
        day = min(first for first, _ in ranges.values())
        last = min(today-timedelta(days=1), max(last for _, last in ranges.values()))
        batch, size = [], 0
        while day <= last:
            for group in groups.values():
                lanes = [s for s in group if s.role in ranges and ranges[s.role][0] <= day <= ranges[s.role][1]]
                if not lanes:
                    continue
                if size and size+len(lanes) > 24:
                    yield batch
                    batch, size = [], 0
                batch.append((day, lanes))
                size += len(lanes)
            day += timedelta(days=1)
        if batch:
            yield batch

    async def _import_current(self):
        """One bounded raw read at startup/day change, then hourly statistics."""
        from homeassistant.components.recorder import get_instance

        try:
            instance = get_instance(self.hass)
        except KeyError:
            self.current_recorder_failed = True
            return
        last = None
        while not self.stopping.is_set():
            end = self.now()
            day = day_at(end, self.store.zone)
            failed = False
            if self.store.barrier.recorder:
                try:
                    async with self.recorder_replay_lock:
                        await self.commit_history(self.store.retry_recorder_decisions)
                except (ValueError, OSError, sqlite3.Error):
                    failed = True
            groups = {}
            for source in self.sources.values():
                if source.kind == "energy":
                    groups.setdefault(self.store.series(self.epochs[source.role])[0], []).append(source)
            for source, *linked in groups.values():
                if self.stopping.is_set():
                    return
                try:
                    await self._recover_window(instance, source, day, self.store.zone, False,
                                               day != last, until=end, linked=linked)
                except Exception:  # Recorder is optional.
                    failed = True
            try:
                await self._recheck_closed(instance, groups, day, changed_only=last is not None)
            except (ValueError, OSError, sqlite3.Error):
                failed = True
            self.current_recorder_failed = failed
            if not failed:
                last = day
            self.tick = True
            self.wake.set()
            try:
                async with asyncio.timeout(min(CURRENT_RECOVERY_INTERVAL, CLOSED_RECHECK_INTERVAL)):
                    await self.stopping.wait()
            except TimeoutError:
                pass

    async def commit_history(self, operation, *args):
        """Do not release the enclosing replay lock until the executor has finished writing."""
        barrier = self.store.barrier
        before = barrier.recorder.copy(), barrier.review.copy()
        future = self.hass.async_add_executor_job(operation, *args)
        try:
            return await self._finish_history_write(future)
        finally:
            if before != (barrier.recorder, barrier.review):
                # The commit fence already invalidates dependent responses.
                # Prompt sensors to withdraw stale totals without cancelling
                # unrelated UI requests.
                self.notify("proof", scoped=True)

    async def _finish_history_write(self, future, committed=None):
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
        if committed is not None:
            committed()
        if cancelled:
            raise asyncio.CancelledError
        return value

    async def refresh_imports(self):
        try:
            await self.hass.async_add_executor_job(self.store.verify_imports)
        except (OSError, sqlite3.Error, ValueError):
            # The durable cursor remains at costs; next startup or operation
            # can re-verify without replaying the input.
            pass
        self.notify("import")

    async def _shutdown(self):
        # Core enumerates its shutdown jobs before cancelling background tasks.
        # Yield before stop() removes this registration from that list.
        await asyncio.sleep(0)
        async with self.maintenance_lock:
            if not await self.stop():
                _LOGGER.error("Eleconomy could not flush remaining samples before Home Assistant shutdown")
            elif not await self.hass.async_add_executor_job(self.store.finalize_unloaded):
                _LOGGER.error("Eleconomy shutdown left an unfinished collection session")

    async def erase(self, operation):
        """Drain every integration writer before the durable cut. Caller owns entry/setup locks."""
        try:
            if not await self.stop():
                raise ValueError("Could not stop collection")
            at = self.now()
            options = self.entry.options or self.entry.data
            retired = (options.get("history_request") or {}).get("id")
            rebuilt = (history_request({"history_range": "all"}, day_at(at, self.store.zone))
                       if operation == "erase_rebuild" else None)
            self.history_reset = await self.hass.async_add_executor_job(
                self.store.erase_energy, at, operation, retired, rebuilt,
            )
            if operation != "erase_rebuild":
                self.recorder_history.clear()
                self.recorder_history_dirty = False
            # Native send_result is synchronous to enqueue. All reads see
            # stopping while the executor commits, then a different reset token.
            self.maintenance_confirmation = None
            self.ui_generation += 1
            async_dispatcher_send(self.hass, UPDATE_EVENT, {"entry_id": self.entry.entry_id, "kind": "cut"})
            self.factory_pending = operation == "factory"
            self.history_request = self.configured_history_request
            self.history_status = {}
            self.latest_power = None
            self.period_reports.clear()
            self.file_import = NucleusFile()
        finally:
            if not self.factory_pending:
                self.subscribe()
                self.notify("plan")

    async def stop(self):
        for unsubscribe in self.unsub:
            unsubscribe()
        self.unsub.clear()
        self.stopping.set()
        if self.update_timer is not None:
            self.update_timer.cancel()
            self.update_timer = None
        self.wake.set()
        if self.importer:
            await asyncio.gather(self.importer, return_exceptions=True)
        if self.current_importer:
            await asyncio.gather(self.current_importer, return_exceptions=True)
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
        publication = database.pop("last_publication", None)
        database["collection_review"] = sorted(set(self.store.barrier.review.values()))
        database["collection_write_failed"] = self.store.barrier.failed
        database["recorder_raw_limited_sources"] = len(self.recorder_raw_limited)
        if publication is not None:
            database["publication_age_seconds"] = max(0, (self.now()-publication)//1_000_000)
        return {"mode": self.store.mode, "storage_error": self.failed,
                "recorder_error": self.recorder_failed or self.current_recorder_failed, "overflow": self.overflow,
                "recalculation_failures": self.recalculation_failures,
                "source_needs_reconfirmation": bool(self.invalid), **database}
