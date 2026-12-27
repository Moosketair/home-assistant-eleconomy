"""Use real Core flows, events, Recorder and WebSockets with a disposable config."""

import asyncio
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import json
import logging
import os
from pathlib import Path
import shutil
import socket
from threading import Event
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("homeassistant")
pytest_asyncio = pytest.importorskip("pytest_asyncio")

from aiohttp import ClientSession
from homeassistant import bootstrap, core, loader
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_READ_ONLY, GROUP_ID_USER
from homeassistant.components.energy.data import EnergyManager
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import StatisticMeanType, async_import_statistics
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType, UnknownFlow
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]

ENERGY = {"unit_of_measurement": "kWh", "device_class": "energy", "state_class": "total_increasing"}
POWER = {"unit_of_measurement": "W", "device_class": "power", "state_class": "measurement"}
SOURCE = Path(__file__).resolve().parents[1] / "custom_components" / "eleconomy"


def describe_pending_tasks(loop):
    """Report where HA coroutines are waiting without printing their locals."""
    task_paths = []
    for task in asyncio.all_tasks(loop):
        coro = task.get_coro()
        frames = []
        while coro is not None:
            frame = getattr(coro, "cr_frame", None) or getattr(coro, "gi_frame", None)
            if frame is not None:
                frames.append(f"{frame.f_code.co_filename}:{frame.f_lineno} ({frame.f_code.co_name})")
            coro = getattr(coro, "cr_await", None) or getattr(coro, "gi_yieldfrom", None)
        if frames:
            task_paths.append("  " + "\n  ".join(frames))
    logging.getLogger(__name__).warning("HA fixture after 20 seconds: pending asyncio tasks:\n%s",
                                       "\n\n".join(task_paths))


@pytest_asyncio.fixture
async def setup_ha(tmp_path):
    instances = []
    loop = asyncio.get_running_loop()
    watchdog = loop.call_later(20, describe_pending_tasks, loop)

    async def factory(*, recorder=False, recorder_url=None, history=False, browser=False, energy=False, restart_from=None,
                      after_stop=None, zone="UTC", package=SOURCE, fixture_dir=None):
        if restart_from is None:
            config_dir = fixture_dir or tmp_path / f"ha-{len(instances)}"
            target = config_dir / "custom_components" / "eleconomy"
            if not target.is_dir():
                shutil.copytree(package, target, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            config_dir = Path(restart_from.config.config_dir)
            await restart_from.async_stop(force=True)
            if after_stop:
                await after_stop()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        hass = core.HomeAssistant(str(config_dir))
        loader.async_setup(hass)
        hass.config.skip_pip = True
        instances.append(hass)
        config = {
            "homeassistant": {"time_zone": zone, "name": "Synthetic test"},
            "http": {"server_host": ["127.0.0.1"], "server_port": port},
            "config": {},
            "diagnostics": {},
            "sensor": [],
        }
        if recorder:
            config["recorder"] = {"commit_interval": 0, "auto_purge": False}
            if recorder_url:
                config["recorder"]["db_url"] = recorder_url
        if history:
            config["history"] = {}
        if energy:
            config["energy"] = {}
        if browser:
            from homeassistant.components.onboarding import OnboardingStorage, STEPS, STORAGE_KEY, STORAGE_VERSION

            await OnboardingStorage(hass, STORAGE_VERSION, STORAGE_KEY, private=True).async_save({"done": list(STEPS)})
            config["brands"] = {}
            config["frontend"] = {"themes": {"Eleconomy OLED fixture": {
                "modes": {"dark": {
                    "primary-background-color": "#000000", "card-background-color": "#0d0d0d",
                    "primary-text-color": "#fafafa", "secondary-text-color": "#d0d7dc",
                }},
            }}}
        # Disable unrelated optional bootstrap integrations (camera, voice,
        # Supervisor etc.); the frontend, flow, recorder and auth stack are real.
        defaults = {"frontend", "network", "lovelace"} if browser else {"frontend", "network"}
        with patch.object(bootstrap, "DEFAULT_INTEGRATIONS", defaults):
            assert await bootstrap.async_from_config_dict(config, hass) is hass
        await hass.async_start()
        await hass.async_block_till_done()
        if recorder:
            assert "recorder" in hass.config.components and get_instance(hass).is_alive(), (
                "The Recorder fixture did not start; inspect Home Assistant's setup errors"
            )
        if history:
            assert "history" in hass.config.components, "The history fixture did not start"
        return hass, f"http://127.0.0.1:{hass.http.server_port}"

    try:
        yield factory
    finally:
        try:
            for hass in instances:
                if hass.is_running:
                    await hass.async_stop(force=True)
        finally:
            watchdog.cancel()


async def init(hass):
    return await hass.config_entries.flow.async_init("eleconomy", context={"source": SOURCE_USER})


def only(data, *keys):
    return {key: data[key] for key in keys if key in data}


async def prepare_initial(hass, flow, settings, *, tariffs=None, prices=None, history=None, gateway="myelectricaldata"):
    mgr = hass.config_entries.flow
    ident = flow["flow_id"]
    mode, regime = settings.get("mode", "local"), settings.get("regime", "base")
    if flow["step_id"] == "user":
        flow = await mgr.async_configure(ident, {"mode": mode})
    if flow["step_id"] == "connection":
        from tests.test_completion import METER, TOKEN
        flow = await mgr.async_configure(ident, {"meter": METER, "bearer": TOKEN, "consent": True, "gateway": gateway})
    if mode != "enedis":
        assert flow["step_id"] in ("general", "general_suggested"), flow
        flow = await mgr.async_configure(ident, {**only(settings, "scope", "energy", "power"), "confirm": True})
    assert flow["step_id"] == "equipment", flow
    flow = await mgr.async_configure(ident, only(settings, "equipment"))
    assert flow["step_id"] == "contract", flow
    flow = await mgr.async_configure(ident, {"regime": regime})
    prices = dict(prices or {})
    for period in ("monthly", "annual"):
        if (key := f"{period}_subscription") in prices:
            prices.update(subscription_amount=prices.pop(key), subscription_period=period)
    hours = prices.pop("hc", None)
    if regime != "base":
        assert flow["step_id"] == "tariffs", flow
        if hours:
            tariffs = {**(tariffs or {}), "offpeak_method": "both" if (tariffs or {}).get("period") else "manual"}
        flow = await submit_tariff_sources(mgr, ident, tariffs)
    if hours:
        assert flow["step_id"] == "calendar_kind"
        assert (await mgr.async_configure(ident, {"calendar_kind": "daily"}))["step_id"] == "offpeak_daily"
        flow = await mgr.async_configure(ident, {"hc": hours})
        if flow.get("errors") == {"base": "unusual_hours"}:
            flow = await mgr.async_configure(ident, {"hc": hours, "confirm_unusual": True})
    assert flow["step_id"] == f"initial_prices_{regime}", flow
    flow = await mgr.async_configure(ident, prices or {})
    assert flow["step_id"] == "extras", flow
    flow = await mgr.async_configure(ident, only(settings, "comparisons", "temperature", "budget"))
    assert flow["step_id"] == "history"
    flow = await mgr.async_configure(ident, history or {"history_range": "none"})
    assert flow["step_id"].startswith("review_"), flow
    return flow


async def submit_tariff_sources(manager, ident, tariffs):
    tariffs = tariffs or {}
    form = await manager.async_configure(ident, {key: val for key, val in tariffs.items()
                                                 if not key.startswith("state_")})
    if form["step_id"] == "period_states":
        form = await manager.async_configure(ident, {key: val for key, val in tariffs.items()
                                                     if key.startswith("state_")})
    elif form["step_id"] == "period_confirm":
        form = await manager.async_configure(ident, {"mapping_action": "edit"})
        form = await manager.async_configure(ident, {key: val for key, val in tariffs.items()
                                                     if key.startswith("state_")})
    return form


async def options_sources(hass, entry_id, mode=None):
    manager = hass.config_entries.options
    flow = await manager.async_init(entry_id)
    assert flow["type"] is FlowResultType.MENU
    ident = flow["flow_id"]
    assert (await manager.async_configure(ident, {"next_step_id": "sources"}))["step_id"] == "sources"
    entry = hass.config_entries.async_get_entry(entry_id)
    return await manager.async_configure(ident, {"mode": mode or (entry.options or entry.data)["mode"]})


async def options_advanced(hass, entry_id):
    manager = hass.config_entries.options
    flow = await manager.async_init(entry_id)
    return await manager.async_configure(flow["flow_id"], {"next_step_id": "advanced_only"})


async def complete(hass, flow, settings, *, advanced=None, tariffs=None, options=False):
    manager = hass.config_entries.options if options else hass.config_entries.flow
    ident = flow["flow_id"]
    if not options:
        await prepare_initial(hass, flow, settings, tariffs=tariffs)
        result = await manager.async_configure(ident, {"next": "create"})
        assert result["type"] is FlowResultType.CREATE_ENTRY, result
        entry = result["result"]
        await hass.async_block_till_done()
        if advanced:
            fo = await options_advanced(hass, entry.entry_id)
            saved = await hass.config_entries.options.async_configure(fo["flow_id"], advanced)
            assert saved["type"] is FlowResultType.CREATE_ENTRY, saved
            await hass.async_block_till_done()
        return entry
    if flow["type"] is FlowResultType.MENU:
        await manager.async_configure(ident, {"next_step_id": "sources"})
        await manager.async_configure(ident, {"mode": settings.get("mode", "local")})
    settings = {key: val for key, val in settings.items() if key != "mode"}
    result = await manager.async_configure(ident, {"confirm": True, **settings})
    assert result["step_id"] == "tariffs", result
    result = await submit_tariff_sources(manager, ident, tariffs)
    assert result["step_id"] == "advanced", result
    result = await manager.async_configure(ident, advanced or {})
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    return result.get("result")


async def fresh(runtime, expectation, *, day=None, timeout=5):
    async with asyncio.timeout(timeout):
        while True:
            runtime.tick = True
            runtime.wake.set()
            label = day or dt_util.utcnow().date()
            row = await runtime.hass.async_add_executor_job(runtime.store.day, label, runtime.scope)
            if row and row.get("total") and not row["pending"]:
                if Decimal(row["total"]["value"]) == expectation:
                    return row
            await asyncio.sleep(.025)


@pytest.mark.parametrize("role,attrs,first,last,result,quality", [
    ("energy", ENERGY, "1000", "1001", Decimal(1), "measured"),
    ("power", POWER, "1200", "1200", Decimal("0.02"), "estimated_power"),
])
async def test_real_graphical_install_and_offline_source(setup_ha, role, attrs, first, last, result, quality):
    hass, _ = await setup_ha()
    sensor = "sensor.generic"
    hass.states.async_set(sensor, first, attrs)
    entry = await complete(hass, await init(hass), {role: sensor}, advanced={"history_days": 0})
    assert entry.state is ConfigEntryState.LOADED
    runtime = entry.runtime_data
    now = dt_util.utcnow()
    at = now.timestamp() + 1
    hass.states.async_set(sensor, first, attrs, timestamp=at)
    hass.states.async_set(sensor, last, attrs, timestamp=at + 60)
    row = await fresh(runtime, result, day=now.date())
    assert row["total"]["quality"] == quality
    assert "recorder" not in hass.config.components
    assert not [state for state in hass.states.async_all() if state.entity_id.startswith("sensor.eleconomy")]


async def test_graphical_refusal_reload_and_remove(setup_ha):
    hass, _ = await setup_ha()
    sensor = "sensor.generic"
    hass.states.async_set(sensor, "4", {"unit_of_measurement": "VA", "device_class": "apparent_power",
                                       "state_class": "measurement"})
    flow = await init(hass)
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], {"mode": "local"})
    rejected = await hass.config_entries.flow.async_configure(flow["flow_id"], {"power": sensor, "confirm": True})
    assert rejected["errors"] == {"base": "incompatible"}
    hass.states.async_set(sensor, "4", ENERGY)
    entry = await complete(hass, flow, {"energy": sensor}, advanced={"history_days": 0})
    old = entry.runtime_data
    path = old.store.path
    record = er.async_get(hass).async_get_or_create("sensor", "eleconomy", "synthetic-direct-output")
    hass.states.async_set(record.entity_id, "42", ENERGY)
    options = await options_sources(hass, entry.entry_id)
    refused = await hass.config_entries.options.async_configure(
        options["flow_id"], {"energy": record.entity_id, "confirm": True},
    )
    assert refused["errors"] == {"base": "recursive"}
    await complete(hass, options, {"energy": sensor}, advanced={"history_days": 0, "half_days": 17},
                   options=True)
    assert old.stopping.is_set() and old.worker.done()
    runtime = entry.runtime_data
    assert entry.state is ConfigEntryState.LOADED and runtime is not old
    assert runtime.store.policy.half_days == 17
    assert await hass.config_entries.async_remove(entry.entry_id) == {"require_restart": False}
    assert runtime.stopping.is_set() and runtime.worker.done() and path.exists()
    assert not hasattr(entry, "runtime_data")


async def token(hass, name, group):
    user = await hass.auth.async_create_user(name, group_ids=[group] if group else [])
    refresh = await hass.auth.async_create_refresh_token(user, "http://localhost/")
    return hass.auth.async_create_access_token(refresh)


async def command(session, url, access, msg):
    async with session.ws_connect(f"{url}/api/websocket") as ws:
        assert (await ws.receive_json())["type"] == "auth_required"
        await ws.send_json({"type": "auth", "access_token": access})
        assert (await ws.receive_json())["type"] == "auth_ok"
        await ws.send_json({"id": 1, **msg})
        return await ws.receive_json()


async def test_remote_modes_secure_ws_and_disconnect(setup_ha, monkeypatch, caplog):
    from custom_components.eleconomy.remote_port import HATransport
    from tests.test_completion import METER, TOKEN, fixture_measure

    captures = os.environ.get("ELECONOMY_CAPTURE_DIR")
    hass, url = await setup_ha(zone="Europe/Paris", browser=bool(captures))
    admin = await token(hass, "Synthetic admin", GROUP_ID_ADMIN)
    viewer = await token(hass, "Synthetic viewer", GROUP_ID_READ_ONLY)
    entity = er.async_get(hass).async_get_or_create("sensor", "test", "remote-power").entity_id
    hass.states.async_set(entity, "750", POWER)
    gateway = hass.config_entries.flow
    calls = []

    async def transport(_self, _url, *, headers, params):
        assert headers["Authorization"] == f"Bearer {TOKEN}"
        calls.append(params["end"])
        from datetime import date
        day = date.fromisoformat(params["end"])-timedelta(days=1)
        return 200, None, {"success": True, "data": fixture_measure(day, "11000")}

    monkeypatch.setattr(HATransport, "get_json", transport)
    ident = (await prepare_initial(hass, await init(hass), {"mode": "enedis"}))["flow_id"]
    created = await gateway.async_configure(ident, {"next": "create"})
    await hass.async_block_till_done()
    entry = created["result"]
    assert entry.state is ConfigEntryState.LOADED, entry.reason
    assert TOKEN not in str(entry.data) and METER not in str(entry.data)
    assert TOKEN not in str(entry.options) and METER not in str(entry.options)
    secret = Path(hass.config.path(".storage", "eleconomy.gateway."+entry.options["remote"]["credential_id"]))
    assert secret.stat().st_mode & 0o077 == 0
    runtime = entry.runtime_data
    from custom_components.eleconomy.engine.model import day_at
    today = day_at(runtime.now(),runtime.store.zone)
    yesterday = today-timedelta(days=1)
    row = await fresh(runtime, Decimal(11), day=yesterday)
    assert row["total"]["origin"] == "myelectricaldata" and calls == [str(today)]
    async with ClientSession() as session:
        for view, params in (
            ("csv", {"start":str(yesterday),"end":str(today),"language":"en"}),
            ("remote_status", {}), ("remote_sync", {}), ("remote_contract", {}), ("remote_index", {}),
            ("rate_edit", {"rate_edit":{"action":"contract","at":str(today),"expected":[],"confirmed":True,"fields":{}}}),
        ):
            request = {"type":"eleconomy/ui","entry_id":entry.entry_id,"view":view,**params}
            response = await command(session,url,viewer,request)
            assert response.get("error", {}).get("code") == "unauthorized", response
        for view, params in (("live",{}),("remote_status",{}),("remote_sync",{}),
                             ("csv",{"start":str(yesterday),"end":str(today),"language":"en"})):
            response = await command(session,url,admin,{"type":"eleconomy/ui","view":view,**params})
            assert response["success"], response
            assert TOKEN not in str(response) and METER not in str(response)
            if view=="live":
                assert response["result"]["power"] is None
            if view=="csv":
                assert ",consumption,kWh,11,complete,myelectricaldata," in response["result"]["csv"]
    assert calls == [str(today)]
    if captures:
        from tests.test_ui import browser_tokens
        ui_token = await browser_tokens(hass,url,"Gateway fixture",GROUP_ID_ADMIN)
        async with ClientSession() as session:
            promoted = await command(session,url,ui_token["access_token"],{"type":"http/config/promote"})
            assert promoted["success"], promoted
        process = await asyncio.create_subprocess_exec(
            "node", str(SOURCE.parents[1]/"frontend/test/ha-browser-remote.mjs"),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        try:
            output, _ = await asyncio.wait_for(process.communicate(json.dumps({
                "url":url,"token":ui_token,"day":str(yesterday),
            }).encode()), timeout=20)
            assert process.returncode == 0, output.decode()
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        assert calls == [str(today)]
    await complete(hass, await hass.config_entries.options.async_init(entry.entry_id),
                   {"mode":"local","power":entity}, advanced={"history_days":0}, options=True)
    assert "remote" not in entry.options
    assert not secret.exists()
    assert entry.runtime_data.store.mode=="local"
    assert (await fresh(entry.runtime_data,Decimal(11),day=yesterday))["total"]["origin"]=="myelectricaldata"
    assert calls == [str(today)] and TOKEN not in caplog.text and METER not in caplog.text


async def test_history_import_acl_http_curve_and_browser(setup_ha, monkeypatch, caplog):
    from datetime import date

    from custom_components.eleconomy.engine.gateways import Credentials, MyElectricalData
    from custom_components.eleconomy.engine.model import HOUR, TEMPO_ZONE, bounds
    from custom_components.eleconomy.nucleus_remote import NucleusLedger as RemoteLedger
    from custom_components.eleconomy.remote_port import HATransport
    from custom_components.eleconomy.runtime import Runtime
    from tests.test_04e import encode, fixture_curve, read_curve
    from tests.test_completion import FixtureTransport, METER, TOKEN, fixture_measure

    today=date(2026,12,10)
    closed=today-timedelta(days=1)
    now=bounds(today,TEMPO_ZONE)[0]+HOUR
    monkeypatch.setattr(Runtime,"now",staticmethod(lambda:now))
    captures=os.environ.get("ELECONOMY_CAPTURE_DIR")
    hass,url=await setup_ha(zone="Europe/Paris",recorder=True,history=True,browser=bool(captures))
    admin=await token(hass,"04E synthetic admin",GROUP_ID_ADMIN)
    viewer=await token(hass,"04E synthetic viewer",GROUP_ID_READ_ONLY)

    calls=[]
    async def transport(_self,endpoint,*,headers,params):
        assert "/consumption/daily/" in endpoint and headers["Authorization"]==f"Bearer {TOKEN}"
        calls.append(endpoint.rsplit("/",1)[0])
        return 200,None,{"success":True,"data":fixture_measure(closed,"13000")}

    monkeypatch.setattr(HATransport,"get_json",transport)
    manager=hass.config_entries.flow
    ident = (await prepare_initial(hass, await init(hass), {"mode": "enedis"}))["flow_id"]
    created=await manager.async_configure(ident, {"next": "create"})
    entry=created["result"]
    await hass.async_block_till_done()
    runtime=entry.runtime_data
    assert (await fresh(runtime,Decimal(13),day=closed))["total"]["origin"]=="myelectricaldata"

    def fixtures():
        start=today-timedelta(days=4)
        a,_=bounds(start,TEMPO_ZONE)
        b,_=bounds(start+timedelta(days=1),TEMPO_ZONE)
        runtime.finance.apply({"id":"fixture-hc","contract":{"effective":a,"regime":"hphc","payload":{
            "supplier":"Recette synthétique","monthly":"31","prices":{"hp":".30","hc":".15"},"hc":"22:00-06:00"}}})
        runtime.finance.apply({"id":"fixture-tempo","contract":{"effective":b,"regime":"tempo","payload":{
            "supplier":"Recette synthétique","monthly":"31","prices":{
                f"{c}_{p}":".35" if p=="hp" else ".15"
                for c in ("blue","white","red") for p in ("hp","hc")}}}})
        for i,col in enumerate(("blue","red","white","blue")):
            runtime.finance.observe_color(start+timedelta(days=i),col,"ha")
        med=runtime.remote.ledger
        meta=med.reserve(now+12*HOUR,"contract")
        contract={"success":True,"data":{"situation_contrat":[
            {"contract_type":"Contrat GRD-F","segment":"C5","usage_point_id":METER,
             "contract_start":"2026-10-02T00:00:00+0200",
             "distribution_tariff":"BT – heures pleines heures creuses associées à deux saisons"}],
            "comptage":{"relais":{"plageHeuresCreuses":"HC (22H00-6H00)"}}}}
        provider=MyElectricalData(FixtureTransport((200,None,contract)),Credentials(METER,TOKEN))
        med.complete(meta,asyncio.run(provider.read(meta.kind,meta.start,meta.end)),now,METER)
        conso=RemoteLedger(runtime.store,"conso_api",7)
        conso.activate(METER,"fixture")
        window=conso.reserve(now)
        rows=[]
        for i in range(4):
            payload=fixture_curve(start+timedelta(days=i),500,begin=window.start,end=window.end)
            # Variable synthetic household profile; the full day still totals 12 kWh.
            profile=[210,190,170,160,150,180,750,1100,530,250,210,270,1200,400,260,230,260,500,1300,1450,660,390,300,880]
            points=payload["grandeur"][0]["points"]
            for j,p in enumerate(points):
                p["v"]=str(profile[j//2]+(-45 if j%2==0 else 45))
            if i==1:
                # One physical interval straddles the 06:00 Tempo boundary.
                points[12]["v"]=str((int(points[11]["v"])+int(points[12]["v"]))//2)
                points[12]["p"]="PT60M"
                del points[11]
            if i==2:
                del payload["grandeur"][0]["points"][13:21]
            rows.extend(payload["grandeur"][0]["points"])
        payload["grandeur"][0]["points"]=rows
        # Parse separately from the active HA event loop; no HTTP is made.
        curves,_=read_curve(payload,window.start,window.end)
        assert conso.complete(window,curves,now,METER)
    await hass.async_add_executor_job(fixtures)
    async with ClientSession() as session:
        endpoint=f"{url}/api/eleconomy/history_import"
        request={"entry":entry.entry_id,"meter":METER,"attested":True,
                 "csv":encode("Date;Valeur (en kWh)\n05/12/2026;9,5\n09/12/2026;17\n")}
        async def submit(access, fields):
            async with session.post(endpoint,headers={"Authorization":f"Bearer {access}"},json=fields) as rsp:
                return rsp.status,await rsp.json()
        assert (await submit(viewer,request))[0]==403
        async with session.post(endpoint,json=request) as rsp:
            assert rsp.status==401
        assert (await submit(admin,{**request,"attested":False}))[0]==400
        assert (await submit(admin,{**request,"csv":"!"*9_000_000}))[0]==413
        status,preview=await submit(admin,request)
        assert status==200 and preview["new"]==1 and preview["conflict"]==1 and METER not in str(preview)
        assert preview["kwh"]=="26.5" and preview["new_kwh"]=="9.5" and preview["new_intervals"]==0
        assert await hass.async_add_executor_job(runtime.store.day,date(2026,12,5),"grid_import") is None
        status,result=await submit(admin,{**request,"receipt":preview["receipt"]})
        assert status==200 and result["imported"]==1
        assert result["new_kwh"]==preview["new_kwh"]
        assert (await submit(admin,{**request,"receipt":preview["receipt"]}))[0]==409
        assert (await fresh(runtime,Decimal("9.5"),day=date(2026,12,5)))["total"]["origin"]=="file_daily"
        for view,params in (("timeline",{"start":"2026-12-09","end":"2026-12-10","resolution":"half"}),
                            ("live",{}),("remote_status",{})):
            reply=await command(session,url,admin,{"type":"eleconomy/ui","view":view,**params})
            assert reply["success"] and METER not in str(reply) and TOKEN not in str(reply)
            if view=="timeline":
                assert reply["result"]["curve"]["difference_kwh"]=="1"
            if view=="live":
                assert reply["result"]["power"] is None
    assert METER not in caplog.text and TOKEN not in caplog.text and len(calls)==1
    if captures:
        from tests.test_ui import browser_tokens
        ui_token=await browser_tokens(hass,url,"Recette synthétique 04.E",GROUP_ID_ADMIN)
        async with ClientSession() as session:
            for msg in (
                {"type":"http/config/promote"},
                {"type":"lovelace/dashboards/create","url_path":"eleconomy-recette","title":"Recette synthétique 04.E"},
                {"type":"lovelace/config/save","url_path":"eleconomy-recette","config":{"views":[
                    {"type":"masonry","title":"Historique synthétique","path":"enedis","cards":[
                        {"type":"custom:eleconomy-card","preset":"history","title":"Historique Enedis synthétique",
                         "period":"week","unit":"kWh"},
                    ]},
                ]}},
            ):
                response=await command(session,url,ui_token["access_token"],msg)
                assert response["success"],response
        proc=await asyncio.create_subprocess_exec(
            "node",str(SOURCE.parents[1]/"frontend/test/ha-browser-04e.mjs"),
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT,
        )
        try:
            output,_=await asyncio.wait_for(proc.communicate(json.dumps({
                "url":url,"token":ui_token,"meter":METER,
            }).encode()),timeout=45)
            assert proc.returncode==0,output.decode()
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()


@pytest.mark.parametrize("status, wait", [(429, 72*3600), (403, None)])
async def test_gateway_refusal_during_reload_persists_through_restart(setup_ha, monkeypatch, status, wait):
    from custom_components.eleconomy.engine.model import HOUR
    from custom_components.eleconomy.remote_port import HATransport
    from custom_components.eleconomy.runtime import Runtime
    from tests.test_completion import METER, TOKEN

    hass,url=await setup_ha(zone="Europe/Paris")
    now=Runtime.now()
    clock=[now]
    monkeypatch.setattr(Runtime,"now",staticmethod(lambda:clock[0]))
    entered=asyncio.Event()
    response=asyncio.Event()
    calls=[]

    async def transport(_self,endpoint,*,headers,params):
        calls.append((endpoint.rsplit("/",1)[-1],params["dateFin"]))
        entered.set()
        await response.wait()
        return status,wait,None

    monkeypatch.setattr(HATransport,"get_json",transport)
    manager=hass.config_entries.flow
    ident = (await prepare_initial(hass, await init(hass), {"mode": "enedis"}, gateway="conso_api"))["flow_id"]
    created=await manager.async_configure(ident, {"next": "create"})
    entry=created["result"]
    await asyncio.wait_for(entered.wait(),3)
    first=entry.runtime_data
    reload=asyncio.create_task(hass.config_entries.async_reload(entry.entry_id))
    try:
        await asyncio.wait_for(first.stopping.wait(),3)
    finally:
        response.set()
    assert await asyncio.wait_for(reload,5)
    state=await hass.async_add_executor_job(entry.runtime_data.remote.ledger.status)
    expected="limited" if status==429 else "forbidden"
    assert state["error"]==expected
    assert state["next"]==now+(72 if status==429 else 24)*HOUR

    clock[0]=now+48*HOUR
    second,url=await setup_ha(zone="Europe/Paris",restart_from=hass)
    entry=second.config_entries.async_get_entry(entry.entry_id)
    admin=await token(second,"Synthetic restart administrator",GROUP_ID_ADMIN)
    async with ClientSession() as session:
        manual=await command(session,url,admin,{"type":"eleconomy/ui","view":"remote_sync"})
    assert manual["success"] and manual["result"]["remote"]["error"]==expected
    assert len(calls)==1


async def test_atomic_ha_rate_publication_rejects_stale_incomplete_and_conflicting_updates(setup_ha):
    from custom_components.eleconomy.automatic_rates import read_publication
    from custom_components.eleconomy.engine.model import stamp
    from custom_components.eleconomy.sources import registry_identity

    hass, _ = await setup_ha()
    registry = er.async_get(hass)
    power = registry.async_get_or_create("sensor","test","test_power_rate").entity_id
    sensor = registry.async_get_or_create("sensor","test","test_full_rate").entity_id
    hass.states.async_set(power, "750", POWER)
    entry = await complete(hass, await init(hass), {"power":power}, advanced={"history_days":0})
    runtime = entry.runtime_data
    now = dt_util.utcnow()
    first = stamp(now-timedelta(days=1))
    today = runtime.now()
    await hass.async_add_executor_job(runtime.finance.apply, {"id":"fixture",
        "contract":{"effective":first,"regime":"hphc","payload":{
            "supplier":"Synthetic","monthly":"20","prices":{"hp":".26","hc":".18"},"hc":"22:00-06:00",
        }}})
    complete_record = {"version":1,"supplier":"Synthetic","regime":"hphc","currency":"EUR","energy_unit":"kWh",
                       "tax_included":True,"effective":(now+timedelta(days=2)).isoformat(),
                       "valid_until":(now+timedelta(days=30)).isoformat(),"prices":{"hp":".30","hc":".20"},
                       "monthly_eur":"21"}
    config = {"regime":"hphc","entity":sensor,"identity":registry_identity(hass,sensor)}
    for edit in ({"prices":{"hc":".20"}},{"prices":{"hp":"9999","hc":".20"}},{"tax_included":False}):
        hass.states.async_set(sensor, "published", {"eleconomy_tariff":{**complete_record,**edit}})
        with pytest.raises(ValueError):
            read_publication(hass,config,runtime.store.zone,runtime.now())
    hass.states.async_set(sensor, "published", {"eleconomy_tariff":complete_record})
    publication = read_publication(hass,config,runtime.store.zone,runtime.now())
    at = publication[0]
    assert await hass.async_add_executor_job(runtime.finance.apply_publication, publication)
    assert await hass.async_add_executor_job(runtime.finance.apply_publication, publication)
    history = await hass.async_add_executor_job(runtime.finance.revisions)
    assert sum(r["effective"]==at for r in history["contracts"]) == 1
    before = await hass.async_add_executor_job(runtime.finance.live, today, "1000")
    after = await hass.async_add_executor_job(runtime.finance.live, at, "1000")
    assert Decimal(before["price_eur_per_kwh"]) in (Decimal(".26"),Decimal(".18"))
    assert Decimal(after["price_eur_per_kwh"]) in (Decimal(".30"),Decimal(".20"))
    with pytest.raises(ValueError,match="fresh"):
        read_publication(hass,config,runtime.store.zone,stamp(now+timedelta(hours=1)))


@pytest.mark.parametrize("regime,fields", [
    ("base", {"eur_base": ".22"}),
    ("hphc", {"eur_hp": ".25", "eur_hc": ".15", "hc": [
        {"start": "22:00", "end": "06:00"}, {"start": "13:00", "end": "14:00"},
    ]}),
    ("tempo", {"eur_blue_hp": ".20", "eur_blue_hc": ".12", "eur_white_hp": ".30",
               "eur_white_hc": ".15", "eur_red_hp": ".75", "eur_red_hc": ".25"}),
])
async def test_finance_forms_native_http_options_restart_and_live(setup_ha, regime, fields):
    hass, url = await setup_ha()
    admin = await token(hass, "Synthetic Admin", GROUP_ID_ADMIN)
    record = er.async_get(hass).async_get_or_create("sensor", "test", "known-power")
    sensor = record.entity_id
    hass.states.async_set(sensor, "1000", POWER)
    entry_url = url + "/api/config/config_entries/flow"
    headers = {"Authorization": f"Bearer {admin}"}
    effective = (dt_util.utcnow().date() - timedelta(days=2)).isoformat()
    for language in ("fr", "en"):
        for category in ("config", "options"):
            loaded = await async_get_translations(hass, language, category, ["eleconomy"])
            prefix = f"component.eleconomy.{category}.step.finance_{regime}.data"
            for key in fields:
                assert f"{prefix}.{key}" in loaded
    form_data = dict(supplier="Synthetic contract", effective=effective, monthly_subscription="19.50",
                     confirm_ttc=True, **fields)
    async with ClientSession() as session:
        async def submit(endpoint, payload):
            async with session.post(endpoint, headers=headers, json=payload) as res:
                assert res.status == 200
                return await res.json()

        flow = await submit(entry_url, {"handler": "eleconomy"})
        endpoint = f'{entry_url}/{flow["flow_id"]}'
        steps = [({"mode": "local"}, "general"), ({"power": sensor, "confirm": True}, "equipment"),
                 ({}, "contract"), ({"regime": regime}, "tariffs" if regime != "base" else "initial_prices_base")]
        if regime != "base":
            if "hc" in form_data:
                steps.extend([({"offpeak_method": "manual"}, "calendar_kind"),
                              ({"calendar_kind": "daily"}, "offpeak_daily"),
                              ({"hc": form_data["hc"]}, "offpeak_daily"),
                              ({"hc": form_data["hc"], "confirm_unusual": True}, f"initial_prices_{regime}")])
            else:
                steps.append(({}, f"initial_prices_{regime}"))
        initial_form_data = {key: val for key, val in form_data.items() if key != "hc"}
        initial_form_data["subscription_amount"] = initial_form_data.pop("monthly_subscription")
        for data, step in steps:
            assert (await submit(endpoint, data))["step_id"] == step
        assert (await submit(endpoint, {**initial_form_data, "subscription_amount": "NaN"}))["errors"] == {
            "base": "invalid_finance",
        }
        assert (await submit(endpoint, initial_form_data))["step_id"] == "extras"
        assert (await submit(endpoint, {}))["step_id"] == "history"
        assert (await submit(endpoint, {}))["step_id"] == f"review_local_grid_import_{regime}"
        assert (await submit(endpoint, {"next": "create"}))["type"] == "create_entry"
        await hass.async_block_till_done()
        entry, = hass.config_entries.async_entries("eleconomy")
        query = {"type": "eleconomy/finance", "entry_id": entry.entry_id}
        resp = await command(session, url, admin, {**query, "view": "contracts"})
        assert resp["success"] and resp["result"]["contracts"][0]["regime"] == regime
        initial = resp["result"]["contracts"]
        runtime = entry.runtime_data
        hass.states.async_set(sensor, "1200", POWER)
        assert runtime.active_power()["value"] == "1200.0"
        result = await command(session, url, admin, {**query, "view": "overview"})
        assert result["success"]
        assert result["result"]["today"]["subscription"] is not None
        if regime == "base":
            assert result["result"]["live"]["eur_per_hour"] == "0.26"
        if regime == "tempo":
            assert result["result"]["live"]["category"] is None
        options = hass.config_entries.options
        option_flow = await options.async_init(entry.entry_id)
        oid = option_flow["flow_id"]
        assert (await options.async_configure(oid, {"next_step_id": "finance_only"}))["step_id"] == f"finance_{regime}"
        assert (await options.async_configure(oid, {**form_data, "supplier": "Replacement"}))["errors"] == {
            "base": "invalid_finance",
        }
        correction = {**form_data, "supplier": "Replacement", "correct_contract": True}
        assert (await options.async_configure(oid, {**correction, "budget": "90"}))["errors"] == {
            "base": "separate_finance_edit",
        }
        assert not entry.runtime_data.finance_plan
        assert (await options.async_configure(oid, correction))["type"] == "create_entry"
        await hass.async_block_till_done()
        budget_flow = await options.async_init(entry.entry_id)
        bid = budget_flow["flow_id"]
        await options.async_configure(bid, {"next_step_id": "finance_only"})
        assert (await options.async_configure(bid, {"budget": "90"}))["type"] == "create_entry"
        await hass.async_block_till_done()
        assert entry.runtime_data is not runtime and entry.runtime_data.finance_plan["budget"] == "90"
        hass, url = await setup_ha(restart_from=hass)
        resp = await command(session, url, admin, {**query, "view": "contracts"})
        assert resp["success"] and resp["result"]["contracts"][1:] == initial
        assert resp["result"]["contracts"][0]["revision"] == 2


@pytest.mark.parametrize("switch_regime", [False, True])
async def test_open_budget_matches_all_current_month_reads_after_core_restart(setup_ha, monkeypatch, switch_regime):
    from datetime import date

    from custom_components.eleconomy.engine.model import HOUR, TEMPO_ZONE, Span, bounds
    from custom_components.eleconomy.runtime import Runtime

    first, today = date(2026, 11, 1), date(2026, 11, 2)
    midnight, next_midnight = bounds(first, TEMPO_ZONE)
    now = midnight - HOUR
    monkeypatch.setattr(Runtime, "now", staticmethod(lambda: now))
    hass, url = await setup_ha(recorder=True, history=True, zone=TEMPO_ZONE.key)
    admin = await token(hass, "Synthetic budget administrator", GROUP_ID_ADMIN)
    sensor = er.async_get(hass).async_get_or_create("sensor", "test", "budget-energy").entity_id
    hass.states.async_set(sensor, "0", ENERGY)
    manager = hass.config_entries.flow
    flow = await prepare_initial(hass, await init(hass), {"energy": sensor, "budget": "60"}, prices={
        "supplier": "Synthetic budget", "effective": str(first), "monthly_subscription": "30",
        "confirm_ttc": True, "eur_base": ".20",
    })
    result = await manager.async_configure(flow["flow_id"], {"next": "create"})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    runtime = result["result"].runtime_data
    now = next_midnight + 13*HOUR

    def seed():
        if switch_regime:
            runtime.finance.apply({"id":"fixture-regime-switch","contract":{
                "effective":next_midnight+6*HOUR,"regime":"hphc","payload":{
                    "supplier":"Synthetic budget","monthly":"30","hc":"22:00-06:00","prices":{"hp":".30","hc":".15"},
                },
            }})
        for day, left, right, value in ((first, midnight, next_midnight, 10),
                                        (today, next_midnight, next_midnight+12*HOUR, 0 if switch_regime else 5)):
            assert runtime.store.import_day(runtime.epochs["energy"], day, "recorder",
                                            [Span(left, right, Decimal(value))])
            assert runtime.store.day(day, runtime.scope)["total"]["value"] == str(value)
        runtime.store.close(now, era=runtime.store.era())

    await hass.async_add_executor_job(seed)
    expected, remaining = ("4.00","56.00") if switch_regime else ("5.00","55.00")

    def assert_dashboard(data):
        assert data["budget"]["actual"] == data["observed"]["month"]["total"] == expected
        assert data["observed"]["month"]["closed_total"] == "3.00"
        assert data["budget"]["remaining"] == remaining

    async with ClientSession() as session:
        for restart in (False, True):
            if restart:
                hass, url = await setup_ha(restart_from=hass, recorder=True, history=True, zone=TEMPO_ZONE.key)
                current = hass.config_entries.async_get_entry(result["result"].entry_id).runtime_data
                first_read = await command(session, url, admin, {
                    "type": "eleconomy/ui", "view": "dashboard", "entry_id": current.entry.entry_id,
                })
                if first_read["success"]:
                    assert_dashboard(first_read["result"])
                else:
                    assert first_read["error"]["code"] == "eleconomy_changed", first_read
                    assert "result" not in first_read
                # The native worker drains startup signals after Core sets
                # up the entry. Require it to reopen before comparing values.
                async with asyncio.timeout(3):
                    while current.admission(current.scope) is None:
                        await asyncio.sleep(.01)
            for kind, view, params in (
                ("ui","dashboard",{}), ("finance","overview",{}),
                ("ui","timeline",{"start":str(first),"end":"2026-11-03","resolution":"day"}),
                ("ui","calendar",{"day":str(first)}),
            ):
                reply = await command(session,url,admin,{"type":f"eleconomy/{kind}","view":view,
                                                        "entry_id":result["result"].entry_id,**params})
                assert reply["success"], reply
                data = reply["result"]
                if view in ("dashboard","overview"):
                    assert_dashboard(data)
                else:
                    assert data["summary"]["total"] == expected
                    if view == "calendar":
                        assert data["budget_actual"] == expected


async def test_finance_entity_rate_units_and_no_recursive_price(setup_ha):
    hass, _ = await setup_ha()
    hass.states.async_set("sensor.total", "1", ENERGY)
    rate = "sensor.validated_price"
    hass.states.async_set(rate, ".235", {"unit_of_measurement": "EUR"})
    bad = er.async_get(hass).async_get_or_create("sensor", "eleconomy", "forbidden-price").entity_id
    hass.states.async_set(bad, ".235", {"unit_of_measurement": "EUR/kWh"})
    entry = await complete(hass, await init(hass), {"energy": "sensor.total"})
    manager, ident = await finance_options(hass, entry, {"energy": "sensor.total"})
    base = {"supplier": "Synthetic", "effective": dt_util.utcnow().date().isoformat(),
            "monthly_subscription": "10", "confirm_ttc": True}
    for entity in (rate, bad):
        assert (await manager.async_configure(ident, {**base, "price_base": entity}))["errors"] == {
            "base": "invalid_finance",
        }
    hass.states.async_set(rate, ".235", {"unit_of_measurement": "EUR/kWh"})
    result = await manager.async_configure(ident, {**base, "price_base": rate})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    item = (await hass.async_add_executor_job(entry.runtime_data.finance.revisions))["contracts"][0]
    assert item["prices"] == {"base": "0.235"} and item["price_origins"]["base"]["kind"] == "ha_snapshot"


async def test_native_permissions_do_not_follow_sources_and_finance_remains_private(setup_ha):
    hass, url = await setup_ha(recorder=True, history=True)
    source, canary = "sensor.restricted_input", "sensor.synthetic_native_output"
    admin = await token(hass, "Synthetic administrator", GROUP_ID_ADMIN)
    group = await hass.auth.async_get_group(GROUP_ID_READ_ONLY)
    group.policy = {"entities": {"entity_ids": {canary: {"read": True}}}}
    viewer = await token(hass, "Synthetic restricted reader", GROUP_ID_READ_ONLY)
    ordinary = await token(hass, "Synthetic standard reader", GROUP_ID_USER)
    since = (dt_util.utcnow() - timedelta(minutes=5)).isoformat()
    hass.states.async_set(source, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": source},
                           advanced={"history_days": 0})
    query = {"type": "eleconomy/finance", "entry_id": entry.entry_id, "view": "overview"}
    async with ClientSession() as session:
        for access in (viewer, ordinary):
            assert (await command(session, url, access, query))["error"]["code"] == "unauthorized"
        assert (await command(session, url, admin, query))["success"]
        async with session.ws_connect(f"{url}/api/websocket") as ws:
            await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": viewer})
            assert (await ws.receive_json())["type"] == "auth_ok"
            await ws.send_json({"id": 1, "type": "subscribe_events", "event_type": "state_changed"})
            assert (await ws.receive_json())["success"]
            hass.states.async_set(source, "101", ENERGY)
            hass.states.async_set(canary, "0.42", {"source": source, "unit_of_measurement": "EUR"})
            event = await ws.receive_json(timeout=3)
            assert event["event"]["data"]["entity_id"] == canary
            assert event["event"]["data"]["new_state"]["attributes"]["source"] == source
        native = await command(session, url, viewer, {"type": "get_states"})
        assert source not in {row["entity_id"] for row in native["result"]}
        assert any(row["entity_id"] == canary and row["state"] == "0.42" for row in native["result"])
        await get_instance(hass).async_block_till_done()
        history = await command(session, url, viewer, {"type": "history/history_during_period",
                                                       "start_time": since, "entity_ids": [source, canary],
                                                       "significant_changes_only": False})
        assert history["success"] and set(history["result"]) == {canary}
        registry = er.async_get(hass).entities.values()
        assert all(row.translation_key == "collection_status" for row in registry if row.platform == "eleconomy")
        for access in (admin, ordinary):
            native = await command(session, url, access, {"type": "get_states"})
            assert not any(row["entity_id"].startswith("sensor.eleconomy") for row in native["result"])


async def finance_options(hass, entry, selected, tariffs=None):
    manager = hass.config_entries.options
    settings = entry.options or entry.data
    assert all(settings.get(key) == value for key, value in (selected | (tariffs or {})).items()
               if not key.startswith("state_"))
    ident = (await manager.async_init(entry.entry_id))["flow_id"]
    assert (await manager.async_configure(ident, {"next_step_id": "finance_only"})
            )["step_id"] == f'finance_{selected.get("regime", "base")}'
    return manager, ident


async def test_04r1_native_hphc_correction_changes_ha_program_and_survives_core_restart(setup_ha):
    from custom_components.eleconomy.engine.tariffs import effective_at

    hass, _ = await setup_ha()
    entity = er.async_get(hass).async_get_or_create("sensor", "test", "tariff_calendar_r1").entity_id
    hass.states.async_set(entity, "100", ENERGY)
    today = dt_util.utcnow().date()
    def day(n):
        return str(today+timedelta(days=n))

    selected = {"energy": entity, "regime": "hphc"}
    entry = await complete(hass, await init(hass), selected)
    flow, id_ = await finance_options(hass, entry, selected)
    terms = {"supplier": "Fixture", "effective": day(-2), "contract_end": day(12), "confirm_ttc": True,
             "monthly_subscription": "31", "eur_hp": ".25", "eur_hc": ".15",
             "hc": [{"start": "22:00", "end": "06:00"}]}
    result = await flow.async_configure(id_, terms)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    rt = entry.runtime_data
    zone = rt.store.zone
    publication = (effective_at(day(5), zone), effective_at(day(12), zone), "Fixture", "hphc",
                   {"hp": Decimal(".30"), "hc": Decimal(".16")}, Decimal(31))
    assert await hass.async_add_executor_job(rt.finance.apply_publication, publication)
    observed = effective_at(day(6)+"T22:30", zone)
    assert (await hass.async_add_executor_job(rt.finance.live, observed, "1000"))["category"] == "hc"

    options, ident = await finance_options(hass, entry, selected)
    corrected = {**terms, "hc": [], "seasons": [{"day": "2001-01-01", "hours": [
        {"start": "23:00", "end": "07:00"},
    ]}],
                 "correct_contract": True}
    assert (await options.async_configure(ident, corrected))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data is not rt

    async def verify(runtime):
        for n, clock, label, value in ((1, "22:30", "hp", ".25"), (6, "22:30", "hp", ".30"),
                                        (6, "23:00", "hc", ".16"), (12, "22:30", None, None)):
            result = await runtime.hass.async_add_executor_job(
                runtime.finance.live, effective_at(day(n)+"T"+clock, zone), "1000",
            )
            assert (result["category"], result["price_eur_per_kwh"]) == (
                label, Decimal(value) if value is not None else None,
            )

    await verify(entry.runtime_data)
    entry_id = entry.entry_id
    restarted, _ = await setup_ha(restart_from=hass)
    await verify(restarted.config_entries.async_get_entry(entry_id).runtime_data)


async def test_04r1_panel_price_edit_keeps_bound_after_return_to_manual(setup_ha):
    from custom_components.eleconomy.engine.tariffs import effective_at

    hass, url = await setup_ha()
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("sensor", "test", "tariff_price_r1").entity_id
    rate_entity = registry.async_get_or_create("sensor", "test", "tariff_synthetic_r1").entity_id
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity},
                           advanced={"history_days": 0, "rate_publication": rate_entity})
    rt = entry.runtime_data
    today = dt_util.utcnow().date()
    def at(n):
        return effective_at(str(today+timedelta(days=n)), rt.store.zone)
    terms = {"supplier": "Fixture", "monthly": "31", "prices": {"base": ".25"}, "end": at(15)}
    await hass.async_add_executor_job(rt.finance.apply, {"id": "r1-terms", "contract": {
        "effective": at(-2), "regime": "base", "payload": terms,
    }})
    assert await hass.async_add_executor_job(rt.finance.apply_publication,
        (at(5), at(12), "Fixture", "base", {"base": Decimal(".30")}, Decimal(31)))
    await hass.async_add_executor_job(rt.finance.apply, {"id": "r1-shortened", "contract": {
        "effective": at(-2), "regime": "base", "correct": True, "payload": {**terms, "end": at(10)},
    }})

    access = await token(hass, "Synthetic price editor", GROUP_ID_ADMIN)
    request = {"type": "eleconomy/ui", "view": "rate_edit", "rate_edit": {
        "action": "reschedule", "at": at(5), "expected": [at(5), 1],
        "confirmed": True, "fields": {"prices": {"base": ".32"}},
    }}
    async with ClientSession() as session:
        rejected = await command(session, url, access, request)
        assert not rejected["success"]
        await complete(hass, await hass.config_entries.options.async_init(entry.entry_id),
                       {"energy": entity}, advanced={"history_days": 0, "remove_rate_publication": True}, options=True)
        assert entry.runtime_data.automatic_rate is None
        edited = await command(session, url, access, request)
        assert edited["success"] and edited["result"]["revision"] == 2, edited
    assert await hass.config_entries.async_reload(entry.entry_id)
    runtime = entry.runtime_data
    effective = await hass.async_add_executor_job(runtime.finance.live, at(9), "1000")
    expired = await hass.async_add_executor_job(runtime.finance.live, at(10), "1000")
    assert effective["price_eur_per_kwh"] == Decimal(".32")
    assert expired["price_eur_per_kwh"] is None


async def test_native_rate_commit_is_refused_when_panel_wins_after_native_validation(setup_ha):
    hass, url = await setup_ha()
    entity = er.async_get(hass).async_get_or_create("sensor","test","manual_race").entity_id
    hass.states.async_set(entity,"100",ENERGY)
    entry = await complete(hass, await init(hass), {"energy":entity}, advanced={"history_days":0})
    old = entry.runtime_data
    manager, ident = await finance_options(hass,entry,{"energy":entity})
    admin = await token(hass, "Synthetic tariff race", GROUP_ID_ADMIN)
    day = str(dt_util.utcnow().date()+timedelta(days=2))
    validated, permit = asyncio.Event(), Event()
    original = old.finance.validate

    def gate(edit):
        state = original(edit)
        hass.loop.call_soon_threadsafe(validated.set)
        assert permit.wait(5)
        return state

    with patch.object(old.finance, "validate", gate):
        native = asyncio.create_task(manager.async_configure(ident, {
            "supplier":"Native demo","effective":day,"monthly_subscription":"24",
            "eur_base":".21","confirm_ttc":True,
        }))
        try:
            await asyncio.wait_for(validated.wait(), timeout=5)
            async with ClientSession() as session:
                written = await command(session,url,admin,{"type":"eleconomy/ui","view":"rate_edit","rate_edit":{
                    "action":"contract","at":day,"expected":[],"confirmed":True,
                    "fields":{"regime":"base","prices":{"base":".25"},"supplier":"Panel demo","monthly":"25"},
                }})
                assert written["success"], written
        finally:
            permit.set()
        rejected = await asyncio.wait_for(native, timeout=5)
    assert rejected["type"] is FlowResultType.FORM and rejected["errors"]["base"]=="invalid_finance"
    assert entry.runtime_data is old and entry.state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_reload(entry.entry_id)
    rows = await hass.async_add_executor_job(entry.runtime_data.finance.revisions)
    assert [r["supplier"] for r in rows["contracts"]] == ["Panel demo"]


async def test_04r1_native_correction_does_not_overwrite_concurrent_panel_edit(setup_ha):
    from custom_components.eleconomy.engine.tariffs import effective_at

    hass, url = await setup_ha()
    entity = er.async_get(hass).async_get_or_create("sensor", "test", "anchored_tariff_race").entity_id
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    rt = entry.runtime_data
    today = dt_util.utcnow().date()
    day = str(today+timedelta(days=5))
    at = effective_at(day, rt.store.zone)
    end = effective_at(str(today+timedelta(days=12)), rt.store.zone)
    await hass.async_add_executor_job(rt.finance.apply, {"id": "r1-race-terms", "contract": {
        "effective": effective_at(str(today-timedelta(days=2)), rt.store.zone), "regime": "base",
        "payload": {"supplier": "Fixture", "monthly": "31", "prices": {"base": ".25"}, "end": end},
    }})
    assert await hass.async_add_executor_job(rt.finance.apply_publication,
        (at, end, "Fixture", "base", {"base": Decimal(".30")}, Decimal(31)))
    options, ident = await finance_options(hass, entry, {"energy": entity})
    admin = await token(hass, "Synthetic concurrent price editor", GROUP_ID_ADMIN)
    validated, permit = asyncio.Event(), Event()
    original = rt.finance.validate

    def gate(edit):
        state = original(edit)
        hass.loop.call_soon_threadsafe(validated.set)
        assert permit.wait(5)
        return state

    with patch.object(rt.finance, "validate", gate):
        native = asyncio.create_task(options.async_configure(ident, {
            "supplier": "Fixture", "effective": day, "monthly_subscription": "31",
            "eur_base": ".33", "confirm_ttc": True, "correct_contract": True,
        }))
        try:
            await asyncio.wait_for(validated.wait(), timeout=5)
            async with ClientSession() as session:
                written = await command(session, url, admin, {"type": "eleconomy/ui", "view": "rate_edit", "rate_edit": {
                    "action": "reschedule", "at": at, "expected": [at, 1], "confirmed": True,
                    "fields": {"prices": {"base": ".32"}},
                }})
                assert written["success"] and written["result"]["revision"] == 2, written
        finally:
            permit.set()
        rejected = await asyncio.wait_for(native, timeout=5)
    assert rejected["type"] is FlowResultType.FORM and rejected["errors"]["base"] == "invalid_finance"
    assert entry.runtime_data is rt and await hass.config_entries.async_reload(entry.entry_id)
    finance = entry.runtime_data.finance
    rows = (await hass.async_add_executor_job(finance.revisions))["contracts"]
    assert [(r["revision"], Decimal(r["prices"]["base"])) for r in rows if r["effective"] == at] == [
        (2, Decimal(".32")), (1, Decimal(".30")),
    ]
    assert (await hass.async_add_executor_job(finance.live, at, None))["price_eur_per_kwh"] == Decimal(".32")


async def test_04r1_native_contract_can_replace_cancelled_intraday_ha_publication(setup_ha):
    from custom_components.eleconomy.engine.tariffs import effective_at

    hass, url = await setup_ha()
    entity = er.async_get(hass).async_get_or_create("sensor", "test", "anchored_tariff_cancel").entity_id
    hass.states.async_set(entity, "100", ENERGY)
    selected = {"energy": entity, "regime": "hphc"}
    entry = await complete(hass, await init(hass), selected, advanced={"history_days": 0})
    rt = entry.runtime_data
    today = dt_util.utcnow().date()
    date_time = str(today+timedelta(days=5))+"T12:00"
    zone = rt.store.zone
    at, end = (effective_at(label, zone) for label in (date_time, str(today+timedelta(days=12))))
    await hass.async_add_executor_job(rt.finance.apply, {"id": "r1-cancel-terms", "contract": {
        "effective": effective_at(str(today-timedelta(days=2)), zone), "regime": "hphc",
        "payload": {"supplier": "Fixture", "monthly": "31", "prices": {"hp": ".25", "hc": ".15"},
                    "end": end, "hc": "22:00-06:00"},
    }})
    assert await hass.async_add_executor_job(rt.finance.apply_publication,
        (at, end, "Fixture", "hphc", {"hp": Decimal(".30"), "hc": Decimal(".16")}, Decimal(31)))
    admin = await token(hass, "Synthetic cancelling editor", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        cancelled = await command(session, url, admin, {"type": "eleconomy/ui", "view": "rate_edit", "rate_edit": {
            "action": "cancel", "at": at, "expected": [at, 1], "confirmed": True, "fields": {},
        }})
        assert cancelled["success"] and cancelled["result"]["revision"] == 2, cancelled
    options, ident = await finance_options(hass, entry, selected)
    form = {"supplier": "Replacement", "effective": date_time, "monthly_subscription": "31", "eur_hp": ".27",
            "eur_hc": ".18", "seasons": [{"day": "2001-01-01", "hours": [
                {"start": "23:00", "end": "07:00"},
            ]}], "confirm_ttc": True}
    result = await options.async_configure(ident, form)
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    finance = entry.runtime_data.finance
    rows = (await hass.async_add_executor_job(finance.revisions))["contracts"]
    latest, tombstone, original = [row for row in rows if row["effective"] == at]
    assert [r["revision"] for r in (latest, tombstone, original)] == [3, 2, 1]
    assert latest["supplier"] == "Replacement" and latest["kind"] == "contract"
    assert latest["contract_id"] != original["contract_id"] == tombstone["contract_id"]
    assert (tombstone["action"], original["action"]) == ("cancel", "automatic")
    for label, category, price in (("T11:59", "hp", ".25"), ("T12:00", "hp", ".27"), ("T22:30", "hp", ".27"),
                                   ("T23:00", "hc", ".18")):
        live = await hass.async_add_executor_job(finance.live, effective_at(date_time[:10]+label, zone), None)
        assert (live["category"], live["price_eur_per_kwh"]) == (category, Decimal(price))


async def test_04r1_new_contract_does_not_inherit_publications_from_cancelled_contract(setup_ha):
    from custom_components.eleconomy.engine.tariffs import effective_at

    hass, url = await setup_ha()
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("sensor", "test", "anchored_tariff_replacement").entity_id
    rate_entity = registry.async_get_or_create("sensor", "test", "anchored_tariff_publication").entity_id
    hass.states.async_set(entity, "100", ENERGY)
    selected = {"energy": entity}
    entry = await complete(hass, await init(hass), selected,
                           advanced={"history_days": 0, "rate_publication": rate_entity})
    rt = entry.runtime_data
    zone = rt.store.zone
    today = dt_util.utcnow().date()
    def day(n):
        return str(today+timedelta(days=n))
    def at(n):
        return effective_at(day(n), zone)
    def manual(end, price):
        return {"supplier": "Fixture", "offer": "Same offer", "monthly": "31",
                "prices": {"base": price}, "end": at(end)}
    await hass.async_add_executor_job(rt.finance.apply, {"id": "r1-replacement-original", "contract": {
        "effective": at(5), "regime": "base", "payload": manual(15, ".25"),
    }})
    assert await hass.async_add_executor_job(rt.finance.apply_publication,
        (at(7), at(10), "Fixture", "base", {"base": Decimal(".30")}, Decimal(31)))
    await complete(hass, await hass.config_entries.options.async_init(entry.entry_id),
                   selected, advanced={"history_days": 0, "remove_rate_publication": True}, options=True)
    assert entry.runtime_data.automatic_rate is None

    form = {"supplier": "Fixture", "offer": "Same offer", "effective": day(5),
            "contract_end": day(15), "monthly_subscription": "31", "confirm_ttc": True}
    options, ident = await finance_options(hass, entry, selected)
    corrected = await options.async_configure(ident, {**form, "eur_base": ".26", "correct_contract": True})
    assert corrected["type"] is FlowResultType.CREATE_ENTRY, corrected
    await hass.async_block_till_done()
    finance = entry.runtime_data.finance
    assert (await hass.async_add_executor_job(finance.live, at(8), None))["price_eur_per_kwh"] == Decimal(".30")

    admin = await token(hass, "Synthetic replacing editor", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        cancelled = await command(session, url, admin, {"type": "eleconomy/ui", "view": "rate_edit", "rate_edit": {
            "action": "cancel", "at": at(5), "expected": [at(5), 2], "confirmed": True, "fields": {},
        }})
        assert cancelled["success"] and cancelled["result"]["revision"] == 3, cancelled
    assert (await hass.async_add_executor_job(finance.live, at(8), None))["price_eur_per_kwh"] is None
    options, ident = await finance_options(hass, entry, selected)
    recreated = await options.async_configure(ident, {**form, "eur_base": ".32"})
    assert recreated["type"] is FlowResultType.CREATE_ENTRY, recreated
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    finance = entry.runtime_data.finance
    assert (await hass.async_add_executor_job(finance.live, at(8), None))["price_eur_per_kwh"] == Decimal(".32")
    rows = (await hass.async_add_executor_job(finance.revisions))["contracts"]
    assert next(row for row in rows if row["effective"] == at(7))["automatic_status"] == "excluded"
    assert [row["revision"] for row in rows if row["effective"] == at(5)] == [4, 3, 2, 1]
    assert not await hass.async_add_executor_job(finance.apply_publication,
        (at(7), at(10), "Fixture", "base", {"base": Decimal(".30")}, Decimal(31)))
    assert await hass.async_add_executor_job(finance.apply_publication,
        (at(10), at(12), "Fixture", "base", {"base": Decimal(".33")}, Decimal(31)))
    options, ident = await finance_options(hass, entry, selected)
    corrected = await options.async_configure(ident, {**form, "eur_base": ".34", "correct_contract": True})
    assert corrected["type"] is FlowResultType.CREATE_ENTRY, corrected
    await hass.async_block_till_done()
    finance = entry.runtime_data.finance
    assert (await hass.async_add_executor_job(finance.live, at(8), None))["price_eur_per_kwh"] == Decimal(".34")
    assert (await hass.async_add_executor_job(finance.live, at(11), None))["price_eur_per_kwh"] == Decimal(".33")


async def test_v8_recreated_contract_ha_publication_keeps_three_euros_through_core_restart(setup_ha):
    from custom_components.eleconomy.engine.model import Span
    from custom_components.eleconomy.engine.tariffs import effective_at

    hass, url = await setup_ha(recorder=True, zone="Europe/Paris")
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("sensor", "test", "v8_meter").entity_id
    rate_entity = registry.async_get_or_create("sensor", "test", "v8_tariff").entity_id
    hass.states.async_set(entity, "100", ENERGY)
    selected = {"energy": entity}
    automatic = {"history_days": 0, "rate_publication": rate_entity}
    entry = await complete(hass, await init(hass), selected, advanced=automatic)
    today = dt_util.now().date()
    zone = entry.runtime_data.store.zone
    def day(n):
        return today + timedelta(days=n)
    def at(n):
        return effective_at(day(n).isoformat(), zone)

    async def set_terms(end):
        manager, ident = await finance_options(hass, entry, selected)
        result = await manager.async_configure(ident, {
            "supplier": "Fixture", "effective": str(day(5)), "contract_end": str(day(end)),
            "monthly_subscription": "31", "eur_base": ".32", "confirm_ttc": True,
        })
        assert result["type"] is FlowResultType.CREATE_ENTRY, result
        await hass.async_block_till_done()

    def send(owner, price):
        owner.states.async_set(rate_entity, "published", {"eleconomy_tariff": {
            "version": 1, "supplier": "Fixture", "regime": "base", "currency": "EUR",
            "energy_unit": "kWh", "tax_included": True, "effective": str(day(7)),
            "valid_until": str(day(10)), "prices": {"base": price}, "monthly_eur": "31",
        }})

    async def follow(config):
        await complete(hass, await hass.config_entries.options.async_init(entry.entry_id),
                       selected, advanced=config, options=True)

    async def await_status(runtime, expected):
        runtime.tick = True
        runtime.wake.set()
        async with asyncio.timeout(5):
            while runtime.rate_status != expected:
                await asyncio.sleep(.01)

    await set_terms(6)
    await follow(automatic)
    send(hass, ".30")
    await await_status(entry.runtime_data, "refused")
    original, = (await hass.async_add_executor_job(entry.runtime_data.finance.revisions))["contracts"]
    await follow({"history_days": 0, "remove_rate_publication": True})
    assert entry.runtime_data.rate_status == "manual"
    access = await token(hass, "Synthetic v8 tariff editor", GROUP_ID_ADMIN)
    async with ClientSession() as session:
        cancelled = await command(session, url, access, {"type": "eleconomy/ui", "view": "rate_edit", "rate_edit": {
            "action": "cancel", "at": at(5), "expected": [at(5), 1], "confirmed": True, "fields": {},
        }})
        assert cancelled["success"], cancelled
    await set_terms(15)

    def measure(runtime):
        scope = runtime.sources[entity].scope
        assert runtime.store.import_day(runtime.epochs["energy"], day(8), "recorder",
                                        [Span(at(8), at(9), Decimal(10))])
        assert runtime.store.day(day(8), scope)["total"]["value"] == "10"
        runtime.store.close(at(9), era=runtime.store.era())
        return scope

    runtime = entry.runtime_data
    assert runtime.automatic_rate is None
    scope = await hass.async_add_executor_job(measure, runtime)
    assert (await hass.async_add_executor_job(runtime.finance.live, at(8), None))["price_eur_per_kwh"] == Decimal(".32")
    await follow(automatic)
    await await_status(entry.runtime_data, "available")

    async def check(owner, runtime):
        row, = (await owner.async_add_executor_job(runtime.finance.history, scope, day(8), day(9)))["days"]
        assert (row["kwh"], row["energy"], row["status"]) == (10, 3, "complete")
        live = await owner.async_add_executor_job(runtime.finance.live, at(8), None)
        assert live["price_eur_per_kwh"] == Decimal(".30")
        publication, replacement, cancellation, old = (
            await owner.async_add_executor_job(runtime.finance.revisions))["contracts"]
        assert publication["contract_id"] == replacement["contract_id"] != original["contract_id"]
        assert cancellation["contract_id"] == old["contract_id"] == original["contract_id"]
        assert (publication["effective"], publication["effective_end"]) == (at(7), at(10))

    await check(hass, entry.runtime_data)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await check(hass, entry.runtime_data)
    entry_id = entry.entry_id
    restarted, _ = await setup_ha(restart_from=hass, recorder=True, zone="Europe/Paris")
    runtime = restarted.config_entries.async_get_entry(entry_id).runtime_data
    async with asyncio.timeout(5):
        while runtime.store.barrier.stamp(runtime.store.signal_scope(runtime.sources[entity])) is None:
            await asyncio.sleep(.01)
    await check(restarted, runtime)
    state = restarted.states.get(rate_entity)
    assert runtime.automatic_rate and (state is None or "eleconomy_tariff" not in state.attributes)


async def test_v8_ha_refuses_old_database_without_reinitializing_it(setup_ha):
    import sqlite3

    hass, _ = await setup_ha()
    entity = er.async_get(hass).async_get_or_create("sensor", "test", "v8_schema_meter").entity_id
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    path = entry.runtime_data.store.path
    assert await hass.config_entries.async_unload(entry.entry_id)
    path.rename(path.with_suffix(".synthetic-v8"))
    def fixture():
        with sqlite3.connect(path) as db:
            db.execute("PRAGMA user_version=7")
            db.execute("CREATE TABLE fixture (kwh TEXT)")
            db.execute("INSERT INTO fixture VALUES ('10')")
        return path.read_bytes()
    before = await hass.async_add_executor_job(fixture)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "database preserved" in entry.reason and "requires N4" in entry.reason
    assert await hass.async_add_executor_job(path.read_bytes) == before


async def test_mixed_remote_and_tariff_form_rejected_before_writing_either(setup_ha, monkeypatch):
    import custom_components.eleconomy.config_flow as flows

    hass, _ = await setup_ha(zone="Europe/Paris")
    entity="sensor.mixed_fixture"
    hass.states.async_set(entity,"100",ENERGY)
    entry=await complete(hass,await init(hass),{"energy":entity},advanced={"history_days":0})
    runtime=entry.runtime_data
    options=hass.config_entries.options
    ident=(await options_sources(hass, entry.entry_id, "hybrid"))["flow_id"]
    await options.async_configure(ident,{"energy":entity,"confirm":True})
    await options.async_configure(ident,{})
    step=await options.async_configure(ident,{"history_days":0,"configure_finance":True})
    assert step["step_id"]=="finance_base"
    async def unreachable(*args):
        raise AssertionError("A mixed edit must never persist a credential")
    def unreachable_write(*args):
        raise AssertionError("A mixed edit must never commit a tariff")
    monkeypatch.setattr(flows,"store_gateway",unreachable)
    monkeypatch.setattr(runtime.finance,"apply",unreachable_write)
    result=await options.async_configure(ident,{
        "supplier":"Mixed fixture","effective":str(dt_util.utcnow().date()),
        "monthly_subscription":"24","eur_base":".21","confirm_ttc":True,
    })
    assert result["type"] is FlowResultType.FORM
    assert result["errors"]=={"base":"separate_tariff_edit"}
    assert entry.runtime_data is runtime and runtime.store.mode=="local"
    rows=await hass.async_add_executor_job(runtime.finance.revisions)
    assert rows["contracts"]==[]


async def test_remote_prm_cannot_change_while_initial_hybrid_response_is_in_flight(setup_ha, monkeypatch):
    from custom_components.eleconomy.remote_port import HATransport
    from tests.test_completion import METER, TOKEN, fixture_measure
    from datetime import date

    hass, _ = await setup_ha(zone="Europe/Paris")
    entity = er.async_get(hass).async_get_or_create("sensor","test","test_hybrid_meter").entity_id
    hass.states.async_set(entity,"100",ENERGY)
    in_flight, release = asyncio.Event(), asyncio.Event()

    async def hold(_self,_url,*,headers,params):
        in_flight.set()
        await release.wait()
        day = date.fromisoformat(params["end"])-timedelta(days=1)
        return 200,None,{"success":True,"data":fixture_measure(day,"10000")}

    monkeypatch.setattr(HATransport,"get_json",hold)
    manager = hass.config_entries.flow
    setup_id = (await prepare_initial(hass, await init(hass), {"mode": "hybrid", "energy": entity}))["flow_id"]
    made = await manager.async_configure(setup_id, {"next": "create"})
    await hass.async_block_till_done()
    entry=made["result"]
    runtime=entry.runtime_data
    try:
        await asyncio.wait_for(in_flight.wait(),timeout=5)
        assert await hass.async_add_executor_job(runtime.remote.ledger.check_meter,"00000000000002")
        options = hass.config_entries.options
        edit_id = (await options_sources(hass, entry.entry_id))["flow_id"]
        await options.async_configure(edit_id,{"energy":entity,"confirm":True})
        await options.async_configure(edit_id,{})
        form = await options.async_configure(edit_id,{"history_days":0,"configure_remote":True})
        assert form["step_id"]=="remote"
        rejected = await options.async_configure(edit_id,{"meter":"00000000000002","bearer":TOKEN,"consent":True})
        assert rejected["step_id"]=="remote" and rejected["errors"]=={"base":"remote_meter"}
        assert entry.runtime_data is runtime and runtime.store.mode=="hybrid" and not runtime.stopping.is_set()
    finally:
        release.set()
    from custom_components.eleconomy.engine.model import day_at
    day = day_at(runtime.now(),runtime.store.zone)-timedelta(days=1)
    assert (await fresh(runtime,Decimal(10),day=day))["total"]["origin"]=="myelectricaldata"


async def test_manual_color_wins_signal_committed_between_validation_and_reload(setup_ha):
    from custom_components.eleconomy.engine.model import Reading, TEMPO_ZONE, day_at, stamp

    hass, _ = await setup_ha()
    source, period = "sensor.total", "sensor.active"
    hass.states.async_set(source, "100", ENERGY)
    hass.states.async_set(period, "blue")
    selected = {"energy": source, "regime": "tempo"}
    tariffs = {"period": period, "state_blue_hp": "blue"}
    entry = await complete(hass, await init(hass), selected, advanced={"history_days": 0}, tariffs=tariffs)
    manager, ident = await finance_options(hass, entry, selected, tariffs)
    old = entry.runtime_data
    validate = old.finance.validate
    at = stamp(dt_util.utcnow())
    tariff_day = day_at(at, TEMPO_ZONE, 6)

    def collide(command):
        validate(command)
        old.store.ingest([(old.epochs["period"], Reading(at, "blue_hp", reset="tempo_color"))])
        assert old.finance.revisions()["colors"][0]["color"] == "blue"

    with patch.object(old.finance, "validate", collide):
        submitted = await manager.async_configure(ident, {"colors": [{"date": str(tariff_day), "color": "red"}]})
    assert submitted["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED and entry.runtime_data is not old
    history = await hass.async_add_executor_job(entry.runtime_data.finance.revisions)
    assert [row["color"] for row in history["colors"]] == ["red", "blue"]
    assert history["colors"][0]["origin"] == "manual"


async def test_budget_edit_keeps_plan_and_equipment_requires_new_attestation(setup_ha):
    hass, _ = await setup_ha()
    total, parent, child = "sensor.total", "sensor.parent_meter", "sensor.child_meter"
    for entity in (total, parent, child):
        hass.states.async_set(entity, "100", ENERGY)
    sources = {"energy": total, "equipment": [parent, child]}
    entry = await complete(hass, await init(hass), sources, advanced={"history_days": 0})
    opts, ident = await finance_options(hass, entry, sources)
    graph_input = {"disjoint": True, "devices": [{"entity": x, "room": "R"} for x in (parent, child)]}
    plan = {"start": "2026-01-01", "end": "2027-01-01", "payments": [
        {"date": "2026-01-15", "status": "paid", "amount": "150"},
    ]}
    assert (await opts.async_configure(ident, {"equipment_graph": graph_input}))["errors"] == {
        "base": "invalid_finance",
    }
    assert (await opts.async_configure(ident, {"equipment_graph": graph_input, "confirm_graph": True,
                                            "payment_plan": plan}))["type"] == "create_entry"
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    graph, before = runtime.active_equipment_graph()
    graph_form = entry.options["equipment_graph_form"]
    assert json.loads(graph_form)["devices"] == {parent: {"room": "R"}, child: {"room": "R"}}
    assert graph["disjoint"] and before
    role = runtime.sources[child].role
    epoch = runtime.epochs[role]
    hass.states.async_remove(child)
    hass.states.async_set(child, "100", ENERGY)
    await hass.async_block_till_done()
    assert not runtime.active_equipment_graph()[0]["disjoint"]
    await complete(hass, await hass.config_entries.options.async_init(entry.entry_id), sources,
                   advanced={"history_days": 0}, options=True)
    assert entry.runtime_data.epochs[role] != epoch
    assert not entry.runtime_data.active_equipment_graph()[0]["disjoint"]
    opts, ident = await finance_options(hass, entry, sources)
    # Submitting a prefilled graph without ticking its new attestation is not a reconfirmation.
    assert (await opts.async_configure(ident, {"budget": "80", "equipment_graph": graph_input}
                                       ))["type"] == "create_entry"
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    assert not runtime.active_equipment_graph()[0]["disjoint"]
    assert runtime.finance_plan["start"] == "2026-01-01"
    assert runtime.finance_plan["payments"][0]["amount"] == "150"
    assert runtime.finance_plan["budget"] == "80"
    opts, ident = await finance_options(hass, entry, sources)
    assert (await opts.async_configure(ident, {"equipment_graph": graph_input, "confirm_graph": True}
                                       ))["type"] == "create_entry"
    await hass.async_block_till_done()
    assert entry.runtime_data.active_equipment_graph()[0]["disjoint"]
    assert entry.runtime_data.active_equipment_graph()[1] != before


async def test_actual_admin_permissions_and_anonymized_diagnostics(setup_ha):
    hass, url = await setup_ha()
    admin = await token(hass, "Synthetic Admin", GROUP_ID_ADMIN)
    viewer = await token(hass, "Synthetic Viewer", None)
    sensor = "sensor.test_restricted_input"
    hass.states.async_set(sensor, "987654.321", {**ENERGY, "friendly_name": "Sensitive fixture address"})
    async with ClientSession() as session:
        assert not any(state["entity_id"] == sensor for state in (
            await command(session, url, viewer, {"type": "get_states"}))["result"])
        form_url = url + "/api/config/config_entries/flow"
        admin_headers = {"Authorization": f"Bearer {admin}"}
        viewer_headers = {"Authorization": f"Bearer {viewer}"}
        async with session.post(form_url, headers=viewer_headers, json={"handler": "eleconomy"}) as r:
            assert r.status in (401, 403)
        async with session.post(form_url, headers=admin_headers, json={"handler": "eleconomy"}) as r:
            assert r.status == 200
            form = await r.json()
        assert {field["name"] for field in form["data_schema"]} == {"mode"}
        for data, step in (({"mode": "local"}, "general"), ({"energy": sensor, "confirm": True}, "equipment"),
                           ({}, "contract"), ({"regime": "base"}, "initial_prices_base"), ({}, "extras"), ({}, "history"),
                           ({}, "review_local_grid_import_base"), ({"next": "create"}, None)):
            async with session.post(f'{form_url}/{form["flow_id"]}', headers=admin_headers, json=data) as r:
                assert r.status == 200
                form = await r.json()
            assert form.get("step_id") == step
        assert form["type"] == "create_entry"
        entry, = hass.config_entries.async_entries("eleconomy")
        await hass.async_block_till_done()
        async with session.post(form_url, headers=viewer_headers,
                                json={"handler": "eleconomy", "entry_id": entry.entry_id}) as r:
            assert r.status in (401, 403)
        async with session.post(url + "/api/config/config_entries/options/flow", headers=viewer_headers,
                                json={"handler": entry.entry_id}) as r:
            assert r.status in (401, 403)
        for language in ("fr", "en"):
            translations = await async_get_translations(hass, language, "config", ["eleconomy"])
            assert "component.eleconomy.config.step.general.data.energy" in translations
        msg = {"type": "eleconomy/history", "entry_id": entry.entry_id}
        rejected = await command(session, url, viewer, msg)
        assert not rejected["success"] and rejected["error"]["code"] == "unauthorized"
        permitted = await command(session, url, admin, msg)
        assert permitted["success"] and permitted["result"]["power"] is None
        relative = f"/api/diagnostics/config_entry/{entry.entry_id}"
        async with session.get(url + relative, headers=viewer_headers) as response:
            assert response.status in (401, 403)
        async with session.get(url + relative, headers=admin_headers) as response:
            assert response.status == 200
            exported = await response.json(content_type=None)
            for value in (sensor, "987654.321", "Sensitive fixture address", hass.config.config_dir):
                assert value not in json.dumps(exported["data"])
            assert set(exported["data"]) == {
                "versions", "loaded", "operation", "storage", "history", "sources",
            }
            assert exported["data"]["storage"]["schema"] == 3
            assert exported["data"]["storage"]["quick_check"] == "ok"
        old = entry.runtime_data
        async with session.post(form_url, headers=admin_headers,
                                json={"handler": "eleconomy", "entry_id": entry.entry_id}) as r:
            assert r.status == 200
            form = await r.json()
        assert form["step_id"] == "reconfigure"
        for data, step in (({"mode": "local"}, "source_details"),
                           ({"energy": sensor, "confirm": True}, "tariffs"), ({}, "advanced"),
                           ({"history_days": 0, "half_days": 15}, None)):
            async with session.post(f'{form_url}/{form["flow_id"]}', headers=admin_headers, json=data) as r:
                assert r.status == 200
                form = await r.json()
            assert form.get("step_id") == step
        assert form["type"] == "abort" and form["reason"] == "reconfigure_successful"
        await hass.async_block_till_done()
        assert hass.config_entries.async_entries("eleconomy") == [entry]
        assert entry.runtime_data is not old and entry.runtime_data.store.policy.half_days == 15
        assert old.stopping.is_set() and old.worker.done()
        await hass.config_entries.async_remove(entry.entry_id)
        removed = await command(session, url, admin, msg)
        assert not removed["success"] and removed["error"]["code"] == "not_found"


@pytest.mark.parametrize("selection", ("none", "individual", "all"))
async def test_read_only_energy_preferences_after_restart(setup_ha, selection):
    from homeassistant.components.energy.data import async_get_manager

    hass, _ = await setup_ha(energy=True)
    manager = await async_get_manager(hass)
    if selection != "none":
        await manager.async_update({"device_consumption": [
            {"stat_consumption": "sensor.kettle", "name": "Synthetic kettle"},
            {"stat_consumption": "sensor.laundry", "name": "Synthetic laundry"},
            {"stat_consumption": "sensor.main"},
            {"stat_consumption": "sensor.child", "included_in_stat": "sensor.kettle"},
            {"stat_consumption": "external:unavailable"},
        ]})
    hass, _ = await setup_ha(restart_from=hass, energy=True)
    for item in ("main", "kettle", "laundry", "child"):
        hass.states.async_set("sensor." + item, "1", ENERGY)
    manager = await async_get_manager(hass)
    before = deepcopy(manager.data)
    mgr = hass.config_entries.flow
    ident = (await init(hass))["flow_id"]
    await mgr.async_configure(ident, {"mode": "local"})
    with (patch.object(manager, "async_update", side_effect=AssertionError),
          patch.object(manager._store, "async_save", side_effect=AssertionError),
          patch.object(manager._store, "async_delay_save", side_effect=AssertionError)):
        result = await mgr.async_configure(ident, {"energy": "sensor.main", "confirm": True})
        assert result["step_id"] == "equipment" and not result["errors"]
        expected = ("0", "0") if selection == "none" else ("5", "2")
        assert result["description_placeholders"] == dict(zip(("detected", "compatible"), expected))
        chosen = ({"from_energy": ["sensor.kettle"]} if selection == "individual" else
                  {"select_all": True} if selection == "all" else {})
        assert (await mgr.async_configure(ident, chosen))["step_id"] == "contract"
        assert not hass.config_entries.async_entries("eleconomy")
        await mgr.async_configure(ident, {"regime": "base"})
        await mgr.async_configure(ident, {})
        await mgr.async_configure(ident, {})
        await mgr.async_configure(ident, {"history_range": "none"})
        done = await mgr.async_configure(ident, {"next": "create"})
        assert done["type"] is FlowResultType.CREATE_ENTRY, done
        expected_equipment = {"none": [], "individual": ["sensor.kettle"],
                              "all": ["sensor.kettle", "sensor.laundry"]}
        assert done["result"].data.get("equipment", []) == expected_equipment[selection]
        assert before == manager.data


async def test_actual_recorder_repeated_import(setup_ha):
    from functools import partial

    hass, _ = await setup_ha(recorder=True)
    from custom_components.eleconomy.recorder_port import fetch
    from custom_components.eleconomy.sources import recorder_identity_since

    # Recorder read only returns rows from the recorder run. Use the actual elapsed
    # current day, which beta.5 now also recovers without an explicit repair.
    registry = er.async_get(hass)
    record = registry.async_get_or_create("sensor", "test", "recorder", suggested_object_id="recorder_counter")
    entity = record.entity_id
    hass.states.async_set(entity, "100", ENERGY)
    await asyncio.sleep(.04)
    hass.states.async_set(entity, "100.0001", ENERGY)
    recorder = get_instance(hass)
    await recorder.async_block_till_done()
    await recorder.async_add_executor_job(lambda: None)
    day = dt_util.utcnow().date()
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 1})
    runtime = entry.runtime_data
    source = runtime.sources[entity]
    since = recorder_identity_since(hass, source)
    snapshot = await recorder.async_add_executor_job(
        fetch, hass, source, runtime.store.policy, day, ZoneInfo("UTC"), True, since,
    )
    assert len(snapshot["recorder"]) == 1
    delta = snapshot["recorder"][0].value
    epoch = runtime.epochs["energy"]
    replay = partial(runtime.store.import_day, epoch, day, "recorder", snapshot["recorder"], bootstrap_since=since)
    row = await fresh(runtime, delta, day=day)
    assert row["total"]["origin"] == "recorder"
    assert not await hass.async_add_executor_job(replay)
    assert not await hass.async_add_executor_job(replay)
    row = await fresh(runtime, delta, day=day)
    assert row["total"]["origin"] == "recorder"
    assert await recorder.async_add_executor_job(
        fetch, hass, source, runtime.store.policy, day, ZoneInfo("UTC"), True, since,
    ) == snapshot


async def test_real_recorder_long_term_statistics_and_scheduled_replay(setup_ha):
    hass, _ = await setup_ha(recorder=True)
    at = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    record = er.async_get(hass).async_get_or_create("sensor", "test", "stat", suggested_object_id="stat_counter")
    # Synthetic historic association, older than every statistic in the fixture.
    for field in ("created_at", "modified_at"):
        object.__setattr__(record, field, at - timedelta(days=3))
    entity = record.entity_id
    hass.states.async_set(entity, "100", ENERGY)
    # Seed hourly Recorder fixtures, not a feature or write pathway of Eleconomy.
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None,
        "source": "recorder", "statistic_id": entity, "unit_of_measurement": "kWh", "unit_class": "energy",
    }, [{"start": at + timedelta(hours=h), "sum": 100 + h, "state": 100 + h} for h in range(-1, 24)])
    await get_instance(hass).async_block_till_done()
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 1})
    row = await fresh(entry.runtime_data, Decimal(24), day=at.date())
    assert row["total"]["origin"] == "statistics"
    assert row["total"]["coverage"] == 0
    assert row["total"]["quality"] == "recorder_unverified"


async def test_real_recorder_does_not_import_previous_registry_owner(setup_ha):
    from custom_components.eleconomy.recorder_port import fetch
    from custom_components.eleconomy.sources import recorder_identity_since

    hass, _ = await setup_ha(recorder=True)
    registry = er.async_get(hass)
    old = registry.async_get_or_create("sensor", "test", "old_counter", suggested_object_id="same_name")
    entity = old.entity_id
    hass.states.async_set(entity, "10", ENERGY)
    await asyncio.sleep(.025)
    hass.states.async_set(entity, "10.0001", ENERGY)
    recorder = get_instance(hass)
    await recorder.async_block_till_done()
    registry.async_remove(entity)
    hass.states.async_remove(entity)
    new = registry.async_get_or_create("sensor", "test", "new_counter", suggested_object_id="same_name")
    assert new.entity_id == entity and new.id != old.id
    hass.states.async_set(entity, "200", ENERGY)
    await asyncio.sleep(.025)
    hass.states.async_set(entity, "200.0002", ENERGY)
    await recorder.async_block_till_done()
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 1})
    runtime = entry.runtime_data
    source = runtime.sources[entity]
    since = recorder_identity_since(hass, source)
    snapshot = await recorder.async_add_executor_job(
        fetch, hass, source, runtime.store.policy, dt_util.utcnow().date(), runtime.store.zone, True, since,
    )
    assert [span.value for span in snapshot["recorder"]] == [Decimal("0.0002")]


async def test_unregistered_removal_persists_across_reload_until_explicit_confirmation(setup_ha):
    hass, _ = await setup_ha()
    entity = "sensor.unregistered"
    hass.states.async_set(entity, "200", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    runtime = entry.runtime_data
    old = runtime.epochs["energy"]
    hass.states.async_remove(entity)
    hass.states.async_set(entity, "400", ENERGY)
    assert entity in runtime.invalid
    assert await hass.config_entries.async_reload(entry.entry_id)
    runtime = entry.runtime_data
    assert entity in runtime.invalid and runtime.epochs["energy"] == old
    from custom_components.eleconomy.sensor import CollectionStatus
    status = CollectionStatus(entry)
    await status.async_update()
    assert status.native_value == "degraded"
    options = await hass.config_entries.options.async_init(entry.entry_id)
    await complete(hass, options, {"energy": entity}, advanced={"history_days": 0}, options=True)
    assert entity not in entry.runtime_data.invalid and entry.runtime_data.epochs["energy"] != old


async def test_real_recorder_replays_tempo_tariff_day_in_paris_not_ha_zone(setup_ha, monkeypatch):
    from custom_components.eleconomy.engine.model import TEMPO_ZONE, bounds, instant, stamp
    from custom_components.eleconomy.runtime import Runtime

    # One civil day of history contains the last tariff day only after
    # the Paris relay. Keep imported hours in the past whatever the wall clock.
    now = dt_util.utcnow().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=1)
    monkeypatch.setattr(Runtime, "now", staticmethod(lambda: stamp(now)))
    hass, _ = await setup_ha(recorder=True)  # civil zone is UTC
    relay = now.astimezone(TEMPO_ZONE) - timedelta(hours=6, days=1)
    day = relay.date()
    start, end = map(instant, bounds(day, TEMPO_ZONE, 6))
    registry = er.async_get(hass)
    record = registry.async_get_or_create("sensor", "test", "blue_hp", suggested_object_id="blue_hp")
    for field in ("created_at", "modified_at"):
        object.__setattr__(record, field, start - timedelta(days=3))
    hass.states.async_set(record.entity_id, "100", ENERGY)
    hass.states.async_set("sensor.total", "1", ENERGY)
    length = int((end - start).total_seconds() // 3600)
    async_import_statistics(hass, {
        "has_sum": True, "mean_type": StatisticMeanType.NONE, "name": None,
        "source": "recorder", "statistic_id": record.entity_id,
        "unit_of_measurement": "kWh", "unit_class": "energy",
    }, [{"start": start + timedelta(hours=h), "sum": 100 + h, "state": 100 + h}
        for h in range(-1, length)])
    await get_instance(hass).async_block_till_done()
    entry = await complete(hass, await init(hass), {"energy": "sensor.total", "regime": "tempo"},
                           advanced={"history_days": 1}, tariffs={"blue_hp": record.entity_id})
    runtime = entry.runtime_data
    if not runtime.history_task.done():
        await asyncio.wait_for(asyncio.shield(runtime.history_task), 15)
    result = await hass.async_add_executor_job(runtime.store.detail, day, runtime.scope)
    tariff, = result["tariff_day"]
    assert tariff["start"] == stamp(start) and start.hour in (4, 5)
    assert tariff["origin"] == "statistics" and Decimal(tariff["value"]) == length
    assert tariff["coverage"] == 0


async def test_stale_options_confirmation_does_not_authorize_replacement(setup_ha):
    hass, _ = await setup_ha()
    entity = "sensor.generic"
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    runtime = entry.runtime_data
    old_epoch = runtime.epochs["energy"]
    manager = hass.config_entries.options
    flow = await options_sources(hass, entry.entry_id)
    ident = flow["flow_id"]
    assert (await manager.async_configure(ident, {"confirm": True, "energy": entity}))["step_id"] == "tariffs"
    assert (await manager.async_configure(ident, {}))["step_id"] == "advanced"
    hass.states.async_remove(entity)
    hass.states.async_set(entity, "400", ENERGY)
    async with asyncio.timeout(5):
        while not await hass.async_add_executor_job(runtime.store.suspended_roles):
            await asyncio.sleep(.025)
    refused = await manager.async_configure(ident, {"history_days": 0})
    assert refused["step_id"] == "source_details" and refused["errors"] == {"base": "source_changed"}
    assert entry.runtime_data is runtime and runtime.epochs["energy"] == old_epoch
    await complete(hass, refused, {"energy": entity}, advanced={"history_days": 0}, options=True)
    assert entry.runtime_data.epochs["energy"] != old_epoch
    assert not await hass.async_add_executor_job(entry.runtime_data.store.suspended_roles)


async def test_second_disappearance_revokes_confirmation_for_same_entity(setup_ha):
    hass, _ = await setup_ha()
    entity = "sensor.generic"
    hass.states.async_set(entity, "100", ENERGY)  # A
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    runtime = entry.runtime_data
    old_epoch = runtime.epochs["energy"]
    await report_delta(hass, entity, "100", "100.0001")
    old_history = await fresh(runtime, Decimal("0.0001"))
    hass.states.async_remove(entity)
    hass.states.async_set(entity, "200", ENERGY)  # B
    first = await wait_suspension(runtime)
    manager, ident = await advance_options(hass, entry, entity)
    hass.states.async_remove(entity)
    hass.states.async_set(entity, "200", ENERGY)  # C, same ID, metadata and value as B
    refused = await manager.async_configure(ident, {"history_days": 0})
    assert refused["type"] is FlowResultType.FORM, refused["type"]
    assert refused["step_id"] == "source_details" and refused["errors"] == {"base": "source_changed"}
    assert entry.runtime_data is runtime and runtime.epochs["energy"] == old_epoch
    await wait_suspension(runtime, after=first)
    await report_delta(hass, entity, "900", "900.0100")  # not attributed while awaiting C
    assert await fresh(runtime, Decimal("0.0001")) == old_history
    await complete(hass, refused, {"energy": entity}, advanced={"history_days": 0}, options=True)
    rt = entry.runtime_data
    assert rt.epochs["energy"] != old_epoch
    await report_delta(hass, entity, "900.0100", "900.0102")
    async with asyncio.timeout(5):
        while True:
            rt.tick = True
            rt.wake.set()
            day = await hass.async_add_executor_job(rt.store.day, dt_util.utcnow().date(), rt.scope)
            if day and not day.get("pending") and len(day.get("local", ())) == 2:
                break
            await asyncio.sleep(.025)
    values = {row["epoch"]: Decimal(row["value"]) for row in day["local"]}
    assert values == {old_epoch: Decimal("0.0001"), rt.epochs["energy"]: Decimal("0.0002")}
    assert Decimal(day["total"]["value"]) in values.values()  # never add the incarnations
    assert next(row for row in day["local"] if row["epoch"] == old_epoch) == old_history["local"][0]


async def report_delta(hass, entity, baseline, next_value):
    hass.states.async_set(entity, baseline, ENERGY)
    await asyncio.sleep(.025)
    hass.states.async_set(entity, next_value, ENERGY)


async def wait_suspension(runtime, *, after=-1):
    async with asyncio.timeout(5):
        while True:
            values = await runtime.hass.async_add_executor_job(runtime.store.suspensions)
            if values.get("energy", -1) > after:
                return values["energy"]
            await asyncio.sleep(.025)


async def advance_options(hass, entry, entity):
    manager = hass.config_entries.options
    ident = (await options_sources(hass, entry.entry_id))["flow_id"]
    assert (await manager.async_configure(ident, {"confirm": True, "energy": entity}))["step_id"] == "tariffs"
    assert (await manager.async_configure(ident, {}))["step_id"] == "advanced"
    return manager, ident


async def test_multiple_stale_forms_then_technical_reload_preserve_suspension(setup_ha):
    hass, _ = await setup_ha()
    entity = "sensor.generic"
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    runtime = entry.runtime_data
    epoch = runtime.epochs["energy"]
    barrier = -1
    for _ in range(3):
        manager, ident = await advance_options(hass, entry, entity)
        hass.states.async_remove(entity)
        hass.states.async_set(entity, "100", ENERGY)
        assert (await manager.async_configure(ident, {"history_days": 0}))["errors"] == {"base": "source_changed"}
        barrier = await wait_suspension(runtime, after=barrier)
        manager.async_abort(ident)
    manager, ident = await advance_options(hass, entry, entity)
    assert await hass.config_entries.async_reload(entry.entry_id)
    refused = await manager.async_configure(ident, {"history_days": 0})
    assert refused["step_id"] == "source_details" and refused["errors"] == {"base": "source_changed"}
    assert entry.runtime_data.epochs["energy"] == epoch and entity in entry.runtime_data.invalid
    await complete(hass, refused, {"energy": entity}, advanced={"history_days": 0}, options=True)
    approved = entry.runtime_data.epochs
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.runtime_data.epochs == approved and not entry.runtime_data.invalid


@pytest.mark.parametrize("at_commit", [False, True], ids=["before_sqlite_configure", "after_sqlite_configure"])
async def test_disappearance_during_runtime_handoff_is_fenced(setup_ha, at_commit):
    hass, _ = await setup_ha()
    entity = "sensor.generic"
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    old = entry.runtime_data
    hass.states.async_remove(entity)
    hass.states.async_set(entity, "100", ENERGY)
    first = await wait_suspension(old)
    manager, ident = await advance_options(hass, entry, entity)
    store_type = type(old.store)
    configure = store_type.configure
    initialize = store_type.initialize
    entered, finish = asyncio.Event(), Event()

    def gate_after(store, *args):
        result = configure(store, *args)
        hass.loop.call_soon_threadsafe(entered.set)
        assert finish.wait(5)
        return result

    def gate_before(store, *args):
        hass.loop.call_soon_threadsafe(entered.set)
        assert finish.wait(5)
        initialize(store, *args)

    attr, gate = ("configure", gate_after) if at_commit else ("initialize", gate_before)
    with patch.object(store_type, attr, gate):
        result = await manager.async_configure(ident, {"history_days": 0})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        try:
            async with asyncio.timeout(5):
                await entered.wait()
            assert old.stopping.is_set()  # runtime detached, replacement during handoff
            hass.states.async_remove(entity)
            hass.states.async_set(entity, "100", ENERGY)
        finally:
            finish.set()
        await hass.async_block_till_done()
    runtime = entry.runtime_data
    assert runtime is not old and entity in runtime.invalid
    if not at_commit:
        assert runtime.epochs == old.epochs  # obsolete proof did not even open an epoch
    await wait_suspension(runtime, after=first)
    await report_delta(hass, entity, "100", "100.0001")
    assert await hass.config_entries.async_reload(entry.entry_id)
    runtime = entry.runtime_data
    assert entity in runtime.invalid
    assert await hass.async_add_executor_job(runtime.store.day, dt_util.utcnow().date(), runtime.scope) is None


async def test_ha_restart_invalidates_pending_proof_and_preserves_history(setup_ha):
    hass, _ = await setup_ha()
    entity = "sensor.generic"
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    runtime = entry.runtime_data
    await report_delta(hass, entity, "100", "100.0001")
    original = await fresh(runtime, Decimal("0.0001"))
    hass.states.async_remove(entity)
    hass.states.async_set(entity, "400", ENERGY)
    first = await wait_suspension(runtime)
    _, ident = await advance_options(hass, entry, entity)
    # Do not let the next invalidation flush before asking real Core to stop.
    hass.states.async_remove(entity)
    hass.states.async_set(entity, "400", ENERGY)
    replacement_time = runtime.invalid_since[entity]
    async def verify_shutdown_flush():
        assert runtime.worker.done() and not runtime.worker.cancelled()
        persisted = await asyncio.to_thread(runtime.store.suspensions)
        assert persisted["energy"] == replacement_time > first

    new_hass, _ = await setup_ha(restart_from=hass, after_stop=verify_shutdown_flush)
    with pytest.raises(UnknownFlow):
        await new_hass.config_entries.options.async_configure(ident, {"history_days": 0})
    persisted_suspension = await new_hass.async_add_executor_job(runtime.store.suspensions)
    assert persisted_suspension["energy"] >= replacement_time > first
    entry = new_hass.config_entries.async_get_entry(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED
    rt = entry.runtime_data
    assert rt.epochs == runtime.epochs and entity in rt.invalid
    new_hass.states.async_set(entity, "700", ENERGY)
    assert await fresh(rt, Decimal("0.0001")) == original
    options = await new_hass.config_entries.options.async_init(entry.entry_id)
    await complete(new_hass, options, {"energy": entity}, advanced={"history_days": 0}, options=True)
    assert not entry.runtime_data.invalid and entry.runtime_data.epochs != runtime.epochs


async def test_registered_source_keeps_epoch_on_normal_reload_and_restart(setup_ha):
    hass, _ = await setup_ha()
    record = er.async_get(hass).async_get_or_create("sensor", "test", "registered")
    entity = record.entity_id
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    epochs = entry.runtime_data.epochs
    await report_delta(hass, entity, "100", "100.0001")
    assert await fresh(entry.runtime_data, Decimal("0.0001"))
    assert await hass.config_entries.async_reload(entry.entry_id)
    new_hass, _ = await setup_ha(restart_from=hass)
    entry = new_hass.config_entries.async_get_entry(entry.entry_id)
    assert entry.runtime_data.epochs == epochs and not entry.runtime_data.invalid
    await report_delta(new_hass, entity, "999", "999.0002")  # no delta across the shutdown
    assert await fresh(entry.runtime_data, Decimal("0.0003"))


async def test_replacement_during_initial_approval_is_also_rejected(setup_ha):
    hass, _ = await setup_ha()
    entity = "sensor.generic"
    hass.states.async_set(entity, "100", ENERGY)
    manager = hass.config_entries.flow
    ident = (await prepare_initial(hass, await init(hass), {"energy": entity}))["flow_id"]
    hass.states.async_remove(entity)
    hass.states.async_set(entity, "100", ENERGY)
    refused = await manager.async_configure(ident, {"next": "create"})
    assert refused["step_id"] == "user" and refused["errors"] == {"base": "source_changed"}
    assert not hass.config_entries.async_entries("eleconomy")
    entry = await complete(hass, refused, {"energy": entity}, advanced={"history_days": 0})
    assert not entry.runtime_data.invalid


async def test_fresh_confirmation_after_replacement_while_unloaded_opens_new_epoch(setup_ha):
    hass, _ = await setup_ha()
    entity = "sensor.generic"
    hass.states.async_set(entity, "100", ENERGY)
    entry = await complete(hass, await init(hass), {"energy": entity}, advanced={"history_days": 0})
    old = entry.runtime_data
    before_epoch = old.epochs["energy"]
    await report_delta(hass, entity, "100", "100.0001")
    before = await fresh(old, Decimal("0.0001"))
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    hass.states.async_remove(entity)
    hass.states.async_set(entity, "100.0001", ENERGY)
    options = await hass.config_entries.options.async_init(entry.entry_id)
    await complete(hass, options, {"energy": entity}, advanced={"history_days": 0}, options=True)
    if entry.state is ConfigEntryState.NOT_LOADED:
        assert await hass.config_entries.async_setup(entry.entry_id)
    rt = entry.runtime_data
    assert not rt.invalid
    assert rt.epochs["energy"] != before_epoch
    hass.states.async_set(entity, "900", ENERGY)
    assert await fresh(rt, Decimal("0.0001")) == before
    await asyncio.sleep(.025)
    hass.states.async_set(entity, "900.0002", ENERGY)
    async with asyncio.timeout(5):
        while True:
            rt.tick = True
            rt.wake.set()
            day = await hass.async_add_executor_job(rt.store.day, dt_util.utcnow().date(), rt.scope)
            if day and not day.get("pending") and len(day.get("local", ())) == 2:
                break
            await asyncio.sleep(.025)
    values = {row["epoch"]: Decimal(row["value"]) for row in day["local"]}
    assert values == {before_epoch: Decimal("0.0001"), rt.epochs["energy"]: Decimal("0.0002")}
    assert Decimal(day["total"]["value"]) in values.values()
