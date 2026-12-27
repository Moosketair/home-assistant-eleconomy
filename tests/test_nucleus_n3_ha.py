"""Nucleus authority, publication and native API on an isolated real Core."""

import asyncio
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
import json
import os
from pathlib import Path
from threading import Event

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_READ_ONLY
from homeassistant.components.recorder.statistics import StatisticMeanType, async_import_statistics
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.eleconomy import nucleus_recorder, runtime as runtime_module
from custom_components.eleconomy.engine.model import HOUR, Span, bounds, stamp
from custom_components.eleconomy.nucleus.imports import Imports
from custom_components.eleconomy.nucleus.proofs import cell
from custom_components.eleconomy.nucleus.store import Change, Stale
from tests import test_ha
from tests.test_beta4_ha import _flush_recorder, _install
from tests.test_beta5_ha import auth
from tests.test_ui import browser_tokens

setup_ha = test_ha.setup_ha
pytestmark = [pytest.mark.asyncio, pytest.mark.ha]
ROOT = Path(__file__).resolve().parents[1]


async def test_history_does_not_record_future_subscription(setup_ha, monkeypatch):
    now = stamp(dt_util.parse_datetime("2026-12-11T12:00:00+00:00"))
    monkeypatch.setattr(runtime_module.Runtime, "now", staticmethod(lambda: now))
    hass, url = await setup_ha()
    meter = "sensor.future_fixture"
    hass.states.async_set(meter, "10", test_ha.ENERGY)
    entry = await _install(hass, {"energy": meter}, prices={
        "supplier": "Synthétique", "effective": "2026-12-11", "eur_base": ".20", "confirm_ttc": True,
        "monthly_subscription": "31",
    })
    admin = await test_ha.token(hass, "Audit synthétique", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        message = {"type": "eleconomy/finance", "view": "history", "entry_id": entry.entry_id}
        future = await test_ha.command(session, url, admin, {**message, "start": "2026-12-12", "end": "2026-12-14"})
        assert not future["success"] and future["error"]["code"] == "invalid_format"
        today = await test_ha.command(session, url, admin, {**message, "start": "2026-12-11", "end": "2026-12-12"})
        wire = today["result"]["summary"]
        assert wire["open"] and wire["total"] == "1.00" and wire["status"] == "partial"


async def test_native_ranges_keep_crossing_once_and_out_of_days(setup_ha):
    hass, url = await setup_ha()
    meter = "sensor.synthetic_crossing"
    hass.states.async_set(meter, "100", test_ha.ENERGY)
    today = dt_util.utcnow().date()
    yesterday, tomorrow = today-timedelta(days=1), today+timedelta(days=1)
    entry = await _install(hass, {"energy": meter}, prices={
        "supplier": "Synthétique", "effective": str(yesterday), "eur_base": ".20", "confirm_ttc": True,
    })
    runtime = entry.runtime_data
    store = runtime.store
    midnight = bounds(today, store.zone)[0]
    scope, series = store.series(runtime.epochs["energy"])
    crossing = Change(scope, yesterday, series, (cell(midnight-HOUR//12, midnight+HOUR//12, 1, index=True),), bridge=True)
    await hass.async_add_executor_job(lambda: store.apply((crossing,), store.ticket((crossing,))))
    admin = await test_ha.token(hass, "Synthetic crossing administrator", GROUP_ID_ADMIN)
    query = {"entry_id": entry.entry_id, "start": str(yesterday), "end": str(tomorrow)}
    async with ClientSession() as session:
        history = (await test_ha.command(session, url, admin, {"type": "eleconomy/history", **query}))["result"]
        assert list(history["days"].values()) == [None, None]
        assert [p["kwh"] for p in history["trans_civil"]] == ["1"]
        for endpoint, view, fields, key in (
            ("finance", "history", {}, "days"), ("ui", "timeline", {"resolution": "day"}, "bars"),
        ):
            result = (await test_ha.command(session, url, admin,
                                            {"type": "eleconomy/"+endpoint, "view": view, **fields, **query}))["result"]
            assert [r["kwh"] for r in result[key]] == [None, None]
            assert result["summary"]["kwh"] == "1" and result["summary"]["energy"] == "0.20"
            assert [p["kwh"] for p in result["summary"]["trans_civil"]] == ["1"]
            assert result["summary"]["total"] == "0.20" and result["summary"]["status"] == "partial"


async def test_equipment_period_and_tariff_residual_over_native_ws(setup_ha, monkeypatch):
    month = date(2026, 2, 1)
    closed, today = month+timedelta(days=12), month+timedelta(days=14)
    tomorrow = today+timedelta(days=1)
    hass, url = await setup_ha(zone="Europe/Paris")
    total, heater = "sensor.synthetic_total", "sensor.synthetic_heater"
    for entity in (total, heater):
        hass.states.async_set(entity, "100", test_ha.ENERGY)
    sources = {"energy": total, "equipment": [heater], "regime": "hphc"}
    entry = await _install(hass, sources, prices={
        "supplier": "Synthétique", "effective": str(month), "eur_hp": ".30", "eur_hc": ".20",
        "hc": [{"start": "22:00", "end": "06:00"}], "confirm_ttc": True,
    })
    opts, ident = await test_ha.finance_options(hass, entry, sources)
    assert (await opts.async_configure(ident, {"confirm_graph": True, "equipment_graph": {
        "disjoint": True, "devices": [{"entity": heater}],
    }}))["type"] == "create_entry"
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    store = runtime.store
    a, b = bounds(closed, store.zone)
    midnight = bounds(today, store.zone)[0]
    monkeypatch.setattr(type(runtime), "now", staticmethod(lambda: midnight+12*HOUR))
    main, grid = store.series(runtime.epochs["energy"])
    asset, device = store.series(runtime.epochs[runtime.sources[heater].role])
    changes = (
        Change(main, closed, grid, (cell(a, a+7*HOUR, 0), cell(a+7*HOUR, a+8*HOUR, 1), cell(a+8*HOUR, b, 0))),
        Change(asset, closed, device, (cell(a, a+4*HOUR, ".5"), cell(a+4*HOUR, b, 0))),
        Change(asset, today-timedelta(days=1), device,
               (cell(midnight-HOUR//12, midnight+HOUR//12, 1, index=True),), bridge=True),
    )
    await hass.async_add_executor_job(lambda: store.apply(changes, store.ticket(changes)))
    admin = await test_ha.token(hass, "Synthetic equipment administrator", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        async def read(view, **fields):
            message = {"type": "eleconomy/ui", "entry_id": entry.entry_id, "view": view, **fields}
            response = await test_ha.command(session, url, admin, message)
            assert response["success"], response
            return response["result"]

        listing = await read("equipment", start=str(month), end=str(tomorrow))
        assert listing["unidentified"][str(closed)]["status"] == "inconsistent_tariff"
        detail = await read("device", asset=asset)
        for row in (listing["devices"][asset], detail["month"]):
            assert (row["kwh"], row["energy"], row["total"], row["status"]) == ("1.5", "0.30", "0.30", "partial")
            assert row["subscription"] is None


async def test_exact_crossing_completes_history_calendar_and_closed_cycle(setup_ha):
    hass, url = await setup_ha()
    meter = "sensor.synthetic_complete_period"
    hass.states.async_set(meter, "100", test_ha.ENERGY)
    first, end, boundary = date(2026, 2, 1), date(2026, 3, 1), date(2026, 2, 11)
    entry = await _install(hass, {"energy": meter}, prices={
        "supplier": "Synthétique", "effective": str(first), "eur_base": ".20", "confirm_ttc": True,
        "monthly_subscription": "28",
    })
    runtime = entry.runtime_data
    settings = dict(entry.options or entry.data)
    settings.pop("finance_plan_form", None)
    settings["finance_plan"] = {"start": str(first), "end": str(end)}
    assert hass.config_entries.async_update_entry(entry, options=settings)
    store = runtime.store
    scope, series = store.series(runtime.epochs["energy"])
    midnight = bounds(boundary, store.zone)[0]
    bridge_start, bridge_end = midnight-HOUR//12, midnight+HOUR//12
    changes = [Change(scope, boundary-timedelta(days=1), series, (cell(bridge_start, bridge_end, 1, index=True),),
                      bridge=True)]
    for offset in range((end-first).days):
        on = first+timedelta(days=offset)
        a, b = bounds(on, store.zone)
        if on == boundary:
            a, qty = bridge_end, Decimal(".5")
        elif on == boundary-timedelta(days=1):
            b, qty = bridge_start, Decimal(".5")
        else:
            qty = Decimal(1)
        changes.append(Change(scope, on, series, (cell(a, b, qty),)))
    await hass.async_add_executor_job(lambda: store.apply(changes, store.ticket(changes)))
    admin = await test_ha.token(hass, "Synthetic closed cycle administrator", GROUP_ID_ADMIN)
    ws = {"entry_id": entry.entry_id}
    span = {"start": str(first), "end": str(end), **ws}
    async with ClientSession() as session:
        async def read(payload):
            result = await test_ha.command(session, url, admin, payload)
            assert result["success"], result
            return result["result"]

        history = await read({"type": "eleconomy/finance", "view": "history", **span})
        calendar = await read({"type": "eleconomy/ui", "view": "calendar", "day": str(first), **ws})
        timeline = await read({"type": "eleconomy/ui", "view": "timeline", "resolution": "month", **span})
        cycle = (await read({"type": "eleconomy/finance", "view": "overview", **ws}))["billing"]
        for result in (history["summary"], calendar["summary"], timeline["summary"], timeline["bars"][0], cycle["actual"]):
            assert Decimal(result["kwh"]) == 28 and result["energy"] == "5.60"
            assert result["subscription"] == "28.00" and result["total"] == "33.60"
            assert result["status"] == "complete" and result["period_support_complete"]
            assert result["complete_days"] == 26 and len(result["trans_civil"]) == 1
            assert result["energy_complete_days"] == 26
        assert cycle["future_days"] == 0 and cycle["total"] == "33.60"
        for rows in (history["days"], calendar["days"]):
            crossed = [r for r in rows if (r.get("day") or r["label"]) in
                       (str(boundary-timedelta(days=1)), str(boundary))]
            assert len(crossed) == 2
            assert all(Decimal(r["kwh"]) == Decimal(".5") and r["total"] == "1.10" and r["status"] == "partial"
                       for r in crossed)


@pytest.mark.parametrize("route", ("single", "batch", "automatic"))
@pytest.mark.parametrize("revocation", ("registry", "review"))
async def test_recorder_invalidates_proof_between_executor_and_commit(setup_ha, monkeypatch, route, revocation):
    from homeassistant.components.recorder import get_instance

    from custom_components.eleconomy.engine.model import CounterBoundary, CounterWindow, Reading
    from custom_components.eleconomy.recorder_port import RecorderWindow

    hass, _ = await setup_ha(recorder=True)
    today = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    first = today - timedelta(days=130 if route == "batch" else 1)
    registry = er.async_get(hass)
    meter = registry.async_get_or_create("sensor", "fixture", "identity-gate")
    for field in ("created_at", "modified_at"):
        object.__setattr__(meter, field, first-timedelta(days=1))
    hass.states.async_set(meter.entity_id, "500", test_ha.ENERGY)

    async def idle(self):
        pass

    monkeypatch.setattr(runtime_module.Runtime, "_import_current", idle)
    entry = await test_ha.complete(hass, await test_ha.init(hass), {"energy": meter.entity_id},
                                   advanced={"history_days": 0})
    runtime = entry.runtime_data
    store = runtime.store
    entered, once, release = asyncio.Event(), Event(), Event()
    original = store._tx

    def gate():
        if not once.is_set():
            once.set()
            hass.loop.call_soon_threadsafe(entered.set)
            assert release.wait(5)

    @contextmanager
    def transaction(write=False, *, before_commit=None, commit_guard=None):
        if commit_guard is not None and commit_guard.args[0]:
            before_commit = gate
        with original(write, before_commit=before_commit, commit_guard=commit_guard) as db:
            yield db

    def recover(ha, source, policy, day, zone, raw, fence, *args, **kwargs):
        if day != first.date():
            return {}
        a = bounds(day, zone)[0]
        if revocation == "review":
            result = RecorderWindow(recorder=[Span(a, a+HOUR, Decimal(1))])
            result.physical_cut = CounterWindow(None, CounterBoundary(day, Reading(a+HOUR, Decimal(501))))
            return result
        return {"statistics": [Span(a, a+HOUR, Decimal(1), "recorder_unverified")]}

    monkeypatch.setattr(store, "_tx", transaction)
    monkeypatch.setattr(nucleus_recorder, "fetch", recover)
    monkeypatch.setattr(runtime_module, "fetch", recover)
    if route == "automatic":
        source = runtime.sources[meter.entity_id]
        task = asyncio.create_task(runtime._recover_window(
            get_instance(hass), source, first.date(), store.zone, False, False))
    else:
        request = {"id": "identity-gate", "first": str(first.date()), "end": str(today.date()), "range": "custom",
                   "correct": route == "single"}
        runtime.initial_history = request
        task = asyncio.create_task(nucleus_recorder.replay(runtime, request))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        if revocation == "review":
            store.barrier.contest("grid", "overflow")
            assert meter.entity_id not in runtime.invalid
        else:
            registry.async_remove(meter.entity_id)
            async with asyncio.timeout(3):
                while meter.entity_id not in runtime.invalid:
                    await asyncio.sleep(.005)
    finally:
        release.set()
    if route == "automatic":
        with pytest.raises(Stale):
            await asyncio.wait_for(task, 5)
    else:
        await asyncio.wait_for(task, 5)
        status = await hass.async_add_executor_job(Imports(store).status, request["id"])
        assert status["cursor"] == int(route == "batch")  # today's empty unit is the only prior commit
        assert status["published"] == 0 and status["status"] == "interrupted"
    with store.transaction(write=False) as db:
        assert db.execute("SELECT 1 FROM days WHERE scope='grid' AND day=?", (str(first.date()),)).fetchone() is None
    assert await hass.async_add_executor_job(store.recorder_boundary, runtime.epochs["energy"]) is None
    if revocation == "review":
        with pytest.raises(Stale):
            await hass.async_add_executor_job(store.read, "grid", first.date())
    else:
        row = await hass.async_add_executor_job(store.day, first.date(), "grid")
        assert row is None or row == {"pending": True, "total": None, "local": []}


async def test_new_statistic_series_revokes_an_earlier_window_in_the_uncommitted_batch(setup_ha, monkeypatch):
    from homeassistant.components.recorder import get_instance

    from custom_components.eleconomy.recorder_port import RecorderWindow, SeriesChanged

    hass, _ = await setup_ha(recorder=True)
    instance = get_instance(hass)
    monkeypatch.setattr(instance, "auto_purge", True)
    today = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    first = today - timedelta(days=130)
    meter = er.async_get(hass).async_get_or_create("sensor", "fixture", "revoked-statistical-batch")
    for field in ("created_at", "modified_at"):
        object.__setattr__(meter, field, first-timedelta(days=1))
    hass.states.async_set(meter.entity_id, "500", test_ha.ENERGY)

    async def idle(self):
        pass

    monkeypatch.setattr(runtime_module.Runtime, "_import_current", idle)
    entry = await _install(hass, {"energy": meter.entity_id})
    runtime = entry.runtime_data
    signature = [1, "kWh"]
    monkeypatch.setattr(nucleus_recorder, "_series", lambda *_: {
        meter.entity_id: ("eligible", signature, runtime.now()),
    })
    reads = []

    def recover(ha, source, policy, day, zone, raw, fence, **kwargs):
        if day == first.date():
            reads.append(day)
            assert not raw and kwargs["expected_series"] == signature
            start = bounds(day, zone)[0]
            result = RecorderWindow(statistics=[Span(start, start+HOUR, Decimal(1), "recorder_unverified")])
            result.signature = signature
            return result
        if day == first.date()+timedelta(days=1):
            reads.append(day)
            raise SeriesChanged
        return {}

    monkeypatch.setattr(nucleus_recorder, "fetch", recover)
    request = {"id": "revoked-batch", "first": str(first.date()), "end": str(today.date()), "range": "custom"}
    runtime.initial_history = request
    await asyncio.wait_for(nucleus_recorder.replay(runtime, request), 10)
    assert reads == [first.date(), first.date()+timedelta(days=1)]
    assert meter.entity_id not in runtime.invalid
    assert runtime.recorder_history[str(runtime.epochs["energy"])]["series_changed"]
    status = await hass.async_add_executor_job(Imports(runtime.store).status, request["id"])
    assert (status["cursor"], status["published"], status["status"]) == (1, 0, "interrupted")
    assert (await hass.async_add_executor_job(runtime.store.read, "grid", first.date())).view.kwh is None


async def test_nucleus_native_publication_reconnect_and_cut(setup_ha, monkeypatch):
    captures = os.environ.get("ELECONOMY_N3_CAPTURES")
    hass, url = await setup_ha(recorder=True, browser=bool(captures))
    today = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    day = today-timedelta(days=1)
    meter = er.async_get(hass).async_get_or_create("sensor", "fixture", "n3-meter")
    for field in ("created_at", "modified_at"):
        object.__setattr__(meter, field, day-timedelta(days=2))
    hass.states.async_set(meter.entity_id, "500", test_ha.ENERGY)
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None, "source": "recorder",
        "statistic_id": meter.entity_id, "unit_of_measurement": "kWh", "unit_class": "energy",
    }, [{"start": day + timedelta(hours=i), "sum": i+1, "state": i+100} for i in range(-1, 24)])
    await _flush_recorder(hass)
    begin, release = asyncio.Event(), Event()
    fetch = nucleus_recorder.fetch

    def gate(ha, source, policy, on, zone, raw, fence, **kwargs):
        if on == day.date():
            ha.loop.call_soon_threadsafe(begin.set)
            assert release.wait(25)
        return fetch(ha, source, policy, on, zone, raw, fence, **kwargs)

    monkeypatch.setattr(nucleus_recorder, "fetch", gate)
    entry = await _install(hass, {"energy": meter.entity_id}, history={
        "history_range": "custom", "history_start": str(day.date()),
    }, prices={"supplier": "Synthétique", "effective": str(day.date()), "eur_base": ".20",
               "monthly_subscription": "0", "confirm_ttc": True})
    runtime = entry.runtime_data
    reader = await browser_tokens(hass, url, "Synthetic N3 administrator", GROUP_ID_ADMIN)
    admin = reader["access_token"]
    viewer = await test_ha.token(hass, "Synthetic N3 viewer", GROUP_ID_READ_ONLY)
    ws = {"entry_id": entry.entry_id}
    hist = {"type": "eleconomy/finance", "view": "history", "start": str(day.date()),
            "end": str(today.date()), **ws}
    process = None
    try:
        await asyncio.wait_for(begin.wait(), 10)
        async with ClientSession() as session:
            ctx = await test_ha.command(session, url, admin, {"type": "eleconomy/ui", "view": "context", **ws})
            state = ctx["result"]["imports"][0]
            assert state["percent"] < 100 and state["status"] == "active"
            assert not (await test_ha.command(session, url, viewer, hist))["success"]
            hass.states.async_set(meter.entity_id, "500", test_ha.ENERGY)
            await asyncio.sleep(.04)
            hass.states.async_set(meter.entity_id, "500.0001", test_ha.ENERGY)
            await test_ha.fresh(runtime, Decimal(".0001"))
            if captures:
                await test_ha.command(session, url, admin, {"type": "http/config/promote"})
                process = await asyncio.create_subprocess_exec(
                    "node", str(ROOT / "frontend/tools/qualify-n3.mjs"),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
                process.stdin.write((json.dumps({"url": url, "tokens": reader, "captures": captures})+"\n").encode())
                await process.stdin.drain()
                async with asyncio.timeout(22):
                    line = await process.stdout.readline()
                    assert line == b"IMPORTING\n", line + await process.stdout.read()
            release.set()
            await asyncio.wait_for(asyncio.shield(runtime.history_task), 15)
            reply = await test_ha.command(session, url, admin, hist)
            assert reply["success"], reply
            row, = reply["result"]["days"]
            assert row["kwh"] is None and row["energy"] is None and row["statistical_coverage_us"] == 0
            estimate = reply["result"]["statistical_reference"]
            dated, = estimate["days"]
            assert (estimate["nature"], estimate["coverage"], dated["day"]) == ("estimated", "complete", str(day.date()))
            assert dated["kwh"] == "24" and dated["estimated_energy"] == "4.80"
            assert dated["justified_energy"] is None and dated["statistical_coverage_us"] == 86_400_000_000
            assert runtime.history_status["percent"] == 100
            assert runtime.history_status["days_with_cost"] >= 1
            with runtime.store.transaction(write=False) as db:
                names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert {"days", "packets", "jobs", "state", "detail"} <= names
            assert not names & {"profiles", "daily", "work", "finance_evidence"}
            native = {"type": "eleconomy/maintenance", **ws}
            export = {"type": "eleconomy/ui", "view": "csv", "language": "en",
                      "start": str(day.date()), "end": str(today.date()), **ws}
            assert not (await test_ha.command(session, url, viewer, export))["success"]
            assert "4.80" not in (await test_ha.command(session, url, admin, export))["result"]["csv"]
            if process:
                async with asyncio.timeout(18):
                    line = await process.stdout.readline()
                    assert line == b"AVAILABLE\n", line + await process.stdout.read()
            waiting, resume = asyncio.Event(), Event()
            history = runtime.finance.history

            def slow(*args, **kwargs):
                result = history(*args, **kwargs)
                hass.loop.call_soon_threadsafe(waiting.set)
                assert resume.wait(8)
                return result

            with monkeypatch.context() as patch:
                patch.setattr(runtime.finance, "history", slow)
                old = asyncio.create_task(test_ha.command(session, url, admin, hist))
                try:
                    await asyncio.wait_for(waiting.wait(), 5)
                    async with session.ws_connect(f"{url}/api/websocket") as socket:
                        await auth(socket, admin)
                        await socket.send_json({"id": 1, **native, "action": "prepare", "operation": "erase_now"})
                        confirmation = (await socket.receive_json())["result"]["confirmation"]
                        await socket.send_json({"id": 2, **native, "action": "erase_now", "confirmation": confirmation})
                        assert (await socket.receive_json())["success"]
                finally:
                    resume.set()
                assert (await asyncio.wait_for(old, 5))["error"]["code"] == "not_found"
            new = await test_ha.command(session, url, admin, hist)
            assert new["result"]["days"][0]["kwh"] is None
            assert new["result"]["statistical_reference"] is None
            if process:
                output, _ = await asyncio.wait_for(process.communicate(), 18)
                assert process.returncode == 0, output.decode()
        # A cold Core still has the same native Recorder data. It must not
        # reopen the retired request or restore a pre-cut balance.
        cold, cold_url = await setup_ha(recorder=True, restart_from=hass)
        restarted = cold.config_entries.async_get_entry(entry.entry_id).runtime_data
        assert restarted.history_reset["era"] == runtime.history_reset["era"] == 1
        assert restarted.configured_history_request is None
        cold_admin = await test_ha.token(cold, "Synthetic N3 cold administrator", GROUP_ID_ADMIN)
        async with ClientSession() as session:
            async with asyncio.timeout(5):
                while True:
                    response = await test_ha.command(session, cold_url, cold_admin, hist)
                    if response["success"]:
                        break
                    assert response["error"]["code"] == "eleconomy_changed" and "result" not in response, response
                    await asyncio.sleep(.02)
            assert response["result"]["days"][0]["kwh"] is None
            assert response["result"]["statistical_reference"] is None
    finally:
        release.set()
        if process and process.returncode is None:
            process.kill()
            await process.wait()
