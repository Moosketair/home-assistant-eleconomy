"""Graphical configuration and advanced collection settings."""

import asyncio
from contextlib import nullcontext
import math
import sqlite3
from uuid import uuid4
from zoneinfo import ZoneInfo

import voluptuous as vol
import probatio
from homeassistant.data_entry_flow import section

from homeassistant import config_entries
from homeassistant.helpers import entity_registry as er, selector
from homeassistant.util import dt as dt_util

from .energy_port import energy_preferences
from .engine.forecast import plan_settings
from .engine.gateways import Credentials
from .engine.model import REGIMES, day_at, stamp
from .engine.remote_sync import GATEWAYS, RemoteLedger
from .engine.tariffs import amount, effective_at
from .finance_flow import finance_input, payment_plan_field, saved_payment_plan
from .finance_fields import annual_last_day, contract_at, hour_selector, money, object_selector
from .finance_selectors import PAYMENT_SECTIONS, finance_selectors, payment_changes, payment_suggestions, payments_fields, saved_fields, to_legacy_form
from .gateway_secrets import remove_gateway, store_gateway
from .history import (
    history_preview, history_request, repair_bindings, repair_request, repair_review, repair_schema, review_series,
)
from .incarnations import incarnations
from .nucleus.store import Stale
from .onboarding import GATEWAY_LINKS, MODES, Onboarding, choices, entities
from .recorder_port import recent_period_states
from .review import _name, _safe
from .sources import DOMAIN, registry_identity, source_config, tic_indexes
from .tariff_states import advertised, fields, serialize, suggestions


def quantity(low, high, step=1):
    return selector.NumberSelector({"min": low, "max": high, "step": step, "mode": "box"})


SOURCES = {
    vol.Required("scope", default="grid_import"): choices(("grid_import", "site_load"), "scope"),
    vol.Optional("energy"): entities(of_kind="energy"),
    vol.Optional("power"): entities(of_kind="power"),
    vol.Optional("comparisons"): entities(multiple=True, of_kind=["energy", "power"]),
    vol.Optional("equipment"): entities(multiple=True, of_kind=["energy", "power"]),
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
    _defaults = DEFAULTS
    _focused = False
    _scope_edit = ()
    _previous: dict
    _selected: dict
    _tariffs: dict

    def _entry(self):
        entries = self.hass.config_entries.async_entries(DOMAIN)
        return entries[0] if entries else None

    def _runtime(self):
        return getattr(self._entry(), "runtime_data", None)

    def _open_existing(self):
        entry = self._entry()
        reset = getattr(self._runtime(), "history_reset", None)
        self._opened_on = (entry, entry.options, entry.data, reset)
        self._previous = dict(entry.options or entry.data)

    def _form_stale(self):
        if not hasattr(self, "_opened_on"):
            return False
        entry, options, data, reset = self._opened_on
        return (self._entry() is not entry or entry.options is not options or entry.data is not data
                or getattr(self._runtime(), "history_reset", None) != reset)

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
        if self._form_stale() or runtime is not self._source_step_runtime or self._entry_options() != self._source_options:
            return False
        if self._focused:
            return sources == self._source_options.get("sources", [])
        if self._scope_edit:
            untouched = lambda seq: {src["role"]: src for src in seq
                                     if not src["role"].startswith(self._scope_edit)}
            if untouched(sources) != untouched(self._source_options.get("sources", [])):
                return False
            sources = [src for src in sources if src["role"].startswith(self._scope_edit)]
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

    def _remote_sources_unchanged(self, settings):
        try:
            current = settings["sources"] if self._focused else source_config(self.hass, settings)
        except ValueError:
            return False
        if getattr(self, "_connect_existing", False):
            runtime = self._runtime()
            return (runtime is not None and not self._form_stale() and runtime is self._source_step_runtime
                    and self._entry_options() == self._source_options
                    and all(src.entity not in runtime.invalid and runtime._identity_matches(src)
                            for src in runtime.sources.values() if src.role in ("energy", "power")
                            or src.role.startswith("tariff:")))
        return current == settings["sources"] and self._unchanged(current)

    def _attach_source_proofs(self, settings):
        prior_times = {role: at for role, at in self._source_options.get("confirmed_at", {}).items()
                       if self._scope_edit and not role.startswith(self._scope_edit)}
        prior_proofs = {role: proof for role, proof in self._source_options.get("incarnations", {}).items()
                        if self._scope_edit and not role.startswith(self._scope_edit)}
        settings["confirmed_at"] = {**prior_times, **{role: at for role, (_, at, _, _) in self._affirmed.items()}}
        settings["incarnations"] = {**prior_proofs, **{role: proof for role, (_, _, watch, proof)
                                                       in self._affirmed.items() if watch is not None}}

    def _submit_watches(self):
        if not self._focused:
            incarnations(self.hass).submitted = {src["entity"]: watch
                for src, _, watch, _ in self._affirmed.values() if watch is not None}

    def _entry_options(self):
        entry = self._entry()
        return dict(entry.options or entry.data) if entry else {}

    async def _commit_settings(self, settings, expected_contract):
        task = self.hass.async_create_task(
            self._commit_settings_locked(settings, expected_contract), "Eleconomy save configuration",
        )
        # The protected work owns the guard even if the submitting HTTP
        # request disconnects after the user confirmed.
        return await asyncio.shield(task)

    async def _commit_settings_locked(self, settings, expected_contract):
        # HA's setup lock also guards unload/reload/remove. Serialize the
        # independent SQL and HA options saves against one another.
        entry = self._entry()
        async with (entry.setup_lock if entry else nullcontext()):
            runtime = self._runtime()
            if not self._remote_sources_unchanged(settings) or runtime and runtime.stopping.is_set():
                return self.async_abort(reason="configuration_changed")
            if not self._has_new_finance_command(settings):
                self._submit_watches()
                return self._finish(settings)
            if runtime is None:
                return self.async_abort(reason="configuration_changed")
            # A source form always submits an attestation, even when every
            # Source field is unchanged. Its timestamps can reopen an epoch.
            # Only a focused form can perform a SQLite-only save, and its
            # entire HA configuration, including attestations, must match.
            if not self._focused or settings != {
                **self._source_options, "finance_command": settings["finance_command"],
            }:
                raise _SeparateFinanceEdit
            async with runtime.rate_lock:
                if runtime.stopping.is_set() or not self._remote_sources_unchanged(settings):
                    return self.async_abort(reason="configuration_changed")
                await self.hass.async_add_executor_job(
                    runtime.finance.apply, settings["finance_command"], expected_contract,
                )
                return self._finish_finance(entry)

    def _has_new_finance_command(self, settings):
        return (settings.get("finance_command") is not None
                and settings.get("finance_command") != self._source_options.get("finance_command"))

    async def _after_sources(self, settings, *, expected_contract=None):
        if settings["mode"] == "local":
            if old := settings.pop("remote", None):
                settings["retired_gateway"] = old["credential_id"]
            settings.pop("configure_remote", None)
            return await self._commit_settings(settings, expected_contract)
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
        return await self._commit_settings(settings, expected_contract)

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
                    entry = self._entry()
                    async with (entry.setup_lock if entry else nullcontext(),
                                runtime.rate_lock if runtime else nullcontext(),
                                remote.lock if switching else nullcontext()):
                        if self._form_stale() or self._runtime() is not runtime:
                            return self.async_abort(reason="configuration_changed")
                        if runtime:
                            ledger = RemoteLedger(runtime.store, gateway, int(depth))
                            if not await self.hass.async_add_executor_job(ledger.check_meter, credential.meter):
                                errors["base"] = "remote_meter"
                        elif self._source_options:
                            errors["base"] = "source_changed"
                        if not errors and self._remote_sources_unchanged(settings) and (
                            runtime is None or not runtime.stopping.is_set()
                        ):
                            reference = uuid4().hex
                            await store_gateway(self.hass, reference, credential.meter, credential.bearer)
                            if not self._remote_sources_unchanged(settings) or runtime and runtime.stopping.is_set():
                                raise ValueError("Source changed")
                            updated = {**settings, "remote": {"gateway":gateway, "history":int(depth),
                                                              "credential_id":reference}}
                            if previous:
                                updated["retired_gateway"] = previous["credential_id"]
                            self._submit_watches()
                            result = self._finish(updated)
                            if switching:
                                remote.superseded = True  # no new first read before the reload
                            return result
                        errors.setdefault("base", "source_changed")
            except (KeyError, ValueError, TypeError, OSError, sqlite3.Error):
                if reference is not None:
                    await remove_gateway(self.hass, reference)
                errors["base"] = "invalid_remote"
        if hasattr(self, "_draft"):
            self._connection = {}
            return self._guide_form("connection", {
                vol.Required("gateway", default="myelectricaldata"): choices(GATEWAYS, "gateway"),
                vol.Required("meter"): selector.TextSelector({"type": "password"}),
                vol.Required("bearer"): selector.TextSelector({"type": "password"}),
                vol.Optional("remote_history", default=0): quantity(0, 1095),
                vol.Required("consent", default=False): selector.BooleanSelector(),
            }, {}, errors=errors, **GATEWAY_LINKS)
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
            description_placeholders=GATEWAY_LINKS,
        )

    def _request_user(self):
        context = self.context.get("context")
        return self.context.get("user_id") or getattr(context, "user_id", None)

    async def _authorize(self):
        # The HA Config/Options WS endpoints are admin-only. Defense in depth when a
        # user_context is also supplied by another caller of the registered flow.
        user_id = self._request_user()
        if user_id is None:
            return True
        user = await self.hass.auth.async_get_user(user_id)
        return user is not None and user.is_admin

    async def _choose_mode(self, step, user_input):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if self._form_stale():
            return self.async_abort(reason="configuration_changed")
        errors = {}
        if user_input is not None:
            mode = user_input["mode"]
            if mode != "local" and self.hass.config.time_zone != "Europe/Paris":
                errors["mode"] = "remote_zone"
            else:
                self._edit_mode = mode
                return await self.async_step_source_details()
        return self.async_show_form(
            step_id=step, errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required("mode", default="local"): choices(MODES, "mode")}),
                user_input if user_input is not None else self._previous),
        )

    async def async_step_source_details(self, user_input=None):
        return await self._sources("source_details", user_input)

    async def _sources(self, step, user_input, *, stale=False):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if self._form_stale():
            return self.async_abort(reason="configuration_changed")
        self._entry_step = step
        errors = {"base": "source_changed"} if stale else {}
        local = self._edit_mode == "local"
        if user_input is not None:
            if not user_input["confirm"]:
                errors["base"] = "confirm"
            else:
                try:
                    user_input["mode"] = self._edit_mode
                    if not local and self.hass.config.time_zone != "Europe/Paris":
                        raise ValueError("remote_zone")
                    if not local:
                        user_input["scope"] = "grid_import"
                    sources = source_config(self.hass, user_input)
                except ValueError as err:
                    errors["base"] = str(err)
                else:
                    self._selected = user_input
                    self._remember(sources)
                    return await self.async_step_tariffs()
        return self.async_show_form(
            step_id=step, errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({key: value for key, value in SOURCES.items() if local or key.schema != "scope"}),
                user_input if user_input is not None else self._previous),
        )

    def _capture_tariff_selection(self, sources, period):
        if self.hass.states.get(period) is None:
            raise ValueError("incompatible")
        candidates = {src["entity"]: (src["identity"], src) for src in sources
                      if src["role"].startswith("tariff:")}
        candidates[period] = (registry_identity(self.hass, period), None)
        at = stamp(dt_util.utcnow())
        self._tariff_selection = {}
        for entity, (identity, source) in candidates.items():
            watch = incarnations(self.hass).watch(entity) if identity.startswith("unregistered:") else None
            self._tariff_selection[entity] = (identity, source, at, watch, watch.proof if watch else None)

    def _tariff_selection_matches(self, sources):
        runtime = self._runtime()
        current = {src["entity"]: src for src in sources if src["role"].startswith("tariff:")}
        for entity, (identity, source, at, watch, proof) in self._tariff_selection.items():
            if (registry_identity(self.hass, entity) != identity or current.get(entity) != source
                    or (watch is not None and watch.proof != proof)
                    or (runtime and runtime.invalid_since.get(entity, -1) >= at)):
                return False
        return True

    async def async_step_tariffs(self, user_input=None, *, stale=False):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if hasattr(self, "_draft"):
            return await self._guided_tariffs(user_input, stale=stale)
        regime = self._selected["regime"]
        schema = {
            vol.Optional("period"): entities(sensor=False),
            **{vol.Optional(cat): entities(of_kind="energy") for cat in REGIMES[regime].categories},
        }
        errors = {"base": "source_changed"} if stale else {}
        if user_input is not None:
            try:
                indexes = {key: val for key, val in user_input.items() if key != "period"}
                sources = source_config(self.hass, {**self._selected, **indexes})
                period = user_input.get("period")
                if period and period in {src["entity"] for src in sources}:
                    raise ValueError("duplicate")
                if period:
                    self._capture_tariff_selection(sources, period)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                self._tariffs = user_input
                if period:
                    return await self.async_step_period_states()
                if self._scope_edit:
                    return await self._finish_scoped(sources, self._tariffs)
                self._remember(sources, tariff=True)
                return await self.async_step_advanced()
        return self.async_show_form(
            step_id="tariffs", errors=errors, description_placeholders={
                "easf": "; ".join(_name(self.hass, e) for e in tic_indexes(self.hass)["easf"]) or "—",
            },
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema), user_input if user_input is not None else
                {**self._previous, **getattr(self, "_tariffs", {})}),
        )

    async def _period_form(self, regime, period, saved, user_input, errors):
        state = self.hass.states.get(period)
        detected = ()
        if user_input is None and not saved and "recorder" in self.hass.config.components:
            from homeassistant.components.recorder import get_instance

            registry = er.async_get(self.hass)
            record = registry.async_get(period)
            recorder = get_instance(self.hass)
            if record and recorder.is_alive():
                since = stamp(max(record.created_at, record.modified_at))
                try:
                    async with asyncio.timeout(2):
                        detected = await recorder.async_add_executor_job(
                            recent_period_states, self.hass, period, since, stamp(dt_util.utcnow()))
                except (KeyError, TimeoutError, ValueError, sqlite3.Error):
                    pass
                if registry.async_get(period) != record:
                    detected = ()
        proposed = fields(regime, saved) if saved else suggestions(state, regime, detected)
        matched = {alias for aliases in proposed.values() for alias in aliases.split("\n") if alias}
        live_states = set(advertised(state))
        suggested_states = ", ".join(_safe(alias) for alias in detected if alias in matched and alias not in live_states) or "—"
        values = user_input if user_input is not None else proposed
        wide = (not hasattr(self, "_draft") or getattr(self, "_alias_editor", False)
                or any("\n" in val or "\r" in val for key, val in {**proposed, **values}.items()
                       if key.startswith("state_") and isinstance(val, str)))
        schema = {vol.Optional("state_" + cat): selector.TextSelector({"multiline": wide})
                  for cat in REGIMES[regime].categories}
        schema[vol.Optional("change_period_source")] = selector.BooleanSelector()
        if not wide:
            schema[vol.Optional("edit_aliases")] = selector.BooleanSelector()
        return self.async_show_form(
            step_id="period_states", errors=errors, description_placeholders={
                "period": _name(self.hass, period), "observed": _safe(state.state) if state else "—",
                "recorded": suggested_states},
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema), values),
        )

    async def async_step_period_states(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input and user_input.get("change_period_source"):
            return await self.async_step_tariffs()
        if hasattr(self, "_draft"):
            if user_input and user_input.get("edit_aliases"):
                self._alias_editor = True
                return await self._period_form(self._draft["regime"], self._draft["period"], self._draft.get("period_map"),
                                               user_input, {})
            return await self._guided_period(user_input)
        regime = self._selected["regime"]
        period = self._tariffs["period"]
        saved = self._previous.get("period_map") if (self._previous.get("period") == period
                                                    and self._previous.get("regime") == regime) else None
        errors = {}
        if user_input is not None:
            try:
                mapping = serialize(regime, user_input, saved)
                sources = source_config(self.hass, {**self._selected, **self._tariffs, "period_map": mapping})
                current = self._tariff_selection_matches(sources)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                if not current:
                    return await self.async_step_tariffs(stale=True)
                self._tariffs["period_map"] = mapping
                if self._scope_edit:
                    return await self._finish_scoped(sources, self._tariffs)
                self._remember(sources, tariff=True)
                return await self.async_step_advanced()
        return await self._period_form(regime, period, saved, user_input, errors)

    async def async_step_advanced(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if self._form_stale():
            return self.async_abort(reason="configuration_changed")
        errors = {}
        if user_input is not None:
            if self._focused and user_input.get("restore_defaults"):
                return self._advanced_form({**user_input, **DEFAULTS, "restore_defaults": False}, {})
            user_input = {k: v for k, v in user_input.items() if k != "restore_defaults"}
            if any(not math.isfinite(float(user_input[key])) for key in DEFAULTS):
                errors["base"] = "numeric"
            elif any(not float(user_input[key]).is_integer() for key in INTEGER_KEYS):
                errors["base"] = "integer"
            elif max(user_input["energy_gap_minutes"], user_input["power_gap_minutes"]) > 60 * user_input["raw_hours"]:
                errors["base"] = "retention_gap"
            else:
                if self._focused:
                    prior = self._source_options.copy()
                else:
                    managed = {key.schema for key in SOURCES} | {
                        "mode", "period", "period_map", "preview_energy",
                        *(cat for regime in REGIMES.values() for cat in regime.categories),
                    }
                    prior = {key: val for key, val in self._source_options.items() if key not in managed}
                settings = {**prior, **({} if self._focused else {**self._selected, **self._tariffs}), **user_input}
                saved_rate = settings.get("automatic_rate", {})
                entity = settings.pop("rate_publication", None)
                clear_rate = settings.pop("remove_rate_publication", False)
                if clear_rate or (saved_rate and saved_rate["regime"] != settings["regime"]):
                    settings.pop("automatic_rate", None)
                if entity and not clear_rate and entity != saved_rate.get("entity"):
                    try:
                        identity = registry_identity(self.hass, entity)
                        if identity.startswith("unregistered:"):
                            raise ValueError
                        settings["automatic_rate"] = {"entity":entity, "identity":identity, "regime":settings["regime"]}
                    except ValueError:
                        return self._advanced_form(user_input, {"rate_publication": "incompatible"})
                edit_finance = settings.pop("configure_finance", False)
                finance_regime = settings.pop("finance_regime", settings["regime"])
                settings.update({key: int(settings[key]) for key in INTEGER_KEYS})
                settings.pop("confirm", None)
                if not self._focused:
                    settings["confirmation"] = uuid4().hex
                try:
                    sources = settings["sources"] if self._focused else source_config(self.hass, settings)
                except ValueError as err:
                    errors["base"] = str(err)
                else:
                    if not self._unchanged(sources):
                        if self._focused:
                            return self.async_abort(reason="configuration_changed")
                        self._previous = {**self._selected, **self._tariffs, **user_input, "confirm": False}
                        return await self._sources(self._entry_step, None, stale=True)
                    settings["sources"] = sources
                    if not self._focused:
                        self._attach_source_proofs(settings)
                    if edit_finance:
                        self._finance_settings = settings
                        self._finance_regime = finance_regime
                        return await self.async_step_finance()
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
                vol.Schema({**{vol.Required(key.schema, default=self._previous.get(key.schema, key.default())): val
                               for key, val in ADVANCED.items()}, FINANCE_ENABLED: selector.BooleanSelector(),
                            REMOTE_RECONFIGURE: selector.BooleanSelector(),
                            vol.Optional("tempo_auto"): selector.BooleanSelector(),
                             vol.Optional("rate_publication"): entities(),
                             vol.Optional("remove_rate_publication"): selector.BooleanSelector(),
                             **({vol.Optional("restore_defaults"): selector.BooleanSelector()} if self._focused else {}),
                            FINANCE_REGIME: choices(REGIMES, "regime")}), suggested),
        )

    async def async_step_finance(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if self._form_stale():
            return self.async_abort(reason="configuration_changed")
        settings = self._finance_settings
        regime = self._finance_regime
        step = f"finance_{regime}"
        text = selector.TextSelector()
        boolean = selector.BooleanSelector()
        structured = finance_selectors()
        schema = {
            vol.Optional("supplier"): text, vol.Optional("offer"): text,
            vol.Optional("effective"): text, vol.Optional("contract_end"): text,
            vol.Optional("monthly_subscription"): text,
            vol.Optional("annual_subscription"): text,
            vol.Optional("confirm_ttc"): boolean, vol.Optional("correct_contract"): boolean,
            vol.Optional("allow_unknown"): boolean,
            vol.Optional("payment_plan"): structured["payment_plan"], vol.Optional("budget"): text,
            vol.Optional("equipment_graph"): structured["equipment_graph"], vol.Optional("confirm_graph"): boolean,
        }
        if settings.get("finance_plan", {}).get("schedule"):
            # The legacy inline payment editor cannot represent a generated schedule.
            schema = {marker: value for marker, value in schema.items() if marker.schema != "payment_plan"}
        if regime == "hphc":
            schema.update({vol.Optional("hc"): hour_selector(), vol.Optional("seasons"): structured["seasons"],
                           vol.Optional("season_transition"): selector.TimeSelector(),
                           vol.Optional("load_hours"): boolean, vol.Optional("clear_hours"): boolean,
                           vol.Optional("remove_contract_end"): boolean})
        if regime == "tempo":
            schema.update({vol.Optional("colors"): structured["colors"], vol.Optional("correct_colors"): boolean})
        for cat in REGIMES[regime].categories:
            schema[vol.Optional("eur_" + cat)] = text
            schema[vol.Optional("price_" + cat)] = entities()
        errors = {}
        if not self._focused:
            schema[vol.Optional("save_sources_only")] = boolean
        if user_input is not None:
            try:
                if user_input.get("save_sources_only"):
                    result = await self._after_sources(settings)
                    return result if result is not None else await self.async_step_remote()
                runtime = self._runtime()
                zone = ZoneInfo(self.hass.config.time_zone)
                form = dict(user_input)
                form.pop("save_sources_only", None)
                calendar = None
                preserved_end = None
                if regime == "hphc":
                    load = form.pop("load_hours", False)
                    clear = form.pop("clear_hours", False)
                    remove_end = form.pop("remove_contract_end", False)
                    at = effective_at(form["effective"], zone) if form.get("effective") else None
                    if load and (clear or remove_end):
                        raise ValueError("Load a schedule without requesting any changes")
                    if load or clear or remove_end or form.get("correct_contract"):
                        if at is None or runtime is None:
                            raise ValueError("An existing contract date is required")
                        calendar = await self.hass.async_add_executor_job(contract_at, runtime.store, at)
                        if self._form_stale() or runtime is not self._runtime():
                            return self.async_abort(reason="configuration_changed")
                    has_hphc = calendar is not None and calendar.contract.regime == "hphc"
                    if load:
                        if not has_hphc:
                            raise ValueError("No current HP/HC contract at this date")
                        self._loaded_calendar = calendar
                        return self._finance_form(step, schema, {**form, **calendar.fields()}, {})
                    if remove_end:
                        if calendar is None or calendar.requested_end is None or (
                            not form.get("correct_contract") or form.get("contract_end")
                        ):
                            raise ValueError("Only remove the end of a verified HP/HC contract without a replacement")
                    elif calendar is not None:
                        preserved_end = calendar.requested_end
                    if clear:
                        if not has_hphc or not form.get("correct_contract") or form.get("hc") or form.get("seasons"):
                            raise ValueError("Clear a verified schedule without supplying another one")
                        form.update(hc=[], seasons=[])
                    elif has_hphc and not (form.get("hc") or form.get("seasons")):
                        form.update(calendar.fields())
                    loaded = getattr(self, "_loaded_calendar", None)
                    if loaded is not None and loaded.contract.effective == at and loaded != calendar:
                        raise ValueError("Off-peak schedule changed after loading")
                legacy = to_legacy_form(form, settings)
                if calendar is not None and calendar.contract.regime == "hphc":
                    calendar.preserve_unchanged(legacy)
                changes = finance_input(self.hass, zone,
                                        runtime.now() if runtime else stamp(dt_util.utcnow()), legacy,
                                        {**settings, "regime": regime},
                                        settings["sources"], getattr(self, "_finance_id", settings["confirmation"]),
                                        preserved_end=preserved_end)
                expected_contract = None
                if runtime and "finance_command" in changes:
                    if runtime.finance_command != settings.get("finance_command") or runtime.stopping.is_set():
                        raise ValueError("Prior edit pending reload")
                    expected_contract = await self.hass.async_add_executor_job(
                        runtime.finance.validate, changes["finance_command"],
                    )
                    if calendar is not None and expected_contract is not None:
                        previous = expected_contract[1]
                        if previous is None or (previous.contract_id, previous.revision) != (
                            calendar.contract.contract_id, calendar.contract.revision,
                        ):
                            raise ValueError("Off-peak schedule changed before validation")
                elif not runtime and self._previous and "finance_command" in changes:
                    raise ValueError("Finance history unavailable while entry is unloaded")
                elif changes.get("finance_command", {}).get("contract", {}).get("correct"):
                    raise ValueError("No prior contract to correct")
                sources = settings["sources"] if self._focused else source_config(self.hass, settings)
            except (ValueError, KeyError, TypeError, OverflowError, sqlite3.Error):
                errors["base"] = "invalid_finance"
            else:
                if not self._unchanged(sources):
                    if self._focused:
                        return self.async_abort(reason="configuration_changed")
                    self._previous = settings
                    return await self._sources(self._entry_step, None, stale=True)
                try:
                    result = await self._after_sources({**settings, **changes}, expected_contract=expected_contract)
                except _SeparateTariffEdit:
                    errors["base"] = "separate_tariff_edit"
                except _SeparateFinanceEdit:
                    errors["base"] = "separate_finance_edit"
                except (ValueError, KeyError, TypeError, OverflowError, sqlite3.Error):
                    errors["base"] = "invalid_finance"
                else:
                    return result if result is not None else await self.async_step_remote()
        return self._finance_form(step, schema, user_input if user_input is not None else saved_fields(settings), errors)

    def _finance_form(self, step, schema, suggested, errors):
        return self.async_show_form(
            step_id=step, errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema), {key: val for key, val in suggested.items() if val is not None},
            ),
        )

    async_step_finance_base = async_step_finance
    async_step_finance_hphc = async_step_finance
    async_step_finance_tempo = async_step_finance


class _SeparateTariffEdit(Exception):
    """Keep remote reconfiguration and tariff persistence in separate submissions."""


class _SeparateFinanceEdit(Exception):
    """Keep SQL tariff changes and HA options in separate submissions."""


class ConfigFlow(Onboarding, _Steps, config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry):
        return EleconomyOptions()

    async def async_step_reconfigure(self, user_input=None):
        if user_input is None:
            self._open_existing()
        return await self._choose_mode("reconfigure", user_input)

    def _finish(self, settings):
        if self.context["source"] == config_entries.SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(self._get_reconfigure_entry(), options=settings)
        settings = {**settings, "nucleus": 3}
        if settings.get("remote"):
            return self.async_create_entry(title="Eleconomy",
                                           data={k: v for k, v in settings.items() if k != "remote"},
                                           options=settings)
        return self.async_create_entry(title="Eleconomy — Local", data=settings)

    def _finish_finance(self, entry):
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_abort(reason="reconfigure_successful")


class EleconomyOptions(_Steps, config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        options = [
            "meter_only", "sources", "equipment_only", "equipment_names", "tariff_sources",
            "finance_only", "payments_only", "budget_only", "temperature_only", "comparisons_only",
            "history_only", "maintenance", "advanced_only",
        ]
        if self._can_connect():
            options.insert(1, "connect_existing")
        return self.async_show_menu(step_id="init", menu_options=options)

    def _can_connect(self):
        runtime = self._runtime()
        return (runtime is not None and runtime.store.zone.key == "Europe/Paris"
                and runtime.store.mode == "local" and runtime.scope == "grid_import")

    async def async_step_connect_existing(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if not self._can_connect():
            return self.async_abort(reason="configuration_changed")
        self._open_existing()
        self._remember([])
        self._focused = True
        self._connect_existing = True
        self._remote_settings = {**self._previous, "mode": "hybrid"}
        return await self.async_step_remote()

    async def async_step_history_only(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        runtime = self._runtime()
        snapshot = repair_review(runtime, self._request_user())
        if snapshot is None:
            return self.async_abort(reason="configuration_changed")
        if user_input is None:
            self._open_existing()
        errors = {}
        candidates = tuple(row.source.entity for row in snapshot.sources)
        selected = frozenset((user_input or {}).get("history_sources", ()))
        recorded = await repair_bindings(runtime, selected or candidates)
        if recorded is None or self._form_stale():
            return self.async_abort(reason="configuration_changed")
        if user_input is not None:
            try:
                request = history_request(user_input, snapshot.today,
                                          last_day=user_input.get("history_last_day"))
            except (TypeError, ValueError, KeyError):
                errors["base"] = "invalid_history_repair"
            else:
                if request is None:
                    return self.async_create_entry(title="", data=None)
                opened, series = self._history_review
                review = opened.select(selected)
                expected = {name: state for name, state in series if not selected or name in selected}
                if (not selected.issubset(candidates) or snapshot.select(selected) != review
                        or review_series(recorded) != expected):
                    return self.async_abort(reason="configuration_changed")
                try:
                    repair_request(request, user_input, review, recorded)
                except (TypeError, ValueError, KeyError):
                    errors["base"] = "invalid_history_repair"
                else:
                    request["correct"] = True

                    async def confirm():
                        # Run only on HA's loop. After authorization there is no
                        # await between sampling the entire context and deciding.
                        if not await self._authorize() or self._form_stale():
                            return False
                        current = repair_review(self._runtime(), self._request_user())
                        return current is not None and current.select(selected) == review

                    async with self.config_entry.setup_lock, runtime.recorder_replay_lock:
                        if not await confirm():
                            return self.async_abort(reason="configuration_changed")
                        try:
                            await runtime.admit_repair(request, review, recorded, confirm)
                        except (Stale, OSError, sqlite3.Error):
                            return self.async_abort(reason="configuration_changed")
                        return self.async_create_entry(title="", data=None)
        # A validation error renders a new review, so take a complete snapshot.
        if selected:
            recorded = await repair_bindings(runtime, candidates)
        preview, _ = await history_preview(self.hass, tuple(runtime.sources.values()))
        if (recorded is None or self._form_stale()
                or repair_review(self._runtime(), self._request_user()) != snapshot):
            return self.async_abort(reason="configuration_changed")
        self._history_review = snapshot, tuple(review_series(recorded).items())
        return self.async_show_form(
            step_id="history_only", errors=errors, last_step=True,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(repair_schema(choices, list(candidates))), user_input or {},
            ),
            description_placeholders=preview,
        )

    async def async_step_sources(self, user_input=None):
        if user_input is None:
            self._open_existing()
        return await self._choose_mode("sources", user_input)

    async def async_step_meter_only(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        runtime = self._runtime()
        if runtime is None or runtime.store.mode == "enedis":
            return self.async_abort(reason="configuration_changed")
        if user_input is None:
            self._begin_scoped(("energy", "power"), ("energy", "power"))
        schema = {marker: field for marker, field in SOURCES.items()
                  if marker.schema in ("energy", "power", "confirm")}
        errors = {}
        if user_input is not None:
            if not user_input.get("confirm"):
                errors["confirm"] = "confirm"
            else:
                try:
                    changes = {key: value for key, value in user_input.items() if key != "confirm"}
                    sources = source_config(self.hass, {**self._selected, **changes})
                    return await self._finish_scoped(sources, changes)
                except ValueError as err:
                    errors["base"] = str(err)
        return self.async_show_form(
            step_id="meter_only", errors=errors,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), user_input or self._previous),
        )

    async def async_step_equipment_names(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is None:
            self._open_existing()
        runtime = self._runtime()
        if runtime is None or self._form_stale():
            return self.async_abort(reason="configuration_changed")
        equipment = {src.entity: src.scope for src in runtime.sources.values() if src.role.startswith("equipment:")}
        errors = {}
        if user_input is not None:
            aliases = {}
            try:
                seen = set()
                for row in user_input.get("aliases", []):
                    entity, name = row["entity"], row.get("name", "").strip()
                    if entity not in equipment or entity in seen or len(name) > 100 or not all(c.isprintable() for c in name):
                        raise ValueError
                    seen.add(entity)
                    if name:
                        aliases[equipment[entity]] = name
            except (TypeError, KeyError, ValueError):
                errors["base"] = "invalid_aliases"
            else:
                async with self.config_entry.setup_lock:
                    if self._form_stale() or runtime is not self._runtime() or runtime.stopping.is_set():
                        return self.async_abort(reason="configuration_changed")
                    self.hass.config_entries.async_update_entry(
                        self.config_entry, options={**self._previous, "equipment_aliases": aliases},
                    )
                    runtime.equipment_aliases = aliases
                    return self.async_create_entry(title="", data=None)
        suggested = {"aliases": [{"entity": entity, "name": runtime.equipment_aliases[scope]}
                                  for entity, scope in equipment.items() if scope in runtime.equipment_aliases]}
        return self.async_show_form(
            step_id="equipment_names", errors=errors, last_step=True,
            data_schema=self.add_suggested_values_to_schema(vol.Schema({
                vol.Optional("aliases"): object_selector("equipment_aliases", {
                    "entity": selector.EntitySelector({"include_entities": list(equipment)}),
                    "name": selector.TextSelector(),
                }, multiple=True, label="entity"),
            } if equipment else {}), user_input if user_input is not None else suggested),
        )

    async def async_step_extras_only(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is None:
            self._begin_scoped(("comparison:", "temperature"), ("comparisons", "temperature"))
        if self._form_stale():
            return self.async_abort(reason="configuration_changed")
        errors = {}
        if user_input is not None:
            changes = {key: value for key, value in user_input.items() if key in ("comparisons", "temperature")}
            try:
                previous = dict(self._previous.get("finance_plan_form", {}))
                budget = user_input.get("budget")
                if budget in (None, ""):
                    previous.pop("budget", None)
                else:
                    previous["budget"] = money(budget)
                changes["finance_plan_form"] = previous
                changes["finance_plan"] = plan_settings({**payment_plan_field(previous.get("payment_plan")),
                                                         "budget": previous.get("budget")})
                sources = source_config(self.hass, {**self._selected, **changes})
                return await self._finish_scoped(sources, changes)
            except (KeyError, ValueError, TypeError, OverflowError):
                errors["base"] = "invalid_extras"
        suggested = {**self._previous, "budget": self._previous.get("finance_plan", {}).get("budget")}
        return self.async_show_form(
            step_id="extras_only", errors=errors,
            data_schema=self.add_suggested_values_to_schema(vol.Schema({
                **{marker: field for marker, field in SOURCES.items() if marker.schema in ("comparisons", "temperature")},
                vol.Optional("budget"): selector.TextSelector(),
            }), user_input if user_input is not None else {k: v for k, v in suggested.items() if v is not None}),
        )

    async def async_step_temperature_only(self, user_input=None):
        return await self._single_extra("temperature", ("temperature",), user_input)

    async def async_step_comparisons_only(self, user_input=None):
        return await self._single_extra("comparisons", ("comparison:",), user_input)

    async def _single_extra(self, key, roles, user_input):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is None:
            self._begin_scoped(roles, (key,))
        if self._form_stale():
            return self.async_abort(reason="configuration_changed")
        errors = {}
        if user_input is not None:
            try:
                sources = source_config(self.hass, {**self._selected, **user_input})
            except ValueError as err:
                errors["base"] = str(err)
            else:
                return await self._finish_scoped(sources, user_input)
        return self.async_show_form(
            step_id=f"{key}_only", errors=errors, last_step=True,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({marker: field for marker, field in SOURCES.items() if marker.schema == key}),
                user_input if user_input is not None else self._previous),
        )

    async def async_step_budget_only(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is None:
            self._open_existing()
        runtime = self._runtime()
        if runtime is None or self._form_stale():
            return self.async_abort(reason="configuration_changed")
        errors = {}
        if user_input is not None:
            try:
                form = dict(self._previous.get("finance_plan_form", {}))
                plan = dict(self._previous.get("finance_plan", {}))
                if user_input.get("budget") not in (None, ""):
                    form["budget"] = plan["budget"] = str(amount(money(user_input["budget"])))
                else:
                    form.pop("budget", None)
                    plan.pop("budget", None)
                settings = {**self._previous, "finance_plan_form": form, "finance_plan": plan}
                settings["finance_plan"] = saved_payment_plan(settings)
            except (KeyError, TypeError, ValueError):
                errors["base"] = "invalid_extras"
            else:
                async with self.config_entry.setup_lock:
                    if self._form_stale() or runtime is not self._runtime() or runtime.stopping.is_set():
                        return self.async_abort(reason="configuration_changed")
                    self.hass.config_entries.async_update_entry(self.config_entry, options=settings)
                    runtime.notify("plan")
                    return self.async_create_entry(title="", data=None)
        return self.async_show_form(
            step_id="budget_only", errors=errors, last_step=True,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional("budget"): selector.TextSelector()}),
                user_input if user_input is not None else runtime.finance_plan),
        )

    async def async_step_maintenance(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is not None:
            return self.async_create_entry(title="", data=None)
        return self.async_show_form(step_id="maintenance", last_step=True)

    async def async_step_payments_only(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is None:
            self._open_existing()
        errors = {}
        runtime = self._runtime()
        if runtime is None or self._form_stale():
            return self.async_abort(reason="configuration_changed")
        if user_input is not None:
            user_input = {key: values[key] for name, keys in PAYMENT_SECTIONS.items()
                          for values in (user_input.get(name, {}),) for key in keys if key in values}
            try:
                if user_input.get("preview_annual"):
                    user_input = {**payment_suggestions(self._previous), **user_input}
                    user_input.update(billing_last_day=annual_last_day(user_input.get("billing_start")),
                                      clear_billing=False, confirm_billing_link=False, preview_annual=False)
                    return self._payments_form(user_input, {})
                changes = payment_changes(user_input, self._previous, day_at(runtime.now(), runtime.store.zone))
            except (TypeError, KeyError, ValueError, OverflowError):
                errors["base"] = "invalid_finance"
            else:
                async with self.config_entry.setup_lock:
                    if self._form_stale() or runtime is not self._runtime() or runtime.stopping.is_set():
                        return self.async_abort(reason="configuration_changed")
                    self.hass.config_entries.async_update_entry(
                        self.config_entry, options={**self._previous, **changes},
                    )
                    runtime.notify("plan")
                    return self.async_create_entry(title="", data=None)
        return self._payments_form(user_input if user_input is not None else payment_suggestions(self._previous), errors)

    def _payments_form(self, suggested, errors):
        fields = payments_fields()
        return self.async_show_form(
            step_id="payments_only", errors=errors, last_step=True,
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema({
                    probatio.Optional(name): section(probatio.Schema({
                        probatio.Optional(key): fields[key] for key in keys
                    }), {"collapsed": name != "schedule_settings"})
                    for name, keys in PAYMENT_SECTIONS.items()
                }),
                {name: {key: suggested[key] for key in keys if key in suggested}
                 for name, keys in PAYMENT_SECTIONS.items()},
            ),
        )

    async def async_step_advanced_only(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        self._open_existing()
        self._remember([])
        self._focused = True
        self._finance_id = uuid4().hex
        return await self.async_step_advanced()

    async def async_step_finance_only(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        self._open_existing()
        self._remember([])
        self._focused = True
        self._finance_id = uuid4().hex
        self._finance_settings = self._source_options.copy()
        self._finance_regime = self._previous["regime"]
        return await self.async_step_finance()

    def _begin_scoped(self, roles, keys):
        self._open_existing()
        self._remember([])
        self._scope_edit = roles
        self._selected = {key: val for key, val in self._previous.items() if key not in keys}

    async def _finish_scoped(self, sources, changes):
        self._remember([source for source in sources if source["role"].startswith(self._scope_edit)], tariff=True)
        if not self._unchanged(sources):
            return self.async_abort(reason="configuration_changed")
        settings = {**self._selected, **changes, "sources": sources, "confirmation": uuid4().hex}
        self._attach_source_proofs(settings)
        result = await self._after_sources(settings)
        if result is None:
            return await self.async_step_remote()
        return result

    async def async_step_tariff_sources(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        self._begin_scoped(("tariff:", "period"), ("period", "period_map", *REGIMES[self._entry_options()[
            "regime"]].categories))
        return await self.async_step_tariffs()

    async def async_step_equipment_only(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is None:
            self._begin_scoped(("equipment:",), ("equipment",))
        errors = {}
        preview = None
        try:
            preview = await energy_preferences(
                self.hass, (src["entity"] for src in self._selected["sources"]
                            if not src["role"].startswith("equipment:")),
            )
        except (OSError, ValueError, TypeError, KeyError):
            errors["base"] = "energy_unavailable"
        candidates = dict(preview.candidates) if preview else {}
        rendered = Onboarding._candidate_terms(self, candidates)
        if user_input is not None:
            imported = tuple(self._energy_rendered) if user_input.get("select_all") else user_input.get("from_energy", ())
            if user_input.get("clear_all"):
                imported = ()
            if any(entity not in rendered or rendered[entity] != self._energy_rendered.get(entity)
                   for entity in imported):
                errors["base"] = "source_changed"
            else:
                manual = () if user_input.get("clear_all") else user_input.get("equipment", ())
                equipment = list(dict.fromkeys((*imported, *manual)))
                try:
                    sources = source_config(self.hass, {**self._selected, "equipment": equipment})
                except ValueError as err:
                    errors["base"] = str(err)
                else:
                    return await self._finish_scoped(sources, {"equipment": equipment})
        self._energy_rendered = rendered
        return self.async_show_form(
            step_id="equipment_only", errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(Onboarding._equipment_schema(candidates)),
                user_input if user_input is not None else self._previous),
            description_placeholders={"detected": str(preview.count if preview else 0),
                                      "compatible": str(len(candidates))},
        )

    def _finish(self, settings):
        if self.hass.config_entries.async_update_entry(self.config_entry, options=settings):
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
        # A successful native options flow with data=None tells HA that there
        # is no deferred options write; the update above ran under the guard.
        return self.async_create_entry(title="", data=None)

    def _finish_finance(self, entry):
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_create_entry(title="", data=None)
