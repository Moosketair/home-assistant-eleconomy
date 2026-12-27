"""Regression witnesses for provisional UI totals and tariff time zones."""

from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from custom_components.eleconomy.nucleus_ha import HAFinance as Finance
from custom_components.eleconomy.engine.forecast import plan_settings
from custom_components.eleconomy.engine.model import HOUR, Source, Span, bounds
from tests.nucleus_fixture import configure, publish_day, replace_day, store_at
from custom_components.eleconomy.engine.tariffs import Catalog, Contract, effective_at
from custom_components.eleconomy.ui_data import current_terms, dashboard, simulation, timeline


@pytest.mark.parametrize("price,monthly,gap", [
    (".25","29",False), (".25","29",True), (None,"29",False), (".25",None,False),
])
def test_observed_today_and_midnight(tmp_path, price, monthly, gap):
    zone=ZoneInfo("UTC")
    today=date(2024,2,29)
    yesterday=today-timedelta(days=1)
    a,b=bounds(yesterday,zone)
    store=store_at(tmp_path/"r1.sqlite","UTC")
    store.initialize()
    scope="grid_import"
    epoch=configure(store, [Source("energy","synthetic","synthetic","energy",scope)], a)["energy"]
    finance=Finance(store)
    finance.apply({"id":"fixture","contract":{"effective":a,"regime":"base","payload":{
        "supplier":"Synthetic","monthly":monthly,"prices":{"base":price},
    }}})
    publish_day(store,epoch,yesterday,"recorder",[Span(a,b,Decimal("8"))])
    store.import_day(epoch,today,"recorder",[Span(b+HOUR if gap else b,b+5*HOUR,Decimal("8"))])
    now=b+6*HOUR
    result=dashboard(finance,scope,today,{},now)["observed"]
    assert result["today"]["kwh"]==8
    assert result["today"]["subscription"]==(None if monthly is None else 1)
    assert result["today"]["energy"]==(None if price is None else 2)
    result=timeline(finance,scope,yesterday,today+timedelta(days=1),"day",now)
    if price and monthly and not gap:
        assert result["summary"]["total"]==6 and result["summary"]["status"]=="provisional"
        assert result["bars"][-1]["total"]==3
        end=bounds(today,zone)[1]
        replace_day(store,epoch,today,"recorder",[Span(b,end,Decimal("12"))])
        closed=timeline(finance,scope,yesterday,today+timedelta(days=1),"day",end)
        assert closed["summary"]["total"]==7 and closed["summary"]["subscription"]==2
        new=dashboard(finance,scope,today+timedelta(days=1),{},end)["observed"]["today"]
        assert new["total"] == Fraction(29,31) and new["status"] == "partial" and new["kwh"] is None
    else:
        expected = (2 if price else 0) + (1 if monthly else 0)
        assert result["summary"]["total"] == 2*expected and result["summary"]["status"] == "partial"
        assert result["bars"][-1]["total"] == expected and result["bars"][-1]["status"] == "partial"


@pytest.mark.parametrize("date_label,utc_hour", [("2026-07-10",20),("2026-12-02",21)])
def test_tempo_next_transition_has_explicit_paris_zone(date_label,utc_hour):
    zone=ZoneInfo("UTC")
    now=effective_at(date_label+"T17:00",zone)
    tariff=Contract.parse(now-HOUR,1,"tempo",{"supplier":"Fixture","monthly":"18",
        "prices":{"white_hp":".24","white_hc":".13"}})
    dto=current_terms(Catalog(zone,[tariff],{date.fromisoformat(date_label):"white"}),now,"1000",None)
    assert dto["next_at"]==effective_at(f"{date_label}T{utc_hour}:00",zone)
    assert dto["tariff_zone"]=="Europe/Paris"
    assert dto["next_category"]=="white_hc"


def test_observed_reads_one_snapshot_with_historical_correction(tmp_path, monkeypatch):
    store = store_at(tmp_path/"r1-snapshot.sqlite", "UTC")
    store.initialize()
    today = date(2026, 9, 2)
    closed = today-timedelta(days=1)
    a,b = bounds(closed,store.zone)
    scope = "grid_import"
    epoch = configure(store, [Source("energy","synthetic","synthetic","energy",scope)], a)["energy"]
    finance = Finance(store)
    for label,at,price in (("old",a,".20"),("new",b,".35")):
        finance.apply({"id":label,"contract":{"effective":at,"regime":"base","payload":{
            "supplier":"Synthetic","monthly":"30","prices":{"base":price},
        }}})

    def publish(day,start,end,kwh):
        replace_day(store,epoch,day,"recorder",[Span(start,end,Decimal(kwh))])

    publish(closed,a,b,"10")
    publish(today,b,b+HOUR,"2")
    original = finance.rows
    corrected = False

    def correct_after_read(*args):
        nonlocal corrected
        out = original(*args)
        if not corrected:
            corrected = True
            publish(closed,a,b,"20")
            publish(today,b,b+HOUR,"4")
        return out

    monkeypatch.setattr(finance,"rows",correct_after_read)
    first = dashboard(finance,scope,today,{},b+2*HOUR)["observed"]
    next_ = dashboard(finance,scope,today,{},b+2*HOUR)["observed"]
    assert (first["today"]["total"],first["month"]["total"]) == (Fraction("1.70"),Fraction("4.70"))
    assert (next_["today"]["total"],next_["month"]["total"]) == (Fraction("2.40"),Fraction("7.40"))


def test_closed_power_estimate_stays_separate_from_index_and_simulation_basis(tmp_path):
    store = store_at(tmp_path/"r1-estimate.sqlite", "UTC")
    store.initialize()
    closed, today = date(2026, 2, 1), date(2026, 2, 2)
    a,b = bounds(closed,store.zone)
    scope = "grid_import"
    opened = a-7*24*HOUR
    epochs = configure(store, [Source("power","synthetic","synthetic","power",scope),
                               Source("energy","meter","meter","energy",scope)], opened)
    finance = Finance(store)
    finance.apply({"id":"fixture","contract":{"effective":opened,"regime":"base","payload":{
        "supplier":"Synthetic","monthly":"28","prices":{"base":".25"},
    }}})
    # Seven fully observed days provide a valid zero kWh weekday model for
    # Monday. The corrected day is Sunday, hence only the past bill changes.
    for back in range(1,8):
        day = closed-timedelta(days=back)
        start,end = bounds(day,store.zone)
        assert publish_day(store,epochs["energy"],day,"recorder",[Span(start,end,Decimal(0))])
    plan = plan_settings({"start":str(closed),"end":str(today+timedelta(days=1)),"monthly":"80","payments":[
        {"date":str(today),"status":"planned","amount":None,"keep":False},
    ]})
    for kwh, expected in ((272, -10), (352, 10)):
        assert replace_day(store,epochs["power"],closed,"recorder",[Span(a,b,Decimal(kwh),"estimated_power")])
        data = dashboard(finance,scope,today,plan,b+HOUR)
        month = data["observed"]["month"]
        assert month["total"] == 2 and month["status"] == "partial" and month["energy"] is None
        alternative = store.day_report(closed, scope)["local"]
        assert any(row["quality"] == "estimated_power" and Decimal(row["value"]) == kwh for row in alternative)
        trial = simulation(finance,scope,today,plan,"80")
        assert trial["simulation_basis"] == data["simulation_basis"]
        assert trial["trial"]["settlement"] is None
        # When a measured reference is available for that day, the comparison
        # may show a credit or due amount, without adding the power estimate.
        assert replace_day(store,epochs["energy"],closed,"recorder",[Span(a,b,Decimal(kwh))])
        trial = simulation(finance,scope,today,plan,"80")
        assert trial["trial"]["settlement"] == expected
        assert trial["trial"]["status"] == ("credit" if expected < 0 else "due")
        if expected < 0:
            original_basis = trial["simulation_basis"]
        else:
            assert original_basis != trial["simulation_basis"]
        assert replace_day(store,epochs["energy"],closed,"recorder",[])
