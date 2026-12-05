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

from custom_components.eleconomy.engine.model import Span, bounds, stamp
from tests.test_ha import ENERGY, POWER, command, init, setup_ha
from tests.test_ui import browser_tokens


@pytest.mark.asyncio
@pytest.mark.ha
@pytest.mark.parametrize("case", ["base", "tempo-winter", "tempo-summer", "power-estimate"])
async def test_browser_tariff_variants(setup_ha, case, monkeypatch):
    if not (captures := os.environ.get("ELECONOMY_CAPTURE_DIR")):
        pytest.skip("Set ELECONOMY_CAPTURE_DIR for the browser acceptance")
    hass, url = await setup_ha(browser=True)
    estimated = case == "power-estimate"
    regime = "tempo" if case.startswith("tempo") else "base"
    energy = "sensor.compteur_fixture"
    power = "sensor.puissance_fixture"
    hass.states.async_set(energy, "28", {**ENERGY, "friendly_name": "Compteur synthétique"})
    # Base intentionally has no active power; apparent power is not selected.
    hass.states.async_set(power, "732", POWER if regime == "tempo" or estimated else {
        **POWER,"unit_of_measurement":"VA","device_class":"apparent_power",
    })
    mgr = hass.config_entries.flow
    flow = (await init(hass))["flow_id"]
    await mgr.async_configure(flow, {"regime":regime, "confirm":True,
                                    **({"energy":energy} if not estimated else {}),
                                    **({"power":power} if regime == "tempo" or estimated else {})})
    await mgr.async_configure(flow, {})
    await mgr.async_configure(flow, {"configure_finance":True,"history_days":0})
    now = (datetime(2026, 12 if case=="tempo-winter" else 7, 2, 17, tzinfo=timezone.utc)
           if regime == "tempo" else datetime(2026, 2, 2, 17, tzinfo=timezone.utc)
           if estimated else dt_util.utcnow())
    tariff_day = (now.astimezone(ZoneInfo("Europe/Paris"))-timedelta(hours=6)).date()
    result = await mgr.async_configure(flow, {
        "supplier":"Contrat synthétique",
        "effective":str(now.date()-timedelta(days=2)),
        "monthly_subscription":"18.60","confirm_ttc":True,
        **({"eur_base":".199"} if regime == "base" else {
            "eur_white_hp":".244", "eur_white_hc":".139", "allow_unknown":True,
            "colors":json.dumps({str(tariff_day):"white"}),
        }),
    })
    assert result["type"] == "create_entry", result
    runtime = result["result"].runtime_data
    if regime == "tempo" or estimated:
        assert runtime.store.zone.key == "UTC"
        monkeypatch.setattr(runtime,"now",lambda:stamp(now))
        hass.states.async_set(power, "732", POWER, timestamp=now.timestamp())
    if estimated:
        def estimated_profiles():
            end = runtime.now()
            today = now.date()
            closed = today-timedelta(days=1)
            begin, midnight = bounds(closed,runtime.store.zone)
            epoch = runtime.epochs["power"]
            with runtime.store.transaction() as db:
                db.execute("UPDATE epochs SET opened=? WHERE id=?", (begin,epoch))
            for day,left,right in ((closed,begin,midnight),(today,midnight,end)):
                assert runtime.store.import_day(epoch,day,"recorder",[
                    Span(left,right,Decimal(8),"estimated_power"),
                ])
                assert runtime.store.recalculate(str(day))
        await hass.async_add_executor_job(estimated_profiles)
    elif regime == "base":
        def partial():
            end = runtime.now()
            day = dt_util.utcnow().date()
            start = bounds(day, runtime.store.zone)[0]
            assert end - start > 2
            epoch = runtime.epochs["energy"]
            with runtime.store.transaction() as db:
                db.execute("UPDATE epochs SET opened=? WHERE id=?", (start, epoch))
            assert runtime.store.import_day(epoch, day, "recorder", [Span((start + end)//2, end, Decimal("3"))])
            assert runtime.store.recalculate(str(day))

        await hass.async_add_executor_job(partial)
    elif regime == "tempo":
        def known_kwh_without_total():
            end = runtime.now()
            today = now.date()
            start = bounds(today, runtime.store.zone)[0]
            epoch = runtime.epochs["energy"]
            with runtime.store.transaction() as db:
                db.execute("UPDATE epochs SET opened=? WHERE id=?", (start,epoch))
            # One energy delta across unproved Tempo classes: the kWh window
            # is continuous but it cannot be fully priced.
            assert runtime.store.import_day(epoch,today,"recorder",[Span(start,end,Decimal(8))])
            assert runtime.store.recalculate(str(today))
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
             "now":now.isoformat() if regime=="tempo" or estimated else None,
        }).encode()), timeout=20)
    finally:
        if run.returncode is None:
            run.kill()
            await run.wait()
    assert run.returncode == 0, data.decode()
