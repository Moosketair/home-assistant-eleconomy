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
    from custom_components.eleconomy import nucleus_recorder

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
    read = nucleus_recorder.fetch
    calls = []
    boundary = first.date()+timedelta(days=7)

    def interrupt(*args, **kwargs):
        day = args[3]
        calls.append(day)
        if day == boundary and calls.count(day) == 1:
            raise OSError("Synthetic interruption at batch boundary")
        return read(*args, **kwargs)

    monkeypatch.setattr(nucleus_recorder, "fetch", interrupt)
    entry = (await mgr.async_configure(flow["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
    assert runtime.history_status["status"] == "interrupted"
    assert runtime.history_status["done"] == 8  # seven closed days and the current-day unit
    assert runtime.history_status["covered"] == 7
    assert await hass.config_entries.async_reload(entry.entry_id)
    runtime = entry.runtime_data
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
    assert calls.count(first.date()) == 1 and calls.count(boundary) == 2
    assert runtime.history_status["status"] == "partial" and runtime.history_status["done"] == 15
    assert runtime.history_status["covered"] == 14
    day = first.date()
    row = await hass.async_add_executor_job(runtime.store.day, day, "grid_import")
    assert row["total"]["origin"] == "statistics"
    assert row["total"]["coverage"] == 0 and Decimal(row["total"]["value"]) == 24
    second = await hass.async_add_executor_job(runtime.store.day, day+timedelta(days=1), "grid_import")
    assert Decimal(second["total"]["value"]) == 22
    detail = await hass.async_add_executor_job(runtime.store.detail, day, "grid_import")
    assert detail["half"] == []
    from custom_components.eleconomy.nucleus_ha import _scope
    retained = await hass.async_add_executor_job(runtime.store.read, _scope(runtime.scope), day)
    assert len(retained.view.native[0].cells) == 24 and all(c.resolution == HOUR for c in retained.view.native[0].cells)
    assert retained.revision == 1


async def test_history_preview_dates_follow_ha_local_midnight(setup_ha, monkeypatch):
    hass, _ = await setup_ha(zone="Europe/Paris")
    entity = "sensor.local_midnight"
    latest = round(dt_util.parse_datetime("2026-12-05T23:00:00+00:00").timestamp() * 1_000_000)
    monkeypatch.setattr(history, "_series", lambda *_: {entity: ("eligible", [1, "kWh"], latest)})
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
    request["correct"] = True
    # The test starts the task itself, but it must own the same saved request
    # as a task started by a normal integration reload.
    hass.config_entries.async_update_entry(entry, options={**(entry.options or entry.data), "history_request": request})
    return hass, entry, first.date(), request


async def test_two_recorder_paths_commit_in_read_order(setup_ha, monkeypatch):
    from custom_components.eleconomy import nucleus_recorder
    from custom_components.eleconomy.nucleus.imports import Imports
    from custom_components.eleconomy.recorder_port import RecorderWindow
    from custom_components.eleconomy import runtime as runtime_module

    hass, entry, day, request = await _replay_fixture(setup_ha)
    runtime = entry.runtime_data
    begin, stop = bounds(day, runtime.store.zone)
    def spans(value):
        return [Span(a, a+HOUR, Decimal(1 if i < value else 0), "recorder_unverified")
                for i, a in enumerate(range(begin, stop, HOUR))]

    def window(value):
        result = RecorderWindow(statistics=spans(value))
        result.signature = [1, "kWh"]
        return result

    read, modern_ready = asyncio.Event(), asyncio.Event()
    class ObservedReplayLock(asyncio.Lock):
        async def __aenter__(self):
            if self.locked():
                modern_ready.set()
            return await super().__aenter__()

    lock = runtime.recorder_replay_lock = ObservedReplayLock()
    release = Event()
    events = []
    apply = runtime.store.import_window
    def legacy_read(*args, **kwargs):
        events.append("old read")
        hass.loop.call_soon_threadsafe(read.set)
        assert release.wait(5)
        return window(24)
    def new_read(*args, **kwargs):
        events.append("corrected read")
        return window(23)
    def ordered(*args, **kwargs):
        result = apply(*args, **kwargs)
        events.append(f"{sum(s.value for s in args[2]['statistics'])} commit")
        return result
    publish = Imports.publish
    def observed_commit(self, *args, **kwargs):
        result = publish(self, *args, **kwargs)
        events.append("23 commit")
        return result
    monkeypatch.setattr(runtime_module, "fetch", legacy_read)
    monkeypatch.setattr(nucleus_recorder, "fetch", new_read)
    monkeypatch.setattr(Imports, "publish", observed_commit)
    monkeypatch.setattr(runtime.store, "import_window", ordered)
    source = next(iter(runtime.sources.values()))
    runtime.importer = entry.async_create_background_task(
        hass, runtime._recover_window(get_instance(hass), source, day, runtime.store.zone, False, False),
        "automatic Recorder fixture")
    try:
        async with asyncio.timeout(5):
            await read.wait()
            runtime.history_task = entry.async_create_background_task(hass, nucleus_recorder.replay(runtime, request), "explicit fixture")
            await modern_ready.wait()
            assert lock.locked() and events == ["old read"]
    finally:
        release.set()
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
    assert events == ["old read", "24 commit", "corrected read", "23 commit"]
    report = await hass.async_add_executor_job(runtime.store.day, day, "grid_import")
    assert report["total"] is None
    review = await hass.async_add_executor_job(runtime.store.statistical_reviews, "grid")
    assert review["status"] == "contested"


@pytest.mark.parametrize("committed", (False, True))
async def test_cancel_history_during_executor_write_retains_exact_cursor(setup_ha, monkeypatch, committed):
    from custom_components.eleconomy import nucleus_recorder
    from custom_components.eleconomy.nucleus.imports import Imports
    hass, entry, day, request = await _replay_fixture(setup_ha)
    runtime, entered, release = entry.runtime_data, asyncio.Event(), Event()
    store = runtime.store
    begin, stop = bounds(day, store.zone)
    monkeypatch.setattr(nucleus_recorder, "fetch", lambda *args, **kwargs: {
        "statistics": [Span(a, a+HOUR, Decimal(1), "recorder_unverified") for a in range(begin, stop, HOUR)],
    })
    operation = Imports.publish
    def gate():
        hass.loop.call_soon_threadsafe(entered.set)
        assert release.wait(5)
    if committed:
        def finish(*args, **kwargs):
            value = operation(*args, **kwargs)
            gate()
            return value
        monkeypatch.setattr(Imports, "publish", finish)
    else:
        def abort():
            gate()
            raise sqlite3.OperationalError("Synthetic failure before transaction commit")
        def rollback(*args, **kwargs):
            return operation(*args, **kwargs, before_commit=abort)
        monkeypatch.setattr(Imports, "publish", rollback)
    runtime.history_task = entry.async_create_background_task(hass, nucleus_recorder.replay(runtime, request), "cancel fixture")
    try:
        await asyncio.wait_for(entered.wait(), 5)
        runtime.history_task.cancel()
        await asyncio.sleep(0)
        assert not runtime.history_task.done() and runtime.recorder_replay_lock.locked()
    finally:
        release.set()
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
    job = await hass.async_add_executor_job(Imports(store).status, request["id"])
    assert job["cursor"] == int(committed) and job["published"] == int(committed)
    row = await hass.async_add_executor_job(store.day, day, "grid_import")
    if committed:
        assert job["status"] == "interrupted" and row["total"]["value"] == "24"
        assert await hass.config_entries.async_reload(entry.entry_id)
    else:
        assert job["status"] == "active" and runtime.history_status["status"] == "interrupted"
        assert store.barrier.failed and row["pending"] and row["total"] is None


@pytest.mark.parametrize("stage", ("initial_read", "finish"))
async def test_optional_history_storage_error_does_not_prevent_reload(setup_ha, monkeypatch, stage):
    from custom_components.eleconomy.nucleus.imports import Imports
    from custom_components.eleconomy.nucleus_recorder import replay
    hass, entry, _, request = await _replay_fixture(setup_ha)
    runtime = entry.runtime_data
    method = "status" if stage == "initial_read" else "verify"
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("Synthetic failure")
    with monkeypatch.context() as context:
        context.setattr(Imports, method, fail)
        runtime.history_task = entry.async_create_background_task(hass, replay(runtime, request), "storage fixture")
        await asyncio.wait_for(asyncio.shield(runtime.history_task), 10)
        assert runtime.history_status["status"] == "interrupted"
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
