"""UI projections, access controls and actual HA browser acceptance."""

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
from time import time
from zoneinfo import ZoneInfo

import pytest

from custom_components.eleconomy.nucleus_ha import HAFinance as Finance
from custom_components.eleconomy.engine.model import HALF, HOUR, Source, Span, bounds
from tests.nucleus_fixture import configure, replace_day, store_at
from custom_components.eleconomy.engine.tariffs import Catalog, Contract, effective_at
from custom_components.eleconomy.ui_data import chart_row, current_terms, device_period, timeline


def test_chart_segments_require_exact_sum_and_preserve_missing():
    row = {"kwh": Decimal("4"), "energy": Fraction("1.23"), "subscription": Fraction(".12"),
           "total": Fraction("1.35"), "categories_kwh": {"hp": Decimal("3")},
           "category_cost": {"hp": Fraction("1.23")}}
    data = chart_row(row, "2026-11-01")["segments"]
    assert data["kwh"] == []
    assert {s["key"]: s["value"] for s in data["total"]} == {"hp": Fraction("1.23"), "subscription": Fraction(".12")}
    assert sum(s["ratio"] for s in data["total"]) == pytest.approx(1)
    assert chart_row({**row, "total": None}, "a")["segments"]["total"] == []


def test_tariff_boundaries_never_guess_unknown_or_inconsistent_tempo():
    zone = ZoneInfo("Europe/Paris")
    at = effective_at("2026-11-29T21:24", zone)
    term = Contract.parse(at-HOUR*24, 1, "tempo", {
        "supplier": "Fixture", "monthly": "30", "prices": {"red_hp": ".6", "red_hc": ".15"},
    })
    catalog = Catalog(zone, [term], {date(2026, 11, 29): "red"})
    assert current_terms(catalog, at, "1000", None)["next_at"] == effective_at("2026-11-29T22:00", zone)
    assert current_terms(catalog, at, "1000", "white_hp")["next_at"] is None
    overnight = current_terms(catalog, effective_at("2026-11-30T05:30", zone), "1000", None)
    assert overnight["tempo_today"] == "red" and overnight["tempo_tomorrow"] is None
    assert overnight["next_at"] is None


def test_half_hours_follow_selected_origin_and_are_not_rebuilt_after_purge(tmp_path):
    store = store_at(tmp_path/"timeline.sqlite", "Europe/Paris")
    store.initialize()
    day = date(2026, 10, 25)  # 25 hours, with two distinct 02:00 readings
    a, b = bounds(day,store.zone)
    epoch = configure(store, [Source("energy","test","test","energy","grid_import")], a)["energy"]
    finance = Finance(store)
    finance.apply({"id":"terms","contract":{"effective":a,"regime":"base","payload":{
        "supplier":"Fixture","monthly":"31","prices":{"base":".25"},
    }}})
    store.import_day(epoch,day,"recorder",[Span(a,b,Decimal("23"))])
    unsliced = timeline(finance,"grid_import",day,day+timedelta(days=1),"half")["bars"]
    assert all(r["kwh"] is None and r["energy"] is None for r in unsliced)
    assert sum(r["total"] for r in unsliced) == 1
    replace_day(store,epoch,day,"recorder",[Span(x,x+HALF,Decimal(".5")) for x in range(a,b,HALF)])
    view = timeline(finance,"grid_import",day,day+timedelta(days=1),"half")
    assert len(view["bars"]) == 50 and view["summary"]["kwh"] == Decimal("25")
    assert [r["label"][-6:] for r in view["bars"] if "T02:00" in r["label"]] == ["+02:00","+01:00"]
    assert sum(r["subscription"] for r in view["bars"]) == 1
    store.maintain(b + 95 * 24 * HOUR)
    view = timeline(finance,"grid_import",day,day+timedelta(days=1),"half", b + 95 * 24 * HOUR)
    assert view["bars"] == [] and view["summary"]["subscription"] == Fraction(1)


def test_timeline_consumption_status_is_independent_of_unavailable_tariffs(tmp_path):
    store = store_at(tmp_path/"quality.sqlite", "UTC")
    store.initialize()
    day = date(2026, 11, 1)
    a,b = bounds(day,store.zone)
    epoch = configure(store, [Source("energy","test","test","energy","grid_import")], a)["energy"]
    store.import_day(epoch,day,"recorder",[Span(a,b,Decimal("10"))])
    for resolution in ("day","month"):
        row = timeline(Finance(store),"grid_import",day,day+timedelta(days=1),resolution)["bars"][0]
        assert row["status"] == "unavailable" and row["total"] is None
        assert row["kwh"] == Decimal("10") and row["kwh_status"] == "complete"
    month = timeline(Finance(store),"grid_import",day,day+timedelta(days=2),"month")["bars"][0]
    assert month["kwh_status"] == "partial" and month["kwh"] == Decimal("10")


def test_device_history_and_share_are_one_snapshot(tmp_path, monkeypatch):
    store = store_at(tmp_path/"device-snapshot.sqlite", "UTC")
    store.initialize()
    day, today = date(2026, 12, 1), date(2026, 12, 2)
    a,b = bounds(day,store.zone)
    asset = "equipment:solar_outlet"
    ids = configure(store, [
        Source("energy","test","test","energy","grid_import"),
        Source(asset,"sub","sub","energy",asset),
    ],a)
    store.import_day(ids["energy"],day,"recorder",[Span(a,b,Decimal("10"))])
    store.import_day(ids[asset],day,"recorder",[Span(a,b,Decimal("2"))])
    finance = Finance(store)
    bindings = {"grid_import":[ids["energy"]], asset:[ids[asset]]}
    original_rows = finance.rows
    corrected = False

    def correct_after_read(db, catalog, scope, start, end):
        nonlocal corrected
        out = original_rows(db, catalog, scope, start, end)
        if scope == asset and not corrected:
            corrected = True
            assert replace_day(store,ids[asset],day,"recorder",[Span(a,b,Decimal("8"))])
        return out

    monkeypatch.setattr(finance,"rows",correct_after_read)
    snapshot = device_period(finance,"grid_import",asset,[asset],today,bindings)
    assert corrected
    assert (snapshot["bars"][0]["kwh"],snapshot["share_percent"]) == (Decimal("2"), Decimal("20"))
    new = device_period(finance,"grid_import",asset,[asset],today,bindings)
    assert (new["bars"][0]["kwh"],new["share_percent"]) == (Decimal("8"), Decimal("80"))


def test_light_panel_views_share_the_qualified_financial_results(tmp_path):
    from custom_components.eleconomy.ui_analysis import calendar_month, comparison, home_observed, provenance_month
    from custom_components.eleconomy.ui_data import dashboard, home_forecast, settings_values

    store = store_at(tmp_path / "light.sqlite")
    store.initialize()
    today = date(2026, 12, 13)
    a, _ = bounds(today, store.zone)
    dawn, _ = bounds(today - timedelta(days=365), store.zone)
    epoch = configure(store, [Source("energy", "test", "test", "energy", "grid_import")], dawn)["energy"]
    finance = Finance(store)
    finance.apply({"id": "terms", "contract": {"effective": dawn, "regime": "hphc", "payload": {
        "supplier": "Fixture", "monthly": "18.60", "prices": {"hp": ".26", "hc": ".14"}, "hc": "22:00-06:00",
    }}})
    yesterday = today - timedelta(days=1)
    left, _ = bounds(yesterday, store.zone)
    assert store.import_day(epoch, yesterday, "recorder", [Span(left, a, Decimal("16"))])
    assert store.import_day(epoch, today, "recorder", [Span(a, a+HOUR, Decimal("1"))])
    store.close(a, era=store.era())
    now = a+HOUR
    month = today.replace(day=1)
    plan = {"budget": "120", "monthly": "85"}
    full = dashboard(finance, "grid_import", today, plan, now)
    light = home_observed(finance, "grid_import", today, now, ["today", "yesterday", "month", "year"])
    assert {name: light[name]["row"] for name in ("today", "month", "year")} == full["observed"]
    assert light["today"]["row"]["kwh_status"] == "provisional"
    assert light["month"]["row"]["kwh_status"] == "partial"
    monthly = timeline(finance, "grid_import", month, today+timedelta(days=1), "day", now)
    assert monthly["summary"]["kwh_status"] == light["month"]["row"]["kwh_status"]
    assert light["today"]["comparison"] == comparison(
        finance, "grid_import", today, today+timedelta(days=1), now, "day")
    forecasts = home_forecast(finance, "grid_import", today, plan, now, ["month", "year", "cycle"])
    assert forecasts == {key: full[key] for key in forecasts}
    narrow = home_forecast(finance, "grid_import", today, plan, now, ["cycle"])
    assert narrow["settlement"] == full["settlement"] and narrow["month"] is None and narrow["year"] is None
    assert settings_values(plan) == {"monthly": full["annual"]["current"], "goal": str(full["budget"]["goal"])}
    original = calendar_month(finance, "grid_import", month, now, {})["days"]
    markers = provenance_month(finance, "grid_import", month, now)["days"]
    assert len(markers) == len(original)
    for simple, row in zip(markers, original):
        assert all(simple.get(key) == row.get(key) for key in ("label", "kwh", "origin"))
        if row["label"] <= str(today):
            assert simple["kwh_status"] == row["kwh_status"]


if find_spec("homeassistant"):
    from aiohttp import ClientSession
    from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_READ_ONLY, GROUP_ID_USER
    from homeassistant.components import frontend
    from homeassistant.components.recorder import get_instance
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util

    from tests.test_ha import (ENERGY, POWER, command, complete, finance_options, init, setup_ha, token)

    @pytest.mark.asyncio
    @pytest.mark.ha
    async def test_ui_acl_assets_range_and_lifecycle(setup_ha):
        hass, url = await setup_ha()
        hass.states.async_set("sensor.fixture_total", "123", ENERGY)
        entry = await complete(hass, await init(hass), {"energy": "sensor.fixture_total"}, advanced={"history_days": 0})
        admin = await token(hass, "Fixture admin", GROUP_ID_ADMIN)
        reader = await token(hass, "Fixture reader", GROUP_ID_READ_ONLY)
        user = await token(hass, "Fixture user", GROUP_ID_USER)
        assert frontend.async_panel_exists(hass, "eleconomy")

        async with ClientSession() as session:
            async def ws(who, view, **kwargs):
                return await command(session, url, who, {"type": "eleconomy/ui", "view": view, **kwargs})
            for who in (reader, user):
                for view, kwargs in [
                    ("context", {}), ("live", {}), ("dashboard", {}), ("power", {"minutes": 60}),
                    ("timeline", {"start": "2026-11-01", "end": "2026-12-01", "resolution": "day"}),
                    ("equipment", {"start": "2026-11-01", "end": "2026-12-01"}),
                    ("equipment_report", {"start":"2026-11-01","end":"2026-12-01","resolution":"day",
                                          "detail":"","lag":"month"}),
                    ("compare_series", {"start":"2026-11-01","end":"2026-12-01","resolution":"day",
                                        "reference":None,"lag":"month"}),
                    ("annual_trial", {"monthly":"75.50","count":11}),
                    ("device", {"asset": "equipment:" + "0"*24}),
                    ("reliability", {"start": "2026-11-01", "end": "2026-12-01"}), ("simulate", {"monthly": "100.00"}),
                ]:
                    result = await ws(who, view, **kwargs)
                    assert not result["success"] and result["error"]["code"] == "unauthorized"
            context = (await ws(admin, "context"))["result"]
            assert context["entry_id"] == entry.entry_id and len(context["sources"]) == 1
            assert (await ws(admin, "live"))["result"]["power"] is None
            assert (await ws(admin, "power", minutes=60))["result"]["samples"] == []
            today = date.fromisoformat(context["today"])
            unconfigured = await ws(admin, "equipment", start=str(today), end=str(today+timedelta(days=1)))
            assert unconfigured["success"] and unconfigured["result"]["devices"] == {}
            assert unconfigured["result"]["metadata"] == {}
            assert (await ws(admin, "timeline", start="2025-01-01", end="2026-12-01", resolution="day"))["error"]["code"] == "invalid_format"
            assert (await ws(admin, "live", minutes=60))["error"]["code"] == "invalid_format"
            assert (await ws(admin, "simulate", monthly="88.50"))["result"]["trial"]["settlement"] is None
            asset = await session.get(url + "/eleconomy-assets/eleconomy.js")
            assert asset.status == 200 and b"eleconomy-card" in await asset.read()
            assert (await session.get(url + "/eleconomy-assets/version.json")).status == 404
            assert (await session.get(url + "/eleconomy-assets/finance.sqlite")).status == 404
            await hass.config_entries.async_reload(entry.entry_id)
            assert (await ws(admin, "context"))["success"]
            hass, url = await setup_ha(restart_from=hass)
            assert frontend.async_panel_exists(hass, "eleconomy")
            assert (await ws(admin, "context"))["result"]["sources"][0]["status"] == "reconfirm"
            assert await hass.config_entries.async_remove(entry.entry_id) == {"require_restart": False}
            assert not frontend.async_panel_exists(hass, "eleconomy")
            assert (await session.get(url + "/eleconomy-assets/eleconomy.js")).status == 404
            assert (await ws(admin, "context"))["error"]["code"] == "not_found"

    @pytest.mark.asyncio
    @pytest.mark.ha
    async def test_individual_equipment_without_graph_has_no_attested_share(setup_ha):
        hass,url = await setup_ha()
        hass.states.async_set("sensor.fixture_total","200",ENERGY)
        hass.states.async_set("sensor.fixture_device","80",ENERGY)
        entry = await complete(hass,await init(hass),{
            "energy":"sensor.fixture_total","equipment":["sensor.fixture_device"],
        },advanced={"history_days":0})
        runtime = entry.runtime_data
        today = dt_util.utcnow().date()
        admin = await token(hass,"Fixture admin",GROUP_ID_ADMIN)
        scope = runtime.sources["sensor.fixture_device"].scope
        async with ClientSession() as session:
            data = (await command(session,url,admin,{"type":"eleconomy/ui","view":"equipment",
                "start":str(today),"end":str(today+timedelta(days=1))}))["result"]
            assert list(data["devices"]) == [scope] and data["metadata"][scope]["include"] is False
            assert data["shares"] == {} and data["unidentified"] is None

    @pytest.mark.asyncio
    @pytest.mark.ha
    @pytest.mark.parametrize("regime,fields", [
        ("base",{"eur_base":".21"}),
        ("hphc",{"eur_hp":".21","eur_hc":".21","hc":[{"start":"01:00","end":"07:00"}]}),
        ("tempo",{"eur_red_hp":".21","eur_red_hc":".21","allow_unknown":True}),
    ])
    async def test_ui_fresh_power_and_tariff_with_missing_data(setup_ha, regime, fields):
        hass,url = await setup_ha()
        entity = "sensor.local_power"
        hass.states.async_set(entity,"1000",POWER)
        selected = {"power": entity, "regime": regime}
        entry = await complete(hass, await init(hass), selected)
        store, ident = await finance_options(hass, entry, selected)
        if regime == "tempo":
            paris = dt_util.utcnow().astimezone(ZoneInfo("Europe/Paris"))
            fields = {**fields, "colors": [{"date": str((paris-timedelta(hours=6)).date()), "color": "red"}]}
        out = await store.async_configure(ident,{
            "supplier":"Terms","effective":str(dt_util.utcnow().date()-timedelta(days=2)),
            "monthly_subscription":"18","confirm_ttc":True,**fields,
        })
        assert out["type"] == "create_entry", out
        await hass.async_block_till_done()
        admin = await token(hass,"Fixture admin",GROUP_ID_ADMIN)
        async with ClientSession() as session:
            async def live():
                return (await command(session,url,admin,{"type":"eleconomy/ui","view":"live"}))["result"]
            original = await live()
            assert Decimal(original["power"]["value"]) == 1000 and original["power"]["unit"] == "W"
            assert original["tariff"]["regime"] == regime and original["tariff"]["eur_per_hour"] == "0.21"
            if regime == "tempo":
                assert original["tariff"]["tempo_today"] == "red"
                assert original["tariff"]["tempo_tomorrow"] is None
            hass.states.async_set(entity,"1450",{**POWER,"unit_of_measurement":"VA"})
            no_active = await live()
            assert no_active["power"] is None and no_active["tariff"]["eur_per_hour"] is None

            def assert_dashboard(result):
                assert result["today"]["total"] == result["today"]["subscription"]
                assert result["today"]["energy"] is None and result["today"]["status"] == "partial"
                assert result["year"]["total"] is None

            assert_dashboard((await command(session,url,admin,{"type":"eleconomy/ui","view":"dashboard"}))["result"])
            hass.states.async_remove(entity)
            hass.states.async_set(entity,"450",POWER)
            async with asyncio.timeout(3):
                while entity not in entry.runtime_data.invalid:
                    await asyncio.sleep(.01)
            for view in ("live", "dashboard"):
                response = await command(session,url,admin,{"type":"eleconomy/ui","view":view})
                if not response["success"]:
                    assert response["error"]["code"] == "eleconomy_changed" and "result" not in response
                elif view == "live":
                    assert response["result"]["power"] is None
                    assert response["result"]["tariff"]["eur_per_hour"] is None
                else:
                    assert_dashboard(response["result"])

    async def browser_tokens(hass, url, name, group):
        person = await hass.auth.async_create_user(name, group_ids=[group])
        refresh = await hass.auth.async_create_refresh_token(person, url + "/")
        return {"hassUrl": url, "clientId": url + "/", "refresh_token": refresh.token,
                "access_token": hass.auth.async_create_access_token(refresh), "expires": int((time()+1500)*1000),
                "expires_in": 1500, "token_type": "Bearer"}

    @pytest.mark.asyncio
    @pytest.mark.ha
    async def test_real_browser(setup_ha, tmp_path):
        if not (captures := os.environ.get("ELECONOMY_CAPTURE_DIR")):
            pytest.skip("Set ELECONOMY_CAPTURE_DIR and use the loopback-only browser recipe")
        root = Path(__file__).resolve().parents[1]
        assert shutil.which("node") and shutil.which("chromium")
        hass, url = await setup_ha(recorder=True, history=True, browser=True)

        # Actual HA registry, states, recorder, config flow and frontend. All
        # fixture names are synthetic and intentionally unlike the design copy.
        registry = er.async_get(hass)
        attrs = {**ENERGY, "friendly_name": "Compteur atelier (démo)"}
        main = registry.async_get_or_create("sensor", "test", "atelier", suggested_object_id="atelier").entity_id
        compare = registry.async_get_or_create("sensor", "test", "temoin", suggested_object_id="temoin").entity_id
        power_id = registry.async_get_or_create("sensor", "test", "active", suggested_object_id="active").entity_id
        temp_id = registry.async_get_or_create("sensor", "test", "outdoor", suggested_object_id="outdoor").entity_id
        hass.states.async_set(main, "138", attrs)
        hass.states.async_set(compare, "114", {**ENERGY, "friendly_name": "Comparateur synthétique"})
        hass.states.async_set(power_id, "910", {**POWER, "friendly_name": "Puissance atelier (démo)"})
        hass.states.async_set(temp_id, "12", {"device_class":"temperature", "state_class":"measurement",
                                              "unit_of_measurement":"°C", "friendly_name":"Température démo"})
        equipment = []
        for i in range(25):
            entity = registry.async_get_or_create("sensor", "test", f"fixture_{i}", suggested_object_id=f"fixture_{i}").entity_id
            hass.states.async_set(entity, str(i+88), {**ENERGY, "friendly_name": f"Équipement démo {i+1:02d}", "icon": "mdi:power-plug-outline"})
            equipment.append(entity)
        hass.states.async_set("sensor.sans_registre", "111", {**ENERGY, "friendly_name": "Témoin non inscrit"})
        now = dt_util.utcnow()
        today = now.date()
        first = today - timedelta(days=430)
        billing_start = today - timedelta(days=42)
        billing_end = today + timedelta(days=71)
        plan = {"start": str(billing_start), "end": str(billing_end), "monthly": "66.50", "payments": [
            {"date": str(today-timedelta(days=22)), "status": "paid", "amount": "66.50"},
            {"date": str(today+timedelta(days=8)), "status": "planned"},
            {"date": str(today+timedelta(days=38)), "status": "planned", "keep": True},
        ]}
        selected = {"energy": main, "power": power_id, "comparisons": [compare, "sensor.sans_registre"],
                    "equipment": equipment, "temperature": temp_id, "regime": "hphc"}
        entry = await complete(hass, await init(hass), selected)
        flow, id_ = await finance_options(hass, entry, selected)
        res = await flow.async_configure(id_, {
            "supplier":"Fournisseur synthétique","offer":"Flexible démo","effective":str(today-timedelta(days=370)),
            "monthly_subscription":"17.30","confirm_ttc":True,"eur_hc":".139","eur_hp":".278",
            "hc":[{"start":"01:00","end":"07:00"},{"start":"15:00","end":"17:00"}],
        })
        assert res["type"] == "create_entry", res
        await hass.async_block_till_done()
        flow, id_ = await finance_options(hass, entry, selected)
        res = await flow.async_configure(id_, {
            "budget":"110","payment_plan":plan,
            "confirm_graph":True,"equipment_graph":{"disjoint":True,"devices":[
                {"entity": entity, "room":f"Pièce {i%4+1}","category":f"Groupe {i%3+1}"} for i,entity in enumerate(equipment)
            ]},
        })
        assert res["type"] == "create_entry", res
        await hass.async_block_till_done()
        options = hass.config_entries.options
        plan_id = (await options.async_init(entry.entry_id))["flow_id"]
        await options.async_configure(plan_id, {"next_step_id": "payments_only"})
        confirmed = await options.async_configure(plan_id, {"billing_period": {"confirm_billing_link": True, "next_count":11}})
        assert confirmed["type"] == "create_entry", confirmed
        runtime = entry.runtime_data

        def seed():
            store = runtime.store
            finance = runtime.finance
            # Two price rows at the same instant, on separate contracts. After
            # cancelling the intervening contract, the older row is the one
            # the panel must offer for editing. Keep it outside forecast ranges.
            future = [bounds(today+timedelta(days=n), store.zone)[0] for n in (495, 500, 503)]
            change, from_, until = future
            def publish_price(hp):
                return finance.apply_publication((from_, until, "Fournisseur synthétique", "hphc",
                                                  {"hp": Decimal(hp), "hc": Decimal(".139")}, Decimal("17.30")))
            assert publish_price(".34")
            finance.apply({"id":"browser-temporary-contract", "contract":{"effective":change, "regime":"hphc",
                "payload":{"supplier":"Fournisseur synthétique", "offer":"Flexible démo", "monthly":"17.30",
                           "prices":{"hp":".278", "hc":".139"}, "hc":"01:00-07:00,15:00-17:00"}}})
            assert publish_price(".39")
            finance.edit_tariff("cancel", change, [change, 1], {}, True, runtime.now())
            epochs = runtime.epochs
            for i in range((today-first).days+1):
                day = first+timedelta(days=i)
                a,b = bounds(day,store.zone)
                old = (today-day).days > 95
                edges = [a,a+HOUR,a+7*HOUR,a+15*HOUR,a+17*HOUR,b] if old else [*range(a,b,HALF),b]
                if day == today:
                    edges = [e for e in edges if e <= runtime.now()]
                for ix, role in enumerate(epochs):
                    if role in ("power", runtime.sources["sensor.sans_registre"].role):
                        continue
                    if i < (today-first).days-36 and role not in ("energy",runtime.sources[compare].role):
                        continue
                    if day==today-timedelta(days=3) and role==runtime.sources[equipment[-1]].role:
                        continue
                    if role=="temperature":
                        if day<today and i%5!=0:
                            with store.transaction() as db:
                                db.execute("INSERT INTO detail VALUES (?,?,?,?)", (
                                    a, f"point:temperature:{epochs[role]}", "temperature",
                                    json.dumps([b-a, str((b-a)*(8+i%17))])))
                        continue
                    gain = ((Decimal(".09") if day==today-timedelta(days=2) else Decimal(".017")) + Decimal(ix)/Decimal(3200)
                            if role.startswith("equipment:") else
                            (Decimal(".67") + Decimal(i%11)/Decimal(16)) * (Decimal(".87") if role != "energy" else 1))
                    intervals = [Span(x,y,gain * (y-x)/HOUR) for x,y in zip(edges,edges[1:])]
                    if intervals:
                        store.import_day(epochs[role],day,"recorder",intervals)
            store.maintain(runtime.now())

        await hass.async_add_executor_job(seed)
        recorder = get_instance(hass)
        await recorder.async_block_till_done()
        # Synthetic Recorder fixture: preserve a proved range for backdated
        # measured events within one run; never adjust a production registry.
        fake_at = now - timedelta(minutes=57)
        record = registry.async_get(power_id)
        object.__setattr__(record,"created_at",fake_at)
        object.__setattr__(record,"modified_at",fake_at)
        recorder.recorder_runs_manager.current.start = fake_at
        for i in range(22):
            if 9<=i<=12: continue
            hass.states.async_set(power_id,"unavailable" if i==8 else str(400+(i*137)%920), POWER,
                                  timestamp=(fake_at+timedelta(minutes=i*2)).timestamp())
        hass.states.async_set(power_id, "914", POWER)
        await recorder.async_block_till_done()
        admin = await browser_tokens(hass,url,"Visuel Synthétique",GROUP_ID_ADMIN)
        viewer = await browser_tokens(hass,url,"Lecteur Synthétique",GROUP_ID_READ_ONLY)
        dashboard = {"views":[
            {"type":"sections","title":"Recette Sections","path":"recette","sections":[{"type":"grid","cards":[
                {"type":"custom:eleconomy-card","preset":"consumption","action":"navigate","tab":"resume",
                 "third_party_extension":{"marker":"keep this setting"}},
                {"type":"custom:eleconomy-card","preset":"history","period":"month","action":"navigate","tab":"historique"},
                {"type":"custom:eleconomy-card","preset":"tariff","grid_options":{"columns":3,"rows":"auto"}},
                {"type":"custom:eleconomy-card","preset":"devices","devices":equipment[:5]},
            ]}]},
            {"type":"masonry","title":"Recette Masonry","path":"masonry","cards":[
                {"type":"horizontal-stack","cards":[{"type":"custom:eleconomy-card","preset":"tariff"},
                                                     {"type":"custom:eleconomy-card","preset":"consumption"}]},
                {"type":"vertical-stack","cards":[{"type":"custom:eleconomy-card","preset":"budget"},
                                                   {"type":"custom:eleconomy-card","preset":"reliability"}]},
                {"type":"grid","columns":2,"square":False,"cards":[{"type":"custom:eleconomy-card","preset":"devices"},
                                                                   {"type":"custom:eleconomy-card","preset":"history"}]},
            ]},
             {"type":"masonry","title":"Parts attestées","path":"anneaux","cards":[
                {"type":"custom:eleconomy-card","preset":"devices","title":"Anneau jours clos","period":"day",
                 "device_view":"ring","devices":equipment[:5]},
                {"type":"custom:eleconomy-card","preset":"devices","title":"Anneau mesures incompatibles","period":"day",
                 "period_offset":1,"device_view":"ring","devices":equipment[:5]},
                {"type":"custom:eleconomy-card","preset":"devices","title":"Anneau couverture insuffisante","period":"day",
                 "period_offset":2,"device_view":"ring","devices":equipment[:5]},
             ]},
             {"type":"masonry","title":"Historique sans graphique","path":"sans-graphique","cards":[
                  {"type":"custom:eleconomy-card","preset":"history","period":"month","graph":False},
              ]},
              {"type":"masonry","title":"Compléments 04","path":"complements","cards":[
                 {"type":"custom:eleconomy-card","preset":"budget","indicators":"amounts",
                  "blocks":["budget","historical_delta","background"],"period":"week","period_offset":1},
              ]},
               {"type":"masonry","title":"Styles","path":"styles","cards":[
                   {"type":"custom:eleconomy-card","preset":"consumption","style":style,
                    "title": f"Style {style}"} for style in ("classic", "premium", "minimal", "technical")
               ]},
               {"type":"masonry","title":"Densité","path":"densite","cards":[
                   {"type":"custom:eleconomy-card","preset":"consumption","compact":compact,
                    "title": "Version compacte" if compact else "Version standard"} for compact in (False, True)
               ]},
        ]}
        async with ClientSession() as session:
            promoted = await command(session,url,admin["access_token"],{"type":"http/config/promote"})
            assert promoted["success"], promoted
            created = await command(session,url,admin["access_token"],{"type":"lovelace/dashboards/create",
                "url_path":"eleconomy-recette","title":"Recette Eleconomy","show_in_sidebar":True,"require_admin":False})
            assert created["success"], created
            saved = await command(session,url,admin["access_token"],{"type":"lovelace/config/save",
                "url_path":"eleconomy-recette","config":dashboard})
            assert saved["success"], saved
        proc = await asyncio.create_subprocess_exec("node", str(root/"frontend/test/ha-browser.mjs"),
            env={**os.environ,"ELECONOMY_CAPTURE_DIR":captures},
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
        try:
            output, _ = await asyncio.wait_for(proc.communicate(json.dumps({
                "url":url,"admin":admin,"viewer":viewer,"entry":entry.entry_id,"today":str(today),
            }).encode()), timeout=200 if os.getenv("ELECONOMY_51C_GALLERY") else 95)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        print(output.decode())
        assert proc.returncode == 0
        assert Path(captures,"01-resume.png").is_file()
