"""Critical beta.4 regressions in isolated Home Assistant and Recorder."""

import asyncio
from datetime import date, timedelta
from decimal import Decimal
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("homeassistant")

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    StatisticMeanType, async_import_statistics, get_last_statistics,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.eleconomy.engine.model import HOUR, stamp
from custom_components.eleconomy.ui_api import _context
from tests.test_ha import ENERGY, POWER, init, prepare_initial, setup_ha

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]


async def _install(hass, settings, **kwargs):
    review = await prepare_initial(hass, await init(hass), settings, **kwargs)
    entry = (await hass.config_entries.flow.async_configure(review["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    return entry


async def _history_done(hass, runtime):
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 15)
    assert runtime.history_status["status"] == "complete"
    await hass.async_add_executor_job(runtime.store.maintain, runtime.now())


async def _browser_capture(hass, url, proof):
    script = os.environ.get("ELECONOMY_PROOF_BROWSER")
    if not script:
        return
    from aiohttp import ClientSession
    from homeassistant.auth.const import GROUP_ID_ADMIN
    from tests.test_ha import command
    from tests.test_ui import browser_tokens

    admin = await browser_tokens(hass, url, "Synthetic qualification", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        promotion = await command(session, url, admin["access_token"], {"type": "http/config/promote"})
        assert promotion["success"] or promotion.get("error", {}).get("message") == "No pending HTTP config to promote"
    proc = await asyncio.create_subprocess_exec("node", script, stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(json.dumps({
            "url": url, "admin": admin, "language": "fr", "proof": proof,
            "captures": os.environ["ELECONOMY_ONBOARDING_CAPTURES"],
        }).encode()), timeout=20)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    assert proc.returncode == 0, out.decode()


async def _meter(hass, monkeypatch, change="name"):
    first = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=92)
    registry = er.async_get(hass)
    with monkeypatch.context() as patch:
        patch.setattr(er, "utcnow", lambda: first - timedelta(days=2))
        record = registry.async_get_or_create("sensor", "fixture", "cumulative")
    entity = record.entity_id
    hass.states.async_set(entity, "5000", ENERGY)
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
        "statistic_id": entity, "unit_of_measurement": "kWh", "unit_class": "energy",
    }, [{"start": first + timedelta(hours=h), "sum": h+1, "state": 1000+h+1}
        for h in range(-1, 92*24)])
    recorder = get_instance(hass)
    await recorder.async_block_till_done()
    if change == "rename":
        updated = registry.async_update_entity(entity, new_entity_id="sensor.renamed_meter")
        entity = updated.entity_id
        hass.states.async_remove(record.entity_id)
        hass.states.async_set(entity, "5000", ENERGY)
    elif change == "recreate":
        registry.async_remove(entity)
        hass.states.async_remove(entity)
        updated = registry.async_get_or_create(
            "sensor", "fixture", "another_device", suggested_object_id=entity.split(".")[1],
        )
        assert updated.entity_id == entity and updated.id != record.id
        hass.states.async_set(entity, "10", ENERGY)
    else:
        updated = registry.async_update_entity(
            entity, **({"name": "Synthetic household meter"} if change == "name" else {"icon": "mdi:counter"}),
        )
    await recorder.async_block_till_done()
    latest = await recorder.async_add_executor_job(get_last_statistics, hass, 1, entity, False, {"sum"})
    assert latest[entity][0]["sum"] == 92 * 24  # the series still exists under the active statistic ID
    assert updated.modified_at > first + timedelta(days=91)
    return entity, first.date()


async def test_cosmetic_change_requires_attestation_for_older_statistics(setup_ha, monkeypatch):
    hass, _ = await setup_ha(recorder=True)
    entity, day = await _meter(hass, monkeypatch)
    entry = await _install(hass, {"energy": entity}, history={"history_range": "all"})
    runtime = entry.runtime_data
    await _history_done(hass, runtime)
    assert runtime.history_status["covered"] == 0
    row = await hass.async_add_executor_job(runtime.store.day, day, "grid_import")
    assert row is None or row["total"] is None
    if "ELECONOMY_PUBLIC_BETA3" not in os.environ:
        assert next(iter(runtime.history_status["sources"].values()))["reason"] == "identity_limit"


async def _repair(hass, entry, entity, day, **params):
    options = hass.config_entries.options
    ident = (await options.async_init(entry.entry_id))["flow_id"]
    form = await options.async_configure(ident, {"next_step_id": "history_only"})
    assert form["step_id"] == "history_only"
    return await options.async_configure(ident, {
        "history_range": "all", "history_sources": [entity], "history_continuity": [entity],
        "history_continuity_start": str(day), **params,
    })


@pytest.mark.parametrize("change", ["name", "icon", "rename", "recreate"])
async def test_repair_finished_request_preserves_epoch_and_is_idempotent(setup_ha, monkeypatch, change):
    hass, _ = await setup_ha(recorder=True)
    entity, day = await _meter(hass, monkeypatch, change)
    entry = await _install(hass, {"energy": entity}, history={"history_range": "all"})
    old = entry.runtime_data
    await _history_done(hass, old)
    assert old.history_status["covered"] == 0
    for _ in range(2):
        repaired = await _repair(hass, entry, entity, day)
        if change == "recreate":
            assert repaired.get("errors") == {"base": "invalid_history_repair"}
            assert (entry.options or entry.data)["history_request"] == old.history_request
            return
        assert repaired["type"] == "create_entry", repaired.get("errors")
        await hass.async_block_till_done()
        runtime = entry.runtime_data
        await _history_done(hass, runtime)
        assert runtime.epochs == old.epochs and runtime.store.path == old.store.path
        row = await hass.async_add_executor_job(runtime.store.day, day, "grid_import")
        assert row["total"]["origin"] == "statistics"
        # The previous hour needed for the first delta is outside attestation.
        assert Decimal(row["total"]["value"]) == 23 and row["total"]["coverage"] == 0
        report = next(iter(runtime.history_status["sources"].values()))
        assert report["complete_days"] == 91 and report["partial_days"] == 1
        assert report["identity_proof"] == "administrator"
        detail = await hass.async_add_executor_job(runtime.store.detail, day, "grid_import")
        assert detail["historical_corrections"] == []


async def test_beta3_tariff_becomes_unavailable_without_a_new_report(setup_ha):
    if "ELECONOMY_PUBLIC_BETA3" not in os.environ:
        pytest.skip("Set ELECONOMY_PUBLIC_BETA3 to the unmodified public integration directory")
    hass, _ = await setup_ha()
    record = er.async_get(hass).async_get_or_create("sensor", "fixture", "period")
    hass.states.async_set("sensor.fixture_meter", "100", ENERGY)
    hass.states.async_set(record.entity_id, "HEURE PLEINE")
    entry = await _install(hass, {"energy": "sensor.fixture_meter", "regime": "hphc"}, tariffs={
        "period": record.entity_id, "offpeak_method": "auto",
        "state_hp": "HEURE PLEINE", "state_hc": "HEURE CREUSE",
    })
    runtime = entry.runtime_data
    hass.states.async_set(record.entity_id, "HEURE PLEINE")
    await hass.async_block_till_done()
    state = hass.states.get(record.entity_id)
    now = stamp(state.last_reported)
    assert runtime.active_period(now) == "hp"
    assert runtime.active_period(now + HOUR // 2) is None
    assert next(src for src in _context(runtime, now + HOUR // 2)["sources"]
                if src["role"] == "period")["status"] == "unavailable"


async def test_live_hphc_persistence_transition_and_power_gap(setup_ha, monkeypatch):
    hass, url = await setup_ha(browser=bool(os.environ.get("ELECONOMY_PROOF_BROWSER")))
    record = er.async_get(hass).async_get_or_create("sensor", "fixture", "period")
    meter, power, period = "sensor.fixture_meter", "sensor.fixture_power", record.entity_id
    hass.states.async_set(meter, "100", ENERGY)
    hass.states.async_set(power, "1200", POWER)
    hass.states.async_set(period, "unknown")
    entry = await _install(hass, {"energy": meter, "power": power, "regime": "hphc"}, tariffs={
        "period": period, "offpeak_method": "auto",
        "state_hp": "HEURE PLEINE", "state_hc": "HEURE CREUSE",
    })
    runtime = entry.runtime_data
    start = runtime.now()
    clock = [start]
    monkeypatch.setattr(runtime, "now", lambda: clock[0])

    async def report(state, elapsed=0, attrs=None):
        clock[0] = start + elapsed
        hass.states.async_set(period, state, attrs, timestamp=clock[0]/1_000_000)
        await hass.async_block_till_done()

    await report("HEURE PLEINE")
    hass.states.async_set(power, "1200", POWER, timestamp=start/1_000_000)
    await hass.async_block_till_done()
    assert runtime.active_power() is not None
    assert runtime.active_period(start) == "hp"
    assert runtime.active_period(start + 16 * HOUR) == "hp"
    assert runtime.active_period(start + 18 * HOUR) is None
    assert runtime.period_status(runtime.sources[period], start + HOUR)["period_status"] == "persistent"
    clock[0] += HOUR
    await _browser_capture(hass, url, "persistent")
    assert runtime.active_power() is None
    await report("HEURE CREUSE", 16 * HOUR)
    assert runtime.active_period(clock[0]) == "hc"
    assert runtime.active_period(clock[0] + 8 * HOUR) == "hc"
    await report("HEURE PLEINE", 24 * HOUR)
    assert runtime.active_period(clock[0]) == "hp"
    for i, (state, reason, attrs) in enumerate((
        ("unavailable", "unavailable", None), ("unknown", "unknown", None),
        ("other", "unmapped", None), ("HEURE CREUSE", "awaiting_report", {"restored": True}),
        ("HEURE CREUSE", "reported", {}),
    ), 25):
        await report(state, i * HOUR, attrs)
        assert runtime.period_status(runtime.sources[period], clock[0])["period_status"] == reason
    er.async_get(hass).async_remove(period)
    await hass.async_block_till_done()
    assert runtime.active_period(clock[0]) is None


async def test_eleven_instalments_and_equipment_name_do_not_reload_or_change_sources(setup_ha):
    from custom_components.eleconomy.engine.forecast import settlement

    hass, url = await setup_ha(browser=bool(os.environ.get("ELECONOMY_PROOF_BROWSER")))
    meter, device = "sensor.fixture_meter", "sensor.fixture_device"
    hass.states.async_set(meter, "100", ENERGY)
    hass.states.async_set(device, "10", {**ENERGY, "friendly_name": "Synthetic device"})
    entry = await _install(hass, {"energy": meter, "equipment": [device]}, prices={
        "effective": "2025-01-01", "supplier": "Fixture", "confirm_ttc": True, "eur_base": "0,135828",
        "cycle_start": "2026-03-01", "cycle_end": "2027-02-28",
    })
    runtime = entry.runtime_data
    sources, epochs = entry.data["sources"], dict(runtime.epochs)
    assert runtime.finance_plan["end"] == "2027-03-01"  # initial entry end is inclusive in the form
    opts = hass.config_entries.options
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(ident, {"next_step_id": "payments_only"})
    assert (await opts.async_configure(ident, {"monthly": "150"}))["type"] == "create_entry"
    assert runtime.finance_plan["start"] == "2026-03-01" and runtime.finance_plan["end"] == "2027-03-01"
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(ident, {"next_step_id": "payments_only"})
    assert (await opts.async_configure(ident, {"monthly": "150", "clear_billing": True, "schedule": {
        "first": "2026-03-05", "day": 5, "count": 11, "amount": "150", "balance_date": "2027-02-05",
    }}))["type"] == "create_entry"
    assert runtime is entry.runtime_data and runtime.epochs == epochs
    plan = runtime.finance_plan
    assert plan["scheduled_fixed_total"] == "1650" and "start" not in plan
    assert len(plan["payments"]) == 11 and plan["payments"][-1]["date"] == "2027-01-05"
    assert all(p["status"] == "planned" and p["amount"] == "150" for p in plan["payments"])
    result = settlement(None, plan, date(2026, 12, 6))
    assert result["future_planned"] == 150 and result["confirmed_paid"] is None
    assert result["settlement"] is None and result["unresolved_past"]
    await _browser_capture(hass, url, "payments")
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(ident, {"next_step_id": "equipment_names"})
    assert (await opts.async_configure(ident, {"aliases": [{"entity": device, "name": "Atelier"}]}))[
        "type"] == "create_entry"
    assert entry.runtime_data is runtime and runtime.epochs == epochs and entry.options["sources"] == sources
    assert next(src for src in _context(runtime, runtime.now())["sources"] if src["entity"] == device)["name"] == "Atelier"


async def test_exact_package_replacement_then_repair(setup_ha, monkeypatch):
    """Run in two separate processes, first on the public tree, then here."""
    phase = os.environ.get("ELECONOMY_UPGRADE_PHASE")
    if phase not in ("before", "after"):
        pytest.skip("Run the documented two-process package qualification")
    directory = Path(os.environ["ELECONOMY_UPGRADE_LAB"])
    fixture = directory / "ha"
    hass, url = await setup_ha(recorder=True, browser=True, fixture_dir=fixture)
    if phase == "before":
        from homeassistant.loader import async_get_integration

        assert str((await async_get_integration(hass, "eleconomy")).version) == "0.1.0-beta.3"
        entity, day = await _meter(hass, monkeypatch)
        entry = await _install(hass, {"energy": entity}, prices={
            "effective": str(day), "supplier": "Fixture", "confirm_ttc": True,
            "eur_base": "0.135828", "subscription_amount": "12", "supplier_monthly": "123",
        }, history={"history_range": "all"})
        runtime = entry.runtime_data
        await _history_done(hass, runtime)
        assert runtime.history_status["covered"] == 0
        await _browser_capture(hass, url, "before")
        hass.states.async_set(entity, "5001", ENERGY)
        hass.states.async_set(entity, "5001.000000001", ENERGY)
        await hass.async_block_till_done()
        assert await runtime.stop()  # flush the real writer before copying the package
        def proof():
            with runtime.store.transaction(write=False) as db:
                return {"schema": db.execute("PRAGMA user_version").fetchone()[0],
                        "profiles": db.execute("SELECT * FROM profiles WHERE origin='live'").fetchall(),
                        "contracts": db.execute("SELECT * FROM contract_revisions").fetchall()}
        observed = await hass.async_add_executor_job(proof)
        assert observed["profiles"] and observed["contracts"]
        (directory / "baseline.json").write_text(json.dumps({
            "entry": entry.entry_id, "entity": entity, "day": str(day), "epochs": runtime.epochs,
            "data": entry.data.copy(), "database": observed,
        }))
        return

    baseline = json.loads((directory / "baseline.json").read_text())
    entry, = hass.config_entries.async_entries("eleconomy")
    runtime = entry.runtime_data
    await _history_done(hass, runtime)
    assert entry.entry_id == baseline["entry"] and entry.data == baseline["data"] and runtime.epochs == baseline["epochs"]
    assert runtime.history_status["covered"] == 0  # beta.3 cursor is still valid, no destructive retry
    assert (await _repair(hass, entry, baseline["entity"], baseline["day"]))["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.runtime_data.epochs == baseline["epochs"]
    runtime = entry.runtime_data
    await _history_done(hass, runtime)
    day = date.fromisoformat(baseline["day"]) + timedelta(days=1)
    row = await hass.async_add_executor_job(runtime.store.day, day, "grid_import")
    assert Decimal(row["total"]["value"]) == 24 and row["total"]["origin"] == "statistics"
    await _browser_capture(hass, url, "after")

    def verify():
        with runtime.store.transaction(write=False) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == baseline["database"]["schema"] == 10
            assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
            for table, clause, key in (("profiles", " WHERE origin='live'", "profiles"),
                                       ("contract_revisions", "", "contracts")):
                assert all(tuple(row) in db.execute(f"SELECT * FROM {table}{clause}").fetchall()
                           for row in baseline["database"][key])
    await hass.async_add_executor_job(verify)
