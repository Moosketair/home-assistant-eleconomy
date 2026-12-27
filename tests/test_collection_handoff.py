"""Reproduce the six collection handoff cases of the first A2 counter-review."""

import asyncio
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
import inspect
import sqlite3
from threading import Event
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from custom_components.eleconomy import async_setup_entry, recorder_port, ui_api
from custom_components.eleconomy.engine.model import HOUR, Reading, bounds, instant
from custom_components.eleconomy.nucleus.store import Stale
from custom_components.eleconomy.nucleus_ha import HAFinance
from custom_components.eleconomy.runtime import Runtime
from tests.test_collection_p1 import recorder_cut  # noqa: F401
from tests.test_collection_recovery import DAY, METER, OTHER, configured, open_store, samples
from tests.test_ha import ENERGY, complete, init, setup_ha  # noqa: F401

pytestmark = pytest.mark.ha
TOMORROW = DAY + timedelta(days=1)


@pytest.mark.asyncio
async def test_equipment_signal_during_calendar_delivery(tmp_path, monkeypatch):
    store, epochs = configured(tmp_path/"entry.nucleus.sqlite", METER, OTHER)
    day = date(2026, 1, 1)
    at = bounds(day, store.zone)[0]
    store.ingest([(e, replace(r, at=r.at+at)) for e, r in (
        samples(epochs["energy"], 30, 32) + samples(epochs["equipment:1"], 70, 71))])
    runtime = Runtime.__new__(Runtime)
    runtime.store, runtime.finance, runtime.scope = store, HAFinance(store), METER.scope
    runtime.sources = {s.entity: s for s in (METER, OTHER)}
    runtime.epochs, runtime.ui_generation, runtime.ui_pending = epochs, 0, 0
    runtime.history_reset, runtime.ui_workers, runtime.stopping = {}, asyncio.Semaphore(2), asyncio.Event()
    runtime._last_event = {OTHER.entity: Reading(at+HOUR, Decimal(71))}
    runtime.queue, runtime.wake = [], asyncio.Event()
    entry = NS(domain="eleconomy", entry_id="test", runtime_data=runtime)
    loop = asyncio.get_running_loop()
    hass = NS(config_entries=NS(async_get_entry=lambda _: entry),
              async_add_executor_job=lambda f, *a: loop.run_in_executor(None, f, *a))
    conn = Mock()
    conn.user.is_admin = True
    ready, release = asyncio.Event(), Event()
    original = ui_api.calendar_detail

    def held(*args):
        result = original(*args)
        assert result["devices"]["equipment:1"]["kwh"] == 1
        loop.call_soon_threadsafe(ready.set)
        assert release.wait(5)
        return result

    monkeypatch.setattr(ui_api, "calendar_detail", held)
    task = asyncio.create_task(inspect.unwrap(ui_api.interface)(hass, conn, {
        "id": 1, "entry_id": "test", "view": "calendar_detail", "day": str(day), "include_curve": False,
    }))
    try:
        done, _ = await asyncio.wait([asyncio.create_task(ready.wait()), task],
                                     return_when=asyncio.FIRST_COMPLETED, timeout=5)
        if task in done:
            await task
        assert ready.is_set(), conn.mock_calls
        runtime._enqueue(OTHER.entity, Reading(at+HOUR, Decimal("71.0005")))
        assert store.read("grid", day).view.kwh == 2 and runtime.ui_generation == 0
    finally:
        release.set()
        await task
    conn.send_result.assert_not_called()
    assert conn.send_error.call_args.args[1] == "eleconomy_changed"
    store.abandon_collection()


@pytest.mark.parametrize("restart", [False, True])
def test_recorder_raw_and_statistical_windows_keep_prior_high(recorder_cut, restart):
    from custom_components.eleconomy.engine.model import Policy
    from zoneinfo import ZoneInfo

    raw = (
        (24*HOUR-HOUR//6, 20), (24*HOUR, 0), (24*HOUR+HOUR//6, 1),
        (24*HOUR+HOUR//3, 20), (24*HOUR+HOUR//2, 21))
    hass = recorder_cut(raw=raw, restarted_at=24*HOUR if restart else None, hourly=[
        (h, q, total, None) for h, q, total in ((22, 20, 100), (23, 0, 100), (24, 1, 101), (25, 20, 120), (26, 21, 121))
    ])
    for day in (TOMORROW, DAY, TOMORROW):
        window = recorder_port.fetch(hass, METER, Policy(max_kw=Decimal(150)), day, ZoneInfo("UTC"), True, 0)
        if day == TOMORROW:
            assert {k: [(s.start, s.value) for s in spans] for k, spans in window.items()} == {
                "recorder": [(24*HOUR+HOUR//3, 1)], "statistics": [(26*HOUR, 1)]}


def test_reopen_only_the_scope_outside_the_interrupted_session(tmp_path):
    path = tmp_path/"entry.nucleus.sqlite"
    first, epochs = configured(path, METER)
    first.ingest(samples(epochs["energy"], 30, 31))
    first.abandon_collection()
    for _ in range(2):
        store = open_store(path)
        store.begin_collection((METER, OTHER))
        epoch = store.configure((METER, OTHER), 24*HOUR, {}, None, {}, {}, {})["equipment:1"]
        store.ingest([(epoch, Reading(h*HOUR, Decimal(q))) for h, q in ((24, 100), (25, 102))])
        assert store.read("equipment:1", TOMORROW).view.kwh == 2
        with pytest.raises(Stale):
            store.read("grid", DAY)
        with pytest.raises(Stale):
            store.history_range("grid_import", DAY, TOMORROW+timedelta(days=1))
        store.finish_collection()


@pytest.mark.parametrize("replacement", [
    replace(METER, entity="sensor.alias"),
    replace(METER, identity="registered-new-id"),
    replace(METER, entity="sensor.unverified", identity="unregistered:sensor.unverified"),
])
def test_ambiguous_replacement_is_not_an_independent_origin(tmp_path, replacement):
    path = tmp_path/"entry.nucleus.sqlite"
    first, epochs = configured(path, METER)
    first.ingest(samples(epochs["energy"], 30, 31))
    first.abandon_collection()
    store = open_store(path)
    store.begin_collection((replacement,))
    epoch = store.configure((replacement,), 24*HOUR, {}, None, {}, {}, {})["energy"]
    store.ingest([(epoch, Reading(h*HOUR, Decimal(q))) for h, q in ((24, 100), (25, 102))])
    with pytest.raises(Stale):
        store.read("grid", TOMORROW)
    store.finish_collection()


def test_replay_durable_checkpoint_after_purge(tmp_path):
    store, epochs = configured(tmp_path/"entry.nucleus.sqlite", METER)
    epoch = epochs["energy"]
    store.ingest(samples(epoch, 10, 11))
    before = store.read("grid", DAY)
    store.purge(200*HOUR, era=0)
    store.ingest([(epoch, Reading(HOUR, Decimal("11.000")))])
    assert store.read("grid", DAY) == before
    store.ingest([(epoch, Reading(HOUR, Decimal("11.0005")))])
    with pytest.raises(Stale):
        store.read("grid", DAY)
    store.finish_collection()


@pytest.mark.asyncio
async def test_failed_final_commit_unloads_and_releases_core(setup_ha, monkeypatch):
    hass, _ = await setup_ha()
    hass.states.async_set(METER.entity, "1", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": METER.entity}, advanced={"history_days": 0})
    runtime = entry.runtime_data
    original = runtime.store._connection
    attempted = Event()
    from contextlib import contextmanager

    @contextmanager
    def controlled():
        with original() as db:
            def authorize(action, arg, *_):
                if action == sqlite3.SQLITE_TRANSACTION and arg == "COMMIT" and runtime.store.barrier.closed:
                    attempted.set()
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            db.set_authorizer(authorize)
            yield db

    monkeypatch.setattr(runtime.store, "_connection", controlled)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert attempted.is_set() and not hasattr(entry, "runtime_data")
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.runtime_data.store.barrier.review["grid"] == "lost_signal"


@pytest.mark.asyncio
@pytest.mark.parametrize("unknown", ["PRAGMA user_version=9", "DELETE FROM state WHERE key='collection:v1'"])
async def test_foreign_tombstone_cannot_trigger_native_removal(tmp_path, unknown):
    from homeassistant.exceptions import ConfigEntryError
    from custom_components.eleconomy.transition import pending_factory_removal
    root = tmp_path/".storage"/"eleconomy"
    path = root/"test.nucleus.sqlite"
    store = open_store(path)
    store.erase_energy(0, "factory")
    assert pending_factory_removal(path, "test")
    with sqlite3.connect(store.path) as db:
        db.execute(unknown)
        db.commit()
        entry = NS(entry_id="test", data={})
        hass = NS(config=NS(path=lambda *args: str(tmp_path.joinpath(*args))), async_add_executor_job=asyncio.to_thread,
                  async_create_background_task=Mock(side_effect=lambda task, label: task.close()),
                  config_entries=NS(async_remove=Mock()))
        before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in path.iterdir()}
        with pytest.raises(ConfigEntryError):
            await async_setup_entry(hass, entry)
        hass.async_create_background_task.assert_not_called()
        hass.config_entries.async_remove.assert_not_called()
        assert before == {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in path.iterdir()}
