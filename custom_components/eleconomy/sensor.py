"""One shared cached snapshot for the Eleconomy sensors."""

from datetime import timedelta
from decimal import Decimal
import logging

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import callback
from homeassistant.helpers import entity_registry
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator

from .refonte.tariff import UNIT

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    service = entry.runtime_data

    async def read_projection():
        return await hass.async_add_executor_job(service.ledger.projection)

    coordinator = DataUpdateCoordinator(
        hass, _LOGGER, config_entry=entry, name="eleconomy",
        update_method=read_projection, update_interval=timedelta(minutes=1),
        request_refresh_debouncer=Debouncer(hass, _LOGGER, cooldown=1, immediate=True),
        always_update=False,
    )
    await coordinator.async_refresh()

    @callback
    def schedule(_now=None):
        entry.async_create_background_task(hass, coordinator.async_request_refresh(), "Eleconomy sensors")

    # The integration requires Europe/Paris. Refresh the cached date even when
    # no import is running and the last day of the billing cycle just ended.
    entry.async_on_unload(async_track_time_change(hass, schedule, hour=0, minute=0, second=0))
    service.on_projection = schedule

    registry = entity_registry.async_get(hass)
    old_id = registry.async_get_entity_id("sensor", "eleconomy", f"{entry.entry_id}-energy_today")
    if old_id and (old := registry.async_get(old_id)) and old.config_entry_id == entry.entry_id:
        registry.async_remove(old_id)

    async_add_entities(Projection(coordinator, entry.entry_id, key) for key in
                       ("spending_today", "spending_yesterday", "month_estimate", "spending_cycle", "spending_year"))


class Projection(CoordinatorEntity, SensorEntity):
    """Amounts are revisable snapshots, never a meter input for Energy."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = "EUR"
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator, entry_id, key):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}-{key}"
        self._attr_translation_key = key

    @property
    def available(self):
        return super().available and (
            self._attr_translation_key != "spending_yesterday" or self.native_value is not None)

    @property
    def native_value(self):
        data = self.coordinator.data
        if not data:
            return None
        match self._attr_translation_key:
            case "spending_today":
                value = data["spending"]
            case "month_estimate":
                value = data["estimate"]["amount"]
            case _:
                value = data[self._attr_translation_key]
        return None if value is None else Decimal(value) / UNIT
