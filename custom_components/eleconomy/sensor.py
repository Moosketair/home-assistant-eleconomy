"""One shared cached snapshot for the Eleconomy sensors."""

from datetime import timedelta
from decimal import Decimal
import logging

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfEnergy
from homeassistant.helpers.debounce import Debouncer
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

    def schedule():
        entry.async_create_background_task(hass, coordinator.async_request_refresh(), "Eleconomy sensors")

    service.on_projection = schedule
    async_add_entities(Projection(coordinator, entry.entry_id, key) for key in
                       ("energy_today", "spending_today", "month_estimate", "spending_cycle", "spending_year"))


class Projection(CoordinatorEntity, SensorEntity):
    """Amounts are revisable snapshots, never a meter input for Energy."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, entry_id, key):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}-{key}"
        self._attr_translation_key = key
        if key == "energy_today":
            self._attr_device_class = SensorDeviceClass.ENERGY
            self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
            self._attr_suggested_display_precision = 3
        else:
            self._attr_device_class = SensorDeviceClass.MONETARY
            self._attr_native_unit_of_measurement = "EUR"
            self._attr_suggested_display_precision = 2

    @property
    def native_value(self):
        data = self.coordinator.data
        if not data:
            return None
        match self._attr_translation_key:
            case "energy_today":
                value = data["energy"]
            case "spending_today":
                value = data["spending"]
            case "month_estimate":
                value = data["estimate"]["amount"]
            case _:
                value = data[self._attr_translation_key]
        return None if value is None else Decimal(value) / UNIT
