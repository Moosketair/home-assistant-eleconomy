"""Civil references, annual scenarios and attested device projections."""

from datetime import date, timedelta
from fractions import Fraction

import pytest

from custom_components.eleconomy.engine.equipment import graph_settings
from custom_components.eleconomy.engine.forecast import plan_settings, update_payment_plan
from custom_components.eleconomy.engine.model import Source, bounds
from custom_components.eleconomy.ui_analysis import compare_series, equipment_report
from custom_components.eleconomy.ui_data import all_remote, annual_trial, dashboard
from tests.test_finance import build, contract, import_day

ONE = timedelta(days=1)


def test_annual_not_remaining_and_lines_reconcile(tmp_path):
    store, fin, epoch = build(tmp_path)
    today = date(2026, 12, 9)
    now = bounds(today, store.zone)[0]
    contract(fin, label="2026-01-01", prices={"base": ".20"}, monthly="15")
    raw = {"start": "2026-01-01", "end": "2027-01-01", "schedule": {
        "first": "2026-02-15", "amount": "75.50", "day": 15, "count": 11,
    }}
    plan = plan_settings(update_payment_plan({}, raw, confirm=True))
    empty = annual_trial(fin, "grid", today, plan, now, "100", 10)
    assert empty["settlement"] is None and empty["recommended"] is None
    for i in range((today-date(2026, 1, 1)).days):
        import_day(store, epoch["energy"], date(2026, 1, 1)+i*ONE, [(None, None, "10")])
    d = dashboard(fin, "grid", today, plan, now)
    assert d["annual"]["total"] == 910 and d["annual"]["recommended"] == Fraction(910, 11)
    trace = d["cycle_lines"]
    assert trace["costs"][-1]["future"] - trace["payments"][-1]["paid"] == d["settlement"]["settlement"]
    for amount, count, due in [("70", 11, 140), ("100", 10, -90), ("91", 10, 0)]:
        trial = annual_trial(fin, "grid", today, plan, now, amount, count)
        assert trial["settlement"] == due and trial["basis"] == d["annual"]["basis"]
    assert dashboard(fin, "grid", today, plan, now) == d
    with pytest.raises(ValueError):
        annual_trial(fin, "grid", today, plan, now, "70", 0)


def test_no_false_origin_or_complete_month_reference(tmp_path):
    row = {"origin":"conso_api", "day_us":10, "coverage_us":10, "kwh":1}
    assert all_remote([row, {**row, "origin":"myelectricaldata_curve"}])
    for change in ({"origin":"live"}, {"origin":"file_daily"}, {"origin":"enedis_simulated"},
                   {"coverage_us":9}, {"pending":True}):
        assert not all_remote([row, {**row, **change}])
    store, fin, epoch = build(tmp_path)
    contract(fin, label="2026-01-01", prices={"base":".2"}, monthly="0")
    start = date(2026, 3, 1)
    for i in range(-28, 31):
        if i != -26:
            import_day(store, epoch["energy"], start+i*ONE, [(None, None, "0" if i < 0 else "1")])
    now = bounds(start+31*ONE, store.zone)[0]
    data = compare_series(fin, "grid", start, start+31*ONE, now, "month", "day", None)
    assert data["points"][0]["kwh"] == 0
    for index in (2, 28, 29, 30):
        assert data["points"][index].get("kwh") is None
    assert data["eur_status"] == "partial"
    first = compare_series(fin, "grid", start, start+2*ONE, now, "custom", "day", start-28*ONE)
    assert first["eur"]["reference"] == 0 and first["eur"]["percent"] is None


def test_device_report_excludes_children_and_rejects_missing_peer(tmp_path, monkeypatch):
    a,b = [Source("equipment:"+s, "sensor."+s, s, "energy", "equipment:"+s) for s in ("a","b")]
    store, fin, epoch = build(tmp_path, extra=(a,b))
    contract(fin, prices={"base":".2"}, monthly="30")
    day = date(2026, 11, 12)
    now = bounds(day+ONE, store.zone)[0]
    graph = graph_settings({"disjoint":True, "devices":{
        a.entity:{"room":"Kitchen"}, b.entity:{"room":"Kitchen","parent":a.entity},
    }}, {a.entity:a.scope,b.entity:b.scope}, "grid")
    for role, value in (("energy","10"), (a.role,"4"), (b.role,"1")):
        import_day(store, epoch[role], day, [(None, None, value)])
    bindings = {"grid":[epoch["energy"]], a.scope:[epoch[a.role]], b.scope:[epoch[b.role]]}
    def report():
        return equipment_report(fin, "grid", day, day+ONE, graph, bindings, now, "day", "room:Kitchen", "day")
    result = report()
    assert result["comparison"] is None and result["share"] == 40 and result["untracked_kwh"] == 6
    assert result["shares"]["room:Kitchen"] == 40
    assert result["detail"]["summary"]["energy"] == result["tracked"]["energy"] == Fraction(".8")
    assert result["detail"]["summary"]["subscription"] is None
    original_rows = fin.rows
    scopes = []

    def record_rows(db,catalog,scope,*span):
        scopes.append(scope)
        return original_rows(db,catalog,scope,*span)

    monkeypatch.setattr(fin, "rows", record_rows)
    focused = equipment_report(fin,"grid",day,day+ONE,graph,bindings,now,"day",a.scope,"day",focus=True)
    assert set(scopes) == {a.scope}
    assert focused["detail"]["summary"]["energy"] == Fraction(".8")
    group = equipment_report(fin,"grid",day,day+ONE,graph,bindings,now,"day","room:Kitchen","day",focus=True)
    assert group["detail"] == result["detail"] and not group["shares"]
    import_day(store, epoch[a.role], day-ONE, [(None, None, "2")])
    assert report()["comparison"]["eur"]["percent"] == 100


def test_focused_equipment_groups_keep_attested_physical_ancestors(tmp_path, monkeypatch):
    parent_a, parent_b, child_a, child_b, sibling, spare = (
        Source("equipment:"+key,"sensor."+key,key,"energy","equipment:"+key)
        for key in ("parent_a","parent_b","child_a","child_b","sibling","spare")
    )
    sources = (parent_a,parent_b,child_a,child_b,sibling,spare)
    store, fin, epoch = build(tmp_path,extra=sources)
    contract(fin,prices={"base":".2"},monthly="30")
    first = date(2026,11,12)
    for role, q in [("energy","24"),*((src.role,str(q)) for src,q in zip(sources,[9,8,2,3,1,1]))]:
        import_day(store,epoch[role],first,[(None,None,q)])
    end = first+ONE
    now = bounds(end,store.zone)[0]
    bindings = {"grid":[epoch["energy"]], **{src.scope:[epoch[src.role]] for src in sources}}
    original_rows = fin.rows
    scopes = []

    def observe_rows(db,catalog,scope,*span):
        scopes.append(scope)
        return original_rows(db,catalog,scope,*span)

    monkeypatch.setattr(fin,"rows",observe_rows)
    for members, kwh in [((child_a,child_b),5),((child_a,sibling),None),((parent_a,child_a,child_b),12)]:
        nodes = {src.entity:{"room":"Kitchen" if src in members else ""} for src in sources}
        for child,parent in [(child_a,parent_a),(child_b,parent_b),(sibling,parent_a)]:
            nodes[child.entity]["parent"] = parent.entity
        graph = graph_settings({"disjoint":True,"devices":nodes},{src.entity:src.scope for src in sources},"grid")
        args = (fin,"grid",first,end,graph,bindings,now,"day","room:Kitchen","day")
        full = equipment_report(*args)
        scopes.clear()
        focus = equipment_report(*args,focus=True)
        assert focus.get("detail") == full.get("detail")
        assert set(scopes).isdisjoint({"grid",spare.scope})
        if kwh is None:
            assert focus["groups"]["room"]["Kitchen"]["summary"] is None
        else:
            summary = focus["detail"]["summary"]
            assert summary["kwh"] == kwh and summary["energy"] == Fraction(kwh,5)
            assert summary["subscription"] is None
