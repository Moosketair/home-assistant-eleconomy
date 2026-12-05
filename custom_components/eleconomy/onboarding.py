"""Progressive HA forms for a new entry; submissions remain in the flow until confirmed."""

from uuid import uuid4
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .energy_port import energy_preferences
from .engine.model import REGIMES, stamp
from .finance_fields import hour_selector, hour_string
from .finance_flow import finance_input
from .incarnations import incarnations
from .review import review_values
from .sources import DOMAIN, registry_identity, source_config, source_hints, state_kind
from .tariff_states import serialize


def entities(*, multiple=False, sensor=True, of_kind=None):
    config = {"multiple": multiple}
    if sensor:
        config["filter"] = {"domain": "sensor"}
        if of_kind:
            config["filter"]["device_class"] = of_kind
    return selector.EntitySelector(config)


def choices(values, key):
    return selector.SelectSelector({"options": list(values), "translation_key": key, "mode": "dropdown"})


MODES = ("local", "enedis", "hybrid")
SCOPES = ("grid_import", "site_load")


class Onboarding:
    def _guide_form(self, step, schema, user_input=None, *, errors=None, **placeholders):
        suggested = dict(user_input if user_input is not None else self._draft)
        # Native flows don't offer a stable browser Back action. A user can
        # revisit a step from the final review without losing their other input.
        return self.async_show_form(
            step_id=step, errors=errors,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), suggested),
            description_placeholders={key: str(value) for key, value in placeholders.items()},
        )

    async def async_step_user(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if not hasattr(self, "_draft"):
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()
            self._previous, self._draft, self._finance_draft, self._changes = {}, {}, {}, {}
        errors = {}
        if user_input is not None:
            mode = user_input["mode"]
            if mode != "local" and self.hass.config.time_zone != "Europe/Paris":
                errors["mode"] = "remote_zone"
            else:
                self._draft["mode"] = mode
                if mode != "local":
                    self._draft["scope"] = "grid_import"
                if mode == "enedis":
                    for key in ("energy", "power"):
                        self._draft.pop(key, None)
                    self._remember([])
                    return await self.async_step_equipment()
                return await self.async_step_general()
        return self._guide_form("user", {vol.Required("mode", default="local"): choices(MODES, "mode")},
                                user_input, errors=errors)

    async def _energy(self, excluded=()):
        # A failed load is not the same thing as an empty Energy dashboard.
        try:
            return await energy_preferences(self.hass, excluded), {}
        except (OSError, ValueError, TypeError, KeyError):
            return None, {"base": "energy_unavailable"}

    def _replace(self, supplied, keys):
        for key in keys:
            if key in supplied and supplied[key] not in (None, "", []):
                self._draft[key] = supplied[key]
            else:
                self._draft.pop(key, None)

    async def async_step_general(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        local = self._draft["mode"] == "local"
        schema = {
            vol.Optional("energy"): entities(of_kind="energy"),
            vol.Optional("power"): entities(of_kind="power"),
            vol.Required("confirm", default=False): selector.BooleanSelector(),
        }
        if local:
            schema = {vol.Required("scope", default="grid_import"): choices(SCOPES, "scope"), **schema}
        errors = {}
        if user_input is not None:
            data = {"mode": self._draft["mode"], "scope": user_input.get("scope", "grid_import"),
                    "regime": "base", **{key: user_input[key] for key in ("energy", "power") if key in user_input}}
            try:
                sources = source_config(self.hass, data)
                if not user_input["confirm"]:
                    raise ValueError("confirm")
            except ValueError as err:
                errors["base"] = str(err)
            else:
                self._draft["scope"] = data["scope"]
                self._replace(data, ("energy", "power"))
                self._remember(sources)
                return await self.async_step_equipment()
        shown = user_input if user_input is not None else self._draft
        selected = tuple(shown.get(key) for key in ("energy", "power"))
        preview, _ = await self._energy()
        grid = preview.grid if preview and shown.get("scope", "grid_import") == "grid_import" else ()
        hints = source_hints(self.hass, grid, selected)
        # A separate native step ID leaves no empty “suggestions” line.
        step = "general_suggested" if hints else "general"
        return self._guide_form(step, schema, user_input, errors=errors,
                                **({"suggestions": ", ".join(hints)} if hints else {}))

    async_step_general_suggested = async_step_general

    async def async_step_equipment(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        excluded = (self._draft.get("energy"), self._draft.get("power"))
        preview, errors = await self._energy(excluded)
        candidates = dict(preview.candidates) if preview else {}
        rendered = self._candidate_terms(candidates)
        if user_input is not None:
            imported = tuple(user_input.get("from_energy", ()))
            if user_input.get("select_all"):
                imported = tuple(self._energy_rendered)
            manual = user_input.get("equipment", [])
            if any(entity not in rendered or rendered[entity] != self._energy_rendered.get(entity)
                   for entity in imported):
                errors["base"] = "source_changed"
            else:
                combined = list(dict.fromkeys((*imported, *manual)))
                try:
                    sources = source_config(self.hass, {
                        **self._main(), "equipment": combined, "regime": "base",
                    })
                except ValueError as err:
                    errors["base"] = str(err)
                else:
                    self._replace({"equipment": combined}, ("equipment",))
                    self._replace_affirmed(sources, ("equipment:",))
                    return await self.async_step_contract()
        self._energy_rendered = rendered
        return self._guide_form("equipment", self._equipment_schema(candidates), user_input, errors=errors,
                                detected=preview.count if preview else 0, compatible=len(candidates))

    def _candidate_terms(self, candidates):
        terms = {}
        for entity in candidates:
            identity = registry_identity(self.hass, entity)
            watch = incarnations(self.hass).watch(entity) if identity.startswith("unregistered:") else None
            terms[entity] = (identity, state_kind(self.hass.states.get(entity)), watch, watch.proof if watch else None)
        return terms

    @staticmethod
    def _equipment_schema(candidates):
        schema = {vol.Optional("equipment"): entities(multiple=True, of_kind=["energy", "power"])}
        if not candidates:
            return schema
        return {
            vol.Optional("from_energy"): selector.SelectSelector({
                "multiple": True, "mode": "dropdown",
                "options": [{"value": entity, "label": f"{label} ({entity})"}
                            for entity, label in candidates.items()],
            }),
            vol.Optional("select_all", default=False): selector.BooleanSelector(), **schema,
        }

    def _main(self):
        return {key: self._draft[key] for key in ("mode", "scope", "energy", "power")
                if key in self._draft}

    def _replace_affirmed(self, sources, prefixes):
        self._affirmed = {role: proof for role, proof in self._affirmed.items()
                          if not role.startswith(prefixes)}
        self._remember([source for source in sources if source["role"].startswith(prefixes)], tariff=True)

    async def async_step_contract(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is not None:
            regime = user_input["regime"]
            if regime != self._draft.get("regime"):
                for key in ("period", "period_map", *(cat for r in REGIMES.values() for cat in r.categories)):
                    self._draft.pop(key, None)
                self._finance_draft = {}
            self._draft["regime"] = regime
            return await self.async_step_tariffs()
        return self._guide_form("contract", {vol.Required("regime", default="base"): choices(REGIMES, "regime")})

    async def _guided_tariffs(self, user_input=None, *, stale=False):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        regime = self._draft["regime"]
        keys = (*REGIMES[regime].categories, "period") if regime != "base" else ()
        if not keys:
            self._replace_affirmed([], ("tariff:", "period"))
            return await self.async_step_initial_prices()
        schema = {vol.Optional(cat): entities(of_kind="energy") for cat in REGIMES[regime].categories}
        schema = {vol.Optional("period"): entities(sensor=False), **schema}
        errors = {"base": "source_changed"} if stale else {}
        if user_input is not None:
            trial = {**self._main(), "equipment": self._draft.get("equipment", []),
                     "regime": regime, **user_input}
            period = trial.pop("period", None)
            try:
                sources = source_config(self.hass, trial)
                if period and period in {src["entity"] for src in sources}:
                    raise ValueError("duplicate")
                if period:
                    self._capture_tariff_selection(sources, period)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                if period != self._draft.get("period"):
                    self._draft.pop("period_map", None)
                self._replace(user_input, keys)
                if period:
                    return await self.async_step_period_states()
                self._draft.pop("period_map", None)
                self._replace_affirmed(sources, ("tariff:", "period"))
                return await self.async_step_initial_prices()
        return self._guide_form("tariffs", schema, user_input, errors=errors)

    async def _guided_period(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        regime = self._draft["regime"]
        errors = {}
        if user_input is not None:
            try:
                mapping = serialize(regime, user_input, self._draft.get("period_map"))
                sources = source_config(self.hass, {**self._draft, "period_map": mapping})
                current = self._tariff_selection_matches(sources)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                if not current:
                    return await self.async_step_tariffs(stale=True)
                self._draft["period_map"] = mapping
                self._replace_affirmed(sources, ("tariff:", "period"))
                return await self.async_step_initial_prices()
        return self._period_form(regime, self._draft["period"], self._draft.get("period_map"), user_input, errors)

    async def async_step_initial_prices(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        regime = self._draft["regime"]
        text = selector.TextSelector()
        schema = {
            vol.Optional("effective"): selector.DateSelector(),
            vol.Optional("supplier"): text,
            **{vol.Optional("eur_" + cat): text for cat in REGIMES[regime].categories},
            vol.Optional("monthly_subscription"): text,
            vol.Optional("confirm_ttc"): selector.BooleanSelector(),
        }
        if regime == "hphc":
            schema[vol.Optional("hc")] = hour_selector()
        errors = {}
        if user_input is not None:
            try:
                form = {key: val for key, val in user_input.items() if val not in ("", None, False, [])}
                self._finance_changes(form, self._draft, uuid4().hex)
            except (ValueError, KeyError, TypeError, OverflowError):
                errors["base"] = "invalid_finance"
            else:
                self._finance_draft = form
                return await self.async_step_extras()
        return self._guide_form(f"initial_prices_{regime}", schema,
                                user_input if user_input is not None else self._finance_draft, errors=errors)

    async_step_initial_prices_base = async_step_initial_prices
    async_step_initial_prices_hphc = async_step_initial_prices
    async_step_initial_prices_tempo = async_step_initial_prices

    def _finance_changes(self, form, settings, ident):
        # Missing prices remain unknown. The existing financial command still
        # checks effective dates, TTC, price precision and schedules.
        if form.get("effective"):
            form = {**form, "allow_unknown": True}
        if "hc" in form:
            form = {**form, "hc": hour_string(form["hc"])}
        return finance_input(self.hass, ZoneInfo(self.hass.config.time_zone),
                             stamp(dt_util.utcnow()), form, settings, source_config(self.hass, settings), ident)

    async def async_step_extras(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        keys = ("budget", "temperature", "comparisons")
        schema = {
            vol.Optional("budget"): selector.TextSelector(),
            vol.Optional("temperature"): entities(of_kind="temperature"),
            vol.Optional("comparisons"): entities(multiple=True, of_kind=["energy", "power"]),
        }
        errors = {}
        if user_input is not None:
            trial = {**{key: val for key, val in self._draft.items() if key not in keys}, **user_input}
            try:
                sources = source_config(self.hass, trial)
                changes = self._finance_changes(
                    {"budget": trial["budget"]} if trial.get("budget") else {}, trial, uuid4().hex)
            except ValueError as err:
                errors["base"] = str(err) if str(err) in ("duplicate", "incompatible", "recursive", "too_many") \
                    else "invalid_finance"
            else:
                self._changes = changes
                self._replace(user_input, keys)
                self._replace_affirmed(sources, ("temperature", "comparison:"))
                return await self.async_step_review()
        return self._guide_form("extras", schema, user_input, errors=errors)

    async def async_step_review(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is not None:
            action = user_input["next"]
            if action != "create":
                return await {"mode": self.async_step_user, "general": self.async_step_general,
                              "equipment": self.async_step_equipment, "contract": self.async_step_contract,
                              "prices": self.async_step_initial_prices, "extras": self.async_step_extras}[action]()
            settings = {**self._defaults, **{key: val for key, val in self._draft.items() if key != "budget"}}
            try:
                sources = source_config(self.hass, settings)
                if not self._unchanged(sources):
                    raise ValueError
            except ValueError:
                # Restart at the first editable step; do not silently rebind a
                # moved entity or publish a stale scope attestation.
                return self._guide_form("user", {vol.Required("mode", default="local"): choices(MODES, "mode")},
                                        errors={"base": "source_changed"})
            confirmation = uuid4().hex
            try:
                changes = self._finance_changes(self._finance_draft, settings, confirmation)
            except (ValueError, KeyError, TypeError, OverflowError):
                return self.async_abort(reason="configuration_changed")
            settings.update(self._changes, **changes, sources=sources, confirmation=confirmation)
            self._attach_source_proofs(settings)
            if settings["mode"] == "local":
                self._submit_watches()
                return self._finish(settings)
            self._remote_settings = settings
            return await self.async_step_remote()
        draft = self._draft
        actions = ["create", "mode", "general", "equipment", "contract", "prices", "extras"]
        if draft["mode"] == "enedis":
            actions.remove("general")
        return self._guide_form(f'review_{draft["mode"]}_{draft["scope"]}_{draft["regime"]}',
                                {vol.Required("next", default="create"): choices(actions, "review_action")},
                                **review_values(self.hass, draft, self._finance_draft))


for _mode in MODES:
    for _scope in SCOPES if _mode == "local" else ("grid_import",):
        for _regime in REGIMES:
            setattr(Onboarding, f"async_step_review_{_mode}_{_scope}_{_regime}", Onboarding.async_step_review)
