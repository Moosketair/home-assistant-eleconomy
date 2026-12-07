"""Opt-in three-year end-to-end Recorder replay, no production data.

Run explicitly with the HA test environment in a loopback-only namespace:
python -m pytest -q -s tests/benchmark_recorder.py
"""

import asyncio
from datetime import timedelta
import json
import os
import socket
from time import perf_counter

import pytest

pytest.importorskip("homeassistant")

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import StatisticMeanType, async_import_statistics
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.eleconomy.engine.model import stamp
from tests.test_ha import ENERGY, POWER, init, prepare_initial, setup_ha


@pytest.mark.asyncio
@pytest.mark.ha
async def test_benchmark_recorder(setup_ha):
    assert {name for _, name in socket.if_nameindex()} == {"lo"}, "Use a dedicated loopback-only namespace"
    hass, _ = await setup_ha(recorder=True)
    last = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    representative = os.getenv("ELECONOMY_BETA5_LOAD") == "1"
    days, n = (302, 22) if representative else (1096, 17)
    first = last - timedelta(days=days)
    registry = er.async_get(hass)
    entities = []
    recorder = get_instance(hass)
    for i in range(n):
        record = registry.async_get_or_create("sensor", "benchmark", f"meter_{i}")
        for field in ("created_at", "modified_at"):
            object.__setattr__(record, field, first - timedelta(days=1))
        entity = record.entity_id
        entities.append(entity)
        hass.states.async_set(entity, "10000", ENERGY)
        # Test fixture only: use the native statistics import API, not the database schema.
        meta = {"has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
                "statistic_id": entity, "unit_of_measurement": "kWh", "unit_class": "energy"}
        for offset in range(0, days*24+1, 2000):
            rows = []
            for h in range(offset, min(offset+2000, days*24+1)):
                absolute = h
                if representative and i in (1, 2):
                    full, tail = divmod(h, 24)
                    peak = 16*full + max(0, min(16, tail-6))
                    absolute = peak if i == 1 else h-peak
                rows.append({"start": first + timedelta(hours=h-1), "sum": absolute/4, "state": 1+absolute/4})
            async_import_statistics(hass, meta, rows)
            await recorder.async_block_till_done()

    settings = {"energy": entities[0], "equipment": entities[1:]}
    kwargs = {}
    if representative:
        power = registry.async_get_or_create("sensor", "benchmark", "general_power").entity_id
        period = registry.async_get_or_create("sensor", "benchmark", "tariff_text").entity_id
        hass.states.async_set(power, "1200", POWER)
        hass.states.async_set(period, "HP")
        settings.update(power=power, regime="hphc", equipment=entities[3:])
        kwargs["tariffs"] = {"period": period, "state_hp": "HP", "state_hc": "HC", "offpeak_method": "auto",
                             "hp": entities[1], "hc": entities[2]}
        kwargs["prices"] = {"effective": str(first.date()), "supplier": "Fixture", "confirm_ttc": True,
                             "eur_hp": "0.20", "eur_hc": "0.10", "hc": [{"start": "22:00", "end": "06:00"}]}
    flow = await prepare_initial(hass, await init(hass), settings,
                                 history={"history_range": "custom", "history_start": str(first.date())}, **kwargs)
    started = perf_counter()
    mgr = hass.config_entries.flow
    entry = (await mgr.async_configure(flow["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    cycles = 0
    max_pending = 0
    async def reports():
        nonlocal cycles, max_pending
        while not runtime.history_task.done():
            cycles += 1
            hass.states.async_set(power, str(1000 + cycles%1000), POWER)
            for i, entity in enumerate(entities):
                if cycles % (i%9+1) == 0:
                    hass.states.async_set(entity, str(10000+cycles/1_000_000), ENERGY)
            if cycles % 50 == 0:
                status = await hass.async_add_executor_job(runtime.store.maintenance_status)
                max_pending = max(max_pending, status["recalculation_pending_days"])
            await asyncio.sleep(.035)

    load = asyncio.create_task(reports()) if representative else None
    try:
        await asyncio.wait_for(asyncio.shield(runtime.history_task), 180)
    finally:
        if load:
            load.cancel()
            await asyncio.gather(load, return_exceptions=True)
    processing = perf_counter()-started
    assert runtime.history_status["status"] == "complete"
    assert runtime.history_status["covered"] == days*n
    started = perf_counter()

    def finish():
        while runtime.store.pending():
            runtime.store.maintain(runtime.now())
        with runtime.store.transaction(write=False) as db:
            return (db.execute("SELECT COUNT(*) FROM profiles WHERE origin='statistics' AND grain='day'").fetchone()[0],
                    db.execute("SELECT COUNT(*) FROM profiles WHERE origin='statistics' AND grain='half'").fetchone()[0])

    profiles, halves = await hass.async_add_executor_job(finish)
    retention = {}
    if representative:
        assert profiles >= days*n and halves == 0 and cycles > 10
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert entry.runtime_data.epochs == runtime.epochs
        assert await hass.async_add_executor_job(finish) == (profiles, halves)
        consolidation = perf_counter()-started

        def compact_and_read():
            end = last.date()
            start = end-timedelta(days=7)
            active = entry.runtime_data
            db, fin = active.store, active.finance
            size = db.path.stat().st_size
            tracked = [active.scope, active.sources[entities[3]].scope]
            def rows():
                return [fin.history(scope, start, end)["days"] for scope in tracked]
            before = rows()
            assert all(any(row["energy"] is not None for row in series) for series in before)
            t = perf_counter()
            future = stamp(last+timedelta(days=91))
            db.purge(future)
            purged = perf_counter()-t
            during = rows()
            assert any(r["pending"] for series in during for r in series)
            without_pending = lambda result: [[{**r, "pending": False} for r in series] for series in result]
            assert without_pending(during) == before
            while db.pending():
                db.maintain(future)
            assert rows() == before
            return {"purge_s": round(purged, 3), "purge_and_republish_s": round(perf_counter()-t, 3),
                    "bytes_before_purge": size}

        retention = await hass.async_add_executor_job(compact_and_read)
    else:
        assert (profiles, halves) == (days*n, 0)
        consolidation = perf_counter()-started
    print(json.dumps({"days": days, "sources": n, "hourly_intervals": days*n*24,
                      "daily_profiles": days*n, "replay_including_setup_s": round(processing, 3),
                      "remaining_consolidation_s": round(consolidation, 3),
                      "eleconomy_sqlite_bytes": runtime.store.path.stat().st_size,
                      "live_cycles": cycles, "pending_peak_sampled": max_pending, **retention}))
