"""Beta.3 native forms and isolated Recorder replay."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
import sqlite3
from threading import Event

import pytest

pytest.importorskip("homeassistant")

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import StatisticMeanType, async_import_statistics
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.eleconomy import history
from custom_components.eleconomy.engine.model import HOUR, Span, bounds
from custom_components.eleconomy.recorder_port import statistical_spans
from tests.test_completion import METER, TOKEN
from tests.test_ha import ENERGY, init, prepare_initial, setup_ha

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]


async def test_wh_and_resets_corrections_and_gaps_are_not_filled():
    rows = [{"start": h*3600, "sum": total, "state": state, "last_reset": reset} for h, total, state, reset in (
        (0, 0, 1000, None), (1, 2000, 3000, None),
        (2, 2200, 200, 7200), (3, 2400, 400, 7200),  # reset row rejected; continuity resumes
        (5, 6000, 3000, 7200), (6, 7100, 4000, 7200),  # missing hour and inconsistent correction
        (7, 8100, 5000, 7200),
    )]
    spans = list(statistical_spans(rows, "Wh", 0, 8*HOUR, Decimal(10), 0, check_reset=True))
    assert [(s.start//HOUR, s.value) for s in spans] == [(1, Decimal(2)), (3, Decimal(".2")), (7, Decimal(1))]
    assert all(s.end-s.start == HOUR for s in spans)


@pytest.mark.parametrize("method", ("manual", "both"))
async def test_manual_schedule_can_be_explicitly_deferred_without_financial_fields(setup_ha, method):
    hass, _ = await setup_ha()
    hass.states.async_set("sensor.fixture_meter", "100", ENERGY)
    hass.states.async_set("sensor.fixture_period", "HP..", {"options": ["HP..", "HC.."]})
    mgr = hass.config_entries.flow
    ident = (await init(hass))["flow_id"]
    for data in ({"mode": "local"}, {"energy": "sensor.fixture_meter", "confirm": True}, {},
                 {"regime": "hphc"}):
        await mgr.async_configure(ident, data)
    tariff = {"offpeak_method": method}
    if method == "both":
        tariff["period"] = "sensor.fixture_period"
    form = await mgr.async_configure(ident, tariff)
    if method == "both":
        assert form["step_id"] == "period_confirm"
        form = await mgr.async_configure(ident, {"mapping_action": "confirm"})
    assert form["step_id"] == "calendar_kind"
    for edit in (True, False):
        assert (await mgr.async_configure(ident, {"calendar_kind": "defer"}))["step_id"] == "initial_prices_hphc"
        assert (await mgr.async_configure(ident, {}))["step_id"] == "extras"
        await mgr.async_configure(ident, {})
        review = await mgr.async_configure(ident, {"history_range": "none"})
        summary = review["description_placeholders"]["summary_fr"]
        assert "durée nominale" not in summary
        assert ("Capteur de tarif actif" in summary) == (method == "both")
        if edit:
            assert (await mgr.async_configure(ident, {"next": "calendar"}))["step_id"] == "calendar_kind"
    assert not hass.config_entries.async_entries("eleconomy")
    entry = (await mgr.async_configure(ident, {"next": "create"}))["result"]
    assert entry.data["offpeak_method"] == ("auto" if method == "both" else "none")
    assert entry.data.get("period") == tariff.get("period") and "finance_command" not in entry.data


async def test_native_history_resumes_and_keeps_real_hourly_units(setup_ha, monkeypatch):
    hass, _ = await setup_ha(recorder=True)
    midnight = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    first = midnight - timedelta(days=14)
    record = er.async_get(hass).async_get_or_create("sensor", "fixture", "registered-meter")
    for field in ("created_at", "modified_at"):
        object.__setattr__(record, field, first - timedelta(days=1))
    entity = record.entity_id
    hass.states.async_set(entity, "500", ENERGY)
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
        "statistic_id": entity, "unit_of_measurement": "Wh", "unit_class": "energy",
    }, [{"start": first + timedelta(hours=h), "sum": 1000*h, "state": 1000*(h+1)}
        for h in range(-1, 14*24) if h != 25])
    await get_instance(hass).async_block_till_done()
    mgr = hass.config_entries.flow
    flow = await prepare_initial(hass, await init(hass), {"energy": entity},
                                 history={"history_range": "custom", "history_start": str(first.date())})
    assert flow["step_id"].startswith("review") and entity not in flow["description_placeholders"]["history_selected"]
    assert not list(Path(hass.config.config_dir).glob(".storage/eleconomy*"))
    read = history._read
    calls = []

    def interrupt(*args):
        calls.append(args[3])
        if len(calls) == 2:
            raise OSError("Synthetic interruption at batch boundary")
        return read(*args)

    monkeypatch.setattr(history, "_read", interrupt)
    entry = (await mgr.async_configure(flow["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
    assert runtime.history_status["status"] == "failed"
    assert runtime.history_status["done"] == 7
    assert await hass.config_entries.async_reload(entry.entry_id)
    runtime = entry.runtime_data
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
    assert calls == [first.date(), first.date()+timedelta(days=7), first.date()+timedelta(days=7)]
    assert runtime.history_status["status"] == "complete" and runtime.history_status["done"] == 14
    await hass.async_add_executor_job(runtime.store.maintain, runtime.now())
    day = first.date()
    row = await hass.async_add_executor_job(runtime.store.day, day, "grid_import")
    assert row["total"]["origin"] == "statistics"
    assert row["total"]["coverage"] == 0 and Decimal(row["total"]["value"]) == 24
    second = await hass.async_add_executor_job(runtime.store.day, day+timedelta(days=1), "grid_import")
    assert Decimal(second["total"]["value"]) == 22
    detail = await hass.async_add_executor_job(runtime.store.detail, day, "grid_import")
    assert detail["half"] == [] and detail["historical_corrections"] == []


async def test_history_preview_dates_follow_ha_local_midnight(setup_ha, monkeypatch):
    from homeassistant.components.recorder import statistics

    hass, _ = await setup_ha(zone="Europe/Paris")
    entity = "sensor.local_midnight"
    latest = dt_util.parse_datetime("2026-12-05T23:00:00+00:00").timestamp()
    monkeypatch.setattr(statistics, "get_metadata", lambda *args, **kwargs: {})
    monkeypatch.setattr(history, "statistics_unit", lambda *_: "kWh")
    monkeypatch.setattr(statistics, "get_last_statistics", lambda *_: {entity: [{"start": latest, "sum": 10}]})
    found = await hass.async_add_executor_job(history._inspect, hass, {entity: 0})
    assert found == {entity: "2026-12-06"}


async def _replay_fixture(setup_ha, *, days=1):
    hass, _ = await setup_ha(recorder=True)
    midnight = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    first = midnight - timedelta(days=days)
    record = er.async_get(hass).async_get_or_create("sensor", "fixture", "replay-meter")
    for field in ("created_at", "modified_at"):
        object.__setattr__(record, field, first - timedelta(days=1))
    hass.states.async_set(record.entity_id, "500", ENERGY)
    flow = await prepare_initial(hass, await init(hass), {"energy": record.entity_id})
    entry = (await hass.config_entries.flow.async_configure(flow["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    request = history.history_request({"history_range": "custom", "history_start": str(first.date())}, midnight.date())
    # The test starts the task itself, but it must own the same saved request
    # as a task started by a normal integration reload.
    hass.config_entries.async_update_entry(entry, options={**(entry.options or entry.data), "history_request": request})
    return hass, entry, first.date(), request


async def test_two_recorder_paths_commit_in_read_order(setup_ha, monkeypatch):
    from custom_components.eleconomy import runtime as runtime_module

    hass, entry, day, request = await _replay_fixture(setup_ha)
    runtime = entry.runtime_data
    begin, stop = bounds(day, runtime.store.zone)
    def spans(value):
        return [Span(begin, stop, Decimal(value), "recorder_unverified")]

    read, modern_ready = asyncio.Event(), asyncio.Event()
    class ObservedReplayLock(asyncio.Lock):
        async def __aenter__(self):
            if self.locked():
                modern_ready.set()
            return await super().__aenter__()

    lock = runtime.recorder_replay_lock = ObservedReplayLock()
    release = Event()
    events = []
    apply = runtime.store.import_day
    def legacy_read(*args):
        events.append("old read")
        hass.loop.call_soon_threadsafe(read.set)
        assert release.wait(5)
        return {"statistics": spans(24)}
    def new_read(*args):
        events.append("corrected read")
        return {day: spans(23)}
    def ordered(*args, **kwargs):
        events.append(f"{args[3][0].value} commit")
        return apply(*args, **kwargs)
    monkeypatch.setattr(runtime_module, "fetch", legacy_read)
    monkeypatch.setattr(history, "_read", new_read)
    monkeypatch.setattr(runtime.store, "import_day", ordered)
    runtime.history_days = 1
    runtime.importer = entry.async_create_background_task(hass, runtime._import(), "legacy fixture")
    try:
        async with asyncio.timeout(5):
            await read.wait()
            runtime.history_task = entry.async_create_background_task(hass, history.replay(runtime, request), "explicit fixture")
            await modern_ready.wait()
            assert lock.locked() and events == ["old read"]
    finally:
        release.set()
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
    assert events == ["old read", "24 commit", "corrected read", "23 commit"]
    await hass.async_add_executor_job(runtime.store.recalculate, str(day))
    report = await hass.async_add_executor_job(runtime.store.day_report, day, "grid_import")
    assert report["day"]["total"]["value"] == "23"
    assert [(r["previous"], r["updated"]) for r in report["detail"]["historical_corrections"]] == [("24", "23")]


@pytest.mark.parametrize("committed", (False, True))
async def test_cancel_history_during_executor_write_retains_exact_cursor(setup_ha, monkeypatch, committed):
    hass, entry, day, request = await _replay_fixture(setup_ha)
    runtime, entered, release = entry.runtime_data, asyncio.Event(), Event()
    store = runtime.store
    begin, stop = bounds(day, store.zone)
    monkeypatch.setattr(history, "_read", lambda *args: {
        day: [Span(begin, stop, Decimal(24), "recorder_unverified")],
    })
    operation = store.import_history_batch
    insert = store.import_day
    def gate():
        hass.loop.call_soon_threadsafe(entered.set)
        assert release.wait(5)
    if committed:
        def finish(*args):
            operation(*args)
            gate()
        monkeypatch.setattr(store, "import_history_batch", finish)
    else:
        def rollback(*args, **kwargs):
            assert insert(*args, **kwargs)
            gate()
            raise sqlite3.OperationalError("Synthetic failure before transaction commit")
        monkeypatch.setattr(store, "import_day", rollback)
    runtime.history_task = entry.async_create_background_task(hass, history.replay(runtime, request), "cancel fixture")
    try:
        await asyncio.wait_for(entered.wait(), 5)
        runtime.history_task.cancel()
        await asyncio.sleep(0)
        assert not runtime.history_task.done() and runtime.recorder_replay_lock.locked()
    finally:
        release.set()
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
    job = await hass.async_add_executor_job(store.history_progress)
    assert job["done"] == int(committed)
    assert job["status"] == ("paused" if committed else "failed")
    assert bool(job["cursors"]) is committed
    await hass.async_add_executor_job(store.recalculate, str(day))
    row = await hass.async_add_executor_job(store.day, day, "grid_import")
    assert bool(row) is committed
    assert await hass.config_entries.async_reload(entry.entry_id)


@pytest.mark.parametrize("stage", ("initial_read", "finish"))
async def test_optional_history_storage_error_does_not_prevent_reload(setup_ha, monkeypatch, stage):
    hass, entry, _, request = await _replay_fixture(setup_ha)
    runtime = entry.runtime_data
    method = "history_progress" if stage == "initial_read" else "finish_history"
    def fail(*args):
        raise sqlite3.OperationalError("Synthetic failure")
    with monkeypatch.context() as context:
        context.setattr(runtime.store, method, fail)
        runtime.history_task = entry.async_create_background_task(hass, history.replay(runtime, request), "storage fixture")
        await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
        assert runtime.history_status["status"] == "failed"
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert runtime.worker.done() and entry.state is ConfigEntryState.LOADED


async def test_suggested_state_confirmed_and_finance_remains_separate(setup_ha):
    hass, _ = await setup_ha(zone="Europe/Paris")
    mgr = hass.config_entries.flow
    entity, period = "sensor.wh_fixture", "sensor.tariff"
    hass.states.async_set(entity, "120", ENERGY)
    hass.states.async_set(period, "HC..", {"friendly_name": "TIC fixture", "options": ["HP..", "HC.."]})
    ident = (await init(hass))["flow_id"]
    for payload in ({"mode": "local"}, {"energy": entity, "confirm": True}, {}, {"regime": "hphc"}):
        await mgr.async_configure(ident, payload)
    form = await mgr.async_configure(ident, {"period": period, "offpeak_method": "auto"})
    assert form["step_id"] == "period_confirm"
    assert form["description_placeholders"]["map_hc"] == "HC.."
    assert (await mgr.async_configure(ident, {"mapping_action": "confirm"}))["step_id"] == "initial_prices_hphc"
    prices = {
        "effective": "2026-01-01", "supplier": "Fixture", "confirm_ttc": True,
        "subscription_period": "annual", "subscription_amount": "100,01",
        "eur_hp": "0,25", "eur_hc": "0,15", "supplier_monthly": "85",
    }
    assert (await mgr.async_configure(ident, prices))["step_id"] == "extras"
    await mgr.async_configure(ident, {"budget": "90"})
    review = await mgr.async_configure(ident, {"history_range": "none"})
    assert review["description_placeholders"]["supplier_fr"] == "Fixture" and review["last_step"]
    edited = await mgr.async_configure(ident, {"next": "prices"})
    assert edited["step_id"] == "initial_prices_hphc"
    suggested = {str(key.schema): key.description["suggested_value"] for key in edited["data_schema"].schema
                 if key.description and "suggested_value" in key.description}
    assert suggested["subscription_period"] == "annual" and suggested["subscription_amount"] == "100,01"
    assert suggested["supplier_monthly"] == "85"
    await mgr.async_configure(ident, prices)
    await mgr.async_configure(ident, {"budget": "90"})
    review = await mgr.async_configure(ident, {"history_range": "none"})
    assert "Connexion Enedis" not in review["description_placeholders"]["summary_fr"]
    assert not hass.config_entries.async_entries("eleconomy")
    entry = (await mgr.async_configure(ident, {"next": "create"}))["result"]
    await hass.async_block_till_done()
    assert entry.runtime_data.finance_plan == {"budget": "90", "monthly": "85"}
    assert entry.data["finance_command"]["contract"]["payload"]["annual"] == "100.01"
    assert entry.state is ConfigEntryState.LOADED
    # Upgrade existing Local without touching contract, history or the entry ID.
    from custom_components.eleconomy.remote_port import HATransport
    from unittest.mock import patch
    async def unavailable(*args, **kwargs):
        return 503, None, {}
    with patch.object(HATransport, "get_json", unavailable):
        opts = hass.config_entries.options
        ident = (await opts.async_init(entry.entry_id))["flow_id"]
        assert (await opts.async_configure(ident, {"next_step_id": "connect_existing"}))["step_id"] == "remote"
        result = await opts.async_configure(ident, {"meter": METER, "bearer": TOKEN, "consent": True})
        assert result["type"] == "create_entry"
        await hass.async_block_till_done()
        assert hass.config_entries.async_entries("eleconomy") == [entry]
        assert entry.runtime_data.store.mode == "hybrid"
        assert entry.options["finance_command"] == entry.data["finance_command"]
        assert entry.options["sources"] == entry.data["sources"]
        assert TOKEN not in str(entry.options) and METER not in str(entry.options)
