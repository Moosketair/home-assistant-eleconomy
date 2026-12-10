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


async def test_beta5_exact_package_upgrade(setup_ha):
    phase = os.environ.get("ELECONOMY_BETA5_UPGRADE_PHASE")
    if not phase:
        pytest.skip("Two isolated Core processes with the exact public package and then the candidate")
    lab = Path(os.environ["ELECONOMY_BETA5_UPGRADE_LAB"])
    from tests.test_beta4_ha import _fixture_cards

    hass, url = await setup_ha(recorder=True, browser=True, fixture_dir=lab / "ha", zone="Europe/Paris")
    marker = lab / "expected.json"
    cards = [{"type": "custom:eleconomy-card", "preset": "history", "title": "Historique synthétique",
              "compact": True, "padding": 10, "gap": 6, "third_party_extension": {"marker": "retained"}}]
    if phase == "before":
        from homeassistant.loader import async_get_integration
        from tests.test_ha import finance_options

        assert str((await async_get_integration(hass, "eleconomy")).version) == "0.1.0-beta.4"
        reg = er.async_get(hass)
        meter = reg.async_get_or_create("sensor", "fixture", "upgrade-meter").entity_id
        device = reg.async_get_or_create("sensor", "fixture", "upgrade-device").entity_id
        hass.states.async_set(meter, "300", ENERGY)
        hass.states.async_set(device, "10", ENERGY)
        settings = {"energy": meter, "equipment": [device]}
        entry = await complete(hass, await init(hass), settings, advanced={"history_days": 0})
        opts, ident = await finance_options(hass, entry, settings)
        now = entry.runtime_data.now()
        zone = entry.runtime_data.store.zone
        day = day_at(now, zone) - timedelta(days=1)
        assert (await opts.async_configure(ident, {
            "supplier": "Fixture", "effective": str(day), "monthly_subscription": "23.39",
            "confirm_ttc": True, "eur_base": "0.17568",
        }))["type"] == "create_entry"
        await hass.async_block_till_done()
        opts, ident = await finance_options(hass, entry, settings)
        assert (await opts.async_configure(ident, {
            "budget": "123", "confirm_graph": True, "equipment_graph": {"disjoint": True, "devices": [
                {"entity": device, "room": "Atelier de test", "category": "Équipement synthétique"},
            ]},
        }))["type"] == "create_entry"
        await hass.async_block_till_done()
        opts = hass.config_entries.options
        ident = (await opts.async_init(entry.entry_id))["flow_id"]
        await opts.async_configure(ident, {"next_step_id": "payments_only"})
        assert (await opts.async_configure(ident, {
            "billing_start": "2026-03-01", "billing_last_day": "2027-02-28",
            "schedule": {"first": "2026-03-05", "day": 5, "count": 11, "amount": "150"},
            "payments": [{"date": "2026-04-05", "status": "skipped"}],
            "confirm_billing_link": True,
        }))["type"] == "create_entry"
        await _fixture_cards(hass, url, cards, create=True)
        runtime = entry.runtime_data
        epoch = runtime.epochs["energy"]
        a, b = bounds(day, zone)
        fixture = partial(runtime.store.import_day, epoch, day, "statistics",
                          [Span(t, t+HOUR, Decimal(1), "recorder_unverified") for t in range(a, b, HOUR)],
                          bootstrap_since=a)
        assert await hass.async_add_executor_job(fixture)
        scope_dev = runtime.sources[device].scope
        assert await hass.async_add_executor_job(partial(
            runtime.store.import_day, runtime.epochs[runtime.sources[device].role], day, "statistics",
            [Span(a, a+HOUR, Decimal(2), "recorder_unverified")], bootstrap_since=a))
        await hass.async_add_executor_job(runtime.store.maintain, now)
        marker.write_text(json.dumps({"id": entry.entry_id, "scope": runtime.scope, "meter": meter, "epoch": epoch,
                                      "day": str(day), "kwh": str((b-a)//HOUR), "options": dict(entry.options),
                                      "data": dict(entry.data), "epochs": runtime.epochs, "device": scope_dev,
                                      "plan": runtime.finance_plan}))
        return
    expected = json.loads(marker.read_text())
    entry = hass.config_entries.async_get_entry(expected["id"])
    runtime = entry.runtime_data
    assert runtime.epochs["energy"] == expected["epoch"]
    assert dict(entry.options) == expected["options"]
    assert dict(entry.data) == expected["data"] and runtime.epochs == expected["epochs"]
    assert runtime.finance_plan == expected["plan"] and runtime.finance_plan["billing_binding"]
    assert any(p["status"] == "skipped" for p in runtime.finance_plan["payments"])
    equipment = await hass.async_add_executor_job(runtime.store.day, date.fromisoformat(expected["day"]), expected["device"])
    assert Decimal(equipment["total"]["value"]) == 2
    await _fixture_cards(hass, url, cards)
    day = date.fromisoformat(expected["day"])
    await hass.async_add_executor_job(runtime.store.maintain, runtime.now())
    row = (await hass.async_add_executor_job(runtime.finance.history, expected["scope"], day,
                                            day+timedelta(days=1)))["days"][0]
    assert row["kwh"] == Decimal(expected["kwh"]) and row["origin"] == "statistics"
    assert row["energy"] is not None
    assert runtime.store.diagnostic_integrity()["schema"] == 10
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.runtime_data.epochs["energy"] == expected["epoch"]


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
        assert row["total"] is None and row["unpriced_kwh"] == Decimal(".279")
        # Unlike N1's 06:00 tariff boundary, 06:30 falls inside an
        # indivisible statistical hour; that hour is known but not priced.
        with store.transaction(write=False) as db:
            row = runtime.finance.day_row(db, store._catalog(db), runtime.scope, today, open_at=fixture_now)
        assert row["kwh"] == Fraction("19.49") and row["unpriced_kwh"] == Fraction("1.446")
        assert row["justified_energy"] == Fraction("2.824213968") and row["total"] is None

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
