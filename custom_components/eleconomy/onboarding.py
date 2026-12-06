"""Progressive HA forms for a new entry; submissions remain in the flow until confirmed."""

from uuid import uuid4
from zoneinfo import ZoneInfo
from datetime import date, timedelta
import json

import voluptuous as vol

from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .energy_port import energy_preferences
from .engine.gateways import Credentials
from .engine.model import REGIMES, Source, day_at, stamp
from .engine.remote_sync import GATEWAYS
from .engine.tariffs import windows
from .finance_fields import annual_last_day, hour_selector, hour_string, money, season_selector, seasonal_rows, transition_minute
from .finance_flow import finance_input
from .history import history_preview, history_request, history_schema
from .incarnations import incarnations
from .review import _exact_state, _name, _safe, review_values, review_summary
from .sources import DOMAIN, compatible, registry_identity, source_config, source_hints, state_kind, tic_indexes
from .tariff_states import recognized, serialize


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
GATEWAY_LINKS = {"med": "https://www.v2.myelectricaldata.fr/", "conso": "https://conso.boris.sh/"}


class Onboarding:
    def _guide_form(self, step, schema, user_input=None, *, errors=None, **placeholders):
        suggested = dict(user_input if user_input is not None else self._draft)
        # Native flows don't offer a stable browser Back action. A user can
        # revisit a step from the final review without losing their other input.
        return self.async_show_form(
            step_id=step, errors=errors,
            last_step=step.startswith("review_"),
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
            self._history_request = None
            self._calendar_deferred = False
        errors = {}
        if user_input is not None:
            mode = user_input["mode"]
            if mode != "local" and self.hass.config.time_zone != "Europe/Paris":
                errors["mode"] = "remote_zone"
            else:
                previous = self._draft.get("mode")
                if previous == "local" and self._draft.get("scope") == "site_load" and mode != "local":
                    self._replace({}, ("energy", "power"))
                    self._scope_changed = True
                self._draft["mode"] = mode
                if mode != "local":
                    self._draft["scope"] = "grid_import"
                    return await self.async_step_connection()
                return await self.async_step_general()
        return self._guide_form("user", {vol.Required("mode", default="local"): choices(MODES, "mode")},
                                 user_input, errors=errors)

    async def async_step_connection(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        errors = {}
        if user_input is not None:
            try:
                depth = user_input.get("remote_history", 0)
                if not user_input["consent"] or not float(depth).is_integer():
                    raise ValueError
                Credentials(user_input["meter"], user_input["bearer"])
            except (KeyError, ValueError, TypeError):
                errors["base"] = "invalid_remote"
            else:
                self._connection = user_input
                if self._draft["mode"] == "enedis":
                    self._remember([])
                    return await self.async_step_equipment()
                return await self.async_step_general()
        shown = user_input if user_input is not None else getattr(self, "_connection", {})
        return self._guide_form("connection", {
            vol.Required("gateway", default="myelectricaldata"): choices(GATEWAYS, "gateway"),
            vol.Required("meter"): selector.TextSelector({"type": "password"}),
            vol.Required("bearer"): selector.TextSelector({"type": "password"}),
            vol.Optional("remote_history", default=0): selector.NumberSelector({"min": 0, "max": 1095, "mode": "box"}),
            vol.Required("consent", default=False): selector.BooleanSelector(),
        }, {k: v for k, v in shown.items() if k in ("gateway", "remote_history")}, errors=errors, **GATEWAY_LINKS)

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
        errors = {"base": "scope_changed"} if getattr(self, "_scope_changed", False) else {}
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
                self._scope_changed = False
                self._remember(sources)
                return await self.async_step_equipment()
        shown = user_input if user_input is not None else self._draft
        selected = tuple(shown.get(key) for key in ("energy", "power"))
        preview, _ = await self._energy()
        grid = preview.grid if preview and shown.get("scope", "grid_import") == "grid_import" else ()
        hints = source_hints(self.hass, grid, selected)
        if user_input is None:
            shown = dict(shown)
            for role in ("energy", "power"):
                candidates = [e for e in grid if compatible(self.hass, e, (role,))
                              and self.hass.states.get(e).state not in ("unknown", "unavailable")]
                if not self._draft.get("energy") and not self._draft.get("power") and len(candidates) == 1:
                    shown[role] = candidates[0]
        east = tic_indexes(self.hass)["east"] if shown.get("scope", "grid_import") == "grid_import" else ()
        hints = tuple(dict.fromkeys((*hints, *(e for e in selected if e), *east)))
        details = self._suggestions(hints)
        # A separate native step ID leaves no empty “suggestions” line.
        step = "general_suggested" if details else "general"
        return self._guide_form(step, schema, shown, errors=errors,
                                 **(details if details else {}))

    async_step_general_suggested = async_step_general

    def _suggestions(self, hints):
        grouped = {f"{kind}_{language}": [] for kind in ("energy", "power") for language in ("fr", "en")}
        for entity in hints:
            state = self.hass.states.get(entity)
            kind = state_kind(state)
            if kind not in ("energy", "power") or not compatible(self.hass, entity, (kind,)):
                continue
            for language in ("fr", "en"):
                key = f"{kind}_{language}"
                value = (_safe(state.state) if state.state not in ("unavailable", "unknown") else
                         "indisponible actuellement" if language == "fr" else "currently unavailable")
                grouped[key].append(f"{_name(self.hass, entity)} ({entity}): {value} "
                                    f"{_safe(state.attributes['unit_of_measurement'])}")
        return ({f"suggested_{k}": "; ".join(v) or "—" for k, v in grouped.items()}
                if any(grouped.values()) else {})

    async def async_step_equipment(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        excluded = (self._draft.get("energy"), self._draft.get("power"))
        preview, errors = await self._energy(excluded)
        candidates = dict(sorted(preview.candidates, key=lambda row: (row[1].casefold(), row[0]))) if preview else {}
        rendered = self._candidate_terms(candidates)
        if user_input is not None:
            if user_input.get("back_to_meter"):
                return await (self.async_step_connection() if self._draft["mode"] == "enedis"
                              else self.async_step_general())
            imported = tuple(user_input.get("from_energy", ()))
            if user_input.get("clear_all"):
                imported, manual = (), []
            elif user_input.get("select_all"):
                imported = tuple(self._energy_rendered)
                manual = user_input.get("equipment", [])
            else:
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
        saved = self._draft.get("equipment", ())
        shown = ({"from_energy": [e for e in saved if e in candidates],
                  "equipment": [e for e in saved if e not in candidates]} if user_input is None else user_input)
        return self._guide_form("equipment", {vol.Optional("back_to_meter"): selector.BooleanSelector(),
                                              **self._equipment_schema(candidates)}, shown, errors=errors,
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
            vol.Optional("select_all", default=False): selector.BooleanSelector(),
            vol.Optional("clear_all", default=False): selector.BooleanSelector(),
            vol.Optional("from_energy"): selector.SelectSelector({
                "multiple": True, "mode": "list",
                "options": [{"value": entity, "label": f"{label} ({entity})" if
                             sum(name == label for name in candidates.values()) > 1 else label}
                            for entity, label in candidates.items()],
            }),
            **schema,
        }

    def _main(self):
        keys = ("mode", "scope") if self._draft["mode"] == "enedis" else ("mode", "scope", "energy", "power")
        return {key: self._draft[key] for key in keys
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
                for key in ("period", "period_map", "offpeak_method",
                            *(cat for r in REGIMES.values() for cat in r.categories)):
                    self._draft.pop(key, None)
                self._finance_draft = {}
                self._hour_draft = {}
                self._calendar_deferred = False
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
        if regime == "hphc":
            schema[vol.Optional("offpeak_method")] = choices(("auto", "manual", "both", "none"), "offpeak_method")
        errors = {"base": "source_changed"} if stale else {}
        if user_input is not None:
            supplied = {key: value for key, value in user_input.items() if key in keys}
            trial = {**self._main(), "equipment": self._draft.get("equipment", []), "regime": regime, **supplied}
            period = trial.pop("period", None)
            method = user_input.get("offpeak_method")
            try:
                if method in ("auto", "both") and not period or method in ("manual", "none") and period:
                    raise ValueError("offpeak_source")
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
                self._replace(supplied, keys)
                self._replace(user_input, ("offpeak_method",))
                if period:
                    if not self._draft.get("period_map") and recognized(self.hass.states.get(period), regime):
                        return await self.async_step_period_confirm()
                    return await self.async_step_period_states()
                self._draft.pop("period_map", None)
                self._replace_affirmed(sources, ("tariff:", "period"))
                return await self._after_tariff_sources()
        indexes = "; ".join(f"{_name(self.hass, e)} ({e})" for e in tic_indexes(self.hass)["easf"])
        return self._guide_form("tariffs", schema, user_input, errors=errors, easf=indexes or "—")

    async def _guided_period(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        regime = self._draft["regime"]
        errors = {}
        if user_input is not None:
            try:
                mapping = serialize(regime, user_input, self._draft.get("period_map"))
                sources = source_config(self.hass, {**self._active_draft(), "period_map": mapping})
                current = self._tariff_selection_matches(sources)
            except ValueError as err:
                errors["base"] = str(err)
            else:
                if not current:
                    return await self.async_step_tariffs(stale=True)
                self._draft["period_map"] = mapping
                self._replace_affirmed(sources, ("tariff:", "period"))
                return await self._after_tariff_sources()
        return await self._period_form(regime, self._draft["period"], self._draft.get("period_map"), user_input, errors)

    async def async_step_period_confirm(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        period, regime = self._draft["period"], self._draft["regime"]
        state = self.hass.states.get(period)
        proposed = recognized(state, regime)
        if proposed is None:
            return await self.async_step_period_states()
        if user_input is not None:
            if user_input["mapping_action"] == "edit" or proposed != self._period_proposed:
                return await self.async_step_period_states()
            return await self._guided_period(proposed)
        self._period_proposed = proposed
        return self._guide_form("period_confirm", {
            vol.Required("mapping_action", default="confirm"): choices(("confirm", "edit"), "mapping_action"),
        }, period=_name(self.hass, period), observed=_safe(state.state),
            **{f"map_{cat}": _safe(proposed.get(f"state_{cat}", "").replace("\n", ", ")) or "—"
               for cat in REGIMES["tempo"].categories + REGIMES["hphc"].categories})

    async def _after_tariff_sources(self):
        if self._draft.get("offpeak_method") in ("manual", "both"):
            return await self.async_step_calendar_kind()
        return await self.async_step_initial_prices()

    async def async_step_calendar_kind(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        kinds = ("daily", "summer_winter", "custom", "defer")
        if user_input is not None:
            if user_input["calendar_kind"] == "defer":
                self._calendar_deferred = True
                return await self.async_step_initial_prices()
            self._calendar_kind = user_input["calendar_kind"]
            self._shown_unusual_calendar = None
            return await self.async_step_offpeak()
        return self._guide_form("calendar_kind", {
            vol.Required("calendar_kind", default=getattr(self, "_calendar_kind", "daily")): choices(kinds, "calendar_kind"),
        })

    async def async_step_offpeak(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        kind = self._calendar_kind
        year = date.today().year
        if kind == "daily":
            schema = {vol.Required("hc"): hour_selector()}
        elif kind == "summer_winter":
            schema = {
                vol.Required("summer", default=f"{year}-04-01"): selector.DateSelector(),
                vol.Required("summer_hours"): hour_selector(),
                vol.Required("winter", default=f"{year}-11-01"): selector.DateSelector(),
                vol.Required("winter_hours"): hour_selector(),
                vol.Optional("season_transition"): selector.TimeSelector(),
            }
        else:
            schema = {vol.Required("seasons"): season_selector(), vol.Optional("season_transition"): selector.TimeSelector()}
        errors = {}
        shown = user_input if user_input is not None else getattr(self, "_hour_draft", {})
        schema[vol.Optional("preview_hours", default=False)] = selector.BooleanSelector()
        totals = "—"
        unusual = False
        candidate = None
        try:
            validated = self._calendar_values(shown)
            periods = (json.loads(validated["seasons"]) if "seasons" in validated else {"": validated["hc"]})
            minutes = [(label, sum(b-a for a, b in windows(hours))) for label, hours in sorted(periods.items()) if hours]
            if not minutes:
                raise ValueError
            candidate = validated
            totals = "; ".join(f"{label + ': ' if label else ''}{m//60} h {m%60:02d}" for label, m in minutes) or "—"
            unusual = any(m != 480 for _, m in minutes)
        except (KeyError, TypeError, ValueError):
            pass
        if user_input is not None:
            if candidate is None:
                errors["base"] = "invalid_calendar"
            elif user_input.get("preview_hours"):
                pass
            elif unusual and (not user_input.get("confirm_unusual")
                              or candidate != getattr(self, "_shown_unusual_calendar", None)):
                errors["base"] = "unusual_hours"
            else:
                self._hour_draft = {key: value for key, value in user_input.items()
                                    if key not in ("confirm_unusual", "preview_hours")}
                self._calendar_deferred = False
                self._shown_unusual_calendar = None
                return await self.async_step_initial_prices()
        self._shown_unusual_calendar = candidate if unusual else None
        if unusual:
            schema[vol.Optional("confirm_unusual", default=False)] = selector.BooleanSelector()
        return self._guide_form(f"offpeak_{kind}", schema,
                                {key: value for key, value in shown.items() if key not in ("confirm_unusual", "preview_hours")},
                                errors=errors,
                                nominal=totals)

    async_step_offpeak_daily = async_step_offpeak
    async_step_offpeak_summer_winter = async_step_offpeak
    async_step_offpeak_custom = async_step_offpeak

    def _calendar_values(self, data):
        kind = self._calendar_kind
        if kind == "daily":
            return {"hc": hour_string(data["hc"])}
        rows = data.get("seasons") if kind == "custom" else [
            {"day": data[season], "hours": data[season + "_hours"]} for season in ("summer", "winter")
        ]
        result = {"seasons": json.dumps(seasonal_rows(rows)), "season_uncertain": True}
        if transition := data.get("season_transition"):
            result["season_transition"] = transition_minute(transition)
        return result

    async def async_step_initial_prices(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        regime = self._draft["regime"]
        text = selector.TextSelector()
        schema = {
            vol.Optional("effective"): selector.DateSelector(),
            vol.Optional("supplier"): text,
            **{vol.Optional("eur_" + cat): text for cat in REGIMES[regime].categories},
            vol.Optional("subscription_period", default="monthly"): choices(("monthly", "annual"), "subscription_period"),
            vol.Optional("subscription_amount"): text,
            vol.Optional("supplier_monthly"): text,
            vol.Optional("cycle_start"): selector.DateSelector(),
            vol.Optional("cycle_end"): selector.DateSelector(),
            vol.Optional("confirm_ttc"): selector.BooleanSelector(),
            vol.Optional("preview_annual"): selector.BooleanSelector(),
        }
        errors = {}
        if user_input is not None:
            try:
                if user_input.get("preview_annual"):
                    preview = {**user_input, "preview_annual": False,
                               "cycle_end": annual_last_day(user_input.get("cycle_start"))}
                    return self._guide_form(f"initial_prices_{regime}", schema, preview)
                form = {key: val for key, val in user_input.items() if val not in ("", None, False, [])}
                self._finance_changes(form, self._active_draft(), uuid4().hex)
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

    def _active_draft(self):
        return {key: value for key, value in self._draft.items()
                if self._draft["mode"] != "enedis" or key not in ("energy", "power")}

    def _finance_changes(self, form, settings, ident):
        # Missing prices remain unknown. The existing financial command still
        # checks effective dates, TTC, price precision and schedules.
        form = dict(form)
        period = form.pop("subscription_period", "monthly")
        if subscription := form.pop("subscription_amount", None):
            if period not in ("monthly", "annual"):
                raise ValueError("Invalid standing charge period")
            form[f"{period}_subscription"] = subscription
        fields = {"start": "cycle_start", "end": "cycle_end", "monthly": "supplier_monthly"}
        plan = {key: form.pop(field) for key, field in fields.items() if field in form}
        if plan:
            if "end" in plan:
                plan["end"] = (date.fromisoformat(plan["end"]) + timedelta(days=1)).isoformat()
            if "monthly" in plan:
                plan["monthly"] = money(plan["monthly"])
            form["payment_plan"] = json.dumps(plan)
        if form.get("effective"):
            form["allow_unknown"] = True
        if (not self._calendar_deferred and settings.get("regime") == "hphc"
                and settings.get("offpeak_method") in ("manual", "both")):
            form.update(self._calendar_values(self._hour_draft))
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
            trial = {**{key: val for key, val in self._active_draft().items() if key not in keys}, **user_input}
            try:
                sources = source_config(self.hass, trial)
                changes = finance_input(
                    self.hass, ZoneInfo(self.hass.config.time_zone), stamp(dt_util.utcnow()),
                    {"budget": trial["budget"]} if trial.get("budget") else {}, trial, sources, uuid4().hex)
            except ValueError as err:
                errors["base"] = str(err) if str(err) in ("duplicate", "incompatible", "recursive", "too_many") \
                    else "invalid_finance"
            else:
                self._changes = changes
                self._replace(user_input, keys)
                self._replace_affirmed(sources, ("temperature", "comparison:"))
                return await self.async_step_history()
        temps = [state.entity_id for state in self.hass.states.async_all("sensor")
                 if compatible(self.hass, state.entity_id, ("temperature",))]
        candidates = [e for e in temps if any(part in e.split(".")[-1].split("_")
                      for part in ("outdoor", "outside", "exterieur", "extérieure"))][:6]
        peers = source_hints(self.hass, (), (self._draft.get("energy"), self._draft.get("power")))
        def display(entities):
            names = []
            for e in list(entities)[:4]:
                state = self.hass.states.get(e)
                unit = state.attributes.get("unit_of_measurement")
                names.append(f"{_name(self.hass, e)} ({_safe(state.state)} {_safe(unit or '')})")
            return "; ".join(names) or "—"
        used = set(self._draft.get("equipment", ())) | {self._draft.get(key) for key in
                    ("period", *REGIMES[self._draft["regime"]].categories)}
        return self._guide_form("extras", schema, user_input, errors=errors,
                                outdoor=display(candidates),
                                comparisons_suggested=display(e for e in peers if e not in used))

    async def async_step_history(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is None:
            try:
                sources = [Source(**item) for item in source_config(self.hass, self._active_draft())]
            except ValueError:
                return await self.async_step_general() if self._draft["mode"] != "enedis" else await self.async_step_equipment()
            self._history_preview, _ = await history_preview(self.hass, sources)
        errors = {}
        if user_input is not None:
            try:
                self._history_request = history_request(
                    user_input, day_at(stamp(dt_util.utcnow()), ZoneInfo(self.hass.config.time_zone)))
            except (KeyError, ValueError, TypeError):
                errors["base"] = "invalid_history_range"
            else:
                self._history_draft = user_input
                return await self.async_step_review()
        return self._guide_form("history", history_schema(choices),
                                user_input if user_input is not None else getattr(self, "_history_draft", {}),
                                errors=errors, **self._history_preview)

    async def async_step_review(self, user_input=None):
        if not await self._authorize():
            return self.async_abort(reason="not_admin")
        if user_input is not None:
            action = user_input["next"]
            if action != "create":
                return await {"mode": self.async_step_user, "general": self.async_step_general,
                               "connection": self.async_step_connection, "tariff_sources": self.async_step_tariffs,
                               "calendar": self.async_step_calendar_kind, "history": self.async_step_history,
                               "equipment": self.async_step_equipment, "contract": self.async_step_contract,
                               "prices": self.async_step_initial_prices, "extras": self.async_step_extras}[action]()
            settings = {**self._defaults, "history_days": 0,
                        **{key: val for key, val in self._active_draft().items() if key != "budget"}}
            if self._calendar_deferred and settings.get("offpeak_method") in ("manual", "both"):
                settings["offpeak_method"] = "auto" if settings.get("period") else "none"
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
                form = {**self._finance_draft, **({"budget": self._draft["budget"]} if self._draft.get("budget") else {})}
                changes = self._finance_changes(form, settings, confirmation)
            except (ValueError, KeyError, TypeError, OverflowError):
                return self.async_abort(reason="configuration_changed")
            if self._history_request:
                settings["history_request"] = self._history_request
            settings.update(self._changes, **changes, sources=sources, confirmation=confirmation)
            self._attach_source_proofs(settings)
            if settings["mode"] == "local":
                self._submit_watches()
                return self._finish(settings)
            self._remote_settings = settings
            return await self.async_step_remote(self._connection)
        draft = self._draft
        actions = ["create", "mode", "general", "equipment", "contract", "prices", "extras", "history"]
        if draft["mode"] == "enedis":
            actions.remove("general")
        if draft["mode"] != "local":
            actions.insert(2, "connection")
        if draft["regime"] != "base":
            actions.insert(actions.index("prices"), "tariff_sources")
        if draft.get("offpeak_method") in ("both", "manual"):
            actions.insert(actions.index("prices"), "calendar")
        financial = {**self._finance_draft, "skip_calendar": self._calendar_deferred}
        manual_calendar = draft.get("offpeak_method") in ("manual", "both") and not self._calendar_deferred
        if manual_calendar and self._calendar_kind == "daily":
            financial["hc"] = self._hour_draft["hc"]
        values = review_values(self.hass, self._active_draft(), financial)
        if manual_calendar and self._calendar_kind != "daily":
            values.update(hours_fr="Voir les périodes ci-dessous", hours_en="See the periods below")
        values.update(self._summary_values())
        values.update(review_summary(self._active_draft(), financial, values))
        return self._guide_form(f'review_{draft["mode"]}_{draft["scope"]}_{draft["regime"]}',
                                 {vol.Required("next", default="create"): choices(actions, "review_action")},
                                 **values)

    def _summary_values(self):
        cal = (self._calendar_values(self._hour_draft) if self._draft.get("offpeak_method") in ("both", "manual")
               and not self._calendar_deferred else {})
        if "seasons" in cal:
            pieces = sorted(json.loads(cal["seasons"]).items())
        else:
            pieces = [("", cal["hc"])] if cal.get("hc") else []
        schedule = []
        for label, hours in pieces:
            minutes = sum(b-a for a, b in windows(hours))
            schedule.append(f"{label + ': ' if label else ''}{hours} ({minutes//60} h {minutes%60:02d})")
        if "season_transition" in cal:
            at = cal["season_transition"]
            schedule.append(f"↔ {at//60:02d}:{at%60:02d}")
        mapped = json.loads(self._draft.get("period_map", "{}"))
        rates = REGIMES[self._draft["regime"]].categories
        return {
            "devices": self._device_preview(),
            "tariff_sources": "; ".join(f"{cat.upper()}: {_name(self.hass, self._draft[cat])}"
                                        for cat in rates if cat in self._draft) or "—",
            "period_sensor": _name(self.hass, self._draft.get("period")) or "—",
            "period_mapping": "; ".join(f"{_exact_state(k)} → {v.upper()}" for k, v in mapped.items()) or "—",
            "schedule": "; ".join(schedule) or "—",
            "history_selected": (f"{self._history_request['first'] or '…'} → "
                                 f"{date.fromisoformat(self._history_request['end']) - timedelta(days=1)}"
                                 if self._history_request else "—"),
            "history_available": self._history_preview["available"],
            "gateway": {"myelectricaldata": "MyElectricalData", "conso_api": "Conso API"}.get(
                getattr(self, "_connection", {}).get("gateway"), "—") if self._draft["mode"] != "local" else "—",
        }

    def _device_preview(self):
        equipment = self._draft.get("equipment", ())
        names = "; ".join(_name(self.hass, entity) for entity in equipment[:5])
        return (names + (f" (+{len(equipment)-5})" if len(equipment) > 5 else "")) or "—"


for _mode in MODES:
    for _scope in SCOPES if _mode == "local" else ("grid_import",):
        for _regime in REGIMES:
            setattr(Onboarding, f"async_step_review_{_mode}_{_scope}_{_regime}", Onboarding.async_step_review)
