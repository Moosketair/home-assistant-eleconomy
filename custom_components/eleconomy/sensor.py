"""Opt-in native projections. The registry tracks explicit selection and native disable."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
import sqlite3

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.core import CoreState, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory, EntityPlatformState
from homeassistant.helpers.entity_platform import async_get_current_platform
from homeassistant.helpers.storage import Store

from .engine.model import bounds, day_at, SECOND
from .engine.tariffs import ONE_DAY
from .entity_data import Value, catalogue, dependency, read_values
from .runtime import UPDATE_EVENT
from .sources import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    runtime = entry.runtime_data
    collection = runtime.entity_collection = EntityCollection(runtime, async_get_current_platform())
    try:
        collection.authorized = await collection.load_authorizations()
    except (OSError, HomeAssistantError, ValueError):
        # A damaged preference file cannot authorize publishing states.
        collection.authorized = set()
    registered = {row.unique_id: row for row in er.async_entries_for_config_entry(collection.registry, entry.entry_id)
                  if row.domain == "sensor" and row.platform == DOMAIN and not row.disabled}
    loaded = [CollectionStatus(entry)]
    for key, (metric, asset) in catalogue(runtime).items():
        if not (row := registered.get(collection.unique_id(key))):
            continue
        if metric.financial and key not in collection.authorized:
            collection.registry.async_update_entity(row.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION)
            hass.states.async_remove(row.entity_id)
        else:
            loaded.append(Projection(collection, key, metric, asset))
    async_add_entities(loaded)


def exposure_store(hass, entry):
    """Only consent keys, never values. The native registry still owns identities."""
    return Store(hass, 1, f"eleconomy.entities.{entry.entry_id}", private=True, atomic_writes=True)


SCAN_INTERVAL = timedelta(seconds=60)


class CollectionStatus(SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["running", "degraded"]
    _attr_translation_key = "collection_status"
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, entry):
        self._runtime = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}-status"

    async def async_update(self):
        runtime = self._runtime
        self._attr_available = not runtime.stopping.is_set()
        self._attr_native_value = "degraded" if (
            runtime.failed or runtime.recorder_failed or runtime.overflow or runtime.invalid
            or runtime.store.barrier.failed or runtime.store.barrier.review
        ) else "running"


# Period totals are recalculable snapshots. In particular kWh has no class
# or state class: do not advertise a resettable or lifetime Energy source.
INTERVALS = {"live": 30, "sources": 30, "period": 60, "forecast": 300, "import": 60}


class Projection(SensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, collection, key, metric, asset):
        self.collection = collection
        self.key = key
        self.request = metric, asset
        self._attr_unique_id = collection.unique_id(key)
        self._attr_translation_key = metric.key
        self._attr_native_unit_of_measurement = metric.unit
        if asset:
            self._attr_translation_placeholders = {"asset": asset.name}
        if metric.key == "active_power":
            self._attr_device_class = SensorDeviceClass.POWER
        elif metric.key == "next_tariff":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        elif metric.key in ("current_tariff", "import_status"):
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = (
                ["base", "hp", "hc", "blue_hp", "blue_hc", "white_hp", "white_hc", "red_hp", "red_hc"]
                if metric.key == "current_tariff" else
                ["active", "interrupted", "failed", "cancelled", "success", "partial", "multiple"]
            )
        if metric.category == "reliability":
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self.result = Value()
        self._set_value(Value(), write=False)

    async def async_added_to_hass(self):
        self.collection.attach(self)
        self.async_on_remove(lambda: self.collection.detach(self))

    @callback
    def _set_value(self, value, *, write=True):
        if write and self.result == value:
            return
        self.result = value
        native = value.value
        if native is not None and self.native_unit_of_measurement:
            native = float(native) if isinstance(native, (Fraction, Decimal, str)) else native
        self._attr_native_value = native
        self._attr_available = native is not None or value.quality != "unavailable"
        self._attr_extra_state_attributes = value.attributes
        if write and self._platform_state is EntityPlatformState.ADDED:
            self.async_write_ha_state()


class EntityCollection:
    """Only loaded enabled sensors subscribe; one read per lane and entry."""

    def __init__(self, runtime, platform):
        self.runtime = runtime
        self.hass = runtime.hass
        self.platform = platform
        self.registry = er.async_get(self.hass)
        self.store = exposure_store(self.hass, runtime.entry)
        self.authorized = set()
        self.sensors = {}
        self.lanes = {}
        self.unlisten = None

    def unique_id(self, key):
        return f"{self.runtime.entry.entry_id}-metric-{key}"

    def registered(self, key):
        entity_id = self.registry.async_get_entity_id("sensor", DOMAIN, self.unique_id(key))
        return self.registry.async_get(entity_id) if entity_id else None

    async def load_authorizations(self):
        stored = await self.store.async_load()
        if not isinstance(stored, dict) or not isinstance(keys := stored.get("financial"), list):
            return set()
        return {key for key in keys if isinstance(key, str)}

    async def select(self, changes, records):
        if self.hass.state is CoreState.stopping:
            raise OSError("Home Assistant is stopping")
        allowed = set(self.authorized)
        for key, enabled in changes.items():
            if records[key][0].financial:
                if enabled:
                    allowed.add(key)
                else:
                    allowed.discard(key)
        if allowed != self.authorized:
            await self.store.async_save({"financial": sorted(allowed)})
            # Store logs I/O errors, and a stopping Core may defer a write.
            # A fresh reader must see committed consent before success.
            persisted = await exposure_store(self.hass, self.runtime.entry).async_load()
            if persisted != {"financial": sorted(allowed)}:
                raise OSError("Could not save Eleconomy exposure selection")
            self.authorized = allowed
        added = []
        for key, enabled in changes.items():
            row = self.registered(key)
            if row and row.config_entry_id != self.runtime.entry.entry_id:
                continue
            if not enabled:
                if row and not row.disabled:
                    self.registry.async_update_entity(row.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
                    if entity := self.sensors.get(key):
                        await entity.async_remove(force_remove=True)
            elif row is None or row.disabled_by in (None, er.RegistryEntryDisabler.USER,
                                                    er.RegistryEntryDisabler.INTEGRATION):
                if row and row.disabled:
                    self.registry.async_update_entity(row.entity_id, disabled_by=None)
                if key not in self.sensors:
                    added.append(Projection(self, key, *records[key]))
        if added:
            await self.platform.async_add_entities(added)
            # HA's global "disable new entities" preference is respected: the
            # catalogue shows the registry result and lets an admin enable it.

    @callback
    def attach(self, sensor):
        self.sensors[sensor.key] = sensor
        metric, _ = sensor.request
        if self.unlisten is None:
            self.unlisten = async_dispatcher_connect(self.hass, UPDATE_EVENT, self.changed)
        lane = self.lanes.setdefault(metric.lane, SensorLane(self, metric.lane))
        lane.sensors[sensor.key] = sensor
        lane.schedule(0)

    @callback
    def detach(self, sensor):
        self.sensors.pop(sensor.key, None)
        key = sensor.request[0].lane
        lane = self.lanes[key]
        lane.sensors.pop(sensor.key, None)
        if not lane.sensors:
            lane.stop()
            self.lanes.pop(key)
        if not self.sensors and self.unlisten:
            self.unlisten()
            self.unlisten = None

    @callback
    def changed(self, data):
        if data.get("entry_id") != self.runtime.entry.entry_id:
            return
        kind = data["kind"]
        for name, lane in self.lanes.items():
            if kind == "cut" or kind == "proof" and self.runtime.admission() is None:
                for sensor in lane.sensors.values():
                    if kind == "cut" or self.runtime.admission(dependency(self.runtime, sensor.request)) is None:
                        sensor._set_value(Value(quality="unavailable"))
            if (kind in ("cut", "plan", "proof") or kind == "live" and name == "live"
                    or kind == "days" and name in ("period", "forecast")
                    or kind == "import" and name == "import"):
                lane.schedule(0 if kind == "cut" else 0.25)


class SensorLane:
    def __init__(self, collection, name):
        self.collection = collection
        self.name = name
        self.sensors = {}
        self.timer = None
        self.task = None
        self.pending = False

    def schedule(self, delay):
        if self.task:
            self.pending = True
            return
        loop = self.collection.hass.loop
        if self.timer and self.timer.when() <= loop.time() + delay:
            return
        if self.timer:
            self.timer.cancel()
        self.timer = loop.call_later(delay, self.start)

    def start(self):
        self.timer = None
        runtime = self.collection.runtime
        self.task = runtime.entry.async_create_background_task(
            self.collection.hass, self.refresh(), f"Eleconomy entities: {self.name}", eager_start=False)

    def stop(self):
        if self.timer:
            self.timer.cancel()
        if self.task:
            self.task.cancel()

    async def refresh(self):
        runtime = self.collection.runtime
        reset = runtime.history_reset
        sensors = dict(self.sensors)
        scopes = {k: dependency(runtime, sensor.request) for k, sensor in sensors.items()}
        stamps = {k: runtime.admission(scope) for k, scope in scopes.items()}
        boundary = None
        try:
            if not runtime.stopping.is_set():
                try:
                    requests = {k: s.request for k, s in sensors.items() if stamps[k] is not None}
                    values = {}
                    if requests:
                        values, boundary = await read_values(runtime, self.name, requests)
                except (OSError, sqlite3.Error, ValueError):
                    values = {key: Value(quality="unavailable") for key in sensors}
                if runtime.history_reset is reset and not runtime.stopping.is_set():
                    for key, sensor in sensors.items():
                        value = values.get(key, Value(quality="unavailable"))
                        if not runtime.admitted(stamps[key], scopes[key]):
                            value = Value(quality="unavailable")
                        if (self.sensors.get(key) is sensor and
                                (not sensor.request[0].financial or key in self.collection.authorized)):
                            sensors[key]._set_value(value)
        finally:
            self.task = None
            if self.sensors:
                now = runtime.now()
                delay = INTERVALS[self.name]
                if self.name in ("period", "forecast"):
                    boundary = bounds(day_at(now, runtime.store.zone) + ONE_DAY, runtime.store.zone)[0]
                if boundary is not None:
                    delay = min(delay, max(0.05, (boundary - now) / SECOND))
                if self.pending:
                    self.pending = False
                    delay = min(delay, 0.25)
                self.schedule(delay)
