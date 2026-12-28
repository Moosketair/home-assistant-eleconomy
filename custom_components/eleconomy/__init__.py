"""Eleconomy 0.2. Preserve the reference and storage of existing b1 entries."""

from pathlib import Path
import re


def _config_schema(config):
    from homeassistant.helpers.config_validation import config_entry_only_config_schema

    return config_entry_only_config_schema("eleconomy")(config)


CONFIG_SCHEMA = _config_schema


async def async_setup(hass, config):
    from .frontend import Assets
    from .refonte.http import PanelView, UploadView

    hass.http.register_view(Assets(hass))
    hass.http.register_view(PanelView(hass))
    hass.http.register_view(UploadView(hass))
    return True


async def async_setup_entry(hass, entry):
    from homeassistant.exceptions import ConfigEntryError

    if not re.fullmatch(r"[a-f0-9]{32}", entry.data.get("candidate_03", "")):
        raise ConfigEntryError("Eleconomy 03 requires a fresh test entry. No migration is implemented.")
    if hass.config.time_zone != "Europe/Paris":
        raise ConfigEntryError("Eleconomy 03 requires Europe/Paris on the test instance.")
    from .frontend import register, unregister
    from .refonte.ledger import Ledger
    from .refonte.service import HomeAssistantPorts, Service

    reference = entry.data["candidate_03"]
    root = Path(hass.config.path(".storage", "eleconomy-03"))
    runtime = Service(Ledger(root / (reference + ".sqlite")), HomeAssistantPorts(hass, reference))
    await runtime.start(lambda job, name: entry.async_create_background_task(hass, job, name))
    entry.runtime_data = runtime
    try:
        await register(hass)
        await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])
    except BaseException:
        unregister(hass)
        await runtime.stop()
        del entry.runtime_data
        raise
    return True


async def async_unload_entry(hass, entry):
    from .frontend import unregister
    if not await hass.config_entries.async_unload_platforms(entry, ["sensor"]):
        return False
    entry.runtime_data.on_projection = None
    await entry.runtime_data.stop()
    del entry.runtime_data
    unregister(hass)
    return True


async def async_remove_entry(hass, entry):
    if reference := entry.data.get("candidate_03"):
        from .gateway_secrets import remove_gateway
        await remove_gateway(hass, reference)
