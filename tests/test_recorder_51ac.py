"""Recorder read consistency on real Core and disposable database volumes."""

import asyncio
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
import os
from pathlib import Path
import socket
from threading import Event
from uuid import uuid4

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    StatisticMeanType, async_import_statistics, async_update_statistics_metadata, get_last_statistics, get_metadata,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from sqlalchemy import column
from sqlalchemy.engine import URL

from custom_components.eleconomy import recorder_port, recorder_statistics
from custom_components.eleconomy.engine.model import HOUR, bounds, stamp
from tests.test_beta4_ha import _flush_recorder, _repair
from tests.test_ha import ENERGY, command, setup_ha, token
from tests.test_history_51a import _done, _install, _source

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]


@pytest.fixture
def recorder_url():
    """Optional pre-provisioned disposable servers, reachable only by Unix socket."""
    maria, postgres = (os.environ.get(f"ELECONOMY_TEST_{db}_SOCKET") for db in ("MARIADB", "POSTGRES"))
    if not (maria or postgres):
        return None
    assert bool(maria) != bool(postgres)
    assert {name for _, name in socket.if_nameindex()} == {"lo"}
    assert Path(maria or postgres).is_socket()
    database = "eleconomy_" + uuid4().hex
    if maria:
        import pymysql

        conn = pymysql.connect(user="root", unix_socket=maria, autocommit=True)
        url = URL.create("mysql+pymysql", username="root", database=database,
                         query={"unix_socket": maria, "charset": "utf8mb4"})
    else:
        import psycopg2

        conn = psycopg2.connect(user="postgres", dbname="postgres", host=str(Path(postgres).parent))
        conn.autocommit = True
        url = URL.create("postgresql+psycopg2", username="postgres", database=database,
                         query={"host": str(Path(postgres).parent)})
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT VERSION()")
            print("Recorder lab:", cursor.fetchone()[0])
            cursor.execute(f"CREATE DATABASE {database}")
    finally:
        conn.close()
    return url.render_as_string()


async def _meta(hass, entity):
    rows = await get_instance(hass).async_add_executor_job(lambda: get_metadata(hass, statistic_ids={entity}))
    return rows.get(entity)


async def _seed(hass, entity, day, slope, unit="kWh", unit_class="energy"):
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
        "statistic_id": entity, "unit_of_measurement": unit, "unit_class": unit_class,
    }, [{"start": day + timedelta(hours=h), "sum": (h+1)*slope, "state": 20000+(h+1)*slope}
        for h in range(-1, 24)])
    await _flush_recorder(hass)


async def _repair_day(hass, entry, entity, day, *, last=None):
    result = await _repair(hass, entry, entity, day, history_identity="unknown", history_range="custom",
                           history_start=str(day), history_last_day=str(last or day))
    assert result["type"] == "create_entry", result


async def _snapshot(hass, runtime, day):
    read = hass.async_add_executor_job
    balance = await read(runtime.store.day, day, runtime.scope)
    history = await read(runtime.finance.history, runtime.scope, day, day+timedelta(days=1))
    def tables():
        with runtime.store.transaction(write=False) as db:
            return db.execute("SELECT count(*) FROM sqlite_schema WHERE type='table'").fetchone()
    assert await read(tables) == (9,)
    row = history["days"][0]
    assert row["justified_energy"] is None
    return balance, row["estimated_energy"]


async def test_real_recorder_revision_requires_exact_admin_withdrawal(setup_ha, monkeypatch):
    hass, url = await setup_ha(recorder=True)
    entity, day = await _source(hass, monkeypatch, "a2_review")
    entry = await _install(hass, {"energy": entity})
    await _repair_day(hass, entry, entity, day)
    runtime = await _done(hass, entry)
    assert (await hass.async_add_executor_job(runtime.store.read, "grid", day)).view.kwh == 24
    admin = await token(hass, "A2 administrator", GROUP_ID_ADMIN)
    viewer = await token(hass, "A2 reader", None)
    start = datetime.combine(day-timedelta(days=1), time(), UTC)

    async def revise(slope):
        async_import_statistics(hass, {
            "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
            "statistic_id": entity, "unit_of_measurement": "kWh", "unit_class": "energy",
        }, [{"start": start+timedelta(hours=h), "sum": h*slope, "state": 1000+h*slope}
            for h in range(8*24)])
        await _flush_recorder(hass)
        await _repair_day(hass, entry, entity, day)
        await _done(hass, entry)

    async with ClientSession() as session:
        message = {"type": "eleconomy/maintenance", "entry_id": entry.entry_id, "scope": "grid_import"}
        await revise(2)
        review = await command(session, url, admin, message | {"action": "statistical_review"})
        first = review["result"]
        assert first["status"] == "contested"
        assert (await hass.async_add_executor_job(runtime.store.read, "grid", day)).view.kwh is None
        withdraw = message | {"action": "withdraw_statistics", "receipt": first["id"]}
        rejected = await command(session, url, viewer, withdraw)
        assert not rejected["success"] and rejected["error"]["code"] == "unauthorized"
        await revise(3)
        assert not (await command(session, url, admin, withdraw))["success"]
        newest = (await command(session, url, admin, message | {"action": "statistical_review"}))["result"]
        withdraw["receipt"] = newest["id"]
        assert (await command(session, url, admin, withdraw))["result"]["status"] == "withdrawn"
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert (await command(session, url, admin, withdraw))["result"]["status"] == "withdrawn"
        assert (await hass.async_add_executor_job(entry.runtime_data.store.read, "grid", day)).view.kwh is None


@pytest.mark.parametrize("route", ["control", "statistic_rename", "registry_rename"])
async def test_repair_rejects_a_transient_other_series(setup_ha, monkeypatch, recorder_url, route):
    hass, _ = await setup_ha(recorder=True, recorder_url=recorder_url)
    registry = er.async_get(hass)
    if route == "registry_rename":
        assert await async_setup_component(hass, "template", {"template": [{"sensor": [
            {"unique_id": f"lab_{name}", "name": f"Lab {name}", "state": "{{ 5000 }}",
             "state_class": "total_increasing", "device_class": "energy", "unit_of_measurement": "kWh"}
            for name in ("a", "b")
        ]}]})
        await hass.async_block_till_done()
        a, b = [registry.async_get_entity_id("sensor", "template", f"lab_{name}") for name in ("a", "b")]
        first = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)-timedelta(days=7)
        day = first.date()
        for name, slope in ((a, 1), (b, 2)):
            record = registry.async_get(name)
            for field in ("created_at", "modified_at"):
                object.__setattr__(record, field, first-timedelta(days=1))
            await _seed(hass, name, first, slope)
    else:
        a, day = await _source(hass, monkeypatch, "lab_a")
        b, _ = await _source(hass, monkeypatch, "lab_b", increment=2)
    independent, other_day = await _source(hass, monkeypatch, "lab_independent", increment=3)
    assert day == other_day
    original = registry.async_get(a)
    aid, bid = (await _meta(hass, a))[0], (await _meta(hass, b))[0]
    assert aid != bid
    entry = await _install(hass, {"energy": a, "equipment": [independent]})
    runtime = entry.runtime_data
    start, end = bounds(day, runtime.store.zone)
    await hass.async_add_executor_job(runtime.finance.apply, {
        "id": "test-history-rate",
        "contract": {"effective": start, "regime": "base",
                     "payload": {"supplier": "Barème synthétique", "monthly": "12", "prices": {"base": ".20"}}},
    })
    await _repair_day(hass, entry, a, day)
    runtime = await _done(hass, entry)
    before = await _snapshot(hass, runtime, day)
    assert before[0]["revision"] == 1
    assert Decimal(before[0]["total"]["value"]) == 24 and before[1] == Fraction(24, 5)
    other_scope = runtime.sources[independent].scope
    assert await hass.async_add_executor_job(runtime.store.day, day, other_scope) is None

    async def rename(old, new):
        if route == "registry_rename":
            registry.async_update_entity(old, new_entity_id=new)
            await hass.async_block_till_done()
        else:
            async_update_statistics_metadata(hass, old, new_statistic_id=new)
        await _flush_recorder(hass)

    parking = "sensor.lab_recorder_parking"
    entered, captured = asyncio.Event(), asyncio.Event()
    release_read, release_result = Event(), Event()
    observed = []
    reader = recorder_port.hourly_statistics

    def gate(core, entity, lower, upper, **options):
        if entity != a or (lower, upper) != (start-HOUR, end):
            return reader(core, entity, lower, upper, **options)
        core.loop.call_soon_threadsafe(entered.set)
        assert release_read.wait(15)
        result = reader(core, entity, lower, upper, **options)
        observed.append(result)
        core.loop.call_soon_threadsafe(captured.set)
        assert release_result.wait(15)
        return result  # No mutation of query, rows or signature.

    with monkeypatch.context() as gates:
        gates.setattr(recorder_port, "hourly_statistics", gate)
        try:
            repair = await _repair(hass, entry, a, day, history_identity="unknown", history_range="custom",
                                   history_sources=[a, independent], history_start=str(day), history_last_day=str(day))
            assert repair["type"] == "create_entry", repair
            await asyncio.wait_for(entered.wait(), 10)
            if route != "control":
                await rename(a, parking)
                await rename(b, a)
                assert (await _meta(hass, a))[0] == bid
            release_read.set()
            await asyncio.wait_for(captured.wait(), 10)
            present, signature, rows = observed[0]
            assert present and signature == [aid if route == "control" else bid, "kWh"]
            assert rows[-1]["sum"] - rows[0]["sum"] == (24 if route == "control" else 48)
            if route != "control":
                await rename(a, b)
                await rename(parking, a)
                assert (await _meta(hass, a))[0] == aid
            release_result.set()
            current = await _done(hass, entry)
        finally:
            release_read.set()
            release_result.set()

    record = registry.async_get(a)
    assert record.id == original.id and current.epochs == runtime.epochs
    assert (record.modified_at != original.modified_at) == (route == "registry_rename")
    assert (a in current.invalid) == (route == "registry_rename")
    key = f"{current.epochs['energy']}:0"
    if route == "statistic_rename":
        assert current.history_status["sources"][key]["reason"] == "identity_changed"
    assert await _snapshot(hass, current, day) == before
    other = await hass.async_add_executor_job(current.store.day, day, other_scope)
    assert Decimal(other["total"]["value"]) == 72


async def test_native_units_absent_and_recreated_metadata(setup_ha, recorder_url):
    hass, url = await setup_ha(recorder=True, recorder_url=recorder_url)
    recorder = get_instance(hass)
    start = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)-timedelta(days=3)
    a = "sensor.lab_wh"
    await _seed(hass, a, start, 1000, "Wh")
    lo, hi = stamp(start), stamp(start)+24*HOUR

    async def read(entity, lower=lo-HOUR, upper=hi):
        return await recorder.async_add_executor_job(recorder_statistics.hourly_statistics, hass, entity, lower, upper)

    present, signature, rows = await read(a)
    aid, unit = signature
    spans = recorder_port.statistical_spans
    assert present and unit == "Wh" and sum(
        it.value for it in spans(rows, unit, lo, hi, Decimal(20), lo-HOUR, check_reset=True)) == 24
    assert await read("sensor.lab_absent") == (False, None, ())
    assert await read(a, hi, hi+HOUR) == (True, [aid, "Wh"], ())
    with pytest.raises(recorder_statistics.RecorderStatisticsUnavailable):
        await read(a, hi, hi+50*HOUR)
    admin = await token(hass, "SQL Recorder lab", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        async def ws(kind, **fields):
            response = await command(session, url, admin, {"type": kind, "statistic_id": a, **fields})
            assert response["success"], response

        await ws("recorder/change_statistics_unit", old_unit_of_measurement="Wh", new_unit_of_measurement="kWh")
        await _flush_recorder(hass)
        present, signature, converted = await read(a)
        assert present and signature == [aid, "kWh"] and converted[-1]["sum"] - converted[0]["sum"] == 24
        async_update_statistics_metadata(hass, a, new_unit_of_measurement="Wh", new_unit_class="energy")
        await _flush_recorder(hass)
        present, signature, relabeled = await read(a)
        assert present and signature == [aid, "Wh"] and relabeled == converted
        assert sum(it.value for it in spans(relabeled, "Wh", lo, hi, Decimal(20), lo-HOUR,
                                           check_reset=True)) == Decimal(".024")
        deleted = await command(session, url, admin, {"type": "recorder/clear_statistics", "statistic_ids": [a]})
        assert deleted["success"] and await read(a) == (False, None, ())
    await _seed(hass, a, start, 2, "kWh")
    present, signature, rows = await read(a)
    assert present and rows[-1]["sum"] - rows[0]["sum"] == 48
    if not recorder_url:
        assert signature[0] == aid  # SQLite may reuse the sole/highest metadata ID.
    await _seed(hass, "sensor.lab_power_stats", start, 1, "W", "power")
    assert await read("sensor.lab_power_stats") == (True, None, ())
    await _seed(hass, "sensor.lab_mwh", start, .001, "MWh")
    present, signature, rows = await read("sensor.lab_mwh")
    assert present and signature[1] == "MWh" and sum(
        it.value for it in spans(rows, "MWh", lo, hi, Decimal(20), lo-HOUR, check_reset=True)
    ).quantize(Decimal(".001")) == 24


async def test_incompatible_projection_interrupts_without_fallback(setup_ha, monkeypatch, recorder_url):
    hass, _ = await setup_ha(recorder=True, recorder_url=recorder_url)
    a, day = await _source(hass, monkeypatch, "lab_unavailable")
    entry = await _install(hass, {"energy": a})
    await _repair_day(hass, entry, a, day)
    original = await _done(hass, entry)
    before = await _snapshot(hass, original, day)
    start, end = bounds(day, original.store.zone)
    reader = recorder_port.hourly_statistics

    def incompatible(core, entity, lower, upper, **options):
        if (entity, lower, upper) == (a, start-HOUR, end):
            # A real failing projection from the actual backend, no schema writes.
            return recorder_statistics._query(core, lambda select, *_: select(column("missing_recorder_field")))
        return reader(core, entity, lower, upper, **options)

    with monkeypatch.context() as adapter:
        adapter.setattr(recorder_port, "hourly_statistics", incompatible)
        await _repair_day(hass, entry, a, day)
        await hass.async_block_till_done()
        current = entry.runtime_data
        await asyncio.wait_for(asyncio.shield(current.history_task), 15)
        assert current.recorder_failed and current.history_status["status"] == "interrupted"
        assert current.history_status["cursor"] == 0
        assert current.history_status["sources"][f"{current.epochs['energy']}:0"]["reason"] == "unsupported_statistics"
        assert await _snapshot(hass, current, day) == before
        request = current.history_request
    assert await hass.config_entries.async_reload(entry.entry_id)
    resumed = await _done(hass, entry)
    assert resumed.history_request == request and resumed.history_status["cursor"] == 1
    assert not resumed.recorder_failed and await _snapshot(hass, resumed, day) == before


async def test_failure_after_a_committed_day(setup_ha, monkeypatch, recorder_url):
    hass, _ = await setup_ha(recorder=True, recorder_url=recorder_url)
    entity, day = await _source(hass, monkeypatch, "lab_published")
    next_day = day+timedelta(days=1)
    entry = await _install(hass, {"energy": entity})
    lo, hi = bounds(next_day, entry.runtime_data.store.zone)
    reader = recorder_port.hourly_statistics
    read = hass.async_add_executor_job

    def fail(core, sensor, lower, upper, **options):
        if (sensor, lower, upper) == (entity, lo-HOUR, hi):
            return recorder_statistics._query(core, lambda select, *_: select(column("missing_recorder_field")))
        return reader(core, sensor, lower, upper, **options)

    with monkeypatch.context() as adapter:
        adapter.setattr(recorder_port, "hourly_statistics", fail)
        await _repair_day(hass, entry, entity, day, last=next_day)
        await hass.async_block_till_done()
        current = entry.runtime_data
        await asyncio.wait_for(asyncio.shield(current.history_task), 15)
        assert current.recorder_failed and current.history_status["status"] == "interrupted"
        assert current.history_status["cursor"] == 1
        report = current.history_status["sources"][f"{current.epochs['energy']}:0"]
        row = await read(current.store.day, day, current.scope)
        assert Decimal(row["total"]["value"]) == 24 and row["revision"] == 1
        assert report["reason"] == "unsupported_statistics" and report["retained_first"] == str(day)
        assert await read(current.store.day, next_day, current.scope) is None
    assert await hass.config_entries.async_reload(entry.entry_id)
    resumed = await _done(hass, entry)
    assert not resumed.recorder_failed
    assert resumed.history_request == current.history_request and resumed.history_status["cursor"] == 2
    assert await read(resumed.store.day, day, resumed.scope) == row
    second_day = await read(resumed.store.day, next_day, resumed.scope)
    assert Decimal(second_day["total"]["value"]) == 24 and second_day["revision"] == 1


@pytest.mark.parametrize("with_sums", [True, False])
async def test_attestation_with_a_null_latest_sum(setup_ha, monkeypatch, recorder_url, with_sums):
    hass, _ = await setup_ha(recorder=True, recorder_url=recorder_url)
    latest = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    registry = er.async_get(hass)
    if with_sums:
        entity, day = await _source(hass, monkeypatch, "lab_latest_null", edited=True)
    else:
        day = latest.date()-timedelta(days=7)
        with monkeypatch.context() as clock:
            clock.setattr(er, "utcnow", lambda: latest-timedelta(days=9))
            entity = registry.async_get_or_create("sensor", "fixture", "lab_only_null").entity_id
        hass.states.async_set(entity, "5000", ENERGY)
        registry.async_update_entity(entity, name="Synthetic display label")
    record = registry.async_get(entity)
    assert record.created_at < record.modified_at
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
        "statistic_id": entity, "unit_of_measurement": "kWh", "unit_class": "energy",
    }, [{"start": latest, "state": 1300}])  # Missing sum becomes SQL NULL.
    await _flush_recorder(hass)
    instance = get_instance(hass)
    rows = await instance.async_add_executor_job(get_last_statistics, hass, 1, entity, False, {"sum"})
    assert rows[entity][0]["sum"] is None and rows[entity][0]["start"] == latest.timestamp()

    entry = await _install(hass, {"energy": entity})
    reply = await _repair(hass, entry, entity, day, history_range="custom", history_start=str(day),
                          history_last_day=str(day))
    if not with_sums:
        assert reply.get("errors") == {"base": "invalid_history_repair"}
        return
    assert reply["type"] == "create_entry", reply.get("errors")
    runtime = await _done(hass, entry)
    report = runtime.history_status["sources"][f"{runtime.epochs['energy']}:0"]
    row = await hass.async_add_executor_job(runtime.store.day, day, runtime.scope)
    assert report["identity_proof"] == "administrator" and Decimal(row["total"]["value"]) == 23
