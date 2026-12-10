"""Administrative confirmation using the native, authenticated Repairs flow."""

import sqlite3
from uuid import uuid4

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir

from .engine.gateways import Credentials
from .engine.model import REGIMES, day_at
from .gateway_secrets import load_gateway
from .runtime import Runtime
from .transition import initialize, paths

DOMAIN = "eleconomy"
RECONSTRUCT = "reconstruct_v10"
UNRECOGNIZED = "unrecognized_v10"
OBSOLETE = frozenset({"finance_command", "history_request", "retired_gateway", "confirmation", "confirmed_at",
                      "incarnations"})


def issue_id(entry):
    return f"{RECONSTRUCT}_{entry.entry_id}"


def report(hass, entry, kind):
    ir.async_create_issue(
        hass, DOMAIN, issue_id(entry), is_fixable=kind == "v10",
        severity=ir.IssueSeverity.WARNING, data={"entry_id": entry.entry_id}, is_persistent=False,
        translation_key=RECONSTRUCT if kind == "v10" else UNRECOGNIZED,
        learn_more_url="https://github.com/Moosketair/home-assistant-eleconomy/blob/main/docs/SAUVEGARDE.md",
    )


def clear(hass, entry):
    ir.async_delete_issue(hass, DOMAIN, issue_id(entry))


async def async_create_fix_flow(hass, identifier, data):
    return Reconstruct()


class Reconstruct(RepairsFlow):
    async def async_step_init(self, user_input=None):
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None):
        entry = self.hass.config_entries.async_get_entry(self.data["entry_id"])
        if (entry is None or entry.domain != DOMAIN or entry.disabled_by is not None
                or self.context["issue_id"] != issue_id(entry)):
            return self.async_abort(reason="unavailable")

        errors = {}
        if user_input is not None:
            if not user_input["confirm"]:
                return self.async_abort(reason="cancelled")
            try:
                await self._initialize(entry)
            except (KeyError, OSError, sqlite3.Error, TypeError, ValueError):
                errors["base"] = "parameters_unavailable"
            else:
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_create_entry(data={})
        return self.async_show_form(
            step_id="confirm", data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
            errors=errors,
        )

    async def _initialize(self, entry):
        async with entry.setup_lock:
            if entry.data.get("nucleus") == 3 or entry.state is not ConfigEntryState.SETUP_ERROR:
                raise ValueError("Not a pending beta.4 entry")
            data, options = entry.data, entry.options
            config = dict(options or data)
            if (config["scope"] not in ("grid_import", "site_load") or config["regime"] not in REGIMES
                    or not isinstance(config["sources"], (list, tuple))
                    or (config.get("mode") != "enedis" and not any(
                        src.get("role") in ("energy", "power") for src in config["sources"]
                    )) or len({src["entity"] for src in config["sources"]}) != len(config["sources"])
                    or len({src["role"] for src in config["sources"]}) != len(config["sources"])):
                raise ValueError("Unusable legacy source settings")
            old, new = paths(self.hass, entry)
            runtime = Runtime(self.hass, entry, new)
            store = runtime.store
            store.transitioned = True
            meter = None
            if runtime.remote_config:
                remote = runtime.remote_config
                gateway = await load_gateway(self.hass, remote["credential_id"])
                if gateway is None:
                    raise ValueError("Gateway needs its saved credentials")
                meter = Credentials(gateway["meter"], gateway["bearer"]).meter
                from .nucleus_remote import NucleusLedger

                NucleusLedger(store, remote["gateway"], remote["history"])
            elif store.mode != "local":
                raise ValueError("Gateway settings missing")
            today = str(day_at(runtime.now(), store.zone))
            request = {"id": uuid4().hex, "range": "all", "first": None, "end": today}
            request, replacements, graph_ok, continuity, lost = await self.hass.async_add_executor_job(
                initialize, store, old, config, meter, request,
            )
            if entry.data is not data or entry.options is not options or entry.disabled_by is not None:
                raise ValueError("Settings changed while preparing reconstruction")
            for key in OBSOLETE:
                config.pop(key, None)
            if not graph_ok:
                config["equipment_graph"] = {
                    key: value for key, value in config["equipment_graph"].items()
                    if key not in ("attestation", "source_terms")
                }
            if replacements:
                config["history_replacements"] = replacements
            if store.mode != "enedis":
                config["history_request"] = {**request, "v10_continuity": continuity}
            new_data = {key: value for key, value in data.items() if key not in OBSOLETE} if options else config
            self.hass.config_entries.async_update_entry(
                entry, data={**new_data, "nucleus": 3, "v10_transition": True}, options=config if options else {},
            )
            if not graph_ok or lost:
                ir.async_create_issue(
                    self.hass, DOMAIN, f"{issue_id(entry)}_review",
                    is_fixable=False, severity=ir.IssueSeverity.WARNING, is_persistent=True,
                    translation_key="reconstruct_v10_review",
                )
