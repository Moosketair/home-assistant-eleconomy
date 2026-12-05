"""An optional native status entity with no energy or source details."""

from datetime import timedelta

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.helpers.entity import EntityCategory


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([CollectionStatus(entry)])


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
        ) else "running"
