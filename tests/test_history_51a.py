"""Recorder continuity on disposable volumes; no pilot data or transports."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    StatisticMeanType, async_import_statistics, async_update_statistics_metadata,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.eleconomy.engine.model import HOUR, bounds
from custom_components.eleconomy.engine.tariffs import date_value
from custom_components.eleconomy.recorder_port import statistical_spans
from tests.test_beta4_ha import _flush_recorder, _history_done, _repair
from tests.test_ha import ENERGY, POWER, command, complete, init, setup_ha, token

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]
ROOT = Path(__file__).resolve().parents[1]
BETA4 = "96f61e2749015afca1fc9154e83fc4b16a0140b9"
BETA5 = "38078d6ab79e21e3e7a0363200dc8533c30efd0a"
HANDOFF = "ELECONOMY_51A_TEST_CASE"


async def _install(hass, settings, **kwargs):
    return await complete(hass, await init(hass), settings, advanced={"history_days": 0}, **kwargs)


async def _source(hass, monkeypatch, name, *, edited=False, increment=1):
    first = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)-timedelta(days=8)
    registry = er.async_get(hass)
    with monkeypatch.context() as patch:
        patch.setattr(er, "utcnow", lambda: first-timedelta(days=1))
        record = registry.async_get_or_create("sensor", "fixture", name)
    object.__setattr__(record, "modified_at", record.created_at)
    entity = record.entity_id
    hass.states.async_set(entity, "5000", ENERGY)
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
        "statistic_id": entity, "unit_of_measurement": "kWh", "unit_class": "energy",
    }, [{"start": first + timedelta(hours=h), "sum": h*increment, "state": 1000+h*increment}
        for h in range(8*24)])
    if edited:
        registry.async_update_entity(entity, name="Synthetic display label")
    await _flush_recorder(hass)
    return entity, first.date()+timedelta(days=1)


async def _done(hass, entry):
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    await _history_done(hass, runtime)
    return runtime


async def _kwh(hass, runtime, day, scope="grid_import"):
    row = await hass.async_add_executor_job(runtime.store.day, day, scope)
    return Decimal(row["total"]["value"]) if row and row["total"] else None


async def _reliability(hass, url, entry, first, last):
    admin = await token(hass, "Historique synthétique", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        response = await command(session, url, admin, {"type": "eleconomy/ui", "view": "reliability",
                                                      "entry_id": entry.entry_id, "start": str(first),
                                                      "end": str(last+timedelta(days=1))})
    assert response["success"], response
    return response["result"]["ha_history"]


async def test_valid_attestation_survives_repair_of_another_source(setup_ha, monkeypatch):
    hass, url = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid", edited=True)
    device, _ = await _source(hass, monkeypatch, "fixture_device", edited=True)
    entry = await _install(hass, {"energy": meter, "equipment": [device]})

    late = first+timedelta(days=3)
    assert (await _repair(hass, entry, meter, first, history_range="custom",
                          history_start=str(late)))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    assert await _kwh(hass, runtime, first) is None
    assert await _kwh(hass, runtime, late) == 24
    kind = runtime.sources[device].scope
    assert (await _repair(hass, entry, device, first))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    assert await _kwh(hass, runtime, first, kind) == 23
    status = await _reliability(hass, url, entry, first, late)
    kept = status["previous_sources"]
    assert kept[f"{runtime.epochs['energy']}:0"]["retained_first"] == str(late)
    assert [row["role"] for row in status["sources"].values()] == [runtime.sources[device].role]
    assert all("binding" not in row and "series" not in row for row in kept.values())

    hass, _ = await setup_ha(restart_from=hass, recorder=True)
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert (await _repair(hass, entry, meter, first, history_identity="unknown"))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    assert await _kwh(hass, runtime, first) == 23
    assert await _kwh(hass, runtime, late) == 24
    assert await _kwh(hass, runtime, first, kind) == 23
    assert next(iter(runtime.history_status["sources"].values()))["identity_proof"] == "administrator"


async def test_previous_report_keeps_exclusion_without_coverage(setup_ha, monkeypatch):
    hass, url = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid", edited=True)
    device, _ = await _source(hass, monkeypatch, "fixture_device")
    entry = await _install(hass, {"energy": meter, "equipment": [device]})
    assert (await _repair(hass, entry, meter, first, history_identity="unknown", history_range="custom",
                          history_start=str(first), history_last_day=str(first)))["type"] == "create_entry"
    original = await _done(hass, entry)
    key = f"{original.epochs['energy']}:0"
    assert original.history_status["sources"][key]["reason"] == "identity_limit"
    assert (await _repair(hass, entry, device, first, history_identity="unknown"))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    status = await _reliability(hass, url, entry, first, first+timedelta(days=2))
    assert key not in status["sources"]
    assert status["previous_sources"][key]["reason"] == "identity_limit"
    assert "retained_first" not in status["previous_sources"][key]
    assert await _kwh(hass, runtime, first, runtime.sources[device].scope) == 24


@pytest.mark.parametrize("change", ["name", "icon"])
async def test_observed_cosmetic_change_keeps_earlier_recorder_boundary(setup_ha, monkeypatch, change):
    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid")
    entry = await _install(hass, {"energy": meter})
    runtime = entry.runtime_data
    assert await _kwh(hass, runtime, first) is None
    er.async_get(hass).async_update_entity(
        meter, **({"name": "Synthetic new label"} if change == "name" else {"icon": "mdi:counter"}),
    )
    await _flush_recorder(hass)
    hass, _ = await setup_ha(restart_from=hass, recorder=True)
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    for _ in range(2):
        assert (await _repair(hass, entry, meter, first, history_identity="unknown"))["type"] == "create_entry"
        runtime = await _done(hass, entry)
        assert await _kwh(hass, runtime, first) == 24


@pytest.mark.parametrize("change", ["options", "statistic_id", "statistic_unit", "rename", "recreate"])
async def test_old_proof_never_authorizes_incompatible_recorder_history(setup_ha, monkeypatch, change):
    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid", edited=True)
    entry = await _install(hass, {"energy": meter})
    late = first+timedelta(days=3)
    assert (await _repair(hass, entry, meter, first, history_range="custom",
                          history_start=str(late)))["type"] == "create_entry"
    previous = await _done(hass, entry)
    registry = er.async_get(hass)
    if change == "options":
        from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
        registry.async_update_entity_options(meter, SENSOR_DOMAIN, {"unit_of_measurement": "Wh"})
        await hass.async_block_till_done()
        registry.async_update_entity(meter, name="Does not hide an options edit")
    elif change == "statistic_id":
        async_update_statistics_metadata(hass, meter, new_statistic_id="sensor.detached_history")
        await _flush_recorder(hass)
        first_hour = dt_util.as_utc(dt_util.parse_datetime(f"{first}T00:00:00+00:00"))
        async_import_statistics(hass, {
            "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
            "statistic_id": meter, "unit_of_measurement": "kWh", "unit_class": "energy",
        }, [{"start": first_hour+timedelta(hours=h), "sum": h*2, "state": 10+h*2} for h in range(24)])
    elif change == "statistic_unit":
        async_update_statistics_metadata(hass, meter, new_unit_class="energy", new_unit_of_measurement="Wh")
    elif change == "rename":
        registry.async_update_entity(meter, new_entity_id="sensor.moved_meter")
    else:
        registry.async_remove(meter)
        registry.async_get_or_create("sensor", "fixture", "fixture_grid")
    await _flush_recorder(hass)
    if change in ("rename", "recreate"):
        assert meter in previous.invalid
    else:
        assert (await _repair(hass, entry, meter, first, history_identity="unknown"))["type"] == "create_entry"
        previous = await _done(hass, entry)
    assert await _kwh(hass, previous, first) is None
    assert await _kwh(hass, previous, late) == 24


@pytest.mark.parametrize("event", ["new_signature", "after_replacement", "absent_at_inventory"])
async def test_new_statistic_series_cannot_inherit_an_unchanged_registry_boundary(setup_ha, monkeypatch, event):
    from custom_components.eleconomy.nucleus.imports import Imports
    from custom_components.eleconomy.runtime import Runtime

    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid")
    plug, _ = await _source(hass, monkeypatch, "fixture_plug")
    entry = await _install(hass, {"energy": meter, "equipment": [plug]})
    initial = entry.runtime_data
    await hass.async_add_executor_job(initial.finance.apply, {
        "id": "test-history-rate",
        "contract": {"effective": bounds(first, initial.store.zone)[0], "regime": "base",
                     "payload": {"supplier": "Barème synthétique", "monthly": "12", "prices": {"base": ".20"}}},
    })
    late = first+timedelta(days=3)
    if event == "after_replacement":
        assert (await _repair(hass, entry, meter, first-timedelta(days=1), history_identity="replaced",
                              history_range="custom", history_start=str(late)))["type"] == "create_entry"
        await _done(hass, entry)
    assert (await _repair(hass, entry, meter, first, history_identity="unknown", history_range="custom",
                          history_start=str(late)))["type"] == "create_entry"
    old = await _done(hass, entry)
    before = await hass.async_add_executor_job(old.store.day, late, old.scope)
    assert Decimal(before["total"]["value"]) == 24
    finance = await hass.async_add_executor_job(old.finance.history, old.scope, late, late+timedelta(days=1))
    assert finance["days"][0]["justified_energy"] == Fraction(24, 5)
    async_update_statistics_metadata(hass, meter, new_statistic_id="sensor.detached_history")
    await _flush_recorder(hass)
    start = dt_util.as_utc(dt_util.parse_datetime(f"{first}T00:00:00+00:00"))

    async def insert_new_series(core):
        async_import_statistics(core, {
            "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
            "statistic_id": meter, "unit_of_measurement": "kWh", "unit_class": "energy",
        }, [{"start": start+timedelta(hours=h), "sum": h*2, "state": 10+h*2} for h in range(5*24)])
        await _flush_recorder(core)

    if event == "absent_at_inventory":
        commit = Runtime.commit_history
        inserted = False

        async def change_after_inventory(self, op, *args):
            nonlocal inserted
            if not inserted and getattr(getattr(op, "func", op), "__func__", None) is Imports.plan:
                await insert_new_series(self.hass)
                inserted = True
            return await commit(self, op, *args)

        monkeypatch.setattr(Runtime, "commit_history", change_after_inventory)
    else:
        await insert_new_series(hass)
    hass, _ = await setup_ha(restart_from=hass, recorder=True)
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert (await _repair(hass, entry, meter, first, history_identity="unknown",
                          history_sources=[meter, plug]))["type"] == "create_entry"
    current = await _done(hass, entry)
    assert current.history_status["sources"][f"{current.epochs['energy']}:0"]["reason"] == "identity_changed"
    assert await _kwh(hass, current, first) is None
    assert await hass.async_add_executor_job(current.store.day, late, current.scope) == before
    assert await hass.async_add_executor_job(current.finance.history, current.scope, late,
                                             late+timedelta(days=1)) == finance
    assert await _kwh(hass, current, first, current.sources[plug].scope) == 24


async def test_hourly_anomalies_are_not_synthetic_energy():
    # Generic adversarial input; unrelated to the unknown origin of the pilot anomaly.
    rows = [{"start": h*3600, "sum": total, "state": index}
            for h, total, index in ((0, 0, 100), (1, 1, 101), (2, 50001, 50101), (3, 2, 102),
                                     (4, 3, 103), (6, 5, 105), (7, 6, 300), (8, 7, 301))]
    result = statistical_spans(rows, "kWh", 0, 9*HOUR, Decimal(20), 0, check_reset=True)
    assert [(span.start//HOUR, span.value) for span in result] == [(1, 1), (4, 1), (8, 1)]


@pytest.mark.parametrize("event", ["first_current_import", "missed_edit_on_failed_unload"])
async def test_current_recovery_pins_the_original_statistic_signature(setup_ha, monkeypatch, event):
    hass, _ = await setup_ha(recorder=True)
    device, first = await _source(hass, monkeypatch, "fixture_device")
    start = dt_util.as_utc(dt_util.parse_datetime(f"{first}T00:00:00+00:00"))
    registry = er.async_get(hass)
    with monkeypatch.context() as age:
        age.setattr(er, "utcnow", lambda: start-timedelta(days=2))
        record = registry.async_get_or_create("sensor", "fixture", "fixture_grid")
    object.__setattr__(record, "modified_at", record.created_at)
    meter = record.entity_id
    hass.states.async_set(meter, "5000", ENERGY)

    async def statistics(day, rate):
        begin = start+timedelta(days=(day-first).days)
        async_import_statistics(hass, {
            "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
            "statistic_id": meter, "unit_of_measurement": "kWh", "unit_class": "energy",
        }, [{"start": begin+timedelta(hours=h), "sum": rate*h, "state": 1000+rate*h} for h in range(-1, 24)])
        await _flush_recorder(hass)

    if event == "missed_edit_on_failed_unload":
        await statistics(first, 1)
    entry = await _install(hass, {"energy": meter, "equipment": [device]})
    runtime = entry.runtime_data
    if event == "first_current_import":
        assert not runtime.recorder_history.get(str(runtime.epochs["energy"]))
        await statistics(first, 1)
    await hass.async_add_executor_job(runtime.finance.apply, {
        "id": "test-history-rate",
        "contract": {"effective": bounds(first, runtime.store.zone)[0], "regime": "base",
                     "payload": {"supplier": "Barème synthétique", "monthly": "12", "prices": {"base": ".20"}}},
    })

    async def recover(entity, day):
        zone = runtime.store.zone
        await runtime._recover_window(get_instance(hass), runtime.sources[entity], day, zone, False, False,
                                      until=bounds(day, zone)[1])

    persisted_before_publish = []
    import_day = runtime.store.import_day

    def require_signature(epoch, day, origin, spans, *args, **kwargs):
        if epoch == runtime.epochs["energy"] and day == first and origin == "statistics":
            saved, _ = runtime.store.recorder_history((epoch,))
            assert saved[str(epoch)]["series"][1] == "kWh"
            persisted_before_publish.append(saved[str(epoch)]["series"])
        return import_day(epoch, day, origin, spans, *args, **kwargs)

    with monkeypatch.context() as publication:
        publication.setattr(runtime.store, "import_day", require_signature)
        await recover(meter, first)
    assert len(persisted_before_publish) == 1
    old_bill = await hass.async_add_executor_job(runtime.finance.history, runtime.scope, first, first+timedelta(days=1))
    old_day = await hass.async_add_executor_job(runtime.store.day, first, runtime.scope)
    assert Decimal(old_day["total"]["value"]) == 24
    assert old_bill["days"][0]["justified_energy"] == Fraction(24, 5)
    if event == "missed_edit_on_failed_unload":
        async def refuse(target, platforms):
            assert target is entry and runtime.stopping.is_set() and not runtime.unsub
            with monkeypatch.context() as edit:
                edit.setattr(er, "utcnow", lambda: start+timedelta(hours=12))
                registry.async_update_entity(meter, name="Edited during unload")
            await hass.async_block_till_done()
            return False

        with monkeypatch.context() as unload:
            unload.setattr(hass.config_entries, "async_unload_platforms", refuse)
            assert not await hass.config_entries.async_reload(entry.entry_id)
        assert entry.runtime_data is runtime and not runtime.stopping.is_set()
    async_update_statistics_metadata(hass, meter, new_statistic_id="sensor.detached_history")
    await _flush_recorder(hass)
    later = first+timedelta(days=2)
    await statistics(later, 2)
    await recover(meter, later)
    await recover(device, later)
    assert await _kwh(hass, runtime, later) is None
    assert await _kwh(hass, runtime, later, runtime.sources[device].scope) == 24
    assert await hass.async_add_executor_job(runtime.store.day, first, runtime.scope) == old_day
    assert await hass.async_add_executor_job(runtime.finance.history, runtime.scope,
                                             first, first+timedelta(days=1)) == old_bill


@pytest.mark.parametrize("bounded", [False, True])
async def test_repair_only_selected_equipment_and_closed_interval(setup_ha, monkeypatch, bounded):
    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid")
    plug, _ = await _source(hass, monkeypatch, "new_equipment")
    entry = await _install(hass, {"energy": meter})
    opts = hass.config_entries.options
    flow = (await opts.async_init(entry.entry_id))["flow_id"]
    assert (await opts.async_configure(flow, {"next_step_id": "equipment_only"}))["step_id"] == "equipment_only"
    assert (await opts.async_configure(flow, {"equipment": [plug]}))["type"] == "create_entry"
    await hass.async_block_till_done()
    last = first+timedelta(days=1)
    window = {"history_last_day": str(last)} if bounded else {}
    assert (await _repair(hass, entry, plug, first, history_identity="unknown", history_range="custom",
                          history_start=str(first), **window))["type"] == "create_entry"
    current = await _done(hass, entry)
    scope = current.sources[plug].scope
    assert await _kwh(hass, current, first, scope) == 24
    assert await _kwh(hass, current, last, scope) == 24
    assert await _kwh(hass, current, last+timedelta(days=1), scope) == (None if bounded else 24)
    assert await _kwh(hass, current, first) is None


async def test_power_only_change_does_not_replace_energy_authority(setup_ha, monkeypatch):
    hass, _ = await setup_ha(recorder=True)
    meter, first = await _source(hass, monkeypatch, "fixture_grid", edited=True)
    hp, _ = await _source(hass, monkeypatch, "fixture_peak")
    hc, _ = await _source(hass, monkeypatch, "fixture_off_peak")
    reg = er.async_get(hass)
    powers = [reg.async_get_or_create("sensor", "fixture", name).entity_id for name in ("clamp", "new_watts")]
    for entity in powers:
        hass.states.async_set(entity, "350", POWER)
    entry = await _install(hass, {"energy": meter, "power": powers[0], "regime": "hphc"},
                           tariffs={"hp": hp, "hc": hc})
    assert (await _repair(hass, entry, meter, first))["type"] == "create_entry"
    original = await _done(hass, entry)
    original_epochs = dict(original.epochs)
    original_request = original.history_request
    options = hass.config_entries.options
    flow = (await options.async_init(entry.entry_id))["flow_id"]
    assert (await options.async_configure(flow, {"next_step_id": "meter_only"}))["step_id"] == "meter_only"
    assert (await options.async_configure(flow, {
        "energy": meter, "power": powers[1], "confirm": True,
    }))["type"] == "create_entry"
    current = await _done(hass, entry)
    assert current.sources[powers[1]].kind == "power"
    assert current.epochs["power"] != original_epochs.pop("power")
    assert {role: current.epochs[role] for role in original_epochs} == original_epochs
    assert current.history_request == original_request
    assert await _kwh(hass, current, first) == 23


async def _seed_public(setup_ha, monkeypatch, lab, *, beta4):
    hass, _ = await setup_ha(fixture_dir=lab/"ha", recorder=True)
    meter, first = await _source(hass, monkeypatch, "tic_east", edited=True)
    hp, _ = await _source(hass, monkeypatch, "tic_easf01", edited=True, increment=.5)
    hc, _ = await _source(hass, monkeypatch, "tic_easf02", edited=True, increment=.5)
    entry = await _install(hass, {"energy": meter, "regime": "hphc"}, tariffs={"hp": hp, "hc": hc})
    late = first+timedelta(days=3)
    assert (await _repair(hass, entry, meter, first, history_range="custom",
                          history_start=str(late)))["type"] == "create_entry"
    await _done(hass, entry)
    assert (await _repair(hass, entry, hp, first, history_sources=[hp, hc]))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    assert await _kwh(hass, runtime, first) is None
    assert await _kwh(hass, runtime, late) == 24
    (lab/"case.json").write_text(json.dumps({"id": entry.entry_id, "first": str(first), "late": str(late),
                                            "meter": meter, "epochs": runtime.epochs}))
    await hass.async_stop(force=True)
    if beta4:
        legacy = lab/"ha"/".storage"/"eleconomy"/f"{entry.entry_id}.sqlite"
        (lab/"v10.sha").write_text(sha256(legacy.read_bytes()).hexdigest())


def _package(root, version):
    root.mkdir()
    archive = subprocess.check_output(["git", "-c", f"safe.directory={ROOT}", "archive", version], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(root, filter="data")
    shutil.copyfile(__file__, root/"tests"/Path(__file__).name)


async def _child(root, lab, action):
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short",
        f"tests/{Path(__file__).name}::test_exact_history_upgrade[beta5]", cwd=root,
        env={**os.environ, HANDOFF: action, "ELECONOMY_51A_TEST_LAB": str(lab)}, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), 40)
        assert proc.returncode == 0, output.decode()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def _replace(lab, package, name):
    installed = lab/"ha"/"custom_components"/"eleconomy"
    installed.rename(lab/name)
    shutil.copytree(package, installed, ignore=shutil.ignore_patterns("__pycache__"))


@pytest.mark.parametrize("route", ["beta5", "beta4-beta5", "beta4-beta5-foreign", "beta4"])
async def test_exact_history_upgrade(setup_ha, monkeypatch, tmp_path, route):
    assert {name for _, name in socket.if_nameindex()} == {"lo"}, "Use a dedicated loopback-only namespace"
    if action := os.environ.get(HANDOFF):
        lab = Path(os.environ["ELECONOMY_51A_TEST_LAB"])
        if action.startswith("seed"):
            await _seed_public(setup_ha, monkeypatch, lab, beta4=action == "seed4")
        else:
            from tests.test_nucleus_n4_ha import _approve

            expected = json.loads((lab/"case.json").read_text())
            hass, url = await setup_ha(fixture_dir=lab/"ha", recorder=True)
            entry = hass.config_entries.async_get_entry(expected["id"])
            assert entry.state is ConfigEntryState.SETUP_ERROR
            runtime = await _approve(hass, url, entry)
            await _history_done(hass, runtime)
            assert await _kwh(hass, runtime, date_value(expected["first"])) is None
            reports = runtime.history_status["sources"]
            assert {row["role"] for row in reports.values() if row["identity_proof"] == "administrator"} == {
                "tariff:hp", "tariff:hc",
            }
            await hass.async_stop(force=True)
        return
    lab = tmp_path
    if route != "beta5":
        _package(lab/"beta4", BETA4)
        await _child(lab/"beta4", lab, "seed4")
    if route != "beta4":
        _package(lab/"beta5", BETA5)
        if route == "beta5":
            await _child(lab/"beta5", lab, "seed5")
        else:
            _replace(lab, lab/"beta5"/"custom_components"/"eleconomy", "retired-beta4")
            await _child(lab/"beta5", lab, "transition")
    _replace(lab, ROOT/"custom_components"/"eleconomy", "retired-final")
    expected = json.loads((lab/"case.json").read_text())
    legacy = lab/"ha"/".storage"/"eleconomy"/f"{expected['id']}.sqlite"
    if route == "beta4-beta5-foreign":
        # A foreign v10 with the same entity/series binding must never unlock
        # the previous beta.5 catalogue. Only this disposable fixture is edited.
        with sqlite3.connect(legacy) as db:
            db.execute("UPDATE epochs SET confirmation = ?", ("a"*32,))
    legacy_hash = sha256(legacy.read_bytes()).hexdigest() if legacy.is_file() else None
    hass, url = await setup_ha(fixture_dir=lab/"ha", recorder=True)
    entry = hass.config_entries.async_get_entry(expected["id"])
    first = date_value(expected["first"])
    if route == "beta4":
        from tests.test_nucleus_n4_ha import _approve

        assert entry.state is ConfigEntryState.SETUP_ERROR
        await _approve(hass, url, entry)
    elif route == "beta5":
        assert await _kwh(hass, entry.runtime_data, first) is None
        assert (await _repair(hass, entry, expected["meter"], first, history_identity="unknown"))["type"] == "create_entry"
    else:
        old = await _done(hass, entry)
        assert await _kwh(hass, old, first) is None
        assert {row["role"] for row in old.history_status["sources"].values()
                if row["identity_proof"] == "administrator"} == {"tariff:hp", "tariff:hc"}
        # The public beta.5 receipt cannot by itself prove the identity of
        # the old v10 file today. Ask for the missing source only.
        assert (await _repair(hass, entry, expected["meter"], first))["type"] == "create_entry"
    runtime = await _done(hass, entry)
    assert await _kwh(hass, runtime, first) == 23
    assert await _kwh(hass, runtime, date_value(expected["late"])) == 24
    if route != "beta5":
        assert sha256(legacy.read_bytes()).hexdigest() == legacy_hash
        if route != "beta4-beta5-foreign":
            assert legacy_hash == (lab/"v10.sha").read_text()
    request = runtime.history_request
    hass, _ = await setup_ha(restart_from=hass, recorder=True)
    current = await _done(hass, hass.config_entries.async_get_entry(expected["id"]))
    assert current.history_request == request and current.epochs == runtime.epochs
    assert await _kwh(hass, current, first) == 23
