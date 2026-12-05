"""HA-loop fence for unregistered entity incarnations."""

from uuid import uuid4
from weakref import WeakValueDictionary

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from .engine.model import stamp

_KEY = "eleconomy_incarnations"


class Incarnation:
    def __init__(self):
        self._id = uuid4().hex
        self._generation = 0
        self.changed_at = -1
        self.listeners = set()

    @property
    def proof(self) -> str:
        return f"{self._id}:{self._generation}"

    @callback
    def revoke(self, at):
        self._generation += 1
        self.changed_at = max(at, self.changed_at + 1)
        for notify in tuple(self.listeners):
            notify(self.changed_at)


class Incarnations:
    def __init__(self, hass):
        self._watched = WeakValueDictionary()
        # Strong references for configured sources across unload/setup, and for
        # the latest submitted form before its config entry reaches setup.
        self.configured = {}
        self.submitted = {}
        hass.bus.async_listen(EVENT_STATE_CHANGED, self._state_removed, self._removal_filter)
        hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_update)

    @callback
    def watch(self, entity) -> Incarnation:
        watch = self._watched.get(entity)
        if watch is None:
            watch = self._watched[entity] = Incarnation()
        return watch

    @callback
    def _removal_filter(self, data):
        return data["new_state"] is None and data["entity_id"] in self._watched

    @callback
    def _state_removed(self, event):
        self._revoke(event.data["entity_id"], stamp(event.time_fired))

    @callback
    def _registry_update(self, event):
        data = event.data
        if data["action"] != "update" or "old_entity_id" in data:
            at = stamp(event.time_fired)
            self._revoke(data["entity_id"], at)
            if old := data.get("old_entity_id"):
                self._revoke(old, at)

    @callback
    def _revoke(self, entity, at):
        if (watch := self._watched.get(entity)) is not None:
            watch.revoke(at)


@callback
def incarnations(hass) -> Incarnations:
    tracker = hass.data.get(_KEY)
    if tracker is None:
        tracker = hass.data[_KEY] = Incarnations(hass)
    return tracker
