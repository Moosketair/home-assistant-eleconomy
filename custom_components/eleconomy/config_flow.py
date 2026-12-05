"""Graphical configuration and advanced collection settings."""

from contextlib import nullcontext
import math
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .energy_port import equipment_preview
from .engine.gateways import Credentials
from .engine.model import REGIMES, stamp
from .engine.remote_sync import GATEWAYS, RemoteLedger
from .finance_flow import finance_input
from .gateway_secrets import remove_gateway, store_gateway
from .incarnations import incarnations
from .sources import DOMAIN, registry_identity, source_config, suggestions


def entities(*, multiple=False, sensor=True, of_kind=None):
    config = {"multiple": multiple}
    if sensor:
        config["filter"] = {"domain": "sensor"}
        if of_kind:
            config["filter"]["device_class"] = of_kind
    return selector.EntitySelector(config)


def choices(values, key):
    return selector.SelectSelector({"options": list(values), "translation_key": key, "mode": "dropdown"})


def quantity(low, high, step=1):
    return selector.NumberSelector({"min": low, "max": high, "step": step, "mode": "box"})


SOURCES = {
    vol.Optional("mode"): choices(("local", "enedis", "hybrid"), "mode"),
    vol.Required("scope", default="grid_import"): choices(("grid_import", "site_load"), "scope"),
    vol.Optional("energy"): entities(of_kind="energy"),
    vol.Optional("power"): entities(of_kind="power"),
    vol.Optional("comparisons"): entities(multiple=True, of_kind=["energy", "power"]),
    vol.Optional("equipment"): entities(multiple=True, of_kind=["energy", "power"]),
    vol.Optional("preview_energy", default=False): selector.BooleanSelector(),
    vol.Optional("temperature"): entities(of_kind="temperature"),
    vol.Required("regime", default="base"): choices(REGIMES, "regime"),
    vol.Required("confirm", default=False): selector.BooleanSelector(),
}
ADVANCED = {
    vol.Required("raw_hours", default=72): quantity(1, 8760),
    vol.Required("half_days", default=90): quantity(1, 3650),
    vol.Required("energy_gap_minutes", default=30): quantity(1, 1440),
    vol.Required("power_gap_minutes", default=5): quantity(1, 60),
    vol.Required("max_kw", default=100): quantity(1, 10000),
    vol.Required("history_days", default=30): quantity(0, 366),
    vol.Required("absolute", default=0.5): quantity(0, 1000, 0.01),
    vol.Required("relative", default=10): quantity(0, 10000, 0.1),
    vol.Required("minimum", default=0.2): quantity(0.01, 1000, 0.01),
    vol.Required("consecutive", default=3): quantity(1, 30),
}
REMOTE_RECONFIGURE = vol.Optional("configure_remote", default=False)
FINANCE_ENABLED = vol.Optional("configure_finance", default=False)
FINANCE_REGIME = vol.Optional("finance_regime")
DEFAULTS = {marker.schema: marker.default() for marker in ADVANCED}
INTEGER_KEYS = ("raw_hours", "half_days", "history_days", "consecutive")


class _Steps:
    _previous: dict
    _selected: dict
    _tariffs: dict

    def _runtime(self):
        entries = self.hass.config_entries.async_entries(DOMAIN)
        return getattr(entries[0], "runtime_data", None) if entries else None

    def _remember(self, sources, *, tariff=False):
        if not tariff:
            self._source_step_runtime = self._runtime()
            self._source_options = self._entry_options()
            self._affirmed = {}
        at = stamp(dt_util.utcnow())
        for src in sources:
            if src["role"] not in self._affirmed:
                watch = (incarnations(self.hass).watch(src["entity"])
                         if src["identity"].startswith("unregistered:") else None)
                self._affirmed[src["role"]] = (src, at, watch, watch.proof if watch else None)

    def _unchanged(self, sources):
        runtime = self._runtime()
        if runtime is not self._source_step_runtime or self._entry_options() != self._source_options:
            return False
        for src in sources:
            previous = self._affirmed.get(src["role"])
            if previous is None or previous[0] != src:
                return False
            watch = previous[2]
            if watch is not None and watch.proof != previous[3]:
                return False
            if runtime and runtime.invalid_since.get(src["entity"], -1) >= previous[1]:
                return False
        return True

    def _entry_options(self):
        entries = self.hass.config_entries.async_entries(DOMAIN)
        return dict(entries[0].options or entries[0].data) if entries else {}

    async def _commit_finance(self, settings, expected_contract):
        command = settings.get("finance_command")
        runtime = self._runtime()
        if not runtime or not command or command == self._source_options.get("finance_command"):
            return
        # A submitted native form and a panel edit compete for the same
        # transaction. Commit here, not as the first action of the new runtime.
        async with runtime.rate_lock:
            if runtime.stopping.is_set() or not self._unchanged(settings["sources"]):
                raise ValueError("Configuration changed")
            await self.hass.async_add_executor_job(runtime.finance.apply, command, expected_contract)

    def _has_new_finance_command(self, settings):
        return (settings.get("finance_command") is not None
                and settings.get("finance_command") != self._source_options.get("finance_command"))

    async def _after_sources(self, settings, *, expected_contract=None):
        if settings["mode"] == "local":
            if old := settings.pop("remote", None):
                settings["retired_gateway"] = old["credential_id"]
            settings.pop("configure_remote", None)
            await self._commit_finance(settings, expected_contract)
            return self._finish(settings)
        edit = settings.pop("configure_remote", False)
        def terms(config):
            return [(s["role"], s["identity"], config.get("incarnations", {}).get(s["role"]))
                    for s in config.get("sources", []) if s["role"] in ("energy", "power") or
                    s["role"].startswith("tariff:")]
        if ("remote" not in settings or edit or (settings["mode"] == "hybrid" and
                (self._source_options.get("mode") != "hybrid" or terms(self._source_options) != terms(settings)))):
            if self._runtime() and self._has_new_finance_command(settings):
                raise _SeparateTariffEdit
            self._remote_settings = settings
            return None
        await self._commit_finance(settings, expected_contract)
        return self._finish(settings)

    async def async_step_remote(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        settings = self._remote_settings
        errors = {}
        previous = settings.get("remote", {})
        if user_input is not None:
            reference = None
            try:
                if not user_input["consent"]:
                    raise ValueError
                gateway = user_input["gateway"]
                depth = user_input.get("remote_history", 0)
                if not float(depth).is_integer():
                    raise ValueError
                credential = Credentials(user_input["meter"], user_input["bearer"])
                runtime = self._runtime()
                if runtime and self._has_new_finance_command(settings):
                    raise ValueError("Mixed remote and finance edits")
                remote = runtime.remote if runtime else None
                switching = remote is not None and remote.credentials.meter != credential.meter
                if switching and remote.lock.locked():
                    # The pending response can bind its meter before this edit
                    # becomes effective. Leave the old entry in operation.
                    errors["base"] = "remote_meter"
                else:
                    async with (runtime.rate_lock if runtime else nullcontext(),
                                remote.lock if switching else nullcontext()):
                        if runtime:
                            ledger = RemoteLedger(runtime.store, gateway, int(depth))
                            if not await self.hass.async_add_executor_job(ledger.check_meter, credential.meter):
                                errors["base"] = "remote_meter"
                        elif self._source_options:
                            errors["base"] = "source_changed"
                        if not errors and self._unchanged(settings["sources"]) and (
                            runtime is None or not runtime.stopping.is_set()
                        ):
                            reference = uuid4().hex
                            await store_gateway(self.hass, reference, credential.meter, credential.bearer)
                            if not self._unchanged(settings["sources"]) or runtime and runtime.stopping.is_set():
                                raise ValueError("Source changed")
                            updated = {**settings, "remote": {"gateway":gateway, "history":int(depth),
                                                              "credential_id":reference}}
                            if previous:
                                updated["retired_gateway"] = previous["credential_id"]
                            result = self._finish(updated)
                            if switching:
                                remote.superseded = True  # no new first read before the reload
                            return result
                        errors.setdefault("base", "source_changed")
            except (KeyError, ValueError, TypeError, OSError, sqlite3.Error):
                if reference is not None:
                    await remove_gateway(self.hass, reference)
                errors["base"] = "invalid_remote"
        return self.async_show_form(
            step_id="remote", errors=errors,
            data_schema=self.add_suggested_values_to_schema(vol.Schema({
                vol.Required("gateway", default="myelectricaldata"): choices(GATEWAYS, "gateway"),
                vol.Required("meter"): selector.TextSelector({"type": "password"}),
                vol.Required("bearer"): selector.TextSelector({"type": "password"}),
                vol.Optional("remote_history", default=0): quantity(0, 1095),
                vol.Required("consent", default=False): selector.BooleanSelector(),
            }), {key: previous[value] for key, value in (("gateway", "gateway"), ("remote_history", "history"))
                 if value in previous}),
            description_placeholders={"med": "https://www.v2.myelectricaldata.fr/",
                                      "conso": "https://conso.boris.sh/"},
        )

    async def _authorize(self):
        # The HA Config/Options WS endpoints are admin-only. Defense in depth when a
        # user_context is also supplied by another caller of the registered flow.
        context = self.context.get("context")
        user_id = self.context.get("user_id") or getattr(context, "user_id", None)
        if user_id is None:
            return True
        user = await self.hass.auth.async_get_user(user_id)
        return user is not None and user.is_admin

    async def _sources(self, step, user_input, *, stale=False):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        self._entry_step = step
        errors = {"base": "source_changed"} if stale else {}
        preview = []
        if user_input is not None:
            if user_input.pop("preview_energy", False):
                preview = equipment_preview(self.hass)
                # Preview is not an implicit selection: the administrator picks what to copy.
                errors["preview_energy"] = "choose_equipment" if preview else "no_energy_preview"
            elif not user_input["confirm"]:
                errors["base"] = "confirm"
            else:
                try:
                    user_input.setdefault("mode", self._previous.get("mode", "local"))
                    if user_input["mode"] != "local" and (
                        user_input["scope"] != "grid_import" or self.hass.config.time_zone != "Europe/Paris"
                    ):
                        raise ValueError("remote_zone")
                    sources = source_config(self.hass, user_input)
                except ValueError as err:
                    errors["base"] = str(err)
                else:
                    self._selected = user_input
                    self._remember(sources)
                    return await self.async_step_tariffs()
        return self.async_show_form(
            step_id=step, errors=errors,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(SOURCES), user_input or self._previous),
            description_placeholders={"suggestions": suggestions(self.hass),
                                      "equipment_preview": ", ".join(preview) or "—"},
        )

    async def async_step_tariffs(self, user_input=None):
        schema = {
            vol.Optional("period"): entities(sensor=False),
            vol.Optional("period_map"): selector.TextSelector({"multiline": True}),
            **{vol.Optional(cat): entities(of_kind="energy") for cat in REGIMES[self._selected["regime"]].categories},
        }
        errors = {}
        if user_input is not None:
            try:
                sources = source_config(self.hass, {**self._selected, **user_input})
            except ValueError as err:
                errors["base"] = str(err)
            else:
                self._tariffs = user_input
                self._remember(sources, tariff=True)
                return await self.async_step_advanced()
        return self.async_show_form(
            step_id="tariffs", errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema), user_input if user_input is not None else self._previous),
        )

    async def async_step_advanced(self, user_input=None):
        errors = {}
        if user_input is not None:
            if any(not math.isfinite(float(user_input[key])) for key in DEFAULTS):
                errors["base"] = "numeric"
            elif any(not float(user_input[key]).is_integer() for key in INTEGER_KEYS):
                errors["base"] = "integer"
            elif max(user_input["energy_gap_minutes"], user_input["power_gap_minutes"]) > 60 * user_input["raw_hours"]:
                errors["base"] = "retention_gap"
            else:
                settings = {**self._selected, **self._tariffs, **user_input}
                if entity := settings.pop("rate_publication", None):
                    try:
                        identity = registry_identity(self.hass, entity)
                        if identity.startswith("unregistered:"):
                            raise ValueError
                        settings["automatic_rate"] = {"entity":entity, "identity":identity, "regime":settings["regime"]}
                    except ValueError:
                        return self._advanced_form(user_input, {"rate_publication": "incompatible"})
                edit_finance = settings.pop("configure_finance", False)
                finance_regime = settings.pop("finance_regime", settings["regime"])
                for key in ("finance_command", "finance_plan", "finance_plan_form", "remote", "retired_gateway",
                            "equipment_graph", "equipment_graph_form"):
                    if key in self._source_options:
                        settings[key] = self._source_options[key]
                settings.update({key: int(settings[key]) for key in INTEGER_KEYS})
                settings.pop("confirm", None)
                settings["confirmation"] = uuid4().hex
                try:
                    sources = source_config(self.hass, settings)
                except ValueError as err:
                    errors["base"] = str(err)
                else:
                    if not self._unchanged(sources):
                        self._previous = {**self._selected, **self._tariffs, **user_input, "confirm": False}
                        return await self._sources(self._entry_step, None, stale=True)
                    settings["sources"] = sources
                    settings["confirmed_at"] = {role: at for role, (_, at, _, _) in self._affirmed.items()}
                    settings["incarnations"] = {role: proof for role, (_, _, watch, proof)
                                                in self._affirmed.items() if watch is not None}
                    if edit_finance:
                        self._finance_settings = settings
                        self._finance_regime = finance_regime
                        return await self.async_step_finance()
                    incarnations(self.hass).submitted = {src["entity"]: watch
                        for src, _, watch, _ in self._affirmed.values() if watch is not None}
                    result = await self._after_sources(settings)
                    return result if result is not None else await self.async_step_remote()
        return self._advanced_form(user_input, errors)

    def _advanced_form(self, user_input, errors):
        suggested = dict(user_input or self._previous)
        if user_input is None and (saved := self._previous.get("automatic_rate")):
            suggested["rate_publication"] = saved["entity"]
        return self.async_show_form(
            step_id="advanced", errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({**ADVANCED, FINANCE_ENABLED: selector.BooleanSelector(),
                            REMOTE_RECONFIGURE: selector.BooleanSelector(),
                            vol.Optional("tempo_auto"): selector.BooleanSelector(),
                            vol.Optional("rate_publication"): entities(),
                            FINANCE_REGIME: choices(REGIMES, "regime")}), suggested),
        )

    async def async_step_finance(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        settings = self._finance_settings
        regime = self._finance_regime
        step = f"finance_{regime}"
        text = selector.TextSelector()
        multi = selector.TextSelector({"multiline": True})
        boolean = selector.BooleanSelector()
        schema = {
            vol.Optional("supplier"): text, vol.Optional("offer"): text,
            vol.Optional("effective"): text, vol.Optional("contract_end"): text,
            vol.Optional("monthly_subscription"): text,
            vol.Optional("confirm_ttc"): boolean, vol.Optional("correct_contract"): boolean,
            vol.Optional("allow_unknown"): boolean,
            vol.Optional("payment_plan"): multi, vol.Optional("budget"): text,
            vol.Optional("equipment_graph"): multi, vol.Optional("confirm_graph"): boolean,
        }
        if regime == "hphc":
            schema.update({vol.Optional("hc"): text, vol.Optional("seasons"): multi})
        if regime == "tempo":
            schema.update({vol.Optional("colors"): multi, vol.Optional("correct_colors"): boolean})
        for cat in REGIMES[regime].categories:
            schema[vol.Optional("eur_" + cat)] = text
            schema[vol.Optional("price_" + cat)] = entities()
        errors = {}
        if user_input is not None:
            try:
                changes = finance_input(self.hass, ZoneInfo(self.hass.config.time_zone),
                                        stamp(dt_util.utcnow()), user_input, {**settings, "regime": regime},
                                        settings["sources"], settings["confirmation"])
                runtime = self._runtime()
                expected_contract = None
                if runtime and "finance_command" in changes:
                    if runtime.finance_command != settings.get("finance_command") or runtime.stopping.is_set():
                        raise ValueError("Prior edit pending reload")
                    expected_contract = await self.hass.async_add_executor_job(
                        runtime.finance.validate, changes["finance_command"],
                    )
                elif not runtime and self._previous and "finance_command" in changes:
                    raise ValueError("Finance history unavailable while entry is unloaded")
                elif changes.get("finance_command", {}).get("contract", {}).get("correct"):
                    raise ValueError("No prior contract to correct")
                sources = source_config(self.hass, settings)
            except (ValueError, KeyError, TypeError, OverflowError, sqlite3.Error):
                errors["base"] = "invalid_finance"
            else:
                if not self._unchanged(sources):
                    self._previous = settings
                    return await self._sources(self._entry_step, None, stale=True)
                try:
                    result = await self._after_sources({**settings, **changes}, expected_contract=expected_contract)
                except _SeparateTariffEdit:
                    errors["base"] = "separate_tariff_edit"
                except (ValueError, KeyError, TypeError, OverflowError, sqlite3.Error):
                    errors["base"] = "invalid_finance"
                else:
                    incarnations(self.hass).submitted = {src["entity"]: watch
                        for src, _, watch, _ in self._affirmed.values() if watch is not None}
                    return result if result is not None else await self.async_step_remote()
        suggested = {**settings.get("finance_plan_form", {}),
                     "equipment_graph": settings.get("equipment_graph_form")}
        return self.async_show_form(
            step_id=step, errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema), user_input if user_input is not None else
                {key: val for key, val in suggested.items() if val is not None},
            ),
        )

    async_step_finance_base = async_step_finance
    async_step_finance_hphc = async_step_finance
    async_step_finance_tempo = async_step_finance


class _SeparateTariffEdit(Exception):
    """Keep remote reconfiguration and tariff persistence in separate submissions."""


class ConfigFlow(_Steps, config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry):
        return EleconomyOptions()

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        self._previous = {}
        return await self._sources("user", user_input)

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        self._previous = dict(entry.options or entry.data)
        return await self._sources("reconfigure", user_input)

    def _finish(self, settings):
        if self.context["source"] == config_entries.SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(self._get_reconfigure_entry(), options=settings)
        if settings.get("remote"):
            return self.async_create_entry(title="Eleconomy",
                                           data={k: v for k, v in settings.items() if k != "remote"},
                                           options=settings)
        return self.async_create_entry(title="Eleconomy — Local", data=settings)


class EleconomyOptions(_Steps, config_entries.OptionsFlowWithReload):
    async def async_step_init(self, user_input=None):
        self._previous = dict(self.config_entry.options or self.config_entry.data)
        return await self._sources("init", user_input)

    def _finish(self, settings):
        return self.async_create_entry(title="", data=settings)
