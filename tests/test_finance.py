"""Financial oracles with independently chosen prices, quantities and totals."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
import shutil
import sqlite3
import subprocess
import sys
from zoneinfo import ZoneInfo

import pytest

from custom_components.eleconomy.engine.equipment import analysis, graph_settings
from custom_components.eleconomy.engine.evidence import catalog_from
from custom_components.eleconomy.engine.finance import Finance, rounded
from custom_components.eleconomy.engine.forecast import budget_status, overview, plan_settings, settlement
from custom_components.eleconomy.engine.model import HOUR, Reading, Source, Span, bounds, stamp
from custom_components.eleconomy.engine.provider import OfficialDay
from custom_components.eleconomy.engine.schema import APPLICATION_ID
from custom_components.eleconomy.engine.store import IncompatibleSchema, Policy, Store
from custom_components.eleconomy.engine.tariffs import effective_at, windows

PARIS = ZoneInfo("Europe/Paris")
DAY = date(2026, 11, 12)
ONE = timedelta(days=1)
TEMPO = dict(blue_hp=".20", blue_hc=".10", white_hp=".30", white_hc=".15", red_hp=".80", red_hc=".25")


def build(tmp_path, *, mode="local", policy=Policy(), extra=(), zone=PARIS.key):
    store = Store(tmp_path / "finance.sqlite", zone, mode, policy)
    store.initialize()
    main = Source("energy", "sensor.total", "synthetic-total", "energy", "grid")
    start = effective_at("2023-01-01", store.zone)
    ids = store.configure((main, *extra), start, start)
    return store, Finance(store), ids


def contract(finance, label="2024-01-01", *, regime="base", monthly="19.50", prices=None,
             supplier="Synthetic A", end=None, correct=False, **fields):
    payload = dict(supplier=supplier, monthly=monthly, prices={"base": ".20"} if prices is None else prices,
                   end=effective_at(end, finance.store.zone) if end else None, **fields)
    return finance.apply({"id": f"{label}/{regime}/{supplier}/{correct}/{prices}/{monthly}",
                          "contract": {"effective": effective_at(label, finance.store.zone),
                                       "regime": regime, "payload": payload, "correct": correct}})


def colors(fin, values):
    return fin.apply({"id": "colors/" + str(values), "colors": values})


def point(day, hm, zone=PARIS):
    return effective_at(day.isoformat() + "T" + hm, zone)


def import_day(store, epoch, day, parts):
    span = [Span(point(day, a, store.zone) if a else bounds(day, store.zone)[0],
                 point(day, b, store.zone) if b else bounds(day, store.zone)[1], Decimal(kwh))
            for a, b, kwh in parts]
    return store.import_day(epoch, day, "recorder", span)


def read(fin, day=DAY, scope="grid"):
    return fin.history(scope, day, day + ONE)["days"][0]


def test_base_amount_and_snapshot_idempotence(tmp_path):
    db, fin, ids = build(tmp_path)
    assert contract(fin, label="2026-11-01", monthly="15")
    assert not contract(fin, label="2026-11-01", monthly="15")
    assert import_day(db, ids["energy"], DAY, [(None, None, "8.25")])
    assert db.recalculate(str(DAY))
    result = read(fin)
    assert (result["energy"], result["subscription"], result["total"]) == (
        Fraction("1.65"), Fraction(".50"), Fraction("2.15"),
    )
    assert result["categories_kwh"] == {"base": Decimal("8.25")}
    assert fin.live(point(DAY, "12:00"), "1000")["eur_per_hour"] == Fraction(".20")
    assert not import_day(db, ids["energy"], DAY, [(None, None, "8.25")])


@pytest.mark.parametrize("quantity,begin,expected", [
    ("5", None, Fraction(5)), ("0", None, Fraction(4)),
    ("5", "06:00", None), (None, None, None),
])
def test_current_budget_uses_same_actual_as_month_history(tmp_path, quantity, begin, expected):
    from custom_components.eleconomy.ui_analysis import calendar_month
    from custom_components.eleconomy.ui_data import dashboard, timeline

    db, fin, epoch = build(tmp_path)
    contract(fin, monthly="30")
    first, today = date(2026, 11, 1), date(2026, 11, 2)
    assert import_day(db, epoch["energy"], first, [(None, None, "10")])
    assert db.recalculate(str(first))
    if quantity is not None:
        assert import_day(db, epoch["energy"], today, [(begin, "12:00", quantity)])
        assert db.recalculate(str(today))
    now = point(today, "13:00")
    data = dashboard(fin, "grid", today, {"budget": "60"}, now)
    # 10 × 0.20 + 1 = 3 € closed; open adds 1 € subscription + 0 or 1 € energy.
    assert data["observed"]["month"]["total"] == expected
    assert data["budget"]["actual"] == expected
    assert data["month"]["actual"]["total"] == 3
    assert data["budget"]["remaining"] == (60 - expected if expected is not None else None)
    if expected is None:
        assert data["budget"]["dated_level"] == "unknown"
    else:
        assert dashboard(fin,"grid",today,{"budget":"600"},now)["budget"]["dated_level"] == "under_provisional"
    assert timeline(fin, "grid", first, today + ONE, "day", now)["summary"]["total"] == expected
    assert calendar_month(fin, "grid", first, now, {}, "60")["budget_actual"] == expected


@pytest.mark.parametrize("today,length,hours", [
    (date(2026, 2, 28), 28, 24), (date(2024, 2, 29), 29, 24),
    (date(2026, 4, 30), 30, 24), (date(2026, 3, 29), 31, 23), (date(2026, 10, 25), 31, 25),
])
def test_budget_single_subscription_across_tariff_change_and_midnight(tmp_path, today, length, hours):
    from custom_components.eleconomy.ui_data import dashboard

    db, fin, epoch = build(tmp_path)
    first = today.replace(day=1)
    contract(fin, monthly=str(length))
    a,b = bounds(today, PARIS)
    # Monthly subscription doubles and price changes 11 elapsed hours into the day.
    fin.apply({"id":"intra-day", "contract":{"effective":a+11*HOUR,"regime":"base","payload":{
        "supplier":"Synthetic B","monthly":str(2*length),"prices":{"base":".30"},
    }}})
    for i in range((today-first).days):
        day=first+ONE*i
        assert import_day(db,epoch["energy"],day,[(None,None,"0")])
        assert db.recalculate(str(day))
    subscription = Fraction(11 + 2*(hours-11),hours)
    assert b-a==hours*HOUR
    with db.transaction() as cx:
        assert catalog_from(cx,PARIS).subscription(today)==(subscription,True)
    def publish(right):
        assert db.import_day(epoch["energy"],today,"recorder",[
            Span(a,a+11*HOUR,Decimal(10)), Span(a+11*HOUR,right,Decimal(10)),
        ])
        assert db.recalculate(str(today))
    publish(a+12*HOUR)
    plan={"budget":str(2*length)}
    data=dashboard(fin,"grid",today,plan,a+13*HOUR)
    total=(today-first).days+subscription+5
    assert data["budget"]["actual"]==total
    assert data["observed"]["month"]["subscription"]==(today-first).days+subscription
    assert data["budget"]["dated_goal"]==2*today.day
    assert data["month"]["total"] is None  # never build a forecast across an ambiguous price scenario
    publish(b)
    following=dashboard(fin,"grid",today+ONE,plan,b)
    assert following["budget"]["actual"] is None
    assert following["observed"]["month"]["closed_total"]==(None if today.day==length else total)


@pytest.mark.parametrize("gap", [False, True])
def test_zero_open_across_regime_switch_is_not_unknown(tmp_path, gap):
    from custom_components.eleconomy.ui_analysis import calendar_month
    from custom_components.eleconomy.ui_data import dashboard, timeline

    db, fin, epoch = build(tmp_path)
    first, today = date(2026, 11, 1), date(2026, 11, 2)
    contract(fin, monthly="30")
    contract(fin, "2026-11-02T06:00", regime="hphc", monthly="30", prices={"hc":".15","hp":".30"}, hc="22:00-06:00")
    assert import_day(db,epoch["energy"],first,[(None,None,"10")])
    assert db.recalculate(str(first))
    assert import_day(db,epoch["energy"],today,[("01:00" if gap else None,"12:00","0")])
    assert db.recalculate(str(today))
    now = point(today,"13:00")
    expected = None if gap else 4  # 3 € first day + 1 € subscription + 0 kWh × any price
    data = dashboard(fin,"grid",today,{"budget":"60"},now)
    assert data["budget"]["actual"] == expected
    assert data["budget"]["remaining"] == (None if gap else 56)
    assert timeline(fin,"grid",first,today+ONE,"day",now)["summary"]["total"] == expected
    assert calendar_month(fin,"grid",first,now,{},"60")["budget_actual"] == expected
    if not gap:
        assert import_day(db,epoch["energy"],today,[(None,None,"0")])
        assert db.recalculate(str(today))
        following = dashboard(fin,"grid",today+ONE,{"budget":"60"},bounds(today,PARIS)[1])
        assert following["observed"]["month"]["closed_total"] == 4
        assert following["budget"]["actual"] is None


def test_budget_does_not_flag_overrun_invisible_at_cent_precision(tmp_path):
    from custom_components.eleconomy.ui_data import dashboard

    db, fin, epoch = build(tmp_path)
    contract(fin,monthly="30")
    first,today = date(2026,11,1),date(2026,11,2)
    assert import_day(db,epoch["energy"],first,[(None,None,"10")])
    assert db.recalculate(str(first))
    for quantity,level in ((".02","near"),(".03","over")):
        assert import_day(db,epoch["energy"],today,[(None,"12:00",quantity)])
        assert db.recalculate(str(today))
        data=dashboard(fin,"grid",today,{"budget":"60"},point(today,"13:00"))
        assert data["budget"]["actual"] == 4+Fraction(quantity)/5
        assert data["budget"]["dated_level"] == level


def test_budget_does_not_add_open_amount_to_prediction_or_enedis_total(tmp_path):
    from custom_components.eleconomy.ui_data import dashboard

    db, fin, epoch = build(tmp_path, mode="hybrid")
    today=date(2026,11,8)
    contract(fin,monthly="30")
    for i in range(1,8):
        day=today-i*ONE
        assert import_day(db,epoch["energy"],day,[(None,None,"5")])
        assert db.recalculate(str(day))
    assert import_day(db,epoch["energy"],today,[(None,"12:00","10")])
    assert db.recalculate(str(today))
    data=dashboard(fin,"grid",today,{"budget":"16"},point(today,"13:00"))
    assert data["month"]["total"]==60  # model 5 kWh/day, plus €1/day; today modeled once.
    assert data["month"]["actual"]["total"]==14
    assert data["budget"]["actual"]==17 and data["budget"]["monthly_exceeded"]
    assert data["budget"]["projected_overrun"]==44
    start,end=bounds(today,PARIS)
    assert db.apply_official([OfficialDay(today,"grid",1,start,end,Decimal(15),True)])==1
    assert db.recalculate(str(today))
    next_day=dashboard(fin,"grid",today+ONE,{"budget":"16"},end)
    assert next_day["observed"]["month"]["closed_total"]==18  # replaced 10 kWh, not added to 15 kWh.
    assert next_day["budget"]["actual"] is None  # no new-day reading, no favorable color
    assert next_day["budget"]["dated_level"]=="unknown"


def test_hphc_seasons_multiple_ranges_and_imprecise_span(tmp_path):
    db, fin, ids = build(tmp_path)
    contract(fin, regime="hphc", prices={"hc": ".16", "hp": ".25"}, seasons={
        "11-01": "23:00-06:00,13:00-14:00",
        "04-01": "22:00-05:00,14:00-15:00",
    })
    parts = [(None, "06:00", "1"), ("06:00", "13:00", "2"), ("13:00", "14:00", "2"),
             ("14:00", "23:00", "4"), ("23:00", None, "0")]
    assert import_day(db, ids["energy"], DAY, parts)
    db.maintain(point(DAY + ONE, "00:00"))
    row = read(fin)
    assert row["energy"] == Fraction("1.98")
    assert row["categories_kwh"] == {"hc": 3, "hp": 6}
    june = date(2026, 6, 14)
    assert fin.live(point(june, "13:30"), "1000")["category"] == "hp"
    assert fin.live(point(june, "14:30"), "1000")["category"] == "hc"
    assert import_day(db, ids["energy"], DAY+ONE, [(None, None, "9")])
    db.recalculate(str(DAY+ONE))
    assert read(fin, DAY+ONE)["total"] is None
    with pytest.raises(ValueError):
        windows("23:00-07:00,06:00-07:00")


@pytest.mark.parametrize("zone", ["Europe/Paris", "UTC"])
def test_tempo_six_rates_and_civil_boundary(tmp_path, zone):
    db, fin, _ = build(tmp_path, zone=zone)
    contract(fin, regime="tempo", prices=TEMPO)
    colors(fin, {"2026-11-11": "white", "2026-11-12": "red", "2026-11-13": "blue"})
    cases = [
        ("2026-11-11T12:00+01:00", "white_hp", ".30"),
        ("2026-11-12T05:59:59+01:00", "white_hc", ".15"),
        ("2026-11-12T06:00+01:00", "red_hp", ".80"),
        ("2026-11-12T22:00+01:00", "red_hc", ".25"),
        ("2026-11-13T06:00+01:00", "blue_hp", ".20"),
        ("2026-11-14T05:00+01:00", "blue_hc", ".10"),
        ("2026-11-14T06:00+01:00", None, None),
    ]
    for now, category, expected in cases:
        result = fin.live(stamp(datetime.fromisoformat(now)), 1000)
        assert result["category"] == category
        assert result["eur_per_hour"] == (Fraction(expected) if expected is not None else None)


@pytest.mark.parametrize("day, hc_count, hp_count, cost", [
    (date(2026, 3, 29), 7, 16, "4.60"), (date(2026, 10, 25), 9, 16, "5.00"),
])
def test_finance_dst_and_repeated_units(tmp_path, day, hc_count, hp_count, cost):
    db, fin, ids = build(tmp_path)
    contract(fin, regime="hphc", prices={"hc": ".20", "hp": ".20"}, hc="22:00-06:00")
    start, stop = bounds(day, PARIS)
    assert db.import_day(ids["energy"], day, "recorder",
                         [Span(at, at + HOUR, Decimal(1)) for at in range(start, stop, HOUR)])
    db.recalculate(str(day))
    row = read(fin, day)
    assert row["categories_kwh"] == {"hc": hc_count, "hp": hp_count}
    assert row["energy"] == Fraction(cost)
    for invalid in ("2026-03-29T02:30", "2026-10-25T02:30"):
        with pytest.raises(ValueError):
            effective_at(invalid, PARIS)


def test_unknown_price_known_category_and_subscription(tmp_path):
    db, fin, ids = build(tmp_path)
    contract(fin, prices={"base": None}, monthly="30")
    assert import_day(db, ids["energy"], DAY, [(None, None, "4")])
    db.recalculate(str(DAY))
    result = read(fin)
    assert result["categories_kwh"] == {"base": 4}
    assert result["energy"] is None and result["total"] is None
    assert result["unpriced_kwh"] == 4 and result["unallocated_kwh"] == 0
    assert result["subscription"] == 1
    missing = read(fin, DAY+ONE)
    assert missing["kwh"] is None and missing["total"] is None and missing["subscription"] == 1


def test_change_dated_and_explicit_retroactive_revision(tmp_path):
    db, fin, ids = build(tmp_path)
    contract(fin, monthly="30")
    contract(fin, "2026-11-12T13:15", monthly="60", prices={"base": ".50"}, supplier="Synthetic B")
    assert import_day(db, ids["energy"], DAY-ONE, [(None, None, "2")])
    assert import_day(db, ids["energy"], DAY, [(None, "13:15", "2"), ("13:15", None, "3")])
    assert import_day(db, ids["energy"], DAY+ONE, [(None, None, "2")])
    db.maintain(point(DAY+ONE*2, "00:00"))
    assert read(fin, DAY-ONE)["energy"] == Fraction(".40")
    row = read(fin)
    assert row["energy"] == Fraction("1.90")
    assert row["subscription"] == Fraction(139, 96)  # 13h15 × 1 €/day, 10h45 × 2 €/day
    assert read(fin, DAY+ONE)["energy"] == Fraction("1")
    with pytest.raises(ValueError):
        contract(fin, prices={"base": ".33"})
    contract(fin, prices={"base": ".33"}, correct=True)
    assert read(fin, DAY-ONE)["energy"] == Fraction(".66")
    assert read(fin)["energy"] == Fraction("2.16")
    contract(fin, "2026-11-13", regime="hphc", prices={"hp": ".4", "hc": ".2"},
             hc="22:00-06:00", supplier="Synthetic C")
    assert read(fin, DAY+ONE)["energy"] is None
    assert [r["regime"] for r in fin.revisions()["contracts"]] == ["hphc", "base", "base", "base"]


@pytest.mark.parametrize("start,end,first", [
    ("2025-02-01","2025-03-01", Fraction(39, 56)),
    ("2024-02-01","2024-03-01", Fraction(39, 58)),
    ("2026-04-01","2026-05-01", Fraction(13, 20)),
    ("2026-01-01","2026-02-01", Fraction(39, 62)),
])
def test_subscription_exact_month_even_without_consumption(tmp_path, start, end, first):
    db, fin, ids = build(tmp_path)
    contract(fin, start, end=end)
    start, end = date.fromisoformat(start), date.fromisoformat(end)
    result = fin.history("grid", start, end)
    assert result["days"][0]["subscription"] == first
    assert result["summary"]["subscription"] == Fraction("19.50")
    assert result["summary"]["total"] is None
    assert read(fin, end)["subscription"] is None
    assert import_day(db, ids["energy"], start, [(None, None, "0")])
    db.recalculate(str(start))
    assert read(fin, start)["energy"] == 0
    assert read(fin, start)["total"] == first


def test_subscription_midmonth_and_round_after_sum(tmp_path):
    _, fin, _ = build(tmp_path)
    contract(fin, "2026-02-02", monthly="28")
    contract(fin, "2026-02-11", monthly="42", end="2026-02-21")
    assert fin.history("grid", date(2026, 2, 1), date(2026, 3, 1))["summary"]["subscription"] == 24
    assert rounded(Fraction(".005")) == "0.01"
    assert rounded(Fraction("-.005")) == "-0.01"
    assert rounded(sum([Fraction(".004")] * 2)) == "0.01"


@pytest.mark.parametrize("tempo", [False, True])
def test_equipment_no_subscription_and_parent_overlap(tmp_path, tempo):
    a = Source("equipment:a", "sensor.parent", "parent", "energy", "equipment:a")
    b = Source("equipment:b", "sensor.child", "child", "energy", "equipment:b")
    db, fin, ids = build(tmp_path, extra=(a, b))
    if tempo:
        contract(fin, regime="tempo", prices=TEMPO)
        colors(fin, {"2026-11-11": "white", "2026-11-12": "red"})
    else:
        contract(fin, regime="hphc", prices={"hc": ".16", "hp": ".25"}, hc="22:00-06:00")
    shape = [(None, "06:00", "1"), ("06:00", "22:00", "2"), ("22:00", None, "0")]
    for role in ("energy", "equipment:a", "equipment:b"):
        assert import_day(db, ids[role], DAY, shape)
    db.recalculate(str(DAY))
    row = read(fin, scope=a.scope)
    assert row["subscription"] is None and row["total"] == Fraction("1.75" if tempo else ".66")
    graph = graph_settings({"disjoint": True, "devices": {
        a.entity: {"room": "R", "category": "C"}, b.entity: {"parent": a.entity, "room": "R", "category": "C"},
    }}, {a.entity: a.scope, b.entity: b.scope}, "grid")
    stats = analysis(fin, "grid", DAY, DAY+ONE, graph)
    assert stats["disjoint_roots"] == [a.scope]
    assert stats["groups"]["room"]["R"]["summary"]["kwh"] == 3
    assert stats["groups"]["category"]["C"]["summary"]["kwh"] == 3
    assert stats["unidentified"][str(DAY)]["energy"] == 0
    assert import_day(db, ids[b.role], DAY, [(None, "06:00", "2"), ("06:00", "22:00", "3"), ("22:00", None, "0")])
    db.recalculate(str(DAY))
    graph["devices"][a.scope]["include"] = False
    residual = analysis(fin, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert residual["status"] == "inconsistent" and residual["overlap_kwh"] == 2 and residual["kwh"] is None


def test_official_revision_snapshot_and_unventilated_total(tmp_path):
    db, fin, ids = build(tmp_path, mode="hybrid")
    contract(fin, regime="hphc", prices={"hc": ".16", "hp": ".25"}, monthly="30", hc="22:00-06:00")
    assert import_day(db, ids["energy"], DAY, [
        (None, "06:00", "3"), ("06:00", "22:00", "6"), ("22:00", None, "0"),
    ])
    db.apply_official([OfficialDay(DAY, "grid", 1, *bounds(DAY, PARIS), Decimal(10), True)])
    db.recalculate(str(DAY))
    row = read(fin)
    assert row["kwh"] == 10 and row["energy"] is None and row["total"] is None
    assert row["local_reference"]["energy"] == Fraction("1.98")
    assert row["local_reference"]["difference_kwh"] == 1

    def update():
        db.apply_official([OfficialDay(DAY, "grid", 2, *bounds(DAY, PARIS), Decimal(12), True)])

    with ThreadPoolExecutor(1) as pool:
        old = fin.history("grid", DAY, DAY+ONE, before_read=lambda: pool.submit(update).result())
    assert old["days"][0]["kwh"] == 10  # coherent read of generation 1, not a queued publication
    assert read(fin)["pending"] and read(fin)["kwh"] is None
    db.recalculate(str(DAY))
    assert read(fin)["kwh"] == 12 and read(fin)["local_reference"]["difference_kwh"] == 3
    contract(fin, "2024-01-01", regime="base", prices={"base": ".25"}, monthly="30", correct=True)
    assert read(fin)["total"] == 4
    assert db.apply_official([OfficialDay(DAY, "grid", 2, *bounds(DAY, PARIS), Decimal(12), True)]) == 0


def test_unrounded_durable_tariff_evidence_replay_and_new_boundary(tmp_path):
    db, fin, ids = build(tmp_path, policy=Policy(half_days=1))
    contract(fin, regime="hphc", prices={"hc": ".10", "hp": ".30"}, hc="22:00-06:15")
    shape = [(None, "06:15", "3"), ("06:15", "22:00", "5"), ("22:00", None, "0")]
    assert import_day(db, ids["energy"], DAY, shape)
    db.recalculate(str(DAY))
    assert read(fin)["energy"] == Fraction("1.80")
    db.maintain(point(DAY+ONE*4, "00:00"))
    assert not db.detail(DAY, "grid")["half"]
    assert read(fin)["energy"] == Fraction("1.80")
    assert not import_day(db, ids["energy"], DAY, shape)
    assert import_day(db, ids["energy"], DAY, [
        (None, "06:15", "4"), ("06:15", "22:00", "4"), ("22:00", None, "0"),
    ])
    assert read(fin)["energy"] == Fraction("1.60")
    assert not db.detail(DAY, "grid")["half"]
    contract(fin, regime="hphc", prices={"hc": ".15", "hp": ".25"}, hc="22:00-06:15", correct=True)
    assert read(fin)["energy"] == Fraction("1.60")
    contract(fin, "2026-11-12T10:00", regime="hphc", prices={"hc": ".15", "hp": ".50"}, hc="22:00-06:15")
    row = read(fin)
    assert row["energy_status"] == "partial" and row["priced_kwh"] == 4 and row["total"] is None


def test_monthly_forecast_misses_closed_days_but_models_future(tmp_path):
    db, fin, ids = build(tmp_path)
    contract(fin, monthly="30", prices={"base": ".50"})
    first = date(2026, 11, 1)
    for i in range(10):
        if i != 3:
            import_day(db, ids["energy"], first+ONE*i, [(None, None, "10")])
    db.maintain(point(first+ONE*10, "00:00"))
    row = overview(fin, "grid", date(2026, 11, 11), {"budget": "100"})
    monthly = row["month"]
    assert monthly["actual"]["energy"] == 45 and monthly["actual"]["subscription"] == 10
    assert monthly["historical_missing_days"] == 1 and monthly["future_days"] == 20
    assert monthly["future_energy"] == 100 and monthly["future_subscription"] == 20
    assert monthly["total"] is None and row["budget"]["remaining"] is None
    import_day(db, ids["energy"], first+ONE*3, [(None, None, "10")])
    db.recalculate(str(first+ONE*3))
    row = overview(fin, "grid", date(2026, 11, 11), {"budget": "100"})
    assert row["month"]["total"] == 180
    assert row["budget"]["remaining"] == 40 and row["budget"]["projected_overrun"] == 80


def test_annual_seasonality_and_billing_period(tmp_path):
    db, fin, ids = build(tmp_path)
    contract(fin, "2025-01-01", monthly="10", prices={"base": ".50"})
    start = date(2025, 1, 1)
    for i in range(365):
        day = start + ONE*i
        import_day(db, ids["energy"], day, [(None, None, "20" if day.month in (1, 2, 12) else "4")])
    db.maintain(point(date(2026, 1, 1), "00:00"), 500)
    plan = plan_settings({"start": "2026-01-01", "end": "2026-03-01", "monthly": "150",
                          "payments": [{"date": "2026-01-15", "status": "planned"},
                                       {"date": "2026-02-15", "status": "planned"}]})
    row = overview(fin, "grid", date(2026, 1, 1), plan)
    assert row["year"]["total"] == 1570  # 90 winter days at 10 €, 275 others at 2 €, 120 € fixed
    assert row["year"]["methods"] == {"prior_year": 365}
    assert row["billing"]["total"] == 610 and row["settlement"]["settlement"] == 310
    assert row["settlement"]["replacement"] == 305


def test_settlement_and_replacement_are_distinct():
    plan = plan_settings({"start": "2026-01-01", "end": "2027-01-01", "monthly": "150", "payments": [
        {"date": "2026-01-15", "status": "paid", "amount": "400"},
        *[{"date": f"2026-{month:02d}-15", "status": "planned"} for month in range(6, 10)],
    ]})
    as_of = date(2026, 6, 1)
    out = settlement(Fraction(1200), plan, as_of)
    assert out["settlement"] == 200 and out["replacement"] == 200 and out["rounding_balance"] == 0
    plan["payments"][1]["keep"] = True
    out = settlement(Fraction(1200), plan, as_of)
    assert rounded(out["replacement"]) == "216.67" and out["rounding_balance"] == Fraction("-.01")
    out = settlement(Fraction(350), {**plan, "payments": plan["payments"][:1]}, as_of)
    assert out["status"] == "credit" and out["settlement"] == -50 and out["replacement"] is None
    july = settlement(Fraction(1200), plan, date(2026, 7, 1))
    assert july["status"] == "due" and july["presumed_paid"] == 150 and july["settlement"] == 200
    unknown_amount = {**plan, "monthly": None}
    assert settlement(Fraction(1200), unknown_amount, date(2026, 7, 1))["status"] == "insufficient_data"
    assert budget_status(None, {"total": 0, "status": "complete"}, None)["remaining"] is None
    with pytest.raises(ValueError):
        plan_settings({**plan, "payments": [*plan["payments"], plan["payments"][1]]})


def test_populated_v8_backup_restores_measurements_and_costs(tmp_path):
    db, _, ids = build(tmp_path, mode="hybrid")
    import_day(db, ids["energy"], DAY, [(None, "12:00", "2"), ("12:00", None, "3")])
    db.apply_official([OfficialDay(DAY, "grid", 1, *bounds(DAY, PARIS), Decimal(6), True)])
    db.recalculate(str(DAY))
    fin = Finance(db)
    assert read(fin)["energy"] is None
    contract(fin, prices={"base": ".25"})
    assert read(fin)["energy"] == Fraction("1.50")
    snapshot, destination = tmp_path / "snapshot", tmp_path / "restored"
    db.backup(snapshot)
    Store.verify(snapshot)
    Store.restore(snapshot, destination)
    Store.verify(destination)
    restored = Store(destination, PARIS.key, "hybrid")
    restored.initialize()
    assert restored.day(DAY, "grid") == db.day(DAY, "grid")
    assert read(Finance(restored)) == read(fin)
    with db.transaction(write=False) as a, restored.transaction(write=False) as b:
        assert sorted(a.iterdump()) == sorted(b.iterdump())


def test_live_writes_survive_purge_and_restart(tmp_path):
    db, fin, ids = build(tmp_path, policy=Policy(half_days=1))
    contract(fin, regime="hphc", hc="22:00-06:00", prices={"hc": ".10", "hp": ".25"})
    db.ingest([(ids["energy"], Reading(point(DAY, tm), Decimal(str(kwh)))) for tm, kwh in (
        ("05:40", 0), ("06:00", 2), ("06:20", 5),
    )])
    db.maintain(point(DAY+ONE*4, "00:00"))
    assert not db.detail(DAY, "grid")["half"]
    restarted = Store(db.path, PARIS.key, policy=Policy(half_days=1))
    restarted.initialize()
    row = read(Finance(restarted))
    assert row["energy"] == Fraction(".95") and row["status"] == "partial"
    assert row["coverage_us"] == 2 * HOUR // 3 and row["total"] is None
    with restarted.transaction(write=False) as cx:
        assert cx.execute("SELECT value FROM checkpoint").fetchone()[0] is None
        assert catalog_from(cx, PARIS).contract(point(DAY, "12:00")).supplier == "Synthetic A"


def test_tempo_color_arriving_after_detail_purge(tmp_path):
    db, fin, ids = build(tmp_path, policy=Policy(half_days=1))
    contract(fin, regime="tempo", prices=TEMPO)
    assert import_day(db, ids["energy"], DAY, [
        (None, "06:00", "1"), ("06:00", "22:00", "2"), ("22:00", None, "3"),
    ])
    db.maintain(point(DAY+ONE*4, "00:00"))
    assert not db.detail(DAY, "grid")["half"] and read(fin)["energy"] is None
    colors(fin, {"2026-11-11": "white", "2026-11-12": "red"})
    assert read(fin)["energy"] == Fraction("2.50")
    assert read(fin)["categories_kwh"] == {"white_hc": 1, "red_hp": 2, "red_hc": 3}


def test_local_measured_indexes_without_schedule_and_price_change(tmp_path):
    indexes = tuple(Source(f"tariff:{cat}", f"sensor.{cat}", cat, "energy", "grid", "hphc") for cat in ("hp", "hc"))
    db, fin, ids = build(tmp_path, extra=indexes)
    contract(fin, regime="hphc", prices={"hc": ".16", "hp": ".25"})
    for role, kwh in [("energy", "9"), ("tariff:hp", "6"), ("tariff:hc", "3")]:
        import_day(db, ids[role], DAY, [(None, None, kwh)])
    db.recalculate(str(DAY))
    assert read(fin)["energy"] == Fraction("1.98")
    contract(fin, "2026-11-12T12:00", regime="hphc", prices={"hc": ".16", "hp": ".30"})
    row = read(fin)
    assert row["energy"] == Fraction(".48") and row["unpriced_kwh"] == 6 and row["total"] is None


def test_site_load_not_mistaken_for_bought_energy(tmp_path):
    other = Source("equipment:site", "sensor.site", "site", "energy", "site_load")
    db, fin, ids = build(tmp_path, extra=[other])
    contract(fin, prices={"base": ".20"}, monthly="30")
    import_day(db, ids[other.role], DAY, [(None, None, "10")])
    db.recalculate(str(DAY))
    result = read(fin, scope="site_load")
    assert result["kwh"] == 10 and result["subscription"] == 1
    assert result["energy"] is None and result["valuation"] == "site_load_not_grid_import"


def test_purge_keeps_priced_span_crossing_subscription_only_edit(tmp_path):
    db, fin, ids = build(tmp_path, policy=Policy(half_days=1))
    for label, amount in (("2024-01-01", "30"), ("2026-11-12T06:15", "60")):
        contract(fin, label, regime="hphc", monthly=amount, prices={"hc": ".10", "hp": ".25"}, hc="22:00-06:00")
    assert import_day(db, ids["energy"], DAY, [
        (None, "05:30", "0"), ("05:30", "06:00", "2"), ("06:00", "06:30", "3"), ("06:30", None, "0"),
    ])
    db.recalculate(str(DAY))
    assert read(fin)["energy"] == Fraction(".95")
    assert db.purge(point(DAY+ONE*4, "00:00"))
    assert not db.detail(DAY, "grid")["half"]
    row = read(fin)
    assert (row["energy"], row["energy_status"], row["categories_kwh"]) == (Fraction(".95"), "complete", {
        "hp": 3, "hc": 2,
    })


def test_contradictory_measured_tariff_indexes_are_not_substituted(tmp_path):
    indexes = tuple(Source(f"tariff:{cat}", f"meter_{cat}", cat, "energy", "grid", "hphc") for cat in ("hp", "hc"))
    db, fin, ids = build(tmp_path, extra=indexes)
    contract(fin, regime="hphc", prices={"hc": ".16", "hp": ".25"}, hc="22:00-06:00")
    import_day(db, ids["energy"], DAY, [(None, "06:00", "0"), ("06:00", "22:00", "9"), ("22:00", None, "0")])
    import_day(db, ids["tariff:hp"], DAY, [(None, None, "0")])
    import_day(db, ids["tariff:hc"], DAY, [(None, None, "9")])
    db.recalculate(str(DAY))
    row = read(fin)
    assert row["energy"] == Fraction("2.25") and row["total"] is None
    assert row["energy_status"] == "conflict" and row["tariff_conflict"]["index_energy"] == Fraction("1.44")


def test_prior_regime_zero_not_admitted_as_forecast_baseline(tmp_path):
    db, fin, ids = build(tmp_path)
    contract(fin, regime="tempo", prices=TEMPO)
    contract(fin, "2026-02-01", prices={"base": ".20"})
    february = date(2026, 2, 1)
    for i in range(1, 8):
        day = february-ONE*i
        import_day(db, ids["energy"], day, [(None, None, "0")])
        db.recalculate(str(day))
    assert read(fin, february-ONE)["energy"] == 0
    month = overview(fin, "grid", february, {})["month"]
    assert month["status"] == "insufficient_data" and month["modeled_energy_days"] == 0
    assert month["total"] is None and month["future_subscription"] == Fraction("19.50")


def test_initial_schema_rolls_back_and_retries(tmp_path, monkeypatch):
    from custom_components.eleconomy.engine import store as storage

    path = tmp_path / "new-v8"
    db = Store(path, PARIS.key)
    with monkeypatch.context() as mod:
        mod.setattr(storage, "CREATE_SCHEMA", (*storage.CREATE_SCHEMA, "INVALID SQL"))
        with pytest.raises(sqlite3.OperationalError):
            db.initialize()
    assert not path.exists()
    db.initialize()
    Store.verify(path)


def test_v8_interrupted_first_creation_never_publishes_an_incomplete_database(tmp_path):
    path = tmp_path / "new.sqlite"
    script = """
import os
from pathlib import Path
import sys
from custom_components.eleconomy.engine import store
class Interrupted(store.Store):
    def _connect(self, *args):
        db = super()._connect(*args)
        db.create_function("abort_creation", 0, lambda: os._exit(17))
        return db
store.CREATE_SCHEMA = ("PRAGMA cache_size=5", *store.CREATE_SCHEMA,
    "CREATE TABLE spill (v BLOB)", "INSERT INTO spill VALUES(zeroblob(1048576))",
    "SELECT abort_creation()")
Interrupted(Path(sys.argv[1]), "Europe/Paris").initialize()
"""
    run = subprocess.run([sys.executable, "-c", script, str(path)], timeout=5, check=False)
    assert run.returncode == 17
    assert not path.exists()
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert before
    Store(path, PARIS.key).initialize()
    Store.verify(path)
    assert {name: (tmp_path/name).read_bytes() for name in before} == before


@pytest.mark.parametrize("committed", [False, True])
def test_v8_tariff_ledger_is_atomic_on_process_interruption(tmp_path, committed):
    db, fin, ids = build(tmp_path)
    contract(fin, prices={"base": ".20"})
    assert import_day(db, ids["energy"], DAY, [(None, None, "10")])
    assert db.recalculate(str(DAY))
    before = fin.revisions()["contracts"]
    # Exit without unwinding the connection or a context manager; write a
    # price correction and its idempotence receipt in the same transaction.
    script = """
import os
from pathlib import Path
import sys
from custom_components.eleconomy.engine.finance import Finance
from custom_components.eleconomy.engine.store import Store
from custom_components.eleconomy.engine.tariffs import effective_at
db = Store(Path(sys.argv[1]), "Europe/Paris")
conn = db._connect()
conn.execute("BEGIN IMMEDIATE")
Finance(db)._put_contract(conn, {"effective":effective_at("2024-01-01", db.zone), "regime":"base",
    "correct":True, "payload":{"supplier":"Fixture","monthly":"19.50","prices":{"base":".30"}}})
conn.execute("INSERT INTO finance_commands VALUES ('interruption-test')")
if sys.argv[2] == "True":
    conn.commit()
os._exit(17)
"""
    result = subprocess.run([sys.executable, "-c", script, str(db.path), str(committed)], timeout=5, check=False)
    assert result.returncode == 17
    reloaded = Store(db.path, PARIS.key)
    reloaded.initialize()
    Store.verify(db.path)
    finance = Finance(reloaded)
    rows = finance.revisions()["contracts"]
    assert len(rows) == 1 + committed and rows[-1] == before[0]
    assert {row["contract_id"] for row in rows} == {before[0]["contract_id"]}
    assert read(finance)["energy"] == (3 if committed else 2)
    with reloaded.transaction(write=False) as cx:
        assert cx.execute("SELECT COUNT(*) FROM finance_commands WHERE id='interruption-test'").fetchone() == (int(committed),)


@pytest.mark.parametrize("version,pending_reference", [(7, False), (10, False), (7, True), (8, True), (9, True)])
def test_hot_rollback_journal_is_recovered_only_for_reference_schema(tmp_path, version, pending_reference):
    db, fin, ids = build(tmp_path)
    contract(fin, prices={"base": ".30"})
    assert import_day(db, ids["energy"], DAY, [(None, None, "10")])
    assert db.recalculate(str(DAY))
    snapshot, restored = tmp_path / "snapshot", tmp_path / "restored"
    db.backup(snapshot)
    Store.restore(snapshot, restored)
    script = """
import os
import sqlite3
import sys
from custom_components.eleconomy.engine.schema import APPLICATION_ID, SCHEMA
db = sqlite3.connect(sys.argv[1], isolation_level=None)
assert db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
db.execute(f"PRAGMA user_version={int(sys.argv[2])}")
db.execute("PRAGMA synchronous=FULL")
db.execute("PRAGMA cache_size=5")
db.execute("BEGIN IMMEDIATE")
if sys.argv[3] == "True":
    db.execute(f"PRAGMA application_id={APPLICATION_ID}")
    db.execute(f"PRAGMA user_version={SCHEMA}")
db.execute("UPDATE contract_revisions SET payload=json_set(payload,'$.prices.base','0.99')")
db.execute("CREATE TABLE spill (payload BLOB)")
db.execute("INSERT INTO spill VALUES (zeroblob(1048576))")
os._exit(17)
"""
    run = subprocess.run([sys.executable, "-c", script, str(restored), str(version), str(pending_reference)],
                         check=False, timeout=5)
    assert run.returncode == 17
    journal = restored.with_name(restored.name + "-journal")
    if pending_reference:
        # Model interruption after page 1 reaches the main file, without
        # relying on SQLite's page-cache flush ordering in this test build.
        with restored.open("r+b") as output:
            output.seek(60)
            output.write((10).to_bytes(4, "big"))
            output.seek(68)
            output.write(APPLICATION_ID.to_bytes(4, "big"))
    before = restored.read_bytes(), journal.read_bytes()
    with pytest.raises(sqlite3.OperationalError) as err:
        with sqlite3.connect(restored.as_uri()+"?mode=ro", uri=True) as conn:
            conn.execute("SELECT * FROM sqlite_schema").fetchall()
    assert err.value.sqlite_errorcode == sqlite3.SQLITE_READONLY_ROLLBACK
    control = tmp_path / "native"
    shutil.copyfile(restored, control)
    shutil.copyfile(journal, control.with_name(control.name+"-journal"))
    with sqlite3.connect(control) as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (version,)
        assert conn.execute("SELECT json_extract(payload,'$.prices.base') FROM contract_revisions").fetchall() == [(".30",)]
        assert not conn.execute("SELECT 1 FROM sqlite_schema WHERE name='spill'").fetchone()
    reopened = Store(restored, PARIS.key)
    if version != 10:
        with pytest.raises(IncompatibleSchema, match=f"development database v{version}"):
            reopened.initialize()
        assert (restored.read_bytes(), journal.read_bytes()) == before
    else:
        reopened.initialize()
        assert not journal.exists()
        Store.verify(restored)
        assert read(Finance(reopened)) == read(fin)


def test_overview_live_and_daily_share_snapshot_during_price_edit(tmp_path, monkeypatch):
    db, fin, ids = build(tmp_path)
    contract(fin, prices={"base": ".20"})
    assert import_day(db, ids["energy"], DAY, [(None, None, "10")])
    db.recalculate(str(DAY))
    rows = fin.rows

    def intercepted(*args):
        monkeypatch.setattr(fin, "rows", rows)
        contract(fin, prices={"base": ".30"}, correct=True)
        return rows(*args)

    monkeypatch.setattr(fin, "rows", intercepted)
    live = (point(DAY, "12:00"), "1000", None)
    old = overview(fin, "grid", DAY, {}, live=live)
    assert old["today"]["energy"] == 2 and old["live"]["eur_per_hour"] == Fraction(".20")
    new = overview(fin, "grid", DAY, {}, live=live)
    assert new["today"]["energy"] == 3 and new["live"]["eur_per_hour"] == Fraction(".30")


def test_disjoint_totals_only_value_attested_epochs(tmp_path):
    device = Source("equipment:a", "sensor.device", "device", "energy", "equipment:a")
    db, fin, ids = build(tmp_path, extra=[device])
    contract(fin)
    import_day(db, ids["energy"], DAY, [(None, None, "10")])
    import_day(db, ids[device.role], DAY, [(None, None, "4")])
    db.recalculate(str(DAY))
    graph = graph_settings({"disjoint": True, "devices": {device.entity: {"room": "R"}}},
                           {device.entity: device.scope}, "grid")
    result = analysis(fin, "grid", DAY, DAY+ONE, graph, attested_epochs={
        "grid": [ids["energy"]], device.scope: [ids[device.role]+1],
    })
    assert result["devices"][device.scope]["kwh"] == 4  # independent history retained
    assert result["groups"]["room"]["R"]["summary"] is None
    assert result["unidentified"][str(DAY)]["status"] == "unattested_epoch"


def test_group_cannot_sum_partly_overlapping_children_of_one_attested_root(tmp_path):
    p, a, b, q = (Source(f"equipment:{name}", f"sensor.{name}", name, "energy", f"equipment:{name}")
                  for name in ("p", "a", "b", "q"))
    db, fin, ids = build(tmp_path, extra=[p, a, b, q])
    contract(fin)
    for role, value in (("energy", "13"), (p.role, "10"), (a.role, "6"), (b.role, "7"), (q.role, "2")):
        import_day(db, ids[role], DAY, [(None, None, value)])
    db.recalculate(str(DAY))
    graph = graph_settings({"disjoint": True, "devices": {
        p.entity: {"room": "parent"}, a.entity: {"room": "same_room", "parent": p.entity, "category": "known"},
        b.entity: {"room": "same_room", "parent": p.entity}, q.entity: {"category": "known"},
    }}, {s.entity: s.scope for s in (p, a, b, q)}, "grid")
    result = analysis(fin, "grid", DAY, DAY+ONE, graph, attested_epochs={
        "grid": [ids["energy"]], **{s.scope: [ids[s.role]] for s in (p, a, b, q)},
    })
    assert result["devices"][a.scope]["kwh"] == 6 and result["devices"][b.scope]["kwh"] == 7
    risky = result["groups"]["room"]["same_room"]
    assert risky["members"] == [a.scope, b.scope] and risky["summary"] is None
    assert risky["status"] == "unproven_disjoint"
    assert result["groups"]["category"]["known"]["summary"]["kwh"] == 8  # distinct branches
    assert result["disjoint_roots"] == [p.scope, q.scope]
    assert result["unidentified"][str(DAY)]["kwh"] == 1
    graph["devices"][p.scope]["include"] = False
    without_parent = analysis(fin, "grid", DAY, DAY+ONE, graph)
    assert without_parent["attribution_status"] == "unproven_disjoint"
    assert without_parent["unidentified"] is None
    assert without_parent["groups"]["category"]["known"]["summary"] is None
