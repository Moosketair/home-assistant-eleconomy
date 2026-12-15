"""Local beta.5 qualification on disposable Core instances."""

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
import json
import os
from pathlib import Path
from functools import partial

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_READ_ONLY
from homeassistant.helpers import entity_registry as er

from custom_components.eleconomy.engine.model import HOUR, Reading, Span, bounds, day_at, stamp
from tests.test_ha import ENERGY, POWER, command, complete, init, prepare_initial, setup_ha, token
from tests.test_ui import browser_tokens

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]
ROOT = Path(__file__).resolve().parents[1]


async def auth(socket, access):
    assert (await socket.receive_json())["type"] == "auth_required"
    await socket.send_json({"type": "auth", "access_token": access})
    assert (await socket.receive_json())["type"] == "auth_ok"


async def test_beta5_maintenance_permissions_cutoff_and_factory_reset(setup_ha):
    hass, url = await setup_ha(recorder=True)
    meter = er.async_get(hass).async_get_or_create("sensor", "fixture", "reset-meter").entity_id
    hass.states.async_set(meter, "42", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": meter}, advanced={"history_days": 0})
    runtime = entry.runtime_data
    store = runtime.store
    options = dict(entry.options or entry.data)
    today = day_at(runtime.now(), store.zone)
    epoch = runtime.epochs["energy"]
    a, _ = bounds(today, store.zone)
    now = runtime.now()
    if now-a > 2_000_000:
        await hass.async_add_executor_job(store.ingest, [(epoch, Reading(now+1, Decimal(42)))])
    admin = await token(hass, "Maintenance admin", GROUP_ID_ADMIN)
    viewer = await token(hass, "Maintenance viewer", GROUP_ID_READ_ONLY)
    ws_type = {"type": "eleconomy/maintenance", "entry_id": entry.entry_id}
    async with ClientSession() as session:
        assert not (await command(session, url, viewer, {**ws_type, "action": "verify"}))["success"]
        async with session.ws_connect(f"{url}/api/websocket") as socket:
            await auth(socket, admin)
            serial = 0

            async def send(action, **fields):
                nonlocal serial
                serial += 1
                await socket.send_json({"id": serial, **ws_type, "action": action, **fields})
                async with asyncio.timeout(12):
                    return await socket.receive_json()

            assert (await send("verify"))["result"]["quick_check"] == "ok"
            assert (await send("recalculate", range="today"))["success"]
            prepared = (await send("prepare", operation="erase_now"))["result"]["confirmation"]
            assert store.reset_state() == {}
            assert not (await send("factory", confirmation=prepared))["success"]
            assert (await send("erase_now", confirmation=prepared))["success"]
            assert not (await send("erase_now", confirmation=prepared))["success"]
            assert store.reset_state()["operation"] == "erase_now"
            assert dict(entry.options or entry.data) == options
            assert hass.states.get(meter).state == "42"
            assert await hass.config_entries.async_reload(entry.entry_id)
            assert entry.runtime_data.history_reset == store.reset_state()
            prepared = (await send("prepare", operation="factory"))["result"]["confirmation"]
            result = await send("factory", confirmation=prepared)
            assert result["success"] and result["result"]["status"] == "complete", result
            assert hass.config_entries.async_get_entry(entry.entry_id) is None
            assert hass.states.get(meter).state == "42"
            assert store.reset_state()["operation"] == "factory"
            with store.transaction(write=False) as db:
                for table in ("days", "packets", "detail", "jobs", "contracts"):
                    assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
                assert store._get(db, "sources") is None


async def test_beta5_cut_rejects_repair_submission_that_started_before_reset(setup_ha, monkeypatch):
    from custom_components.eleconomy import config_flow

    hass, url = await setup_ha(recorder=True)
    meter = er.async_get(hass).async_get_or_create("sensor", "fixture", "repair-race").entity_id
    hass.states.async_set(meter, "42", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": meter})
    opts = hass.config_entries.options
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    assert (await opts.async_configure(ident, {"next_step_id":"history_only"}))["step_id"] == "history_only"
    captured, resume = asyncio.Event(), asyncio.Event()
    original = config_flow.repair_bindings
    admin = await token(hass, "Synthetic repair administrator", GROUP_ID_ADMIN)

    async def pause(*args, **kwargs):
        captured.set()
        await resume.wait()
        return await original(*args, **kwargs)

    with monkeypatch.context() as switching:
        switching.setattr(config_flow, "repair_bindings", pause)
        task = asyncio.create_task(opts.async_configure(ident, {"history_range":"all"}))
        await asyncio.wait_for(captured.wait(),5)
        try:
            async with ClientSession() as session, session.ws_connect(f"{url}/api/websocket") as socket:
                await auth(socket, admin)
                maintenance = {"type": "eleconomy/maintenance", "entry_id": entry.entry_id}
                await socket.send_json({"id": 1, **maintenance, "action": "prepare", "operation": "erase_now"})
                confirmation = (await socket.receive_json())["result"]["confirmation"]
                await socket.send_json({"id": 2, **maintenance, "action": "erase_now", "confirmation": confirmation})
                assert (await socket.receive_json())["success"]
        finally:
            resume.set()
        assert (await task)["reason"] == "configuration_changed"
    assert entry.runtime_data.configured_history_request is None
    fresh_id = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(fresh_id, {"next_step_id":"history_only"})
    assert (await opts.async_configure(fresh_id, {"history_range":"all"}))["type"] == "create_entry"


async def test_repair_rechecks_selected_registry_identity_before_replacing_active_job(setup_ha, monkeypatch):
    from custom_components.eleconomy.nucleus.imports import Imports

    hass, _ = await setup_ha(recorder=True, history=True)
    registry = er.async_get(hass)
    main, device = [registry.async_get_or_create("sensor", "fixture", label).entity_id
                    for label in ("continuing-meter", "invalidated-meter")]
    for entity in (main, device):
        hass.states.async_set(entity, "42", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": main, "equipment": [device]})
    options = hass.config_entries.options

    async def open_repair():
        ident = (await options.async_init(entry.entry_id))["flow_id"]
        form = await options.async_configure(ident, {"next_step_id": "history_only"})
        assert form["step_id"] == "history_only"
        return ident

    started, resume = asyncio.Event(), asyncio.Event()
    runtime_class = type(entry.runtime_data)
    commit = runtime_class.commit_history

    async def hold_initial_job(runtime, operation, *args):
        result = await commit(runtime, operation, *args)
        if not started.is_set() and getattr(getattr(operation, "func", operation), "__name__", "") == "plan":
            started.set()
            await asyncio.wait_for(resume.wait(), 10)
        return result

    monkeypatch.setattr(runtime_class, "commit_history", hold_initial_job)
    initial = await options.async_configure(await open_repair(), {"history_range": "all", "history_sources": [main]})
    assert initial["type"] == "create_entry"
    await asyncio.wait_for(started.wait(), 5)
    try:
        runtime = entry.runtime_data
        previous = dict(entry.options)
        job = previous["history_request"]["id"]
        jobs = Imports(runtime.store)
        original = await hass.async_add_executor_job(jobs.status, job)
        assert original["status"] == "active"
        ident = await open_repair()
        queued = asyncio.Event()

        class ObservedLock(asyncio.Lock):
            async def __aenter__(self):
                if self.locked():
                    queued.set()
                return await super().__aenter__()

        lock = runtime.recorder_replay_lock = ObservedLock()
        replacement = day_at(runtime.now(), runtime.store.zone) - timedelta(days=5)
        async with lock:
            task = asyncio.create_task(options.async_configure(ident, {
                "history_range": "all", "history_sources": [device], "history_identity": "replaced",
                "history_identity_start": str(replacement),
            }))
            await asyncio.wait_for(queued.wait(), 5)
            registry.async_remove(device)
            await asyncio.sleep(0)
        result = await task
        assert result["type"] == "abort" and result["reason"] == "configuration_changed"
        assert dict(entry.options) == previous
        status = await hass.async_add_executor_job(jobs.status, job)
        assert status["status"] == "active" and status["cursor"] == original["cursor"]
    finally:
        resume.set()
    await asyncio.wait_for(runtime.history_task, 8)
    assert (await hass.async_add_executor_job(jobs.status, job))["status"] == "success"


async def test_beta5_factory_tombstone_resumes_native_removal_after_cold_start(setup_ha):
    from custom_components.eleconomy.gateway_secrets import load_gateway, store_gateway

    hass, _ = await setup_ha()
    meter = er.async_get(hass).async_get_or_create("sensor", "fixture", "factory-crash").entity_id
    hass.states.async_set(meter, "42", ENERGY)
    entry = await complete(hass, await init(hass), {"energy":meter})
    reference = "1" * 32
    await store_gateway(hass,reference,"00000000000001","synthetic-not-a-real-credential")
    hass.config_entries.async_update_entry(entry, options={**(entry.options or entry.data),"retired_gateway":reference})
    runtime = entry.runtime_data
    assert await runtime.stop()
    # Durable boundary of a crash before either the credentials or entry were removed.
    await hass.async_add_executor_job(runtime.store.erase_energy,runtime.now(),"factory")
    cold, _ = await setup_ha(restart_from=hass)
    async with asyncio.timeout(8):
        while cold.config_entries.async_get_entry(entry.entry_id):
            await asyncio.sleep(.025)
    assert await load_gateway(cold,reference) is None
    assert runtime.store.reset_state()["operation"] == "factory"


async def test_beta5_publish_live_notifications_and_browser(setup_ha):
    captures = os.environ.get("ELECONOMY_BETA5_CAPTURES")
    hass, url = await setup_ha(recorder=True, browser=bool(captures), zone="Europe/Paris")
    registry = er.async_get(hass)
    meter = registry.async_get_or_create("sensor", "fixture", "local-meter").entity_id
    power = registry.async_get_or_create("sensor", "fixture", "active-power").entity_id
    hass.states.async_set(meter, "120", ENERGY)
    hass.states.async_set(power, "120", POWER)
    setup = await prepare_initial(hass, await init(hass), {"energy": meter, "power": power}, prices={
        "effective": "2024-01-01", "supplier": "Fixture", "confirm_ttc": True, "eur_base": "0.20",
    })
    entry = (await hass.config_entries.flow.async_configure(setup["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    admin = await browser_tokens(hass, url, "Synthetic live admin", GROUP_ID_ADMIN)
    viewer = await token(hass, "Synthetic live viewer", GROUP_ID_READ_ONLY)
    msg = {"type": "eleconomy/subscribe"}
    async with ClientSession() as session:
        assert not (await command(session, url, viewer, msg))["success"]
        async with session.ws_connect(f"{url}/api/websocket") as socket:
            await auth(socket, admin["access_token"])
            await socket.send_json({"id": 1, **msg})
            assert (await socket.receive_json())["success"]
            for watts in range(121, 145):
                hass.states.async_set(power, str(watts), POWER)
            async with asyncio.timeout(3):
                while True:
                    update = await socket.receive_json()
                    if update.get("event", {}).get("kind") == "live":
                        break
            assert set(update["event"]) == {"entry_id", "kind"}
            live = (await command(session, url, admin["access_token"], {
                "type": "eleconomy/ui", "view": "live",
            }))["result"]
            assert Decimal(live["power"]["value"]) == 144
            for step, change in (
                ("budget_only", {"budget":"60"}), ("payments_only", {"schedule_settings":{"monthly":"150"}}),
            ):
                options = hass.config_entries.options
                ident = (await options.async_init(entry.entry_id))["flow_id"]
                await options.async_configure(ident, {"next_step_id":step})
                assert (await options.async_configure(ident, change))["type"] == "create_entry"
                async with asyncio.timeout(3):
                    while True:
                        update = await socket.receive_json()
                        if update.get("event", {}).get("kind") == "plan":
                            break
                assert update["event"]["entry_id"] == entry.entry_id
        if not captures:
            return
        promotion = await command(session, url, admin["access_token"], {"type": "http/config/promote"})
        assert promotion["success"] or promotion.get("error", {}).get("message") == "No pending HTTP config to promote"
    process = await asyncio.create_subprocess_exec(
        "node", str(ROOT / "frontend/tools/qualify-beta5.mjs"), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    try:
        process.stdin.write((json.dumps({"url": url, "tokens": admin, "captures": captures})+"\n").encode())
        await process.stdin.drain()
        async with asyncio.timeout(20):
            line = await process.stdout.readline()
            assert line == b"READY\n", line + await process.stdout.read()
        start = hass.loop.time()
        hass.states.async_set(power, "765", POWER)
        async with asyncio.timeout(7):
            line = await process.stdout.readline()
            assert line == b"UPDATED\n", line + await process.stdout.read()
        print(f"Core to two Chromium pages: {(hass.loop.time()-start)*1000:.0f} ms")
        async with asyncio.timeout(12):
            line = await process.stdout.readline()
            assert line == b"RECONNECTED\n", line + await process.stdout.read()
        hass.states.async_set(power, "642", POWER)
        async with asyncio.timeout(10):
            line = await process.stdout.readline()
            assert line == b"FOLLOWED\n", line + await process.stdout.read()
        rest, _ = await asyncio.wait_for(process.communicate(), 55)
        assert process.returncode == 0, rest.decode()
        print(rest.decode())
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


async def test_beta5_financial_witness_browser(setup_ha, monkeypatch):
    captures = os.environ.get("ELECONOMY_BETA5_FINANCE_CAPTURES")
    if not captures:
        pytest.skip("Optional fixed-date screenshots in real, isolated Chromium")
    from homeassistant.util import dt as dt_util
    from custom_components.eleconomy.runtime import Runtime

    fixture_now = stamp(dt_util.parse_datetime("2026-12-06T15:00:00+01:00"))
    monkeypatch.setattr(Runtime, "now", staticmethod(lambda: fixture_now))
    hass, url = await setup_ha(browser=True, zone="Europe/Paris")
    reg = er.async_get(hass)
    with monkeypatch.context() as registry:
        backdated = dt_util.parse_datetime("2026-02-01T00:00:00+01:00")
        registry.setattr(er, "utcnow", lambda: backdated)
        main, hp, hc, device, power = [reg.async_get_or_create("sensor", "fixture", role).entity_id for role in (
            "compteur", "index_hp", "index_hc", "borne", "puissance",
        )]
    for entity in (main, hp, hc, device):
        hass.states.async_set(entity, "1000", ENERGY)
    hass.states.async_set(power, "120", POWER)
    options = dict(energy=main, power=power, regime="hphc", equipment=[device])
    form = await prepare_initial(hass, await init(hass), options, tariffs={"hp": hp, "hc": hc}, prices={
        "supplier": "Barème synthétique", "effective": "2026-02-07", "monthly_subscription": "23.39",
        "confirm_ttc": True, "eur_hp": "0.17568", "eur_hc": "0.135828",
        "hc": [{"start": "22:30", "end": "06:30"}],
    })
    entry = (await hass.config_entries.flow.async_configure(form["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    opts = hass.config_entries.options
    ident = (await opts.async_init(entry.entry_id))["flow_id"]
    await opts.async_configure(ident, {"next_step_id": "payments_only"})
    assert (await opts.async_configure(ident, {
        "schedule_settings": {
            "schedule": {"first":"2026-03-05", "day":5, "count":11, "amount":"150", "balance_date":"2027-02-05"},
        },
    }))["type"] == "create_entry"
    runtime = entry.runtime_data
    store = runtime.store
    epoch = lambda entity: runtime.epochs[runtime.sources[entity].role]
    yesterday, today = date(2026, 12, 5), date(2026, 12, 6)
    a, b = bounds(yesterday, store.zone)
    estimated = yesterday-timedelta(days=1)
    before_a, _ = bounds(estimated, store.zone)

    def populate():
        def put(entity, label, origin, spans):
            store.import_day(epoch(entity), label, origin, spans, bootstrap_since=before_a)
        with_cells = "recorder_unverified"
        put(power, estimated, "recorder", [Span(before_a, before_a+2*HOUR, Decimal(".24"), "estimated_power")])
        # A true Recorder hour spans 22:30. Native energy remains known but
        # only the compatible tariff registers justify a cost for this day.
        for entity, quantity in ((main,"25.612"),(hp,"14.976"),(hc,"10.357")):
            put(entity, yesterday, "statistics", [
                Span(at, at+HOUR, Decimal(quantity if at==b-2*HOUR else "0"), with_cells)
                for at in range(a,b,HOUR)
            ])
        # A single indivisible index delta, plus a justifiable
        # statistical hour from the following day.
        put(device, yesterday, "recorder", [Span(a,b,Decimal("20.35"))])
        put(device, today, "statistics", [Span(b+HOUR,b+2*HOUR,Decimal(2),with_cells)])
        put(main,today,"statistics",[Span(b+i*HOUR,b+(i+1)*HOUR,Decimal("1.446"),with_cells) for i in range(10)])
        put(main,today,"recorder",[Span(b+10*HOUR,b+10*HOUR+HOUR//3,Decimal("5.03"))])
        store.maintain(fixture_now)
        row, = runtime.finance.history(runtime.scope, yesterday, today)["days"]
        assert row["kwh"] == Decimal("25.612")
        assert row["index_difference_kwh"] == Decimal(".279")
        assert row["justified_energy"] == Fraction("4.037754276")
        assert row["total"] == Fraction("4.037754276") + Fraction("23.39")/31
        assert row["status"] == "partial" and row["unpriced_kwh"] == Decimal(".279")
        # Unlike N1's 06:00 tariff boundary, 06:30 falls inside an
        # indivisible statistical hour; that hour is known but not priced.
        with store.transaction(write=False) as db:
            row = runtime.finance.day_row(db, store._catalog(db), runtime.scope, today, open_at=fixture_now)
        assert row["kwh"] == Fraction("19.49") and row["unpriced_kwh"] == Fraction("1.446")
        assert row["justified_energy"] == Fraction("2.824213968")
        assert row["total"] == Fraction("2.824213968") + Fraction("23.39")/31 and row["status"] == "partial"

    await hass.async_add_executor_job(populate)
    admin = await browser_tokens(hass,url,"Finance synthétique",GROUP_ID_ADMIN)
    async with ClientSession() as session:
        promotion = await command(session, url, admin["access_token"], {"type": "http/config/promote"})
        assert promotion["success"] or promotion.get("error", {}).get("message") == "No pending HTTP config to promote"
    proc = await asyncio.create_subprocess_exec(
        "node", str(ROOT / "frontend/tools/qualify-beta5-finance.mjs"), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    try:
        out,_ = await asyncio.wait_for(proc.communicate(json.dumps({
            "url":url,"tokens":admin,"captures":captures,
        }).encode()),40)
        assert proc.returncode == 0, out.decode()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
