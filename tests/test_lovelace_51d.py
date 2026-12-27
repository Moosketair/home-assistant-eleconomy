"""Use the documented YAML, native editors and real Chromium on a synthetic Core."""

import asyncio
from datetime import timedelta
from decimal import Decimal
import json
import os
from pathlib import Path

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_READ_ONLY
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml

from custom_components.eleconomy.engine.model import HOUR, Span, bounds
from custom_components.eleconomy.nucleus.proofs import cell
from custom_components.eleconomy.nucleus.store import Change
from tests.test_ha import ENERGY, POWER, command, complete, finance_options, init, setup_ha
from tests.test_ui import browser_tokens

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.ha
@pytest.mark.asyncio
async def test_lovelace_collection(setup_ha):
    if not (captures:=os.environ.get("ELECONOMY_CAPTURE_DIR")):
        pytest.skip("Set ELECONOMY_CAPTURE_DIR in the isolated Chromium recipe")
    hass,url=await setup_ha(recorder=True,history=True,browser=True)
    reg=er.async_get(hass)
    power,energy,parent,child,peer_a,peer_b=[reg.async_get_or_create("sensor","fixture",f"d_{key}").entity_id
                               for key in ("power","energy","parent","child","peer_a","peer_b")]
    for entity in (energy,parent,child,peer_a,peer_b):
        hass.states.async_set(entity,"1000",ENERGY)
    hass.states.async_set(power,"985",POWER)
    today=dt_util.utcnow().date()
    day=timedelta(days=1)
    first=today-65*day
    settings={"energy":energy,"power":power,"equipment":[parent,child,peer_a,peer_b],"regime":"hphc"}
    entry=await complete(hass,await init(hass),settings)
    flow, ident=await finance_options(hass,entry,settings)
    result=await flow.async_configure(ident,{
        "supplier":"Laboratoire synthétique","effective":str(first),
        "monthly_subscription":"18.60","confirm_ttc":True,"eur_hc":".139","eur_hp":".278",
        "hc":[{"start":"00:00","end":"08:00"}],
    })
    assert result["type"]=="create_entry",result.get("errors",result)
    await hass.async_block_till_done()
    flow, ident=await finance_options(hass,entry,settings)
    billing_start=today-38*day
    billing_end=today+27*day
    result=await flow.async_configure(ident, {
        "budget":"120","payment_plan":{"start":str(billing_start),"end":str(billing_end),"monthly":"20",
           "payments":[{"date":str(today-20*day),"status":"paid","amount":"20"},
                       {"date":str(today+10*day),"status":"planned"}]},
        "confirm_graph":True,"equipment_graph":{"disjoint":True,"devices":[
            {"entity":parent,"room":"Atelier","category":"Synthétique"},
            {"entity":child,"room":"Atelier","parent":parent},
            {"entity":peer_a},{"entity":peer_b},
        ]},
    })
    assert result["type"]=="create_entry",result.get("errors",result)
    await hass.async_block_till_done()
    opt=hass.config_entries.options
    ident=(await opt.async_init(entry.entry_id))["flow_id"]
    await opt.async_configure(ident,{"next_step_id":"payments_only"})
    assert (await opt.async_configure(ident,{
        "billing_period":{"confirm_billing_link":True,"next_count":11},
    }))["type"]=="create_entry"
    runtime=entry.runtime_data

    def seed():
        srcs=runtime.sources
        roles=[srcs[id_].role for id_ in (energy,parent,child,peer_a,peer_b)]
        for i in range((today-first).days+1):
            date=first+i*day
            a,b=bounds(date,runtime.store.zone)
            end=min(b,runtime.now())
            if date!=today:
                runtime.store.close(b,era=runtime.store.era())
            for idx,role in enumerate(roles):
                epoch=runtime.epochs[role]
                if idx==0 and date==today-day:
                    scope,series=runtime.store.series(epoch,"direct")
                    pivot=a+8*HOUR
                    change=Change(scope,date,series,(cell(pivot-HOUR//12,pivot+HOUR//12,Decimal(1),index=True),))
                    assert runtime.store.apply((change,),runtime.store.ticket((change,)))
                    continue
                edges=[a,a+8*HOUR,b] if date<today-2*day else [*range(a,b,HOUR//2),b]
                parts=[Span(s,min(t,end),Decimal(9+i%6)/(idx+1)*Decimal(min(t,end)-s)/Decimal(b-a))
                       for s,t in zip(edges,edges[1:]) if s<end]
                if parts:
                    # The card fixture supplies published synthetic readings.
                    # A span alone is not a historical Recorder frontier.
                    scope,series=runtime.store.series(epoch)
                    change=Change(scope,date,series,tuple(cell(p.start,p.end,p.value) for p in parts))
                    assert runtime.store.apply((change,),runtime.store.ticket((change,)))

    await hass.async_add_executor_job(seed)
    for watts in ("930","960","990","985"):
        hass.states.async_set(power,watts,POWER)
        await asyncio.sleep(.035)

    admin=await browser_tokens(hass,url,"Visuel 5.1.D",GROUP_ID_ADMIN)
    viewer=await browser_tokens(hass,url,"Visuel lecture 5.1.D",GROUP_ID_READ_ONLY)
    doc=load_yaml(ROOT/"docs/lovelace-51d.yaml")
    left=doc["sections"][0]["cards"]
    compact={"type":"custom:eleconomy-live-card","title":"Compact","show_link":False,"show_icon":False,
             "indicators":["power"],"grid_options":{"columns":3,"rows":1}}
    empty={"type":"custom:eleconomy-budget-card","title":"Vide","show_title":False,"show_icon":False,
           "indicators":[],"grid_options":{"columns":4,"rows":"auto"}}
    old={"type":"custom:eleconomy-card","preset":"consumption","title":"Carte antérieure","graph":False}
    sizes={"type":"sections","title":"Formats","path":"formats","sections":[{"type":"grid","cards":[compact,
        {**left[0],"title":"Large et basse","indicators":["tariff","price","hourly_cost"],"show_link":False,
         "grid_options":{"columns":9,"rows":2}},
        {**left[2],"title":"Étroite et haute","show_link":False,"grid_options":{"columns":4,"rows":6}},
        {**left[2],"title":"Grand graphique","unit":"kWh","grid_options":{"columns":8,"rows":6}},
        empty,old,
    ]}]}
    selected=[runtime.sources[id_].scope for id_ in (parent,child,peer_a,peer_b)]
    charge={"type":"masonry","title":"Charge","path":"charge","cards":[compact,*[
        {"type":"custom:eleconomy-equipment-card","period":"year","asset":asset,
         "indicators":["spending","consumption"]} for asset in selected
    ]]}
    overall={"views":[doc,sizes,charge,{"title":"Sans cartes","path":"vide","cards":[{"type":"markdown","content":"Témoin"}]}]}
    async with ClientSession() as session:
        async def send(payload):
            result=await command(session,url,admin["access_token"],payload)
            assert result["success"],result
            return result["result"]
        await send({"type":"http/config/promote"})
        await send({"type":"lovelace/dashboards/create","url_path":"eleconomy-cartes",
                    "title":"Cartes 5.1.D","require_admin":False})
        await send({"type":"lovelace/config/save","url_path":"eleconomy-cartes","config":overall})
        assert await send({"type":"lovelace/config","url_path":"eleconomy-cartes"})==overall

    proc=await asyncio.create_subprocess_exec("node", str(ROOT/"frontend/test/lovelace-51d.mjs"),
        env={**os.environ,"ELECONOMY_D_CAPTURES":str(Path(captures)/"51d")},
        stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
    try:
        out,_=await asyncio.wait_for(proc.communicate(json.dumps({
            "url":url,"admin":admin,"viewer":viewer,"entry":entry.entry_id,"power":power,"attrs":POWER,
        }).encode()),timeout=125)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    print(out.decode())
    assert proc.returncode==0
