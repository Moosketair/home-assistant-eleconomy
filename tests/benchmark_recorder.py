"""Opt-in three-year end-to-end Recorder replay, no production data.

Run explicitly with the HA test environment in a loopback-only namespace:
python -m pytest -q -s tests/benchmark_recorder.py
"""

import asyncio
from datetime import timedelta
import json
import socket
from time import perf_counter

import pytest

pytest.importorskip("homeassistant")

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import StatisticMeanType, async_import_statistics
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from tests.test_ha import ENERGY, init, prepare_initial, setup_ha


@pytest.mark.asyncio
@pytest.mark.ha
async def test_benchmark_recorder(setup_ha):
    assert {name for _, name in socket.if_nameindex()} == {"lo"}, "Use a dedicated loopback-only namespace"
    hass, _ = await setup_ha(recorder=True)
    last = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    days, n = 1096, 17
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
            async_import_statistics(hass, meta, [
                {"start": first + timedelta(hours=h-1), "sum": h/4, "state": 1+h/4}
                for h in range(offset, min(offset+2000, days*24+1))
            ])
            await recorder.async_block_till_done()

    flow = await prepare_initial(hass, await init(hass), {"energy": entities[0], "equipment": entities[1:]},
                                 history={"history_range": "custom", "history_start": str(first.date())})
    started = perf_counter()
    mgr = hass.config_entries.flow
    entry = (await mgr.async_configure(flow["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    await asyncio.wait_for(asyncio.shield(runtime.history_task), 180)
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

    assert await hass.async_add_executor_job(finish) == (days*n, 0)
    print(json.dumps({"days": days, "sources": n, "hourly_intervals": days*n*24,
                      "daily_profiles": days*n, "replay_including_setup_s": round(processing, 3),
                      "remaining_consolidation_s": round(perf_counter()-started, 3),
                      "eleconomy_sqlite_bytes": runtime.store.path.stat().st_size}))
