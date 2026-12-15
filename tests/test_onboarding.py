"""Verify beta.2 config flow choices on actual Core and the native frontend."""

import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
from threading import Event

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.energy.data import async_get_manager
from homeassistant.config_entries import SOURCE_USER, ConfigEntry, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.eleconomy.sources import source_hints
from custom_components.eleconomy.tariff_states import fields, serialize, suggestions
from tests.test_ha import (ENERGY, POWER, command, complete, init, options_advanced, options_sources,
                           prepare_initial, setup_ha)
from tests.test_ui import browser_tokens

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]


async def test_initial_tariff_requires_a_choice_and_remembers_it_at_review(setup_ha):
    from voluptuous import UNDEFINED

    hass, _ = await setup_ha()
    meter = "sensor.test_main"
    hass.states.async_set(meter, "10", ENERGY)
    mgr = hass.config_entries.flow
    ident = (await init(hass))["flow_id"]
    await mgr.async_configure(ident, {"mode": "local"})
    await mgr.async_configure(ident, {"energy": meter, "confirm": True})
    step = await mgr.async_configure(ident, {})
    assert step["step_id"] == "contract"
    field, = step["data_schema"].schema
    assert field.schema == "regime" and field.default is UNDEFINED
    await mgr.async_configure(ident, {"regime": "base"})
    await mgr.async_configure(ident, {})
    step = await mgr.async_configure(ident, {})
    assert step["step_id"] == "history"
    history_range = next(key for key in step["data_schema"].schema if key.schema == "history_range")
    assert history_range.default() == "none"
    await mgr.async_configure(ident, {})
    step = await mgr.async_configure(ident, {"next": "contract"})
    field, = step["data_schema"].schema
    assert field.default is UNDEFINED and field.description["suggested_value"] == "base"
    assert not hass.config_entries.async_entries("eleconomy")


async def test_manual_aliases_are_exact_and_legacy_mappings_lossless():
    legacy = '{" PEAK ":"hp","Alpha\\nBeta":"hc","02":"hc"}'
    assert serialize("hphc", fields("hphc", legacy), legacy) == legacy
    modified = serialize("hphc", {"state_hp": "HEURE PLEINE\n Peak ", "state_hc": "Alpha\nBeta\n02"}, legacy)
    assert json.loads(modified) == {"HEURE PLEINE": "hp", " Peak ": "hp", "Alpha\nBeta": "hc", "02": "hc"}
    with pytest.raises(ValueError, match="period_map"):
        serialize("hphc", {"state_hp": "ambiguous", "state_hc": "ambiguous"})
    with pytest.raises(ValueError, match="legacy_multiline"):
        serialize("hphc", {**fields("hphc", legacy), "state_hc": "Alpha\nBeta\n02\nGamma"}, legacy)


async def test_tempo_tic_suggests_only_observed_or_advertised_documented_states():
    from homeassistant.core import State

    state = State("sensor.tic_ptec", "HPJB", {"options": ["HCJB", "HPJW", "HCJW", "HPJR", "HCJR", "02", "HPB"]})
    proposed = suggestions(state, "tempo")
    assert proposed == {"state_blue_hp": "HPJB", "state_blue_hc": "HCJB", "state_white_hp": "HPJW",
                        "state_white_hc": "HCJW", "state_red_hp": "HPJR", "state_red_hc": "HCJR"}
    only_one = suggestions(State("sensor.tic_ptec", " hcjr "), "tempo")
    assert json.loads(serialize("tempo", only_one)) == {" hcjr ": "red_hc"}


async def test_compatible_peers_and_tariff_states_are_hints_not_bindings(setup_ha):
    hass, _ = await setup_ha()
    fixture = ConfigEntry(domain="template", title="Fixture", data={}, source=SOURCE_USER, version=2,
                          options={"template_type": "sensor", "name": "Fixture", "state": "{{ 1 }}"},
                          minor_version=1, unique_id=None, discovery_keys={}, subentries_data=[])
    await hass.config_entries.async_add(fixture)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=fixture.entry_id,
                                                   identifiers={("fixture", "meter")})
    registry = er.async_get(hass)
    main, peer, apparent = (registry.async_get_or_create("sensor", "fixture", label, device_id=device.id).entity_id
                            for label in ("meter", "w", "va"))
    hass.states.async_set(main, "10", ENERGY)
    hass.states.async_set(peer, "500", POWER)
    hass.states.async_set(apparent, "500", {**POWER, "unit_of_measurement": "VA"})
    assert source_hints(hass, (), (main,)) == (peer,)
    assert source_hints(hass, (), ()) == ()
    signal = "sensor.tariff_fixture"
    hass.states.async_set(signal, "01", {"options": ["HEURE PLEINE", "HEURE CREUSE", "02", "unexpected"]})
    mgr = hass.config_entries.flow
    ident = (await init(hass))["flow_id"]
    await mgr.async_configure(ident, {"mode": "local"})
    await mgr.async_configure(ident, {"energy": main, "confirm": True})
    await mgr.async_configure(ident, {})
    await mgr.async_configure(ident, {"regime": "hphc"})
    step = await mgr.async_configure(ident, {"period": signal})
    assert step["step_id"] == "period_states"
    proposed = {key.schema: (key.description or {}).get("suggested_value")
                for key in step["data_schema"].schema if key.schema.startswith("state_")}
    assert proposed == {"state_hp": "HEURE PLEINE", "state_hc": "HEURE CREUSE"}
    rejected = await mgr.async_configure(ident, {"state_hp": "same", "state_hc": "same"})
    assert rejected["errors"] == {"base": "period_map"}
    await mgr.async_configure(ident, proposed)
    await mgr.async_configure(ident, {})
    await mgr.async_configure(ident, {})
    await mgr.async_configure(ident, {"history_range": "none"})
    done = await mgr.async_configure(ident, {"next": "create"})
    assert done["type"] is FlowResultType.CREATE_ENTRY, done
    entry = done["result"]
    assert "finance_command" not in entry.data and "power" not in entry.data
    await hass.async_block_till_done()
    assert entry.runtime_data.active_period(entry.runtime_data.now()) is None
    opts = hass.config_entries.options
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(ident, {"next_step_id": "tariff_sources"})
    form = await opts.async_configure(ident, {"period": signal})
    assert form["step_id"] == "period_states"
    before = {key: entry.data[key] for key in ("confirmed_at", "incarnations", "period_map")}
    done = await opts.async_configure(ident, proposed)
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["confirmed_at"]["energy"] == before["confirmed_at"]["energy"]
    assert entry.options["incarnations"].get("energy") == before["incarnations"].get("energy")
    assert entry.options["period_map"] == before["period_map"]


async def test_tariff_selection_must_be_reconfirmed_if_entity_is_replaced_during_mapping(setup_ha):
    hass, _ = await setup_ha()
    mgr = hass.config_entries.flow
    meter, signal = "sensor.test_main", "sensor.test_period"
    hass.states.async_set(meter, "10", ENERGY)
    hass.states.async_set(signal, "HP")
    ident = (await init(hass))["flow_id"]
    await mgr.async_configure(ident, {"mode": "local"})
    await mgr.async_configure(ident, {"energy": meter, "confirm": True})
    await mgr.async_configure(ident, {})
    await mgr.async_configure(ident, {"regime": "hphc"})
    assert (await mgr.async_configure(ident, {"period": signal}))["step_id"] == "period_states"
    hass.states.async_remove(signal)
    hass.states.async_set(signal, "HP")
    step = await mgr.async_configure(ident, {"state_hp": "HP"})
    assert step["step_id"] == "tariffs" and step["errors"] == {"base": "source_changed"}
    assert not hass.config_entries.async_entries("eleconomy")


async def test_cancel_does_not_create_entry_database_or_gateway(setup_ha):
    hass, _ = await setup_ha(zone="Europe/Paris")
    mgr = hass.config_entries.flow
    flow = await init(hass)
    ident = flow["flow_id"]
    connection = await mgr.async_configure(ident, {"mode": "hybrid"})
    assert connection["step_id"] == "connection"
    hass.states.async_set("sensor.fixture_main", "100", ENERGY)
    flow = await prepare_initial(hass, connection, {"mode": "hybrid", "energy": "sensor.fixture_main"})
    assert flow["step_id"] == "review_hybrid_grid_import_base"
    assert flow["last_step"] and not any("synthetic" in x.lower() for x in flow["description_placeholders"].values())
    mgr.async_abort(ident)
    await hass.async_block_till_done()
    assert not hass.config_entries.async_entries("eleconomy")
    assert not list(Path(hass.config.config_dir).glob(".storage/eleconomy*"))


async def test_contract_update_holds_native_reconfigure_until_both_writes_finish(setup_ha, monkeypatch):
    from homeassistant.config_entries import SOURCE_RECONFIGURE
    from homeassistant.util import dt as dt_util

    from custom_components.eleconomy.config_flow import _Steps

    hass, _ = await setup_ha()
    meter = "sensor.test_main"
    hass.states.async_set(meter, "10", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": meter})
    runtime = entry.runtime_data
    apply = runtime.finance.apply
    committing, competing, release = asyncio.Event(), asyncio.Event(), Event()
    commit_locked = _Steps._commit_settings_locked

    def gate(*args):
        hass.loop.call_soon_threadsafe(committing.set)
        assert release.wait(5)
        return apply(*args)

    async def observe(flow, settings, expected_contract):
        if settings["half_days"] == 109:
            competing.set()
        return await commit_locked(flow, settings, expected_contract)

    monkeypatch.setattr(runtime.finance, "apply", gate)
    monkeypatch.setattr(_Steps, "_commit_settings_locked", observe)
    opts, cfg = hass.config_entries.options, hass.config_entries.flow
    a = (await opts.async_init(entry.entry_id))["flow_id"]
    assert (await opts.async_configure(a, {"next_step_id": "finance_only"}))["step_id"] == "finance_base"
    b = (await cfg.async_init("eleconomy", context={"source": SOURCE_RECONFIGURE,
                                                  "entry_id": entry.entry_id}))["flow_id"]
    await cfg.async_configure(b, {"mode": "local"})
    await cfg.async_configure(b, {"energy": meter, "confirm": True})
    assert (await cfg.async_configure(b, {}))["step_id"] == "advanced"
    pending = asyncio.create_task(opts.async_configure(a, {
        "supplier": "Synthetic", "effective": dt_util.utcnow().date().isoformat(),
        "monthly_subscription": "25", "eur_base": "0.22", "confirm_ttc": True,
    }))
    second = None
    try:
        async with asyncio.timeout(5):
            await committing.wait()
            second = asyncio.create_task(cfg.async_configure(b, {"half_days": 109}))
            await competing.wait()
            assert not second.done() and not entry.options
    finally:
        release.set()
    assert (await pending)["type"] is FlowResultType.CREATE_ENTRY
    refused = await second
    assert refused["type"] is FlowResultType.ABORT and refused["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.options["half_days"] == 109 and "finance_command" not in entry.options
    hass, _ = await setup_ha(restart_from=hass)
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert entry.options["half_days"] == 109 and entry.runtime_data.store.policy.half_days == 109
    records = await hass.async_add_executor_job(entry.runtime_data.finance.revisions)
    assert len(records["contracts"]) == 1 and records["contracts"][0]["prices"] == {"base": "0.22"}


async def test_stale_source_form_cannot_restore_shorter_retention(setup_ha):
    hass, _ = await setup_ha()
    meter = "sensor.test_main"
    hass.states.async_set(meter, "10", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": meter})
    first = (await options_sources(hass, entry.entry_id))["flow_id"]
    second = (await options_advanced(hass, entry.entry_id))["flow_id"]
    mgr = hass.config_entries.options
    assert (await mgr.async_configure(second, {"raw_hours": 77, "half_days": 109})
            )["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    stale = await mgr.async_configure(first, {"energy": meter, "confirm": True})
    assert stale["type"] is FlowResultType.ABORT and stale["reason"] == "configuration_changed"
    hass, _ = await setup_ha(restart_from=hass)
    final = hass.config_entries.async_get_entry(entry.entry_id)
    assert final.options["raw_hours"] == 77 and final.runtime_data.store.policy.half_days == 109


@pytest.mark.parametrize("existing", (False, True))
@pytest.mark.parametrize("all_equipment", (False, True))
async def test_energy_import_rejects_replaced_unregistered_equipment(setup_ha, existing, all_equipment):
    hass, _ = await setup_ha(energy=True)
    main, washer = "sensor.fixture_main", "sensor.fixture_washer"
    for entity in (main, washer):
        hass.states.async_set(entity, "100", ENERGY)
    manager = await async_get_manager(hass)
    await manager.async_update({"device_consumption": [{"stat_consumption": washer}]})
    if existing:
        entry = await complete(hass, await init(hass), {"energy": main})
        mgr = hass.config_entries.options
        ident = (await mgr.async_init(entry.entry_id))["flow_id"]
        form = await mgr.async_configure(ident, {"next_step_id": "equipment_only"})
    else:
        mgr = hass.config_entries.flow
        ident = (await init(hass))["flow_id"]
        await mgr.async_configure(ident, {"mode": "local"})
        form = await mgr.async_configure(ident, {"energy": main, "confirm": True})
    assert form["description_placeholders"]["compatible"] == "1"
    hass.states.async_remove(washer)
    hass.states.async_set(washer, "100", ENERGY)
    submitted = {"select_all": True} if all_equipment else {"from_energy": [washer]}
    refused = await mgr.async_configure(ident, submitted)
    assert refused["step_id"] == form["step_id"] and refused["errors"] == {"base": "source_changed"}
    if existing:
        assert not entry.options and not entry.data.get("equipment")
        assert (await mgr.async_configure(ident, submitted))["type"] is FlowResultType.CREATE_ENTRY
        assert entry.options["equipment"] == [washer]
    else:
        assert not hass.config_entries.async_entries("eleconomy")
        assert (await mgr.async_configure(ident, submitted))["step_id"] == "contract"


async def test_energy_native_accessor_can_load_when_preferences_are_not_in_memory(setup_ha, monkeypatch):
    from homeassistant.components.energy.data import EnergyManager

    hass, _ = await setup_ha(energy=True)
    manager = await async_get_manager(hass)
    await manager.async_update({"device_consumption": [{"stat_consumption": "sensor.fixture_washer"}]})
    hass, _ = await setup_ha(energy=True, restart_from=hass)
    # Do not open the dashboard. Force just the manager lookup cold as well:
    # Core normally initializes this singleton via the sensor platform at boot.
    hass.data.pop("energy_manager", None)
    seen = []
    initialize = EnergyManager.async_initialize

    async def record_load(self):
        seen.append(self)
        await initialize(self)

    monkeypatch.setattr(EnergyManager, "async_initialize", record_load)
    for entity in ("sensor.fixture_main", "sensor.fixture_washer"):
        hass.states.async_set(entity, "100", ENERGY)
    mgr = hass.config_entries.flow
    ident = (await init(hass))["flow_id"]
    await mgr.async_configure(ident, {"mode": "local"})
    assert len(seen) == 1
    result = await mgr.async_configure(ident, {"energy": "sensor.fixture_main", "confirm": True})
    assert result["description_placeholders"] == {"detected": "1", "compatible": "1"}
    assert not result["errors"] and len(seen) == 1


@pytest.mark.parametrize("language", ("fr", "en"))
async def test_native_onboarding_browser(setup_ha, language, monkeypatch):
    captures = os.environ.get("ELECONOMY_ONBOARDING_CAPTURES")
    if not captures:
        pytest.skip("Set ELECONOMY_ONBOARDING_CAPTURES for the real-form acceptance")
    hass, url = await setup_ha(browser=True, energy=True, recorder=language == "fr", zone="Europe/Paris")
    admin = await browser_tokens(hass, url, "Synthetic lab", GROUP_ID_ADMIN)
    registry = er.async_get(hass)
    for label, name, value, attrs in (
        ("main", "Synthetic main meter", "100", ENERGY),
        ("washer", "Synthetic washer", "15", ENERGY),
        ("dryer", "Synthetic dryer", "25", ENERGY),
        ("peak", "Synthetic peak index", "10", ENERGY),
        ("no_history", "Synthetic meter without history", "10", ENERGY),
        ("tariff", "Synthetic tariff sensor", "CUSTOM-PEAK", {"options": ["CUSTOM-PEAK", "CUSTOM-OFF"]}),
    ):
        entry = registry.async_get_or_create("sensor", "fixture", label, suggested_object_id=f"beta2_{label}",
                                     original_device_class=attrs.get("device_class"))
        hass.states.async_set(f"sensor.beta2_{label}", value, {**attrs, "friendly_name": name})
        if language == "fr" and label not in ("tariff", "no_history"):
            from homeassistant.components.recorder.statistics import StatisticMeanType, async_import_statistics
            from homeassistant.util import dt

            first = (dt.utcnow() - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
            for field in ("created_at", "modified_at"):
                object.__setattr__(entry, field, first - timedelta(days=2))
            async_import_statistics(hass, {
                "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
                "statistic_id": entry.entity_id, "unit_of_measurement": "kWh", "unit_class": "energy",
            }, [{"start": first + timedelta(hours=h), "sum": 100+h/4, "state": 100+h/4} for h in range(120)])
    if language == "fr":
        from homeassistant.components.recorder import get_instance
        await get_instance(hass).async_block_till_done()
        for entity, state, name in (("primary_east", "312", "Compteur réseau candidat"),
                                    ("secondary_east", "unavailable", "Compteur annexe")):
            hass.states.async_set("sensor." + entity, state, {**ENERGY, "friendly_name": name})
        manager = await async_get_manager(hass)
        await manager.async_update({"device_consumption": [
            {"stat_consumption": f"sensor.beta2_{label}"} for label in ("washer", "dryer", "no_history")
        ]})
    async with ClientSession() as session:
        auth = {"Authorization": f"Bearer {admin['access_token']}"}
        for area in ("integration", "marketplace"):
            for variant in ("icon.png", "dark_icon.png", "logo@2x.png", "dark_logo@2x.png"):
                async with session.get(f"{url}/api/brands/{area}/eleconomy/{variant}?placeholder=no",
                                       headers=auth) as response:
                    assert response.status == 200 and response.content_type == "image/png"
                    expected = {"dark_icon.png": "dark_icon.png", "dark_logo@2x.png": "dark_icon@2x.png"}.get(
                        variant, "icon.png",
                    )
                    assert await response.read() == (Path(__file__).parents[1] /
                                                     f"custom_components/eleconomy/brand/{expected}").read_bytes()
        assert (await command(session, url, admin["access_token"], {"type": "http/config/promote"}))["success"]
    release_verification = asyncio.Event()
    before_verification = {}
    if language == "fr":
        from homeassistant.core import callback

        from custom_components.eleconomy.nucleus.imports import Imports
        from custom_components.eleconomy.runtime import Runtime

        commit_history = Runtime.commit_history
        notify = Runtime.notify

        async def verify_after_browser_reads(runtime, operation, *args):
            if getattr(getattr(operation, "func", None), "__func__", None) is Imports.verify:
                before_verification.update({k: runtime.history_status[k]
                                            for k in ("id", "status", "phase", "cursor", "total", "published")})
                await release_verification.wait()
            return await commit_history(runtime, operation, *args)

        @callback
        def browser_saw_progress(_event):
            release_verification.set()

        @callback
        def notify_without_days(runtime, kind, **metadata):
            # Isolate the last import notification: an earlier days refresh
            # must not serve a terminal result after the verification gate opens.
            if kind != "days":
                notify(runtime, kind, **metadata)

        monkeypatch.setattr(Runtime, "commit_history", verify_after_browser_reads)
        monkeypatch.setattr(Runtime, "notify", notify_without_days)
        unsubscribe = hass.bus.async_listen("eleconomy_test_onboarding_import_visible", browser_saw_progress)
    script = Path(__file__).parents[1] / "frontend/test/ha-onboarding.mjs"
    proc = await asyncio.create_subprocess_exec("node", str(script), stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        output, _ = await asyncio.wait_for(proc.communicate(json.dumps({
            "url": url, "admin": admin, "language": language, "captures": captures,
        }).encode()), timeout=65)
    finally:
        if language == "fr":
            unsubscribe()
            release_verification.set()
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode != 0:
        entry = next(iter(hass.config_entries.async_entries("eleconomy")), None)
        runtime = getattr(entry, "runtime_data", None)
        fields = ("id", "status", "phase", "cursor", "total", "published", "still_published",
                  "days_with_cost", "days_with_unpriced")
        status = {k: getattr(runtime, "history_status", {}).get(k) for k in fields}
        pytest.fail(f"{output.decode()}\nRecorder avant vérification : {before_verification}; "
                    f"serveur au retour du navigateur : {status}", pytrace=False)
    entry, = hass.config_entries.async_entries("eleconomy")
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED, entry.reason
    assert entry.data["energy"] == "sensor.beta2_main"
    assert set(entry.data.get("equipment", [])) == (
        {"sensor.beta2_washer", "sensor.beta2_dryer", "sensor.beta2_no_history"} if language == "fr" else set())
    if language == "fr":
        assert json.loads(entry.data["period_map"]) == {
            "CUSTOM-PEAK": "hp", " CUSTOM-OFF' [link](https://example.invalid)": "hc",
        }
        assert entry.data["finance_plan"]["budget"] == "75.50"
    payload = entry.data["finance_command"]["contract"]["payload"]
    assert payload["prices"] == ({"hp": "0.2400", "hc": "0.16"} if language == "fr" else {"base": "0.2400"})
    if language == "fr":
        assert payload["monthly"] == "20.50"
        assert entry.data["finance_plan"]["monthly"] == "90"
        status = entry.runtime_data.history_status
        assert before_verification["status"] == "active" and before_verification["phase"] == "costs"
        assert before_verification["cursor"] == before_verification["total"] > 0
        assert status["id"] == before_verification["id"] and status["status"] == "partial"
        assert (status["phase"], status["percent"]) == ("final", 100)
        assert status["covered"] > 0 and status["still_published"] > 0
        # The tariff starts today; earlier Recorder readings must stay unpriced.
        durable = await hass.async_add_executor_job(Imports(entry.runtime_data.store).status, status["id"])
        assert (durable["status"], durable["phase"], durable["still_published"]) == (
            status["status"], "final", status["still_published"])
        assert durable["days_with_unpriced"] > 0 and durable["days_with_cost"] == 0
    else:
        assert payload["monthly"] is None and payload["annual"] == "246"
    assert payload.get("hc") == ("22:00-06:00,13:00-15:00" if language == "fr" else None)
    if language == "en":
        assert entry.options["confirmation"] != entry.data["confirmation"]
        assert entry.options["sources"] == entry.data["sources"]
