"""Real Core registry, ACL and passage of civil intervals for native projections."""

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_READ_ONLY
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.eleconomy.engine.model import HOUR, Source, Span, bounds
from custom_components.eleconomy.engine.forecast import plan_settings, update_payment_plan
from custom_components.eleconomy.entity_data import _forecast_values, _period_values, catalogue, read_values
from custom_components.eleconomy.nucleus.imports import Imports
from custom_components.eleconomy.ui_equipment import Asset
from tests.test_finance import build, contract, import_day
from tests.test_ha import ENERGY, POWER, command, complete, finance_options, init, setup_ha, token

pytestmark = [pytest.mark.asyncio, pytest.mark.ha]
ONE_DAY = timedelta(days=1)


async def until(check):
    async with asyncio.timeout(10):
        while not check():
            await asyncio.sleep(.035)


async def test_native_selection_with_permissions_and_restart(setup_ha, monkeypatch):
    hass, url = await setup_ha(recorder=True, history=True)
    registry = er.async_get(hass)
    energy = registry.async_get_or_create("sensor", "fixture", "electric").entity_id
    power = registry.async_get_or_create("sensor", "fixture", "active").entity_id
    hass.states.async_set(energy, "23", ENERGY)
    hass.states.async_set(power, "430", POWER)
    settings = {"energy": energy, "power": power, "regime": "base"}
    entry = await complete(hass, await init(hass), settings)
    options, flow_id = await finance_options(hass, entry, settings)
    assert (await options.async_configure(flow_id, {
        "supplier": "Laboratory", "effective": str(dt_util.utcnow().date()-ONE_DAY),
        "monthly_subscription": "18", "eur_base": ".21", "confirm_ttc": True,
    }))["type"] == "create_entry"
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    hass.states.async_set(power, "431", POWER)
    admin = await token(hass, "Admin", GROUP_ID_ADMIN)
    reader = await token(hass, "Reader", GROUP_ID_READ_ONLY)

    async with ClientSession() as session:
        async def send(who, action, **opts):
            return await command(session,url,who,{"type":"eleconomy/entities","entry_id":entry.entry_id,
                                                 "action":action,**opts})

        assert not runtime.entity_collection.sensors
        assert not runtime.entity_collection.lanes
        assert (await send(reader,"catalogue",language="en"))["error"]["code"] == "unauthorized"
        assert (await send(reader,"preview",keys=["current_price"]))["error"]["code"] == "unauthorized"
        values = (await send(admin,"catalogue",language="fr"))["result"]
        assert len(values["metrics"]) == 29 and not values["selected"]
        assert next(row for row in values["metrics"] if row["key"]=="cost_today")["name"].startswith("Dépenses")
        keys = {"active_power":True,"current_price":True,"kwh_today":True,"settlement":True}
        assert not (await send(reader,"select",changes=keys,confirm_financial=True))["success"]
        assert not (await send(admin,"select",changes=keys,confirm_financial=False))["success"]
        assert not runtime.entity_collection.sensors
        assert (await send(admin,"preview",keys=["current_price","settlement"]))["result"]["settlement"]["value"] is None
        reply = await send(admin,"select",changes=keys,confirm_financial=True)
        assert reply["success"], reply
        selection = reply["result"]
        ids = {key: row["id"] for key, row in selection.items()}

        def state(key):
            return getattr(hass.states.get(ids[key]), "state", None)

        await until(lambda: state("current_price")=="0.21" and state("active_power") in ("431","431.0"))
        assert state("settlement") == "unknown"
        meter = hass.states.get(ids["kwh_today"])
        assert meter.state in ("unknown","unavailable")
        assert set(meter.attributes).isdisjoint({"state_class","device_class","eur","tariff","cost"})
        all_states = (await command(session,url,reader,{"type":"get_states"}))["result"]
        assert any(row["entity_id"] == ids["current_price"] for row in all_states)
        denied = await command(session,url,reader,{"type":"eleconomy/ui","view":"dashboard"})
        assert denied["error"]["code"] == "unauthorized"
        power_state = hass.states.get(ids["active_power"])
        hass.states.async_set(power,"431",POWER)
        await until(lambda: not runtime.entity_collection.lanes["live"].task)
        assert hass.states.get(ids["active_power"]) is power_state
        hass.states.async_set(power,"unavailable",POWER)
        await until(lambda: state("active_power")=="unavailable")
        hass.states.async_set(power,"500",POWER)
        await until(lambda: state("active_power") in ("500","500.0"))
        from custom_components.eleconomy import sensor as projections
        entered, release = asyncio.Event(), asyncio.Event()

        async def hold_result(rt, lane, selected):
            result = await read_values(rt, lane, selected)
            if lane=="live" and "current_price" in selected:
                entered.set()
                await release.wait()
            return result

        with monkeypatch.context() as patch:
            patch.setattr(projections, "read_values", hold_result)
            runtime.entity_collection.lanes["live"].schedule(0)
            await asyncio.wait_for(entered.wait(), 5)
            try:
                disabled = await send(admin,"select",changes={"current_price":False},confirm_financial=False)
                assert disabled["result"]["current_price"] == {"id":ids["current_price"],"enabled":False}
                await until(lambda: state("current_price") is None)
            finally:
                release.set()
            await until(lambda: runtime.entity_collection.lanes["live"].task is None)
        assert state("current_price") is None
        assert registry.async_get(ids["current_price"]).disabled_by is er.RegistryEntryDisabler.USER

        # A registry rename, HA reload and cold restart preserve the same binding.
        registry.async_update_entity(ids["active_power"],new_entity_id="sensor.fixture_active_projection")
        assert await hass.config_entries.async_reload(entry.entry_id)
        await until(lambda: hass.states.get("sensor.fixture_active_projection") is not None)
        assert hass.states.get(ids["current_price"]) is None
        selected = (await send(admin,"catalogue",language="en"))["result"]["selected"]
        assert selected["active_power"] == {"id":"sensor.fixture_active_projection","enabled":True}
        original_entry_id = entry.entry_id
        hass, url = await setup_ha(restart_from=hass,recorder=True,history=True)
        restored = hass.config_entries.async_get_entry(original_entry_id)
        assert restored.runtime_data.entity_collection.registered("active_power").entity_id == "sensor.fixture_active_projection"
        assert hass.states.get(ids["current_price"]) is None
        admin = await token(hass, "Second admin", GROUP_ID_ADMIN)
        assert (await send(admin,"select",changes={"current_price":True},confirm_financial=True))["result"][
            "current_price"] == selection["current_price"]
        try:
            await until(lambda: state("current_price")=="0.21")
        except TimeoutError:
            preview=await send(admin,"preview",keys=["current_price"])
            pytest.fail(f"{hass.states.get(ids['current_price'])}, {preview}, "
                        f"loaded {list(restored.runtime_data.entity_collection.sensors)}")


async def test_native_periods_preserve_corrections_and_group_roots(tmp_path):
    parent, child = [Source("equipment:"+key,"sensor."+key,key,"energy","equipment:"+key) for key in ("parent","child")]
    store, finance, epochs = build(tmp_path,extra=(parent,child),zone="Europe/Paris")
    assert contract(finance,label="2026-01-01",prices={"base":".25"},monthly="31")
    scope = "grid"
    runtime = SimpleNamespace(store=store,finance=finance,scope=scope)
    last = date(2026,12,31)
    for role, value in (("energy","8"), (parent.role,"4"), (child.role,"1")):
        assert import_day(store,epochs[role],last,[(None,None,value)])
    group = Asset("group:fixture","Kitchen","room:Kitchen")
    all_requests = catalogue(runtime,{group.key:group})
    requests = {k:v for k,v in all_requests.items() if v[0].lane=="period" and not v[1]}
    graph = {"devices":{
        parent.scope: {"include": True,"room":"Kitchen","parent":None},
        child.scope: {"include": True,"room":"Kitchen","parent":parent.scope}},
        "disjoint":True,"reference":scope}
    binding = {p.scope:[epochs[p.role]] for p in (parent,child)}
    now = bounds(last+ONE_DAY,store.zone)[0]
    result = _period_values(runtime,now,requests,(graph,binding))
    assert result["kwh_yesterday"].value == 8
    assert result["cost_yesterday"].value == 3
    assert result["kwh_year"].start == "2027-01-01"
    assert result["kwh_month"].end == "2027-02-01"
    assert result["kwh_today"].value is None and result["kwh_year"].value is None
    assert result["cost_today"].value == 1 and result["cost_today"].quality == "partial"
    assert import_day(store,epochs["energy"],last,[(None,None,"3")],correct=True)
    assert _period_values(runtime,now,requests,(graph,binding))["kwh_yesterday"].value == 3

    # A fully covered prefix is part of the attested root, not a second total.
    for p, q in [(parent,Decimal("2")), (child,Decimal("1"))]:
        store.import_day(epochs[p.role],last+ONE_DAY,"recorder",[Span(now,now+HOUR,q)])
    key=f"{group.key}/asset_kwh_today"
    cost=f"{group.key}/asset_cost_today"
    req={k:all_requests[k] for k in (key,cost)}
    projected=_period_values(runtime,now+2*HOUR,req,(graph,binding))
    assert projected[key].value == 2 and projected[cost].value == Decimal(".50")
    assert _period_values(runtime,now+2*HOUR,req,({**graph,"disjoint":False},binding))[key].value is None


@pytest.mark.parametrize("regime,fields,start_hour,next_hour,category,following",[
    ("base",{"prices":{"base":".20"}},19,None,"base",None),
    ("hphc",{"prices":{"hp":".20","hc":".10"},"hc":"22:00-06:00"},21,22,"hp","hc"),
    ("tempo",{"prices":{"white_hp":".20","white_hc":".10"}},21,22,"white_hp","white_hc"),
])
async def test_native_tariff_projections(tmp_path, regime, fields, start_hour, next_hour, category, following):
    from custom_components.eleconomy.engine.model import instant
    from tests.test_finance import colors

    store, finance, _ = build(tmp_path)
    today=date(2026,12,12)
    contract(finance,regime=regime,**fields)
    if regime=="tempo":
        colors(finance,{str(today):"white"})

    async def execute(func,*args):
        return func(*args)

    start=bounds(today,store.zone)[0]
    clock = [start+start_hour*HOUR]
    rt=SimpleNamespace(store=store,sources={},scope="grid",offpeak_method=None,
        hass=SimpleNamespace(async_add_executor_job=execute),now=lambda:clock[0],
        active_period_status=lambda now:{"category":None,"period_status":"not_configured"})
    requests={k:v for k,v in catalogue(rt,{}).items() if v[0].lane=="live"}
    values, edge = await read_values(rt,"live",requests)
    assert values["current_tariff"].value==category
    assert values["current_price"].value==Decimal(".20")
    assert values["hourly_cost"].value is None
    assert values["next_tariff"].value==(instant(start+next_hour*HOUR) if next_hour else None)
    if edge:
        clock[0]=edge
        values, _ = await read_values(rt,"live",requests)
        assert values["current_tariff"].value==following and values["current_price"].value==Decimal(".10")


async def test_budget_projections_keep_cycle_sign_and_unknown(tmp_path):
    store, finance, epochs=build(tmp_path)
    contract(finance,label="2026-01-01",prices={"base":".20"},monthly="15")
    today=date(2026,1,25)
    now=bounds(today,store.zone)[0]
    runtime=SimpleNamespace(store=store,finance=finance,scope="grid")

    def plan(monthly):
        return plan_settings(update_payment_plan({}, {
            "start":"2026-01-01","end":"2026-02-01",
            "schedule":{"first":"2026-01-26","amount":monthly,"day":26,"count":1},
        },confirm=True))

    empty=_forecast_values(runtime,now,plan("77"))
    assert empty["settlement"].value is None and empty["recommended_payment"].value is None
    for i in range(24):
        import_day(store,epochs["energy"],date(2026,1,1)+i*ONE_DAY,[(None,None,"10")])
    for amount,evidence,expected in [("70","due","7.00"),("80","credit","-3.00"),("77","balanced","0.00")]:
        values=_forecast_values(runtime,now,plan(amount))
        assert (values["settlement"].evidence,values["settlement"].value)==(evidence,expected)
        assert values["settlement"].quality=="estimated"
        assert values["cycle_cost"].value==77


async def test_import_scalar_progress_comes_from_committed_cursor(tmp_path):
    store, _, _=build(tmp_path)
    job=Imports(store)

    async def execute(func,*args):
        return func(*args)

    day=date(2026,11,12)
    runtime=SimpleNamespace(store=store,hass=SimpleNamespace(async_add_executor_job=execute),
        now=lambda:bounds(day,store.zone)[0],configured_history_request={"id":"rec"})
    requests={k:v for k,v in catalogue(runtime,{}).items() if v[0].lane=="import"}
    values, _=await read_values(runtime,"import",requests)
    assert values["import_progress"].value is None
    era=store.era()
    job.start("rec",{"kind":"recorder"},era=era)
    job.plan("rec",[(day,"grid","source"),(day+ONE_DAY,"grid","source")],era=era)
    values, _=await read_values(runtime,"import",requests)
    assert values["import_status"].value=="active" and values["import_progress"].value==0
    job.publish("rec",0,[((),"missing")],store.ticket(()))
    values, _=await read_values(runtime,"import",requests)
    assert values["import_progress"].value==50
    job.publish("rec",1,[((),"missing")],store.ticket(()))
    job.verify("rec",era=era)
    values, _=await read_values(runtime,"import",requests)
    assert values["import_status"].value=="partial" and values["import_progress"].value==100
