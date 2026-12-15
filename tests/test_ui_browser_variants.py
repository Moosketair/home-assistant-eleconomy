"""Exercise alternate live tariff and missing-data states in the real panel."""

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.util import dt as dt_util

from custom_components.eleconomy.engine.model import Span, bounds, day_at, stamp
from tests.test_ha import ENERGY, POWER, command, complete, finance_options, init, setup_ha
from tests.test_ui import browser_tokens


@pytest.mark.asyncio
@pytest.mark.ha
@pytest.mark.parametrize("case", ["base", "tempo-winter", "tempo-summer", "power-estimate", "partial-prefix"])
async def test_browser_tariff_variants(setup_ha, case, monkeypatch):
    if not (captures := os.environ.get("ELECONOMY_CAPTURE_DIR")):
        pytest.skip("Set ELECONOMY_CAPTURE_DIR for the browser acceptance")
    hass, url = await setup_ha(browser=True)
    estimated = case == "power-estimate"
    prefix = case == "partial-prefix"
    regime = "hphc" if prefix else "tempo" if case.startswith("tempo") else "base"
    now = (datetime(2026, 11, 12, 1, tzinfo=timezone.utc) if prefix else
           datetime(2026, 12 if case=="tempo-winter" else 7, 2, 17, tzinfo=timezone.utc)
           if regime == "tempo" else datetime(2026, 2, 2, 17, tzinfo=timezone.utc)
           if estimated else dt_util.utcnow())
    from custom_components.eleconomy.runtime import Runtime

    monkeypatch.setattr(Runtime, "now", staticmethod(lambda: stamp(now)))
    energy = "sensor.compteur_fixture"
    power = "sensor.puissance_fixture"
    hass.states.async_set(energy, "28", {**ENERGY, "friendly_name": "Compteur synthétique"})
    # Base intentionally has no active power; apparent power is not selected.
    hass.states.async_set(power, "732", POWER if regime == "tempo" or estimated else {
        **POWER,"unit_of_measurement":"VA","device_class":"apparent_power",
    })
    selected = {"regime": regime, **({"energy": energy} if not estimated else {}),
                **({"power": power} if regime == "tempo" or estimated else {})}
    entry = await complete(hass, await init(hass), selected)
    mgr, flow = await finance_options(hass, entry, selected)
    tariff_day = (now.astimezone(ZoneInfo("Europe/Paris"))-timedelta(hours=6)).date()
    result = await mgr.async_configure(flow, {
        "supplier":"Contrat synthétique",
        "effective":str(now.date()-timedelta(days=2)),
        "monthly_subscription":"30" if prefix else "18.60","confirm_ttc":True,
        **({"eur_hp":".30","eur_hc":".10","hc":[{"start":"00:00","end":"00:15"}]}
           if prefix else {"eur_base":".199"} if regime == "base" else {
            "eur_white_hp":".244", "eur_white_hc":".139", "allow_unknown":True,
            "colors":[{"date": str(tariff_day), "color": "white"}],
        }),
    })
    assert result["type"] == "create_entry", result
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    if regime == "tempo" or estimated:
        assert runtime.store.zone.key == ("Europe/Paris" if regime == "tempo" else "UTC")
        hass.states.async_set(power, "732", POWER, timestamp=now.timestamp())
    if prefix:
        # Same two prefixes as test_partial_prefix_does_not_appear_to_save_money.
        def partial_prefixes():
            minute = 60_000_000
            for day, split in ((now.date()-timedelta(days=1), 15), (now.date(), 10)):
                start = bounds(day, runtime.store.zone)[0]
                assert runtime.store.import_day(runtime.epochs["energy"], day, "recorder", [
                    Span(start, start+split*minute, Decimal(1)),
                    Span(start+split*minute, start+30*minute, Decimal(9)),
                ])
        await hass.async_add_executor_job(partial_prefixes)
    elif estimated:
        def estimated_profiles():
            end = runtime.now()
            today = now.date()
            closed = today-timedelta(days=1)
            begin, midnight = bounds(closed,runtime.store.zone)
            epoch = runtime.epochs["power"]
            for day,left,right in ((closed,begin,midnight),(today,midnight,end)):
                assert runtime.store.import_day(epoch,day,"recorder",[
                    Span(left,right,Decimal(8),"estimated_power"),
                ])
        await hass.async_add_executor_job(estimated_profiles)
    elif regime == "base":
        def partial():
            end = runtime.now()
            day = dt_util.utcnow().date()
            start = bounds(day, runtime.store.zone)[0]
            assert end - start > 2
            epoch = runtime.epochs["energy"]
            assert runtime.store.import_day(epoch, day, "recorder", [Span((start + end)//2, end, Decimal("3"))])

        await hass.async_add_executor_job(partial)
    elif regime == "tempo":
        def known_kwh_without_total():
            end = runtime.now()
            today = day_at(end, runtime.store.zone)
            start = bounds(today, runtime.store.zone)[0]
            epoch = runtime.epochs["energy"]
            # One energy delta across unproved Tempo classes: the kWh window
            # is continuous but it cannot be fully priced.
            assert runtime.store.import_day(epoch,today,"recorder",[Span(start,end,Decimal(8))])
        await hass.async_add_executor_job(known_kwh_without_total)
    admin = await browser_tokens(hass,url,"Visuel Synthétique",GROUP_ID_ADMIN)
    access = admin["access_token"]
    async with ClientSession() as session:
        assert (await command(session,url,access,{"type":"http/config/promote"}))["success"]
        assert (await command(session,url,access,{"type":"lovelace/dashboards/create",
            "url_path":"eleconomy-vide","title":"Recette sans équipement","show_in_sidebar":False,
            "require_admin":True}))["success"]
        cards = ([{"type":"custom:eleconomy-card","preset":"history","title":title,"period":"day",
                   "period_offset":offset,"graph":False}
                  for title,offset in (("Aujourd’hui",0),("Hier",1))] if estimated else [
                 {"type":"custom:eleconomy-card","preset":"devices"},
             ])
        if regime == "tempo":
            cards.append({"type":"custom:eleconomy-card","preset":"history","title":"Historique kWh",
                          "period":"day","graph":False,"unit":"kWh"})
        assert (await command(session,url,access,{"type":"lovelace/config/save","url_path":"eleconomy-vide",
            "config":{"views":[{"path":"equipements","title":"Historique estimé" if estimated else "Équipements",
                                "cards":cards}]}}))["success"]
    test = Path(__file__).resolve().parents[1]/"frontend/test/ha-variants.mjs"
    run = await asyncio.create_subprocess_exec("node", str(test), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        data, _ = await asyncio.wait_for(run.communicate(json.dumps({
             "url":url,"admin":admin,"regime":regime,"captures":captures,"case":case,
             "now":now.isoformat() if regime=="tempo" or estimated or prefix else None,
        }).encode()), timeout=20)
    finally:
        if run.returncode is None:
            run.kill()
            await run.wait()
    assert run.returncode == 0, data.decode()


@pytest.mark.asyncio
@pytest.mark.ha
@pytest.mark.parametrize("case", ("season-unknown", "season-confirmed", "season-fall"))
async def test_beta3_season_panel(setup_ha, case, monkeypatch):
    if not (captures := os.environ.get("ELECONOMY_CAPTURE_DIR")):
        pytest.skip("Set ELECONOMY_CAPTURE_DIR for the browser acceptance")
    hass, url = await setup_ha(browser=True, zone="Europe/Paris")
    entity = "sensor.season_fixture"
    hass.states.async_set(entity, "42", ENERGY)
    entry = await complete(hass, await init(hass), {"regime": "hphc", "energy": entity})
    mgr, flow = await finance_options(hass, entry, {"regime": "hphc"})
    fall = case == "season-fall"
    assert (await mgr.async_configure(flow, {
        "supplier": "Contrat synthétique", "effective": "2027-01-01", "eur_hp": "0.29", "eur_hc": "0.15",
        "annual_subscription": "100.01", "confirm_ttc": True,
        "seasons": [
            {"day": "2027-04-01", "hours": [{"start": "22:00:00" if fall else "23:00:00",
                                            "end": "02:30:00" if fall else "03:00:00"}]},
            {"day": "2027-10-31" if fall else "2027-11-01", "hours": [
                {"start": "22:00:00", "end": "02:30:00" if fall else "06:00:00"},
            ]},
        ], **({"season_transition": "07:00:00"} if case != "season-unknown" else {}),
    }))["type"] == "create_entry"
    await hass.async_block_till_done()
    zone = ZoneInfo("Europe/Paris")
    now = datetime(2027, 10, 31, 2, 15, tzinfo=zone, fold=1) if fall else datetime(2027, 4, 1, 4, tzinfo=zone)
    monkeypatch.setattr(entry.runtime_data, "now", lambda: stamp(now))
    admin = await browser_tokens(hass, url, "Contrat synthétique", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        assert (await command(session, url, admin["access_token"], {"type": "http/config/promote"}))["success"]
    test = Path(__file__).resolve().parents[1] / "frontend/test/ha-variants.mjs"
    run = await asyncio.create_subprocess_exec("node", str(test), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(run.communicate(json.dumps({
            "url": url, "admin": admin, "captures": captures, "regime": "hphc",
            "case": case, "now": now.isoformat(),
        }).encode()), 25)
    finally:
        if run.returncode is None:
            run.kill()
            await run.wait()
    assert run.returncode == 0, out.decode()


@pytest.mark.asyncio
@pytest.mark.ha
async def test_beta3_r1_mixed_reliability_panel(setup_ha, monkeypatch):
    from custom_components.eleconomy.nucleus.proofs import Series, cell
    from custom_components.eleconomy.nucleus.store import Change
    from custom_components.eleconomy.remote_port import HATransport
    from tests.test_completion import METER
    from tests.test_ha import prepare_initial

    if not (captures := os.environ.get("ELECONOMY_CAPTURE_DIR")):
        pytest.skip("Set ELECONOMY_CAPTURE_DIR for the browser acceptance")
    from homeassistant.helpers import entity_registry as er

    hass, url = await setup_ha(browser=True, recorder=True, history=True, zone="Europe/Paris")
    entity = er.async_get(hass).async_get_or_create("sensor", "fixture", "reliability_fixture").entity_id
    hass.states.async_set(entity, "42", ENERGY)
    async def offline(*args, **kwargs):
        return 503, None, {}
    monkeypatch.setattr(HATransport, "get_json", offline)
    opts = await prepare_initial(hass, await init(hass), {"mode": "hybrid", "energy": entity})
    entry = (await hass.config_entries.flow.async_configure(opts["flow_id"], {"next": "create"}))["result"]
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    now = datetime(2026, 12, 6, 14, tzinfo=runtime.store.zone)
    monkeypatch.setattr(runtime, "now", lambda: stamp(now))
    first = now.date()-timedelta(days=6)
    def fixtures():
        store = runtime.store
        epoch = runtime.epochs["energy"]
        ledger = runtime.remote.ledger
        ledger.attest_epochs(METER, [epoch])
        scope, direct = store.series(epoch)
        remote = Series("myelectricaldata", 0, "official", meter=direct.meter)
        changes = []
        for i in range(6):
            day = first+timedelta(days=i)
            a,b = bounds(day,store.zone)
            if i in (0, 1, 3, 4, 5):
                if i == 0:
                    from custom_components.eleconomy.engine.model import HOUR

                    assert store.import_day(epoch, day, "statistics", [
                        Span(t, t+HOUR, Decimal(10 if t == a else 0), "recorder_unverified")
                        for t in range(a, b, HOUR)])
                else:
                    changes.append(Change(scope, day, direct, (cell(a, b if i != 5 else (a+b)//2, 10),)))
            if i in (2, 3, 4):
                changes.append(Change(scope, day, remote, (cell(a, b, 13 if i == 4 else 10),)))
        with store.transaction() as db:
            store._apply(db, changes)
        store.maintain(runtime.now())

    await hass.async_add_executor_job(fixtures)
    admin = await browser_tokens(hass,url,"Fiabilité synthétique",GROUP_ID_ADMIN)
    async with ClientSession() as session:
        assert (await command(session,url,admin["access_token"],{"type":"http/config/promote"}))["success"]
    test = Path(__file__).resolve().parents[1]/"frontend/test/ha-variants.mjs"
    run = await asyncio.create_subprocess_exec("node", str(test), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out,_ = await asyncio.wait_for(run.communicate(json.dumps({
            "url":url,"admin":admin,"captures":captures,"case":"reliability-r1","now":now.isoformat(),
        }).encode()),45)
    finally:
        if run.returncode is None:
            run.kill()
            await run.wait()
    assert run.returncode==0,out.decode()
