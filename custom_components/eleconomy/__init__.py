"""Eleconomy integration lifecycle; HA imports are lazy for pure engine tests."""

import logging
import sqlite3

_LOGGER = logging.getLogger(__name__)


def _config_schema(config):
    """This integration is configured via a Home Assistant config entry only."""
    from homeassistant.helpers.config_validation import config_entry_only_config_schema

    return config_entry_only_config_schema("eleconomy")(config)


CONFIG_SCHEMA = _config_schema


async def async_setup(hass, config):
    from homeassistant.components import websocket_api

    from .api import financial, history
    from .entity_api import entities
    from .frontend import Assets
    from .import_http import ImportView
    from .ui_api import interface, subscribe
    from .maintenance_api import maintenance

    websocket_api.async_register_command(hass, history)
    websocket_api.async_register_command(hass, financial)
    websocket_api.async_register_command(hass, entities)
    websocket_api.async_register_command(hass, interface)
    websocket_api.async_register_command(hass, subscribe)
    websocket_api.async_register_command(hass, maintenance)
    hass.http.register_view(Assets(hass))
    hass.http.register_view(ImportView(hass))
    return True


async def async_setup_entry(hass, entry):
    from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady

    from .nucleus_ha import TransitionRequired
    from .repairs import clear, report
    from .runtime import FactoryResetPending, Runtime
    from .transition import legacy_kind, paths, pending_factory_removal

    old, path = paths(hass, entry)
    try:
        if entry.data.get("nucleus") != 3:
            # A committed removal outranks a reconstruction whose HA marker
            # had not yet reached disk. Never start a runtime to check it.
            if await hass.async_add_executor_job(pending_factory_removal, path, entry.entry_id):
                raise FactoryResetPending
            kind = await hass.async_add_executor_job(legacy_kind, old)
            report(hass, entry, kind)
            raise ConfigEntryError("Eleconomy must reconstruct beta.4 history; see Home Assistant Repairs")
        runtime = Runtime(hass, entry, path)
        await runtime.start()
    except FactoryResetPending:
        # Core holds setup_lock during this callback. The background finisher
        # waits for it and never starts collectors for a tombstoned entry.
        hass.async_create_background_task(_resume_factory_reset(hass, entry), "Eleconomy pending entry removal")
        raise ConfigEntryError("Eleconomy reset pending; remove the entry in Home Assistant if cleanup fails") from None
    except TransitionRequired as exc:
        raise ConfigEntryError(str(exc)) from None
    except (KeyError, OSError, sqlite3.Error, ValueError):
        raise ConfigEntryNotReady("Eleconomy storage or settings unavailable; history not reset") from None
    entry.runtime_data = runtime
    clear(hass, entry)
    runtime.notify("plan")
    try:
        await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])
    except BaseException:
        if await runtime.stop():
            await hass.async_add_executor_job(runtime.store.finalize_unloaded)
        del entry.runtime_data
        raise
    from .frontend import register

    try:
        await register(hass)
    except (OSError, KeyError, ValueError):
        # A bad/missing static artifact must not take down local collection.
        _LOGGER.error("Eleconomy interface could not be registered; collection remains active")
    return True


async def _resume_factory_reset(hass, entry):
    from .maintenance_api import finish_factory_reset

    try:
        await finish_factory_reset(hass, entry)
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        _LOGGER.error("Eleconomy reset cleanup could not finish; remove the entry in Home Assistant")


async def async_unload_entry(hass, entry):
    from .frontend import unregister

    runtime = entry.runtime_data
    async with runtime.maintenance_lock:
        if not await runtime.stop():
            if not runtime.factory_pending:
                runtime.subscribe()
            return False
        if not await hass.config_entries.async_unload_platforms(entry, ["sensor"]):
            if not runtime.factory_pending:
                runtime.subscribe()
            return False
        if not await hass.async_add_executor_job(runtime.store.finalize_unloaded):
            _LOGGER.error("Eleconomy unloaded with an unfinished collection session; recovery required")
    del entry.runtime_data
    # A reload is unload + setup; tearing down the panel in between makes HA
    # navigate away from the open tab. Only an explicit disable or removal
    # withdraws the public shell. API access still requires a loaded runtime.
    if entry.disabled_by is not None:
        unregister(hass)
    return True


async def async_remove_entry(hass, entry):
    """Deliberately retain private history; no orphan is attached to a new entry."""
    from .frontend import unregister
    from .gateway_secrets import remove_gateway
    from .incarnations import incarnations
    from .repairs import clear, issue_id
    from .sensor import exposure_store
    from homeassistant.helpers import issue_registry as ir

    unregister(hass)
    clear(hass, entry)
    ir.async_delete_issue(hass, "eleconomy", f"{issue_id(entry)}_review")
    tracker = incarnations(hass)
    tracker.configured.clear()
    tracker.submitted.clear()
    await exposure_store(hass, entry).async_remove()
    options = entry.options or entry.data
    for reference in (options.get("remote", {}).get("credential_id"), options.get("retired_gateway")):
        if reference:
            await remove_gateway(hass, reference)
