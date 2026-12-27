"""Financial oracles with independently chosen prices, quantities and totals."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from custom_components.eleconomy.nucleus_ha import HAFinance as Finance
from custom_components.eleconomy.engine.equipment import analysis, graph_settings
from custom_components.eleconomy.engine.evidence import catalog_from
from custom_components.eleconomy.engine.finance import rounded
from custom_components.eleconomy.engine.forecast import budget_status, overview, plan_settings, settlement
from custom_components.eleconomy.engine.model import HOUR, Policy, Reading, Source, Span, bounds, stamp
from tests.nucleus_fixture import official
from tests.nucleus_fixture import configure, publish_day, replace_day, store_at
from custom_components.eleconomy.engine.tariffs import effective_at, windows

PARIS = ZoneInfo("Europe/Paris")
DAY = date(2026, 11, 12)
ONE = timedelta(days=1)
TEMPO = dict(blue_hp=".20", blue_hc=".10", white_hp=".30", white_hc=".15", red_hp=".80", red_hc=".25")


def build(tmp_path, *, mode="local", policy=Policy(), extra=(), zone=PARIS.key):
    store = store_at(tmp_path / "finance.sqlite", zone, mode, policy)
    store.initialize()
    main = Source("energy", "sensor.total", "synthetic-total", "energy", "grid")
    start = effective_at("2023-01-01", store.zone)
    ids = configure(store, (main, *extra), start)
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


def import_day(store, epoch, day, parts, *, correct=False):
    span = [Span(point(day, a, store.zone) if a else bounds(day, store.zone)[0],
                 point(day, b, store.zone) if b else bounds(day, store.zone)[1], Decimal(kwh))
            for a, b, kwh in parts]
    return (replace_day if correct else publish_day)(store, epoch, day, "recorder", span)


def read(fin, day=DAY, scope="grid"):
    return fin.history(scope, day, day + ONE)["days"][0]


def test_base_amount_and_snapshot_idempotence(tmp_path):
    db, fin, ids = build(tmp_path)
    assert contract(fin, label="2026-11-01", monthly="15")
    assert not contract(fin, label="2026-11-01", monthly="15")
    assert import_day(db, ids["energy"], DAY, [(None, None, "8.25")])
    result = read(fin)
    assert (result["energy"], result["subscription"], result["total"]) == (
        Fraction("1.65"), Fraction(".50"), Fraction("2.15"),
    )
    assert result["categories_kwh"] == {"base": Decimal("8.25")}
    assert fin.live(point(DAY, "12:00"), "1000")["eur_per_hour"] == Fraction(".20")
    assert not import_day(db, ids["energy"], DAY, [(None, None, "8.25")])


@pytest.mark.parametrize("quantity,begin,expected", [
    ("5", None, Fraction(5)), ("0", None, Fraction(4)),
    ("5", "06:00", Fraction(5)), (None, None, Fraction(4)),
])
def test_current_budget_uses_same_actual_as_month_history(tmp_path, quantity, begin, expected):
    from custom_components.eleconomy.ui_analysis import calendar_month
    from custom_components.eleconomy.ui_data import dashboard, timeline

    db, fin, epoch = build(tmp_path)
    contract(fin, monthly="30")
    first, today = date(2026, 11, 1), date(2026, 11, 2)
    assert import_day(db, epoch["energy"], first, [(None, None, "10")])
    if quantity is not None:
        assert import_day(db, epoch["energy"], today, [(begin, "12:00", quantity)])
    now = point(today, "13:00")
    data = dashboard(fin, "grid", today, {"budget": "60"}, now)
    # 10 × 0.20 + 1 = 3 € closed; open adds 1 € subscription + 0 or 1 € energy.
    assert data["observed"]["month"]["total"] == expected
    assert data["budget"]["actual"] == expected
    assert data["month"]["actual"]["total"] == 3
    assert data["budget"]["remaining"] == (60 - expected if expected is not None else None)
    if begin is not None or quantity is None:
        assert data["budget"]["actual_status"] == "partial"
        assert dashboard(fin,"grid",today,{"budget":"600"},now)["budget"]["dated_level"] == "unknown"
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
    subscription = Fraction(11 + 2*(hours-11),hours)
    assert b-a==hours*HOUR
    with db.transaction() as cx:
        assert catalog_from(cx,PARIS).subscription(today)==(subscription,True)
    def publish(right):
        assert replace_day(db, epoch["energy"],today,"recorder",[
            Span(a,a+11*HOUR,Decimal(10)), Span(a+11*HOUR,right,Decimal(10)),
        ])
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
    expected_next = Fraction(2*length, 31) if today.day==length else total+2
    assert following["budget"]["actual"] == expected_next and following["budget"]["actual_status"] == "partial"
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
    assert import_day(db,epoch["energy"],today,[("01:00" if gap else None,"12:00","0")])
    now = point(today,"13:00")
    expected = 4  # 3 € first day + 1 € subscription + 0 kWh × any price
    data = dashboard(fin,"grid",today,{"budget":"60"},now)
    assert data["budget"]["actual"] == expected
    assert data["budget"]["remaining"] == 56
    assert data["budget"]["actual_status"] == ("partial" if gap else "provisional")
    assert timeline(fin,"grid",first,today+ONE,"day",now)["summary"]["total"] == expected
    assert calendar_month(fin,"grid",first,now,{},"60")["budget_actual"] == expected
    if not gap:
        assert import_day(db,epoch["energy"],today,[(None,None,"0")], correct=True)
        following = dashboard(fin,"grid",today+ONE,{"budget":"60"},bounds(today,PARIS)[1])
        assert following["observed"]["month"]["closed_total"] == 4
        assert following["budget"]["actual"] == 5 and following["budget"]["actual_status"] == "partial"


def test_budget_does_not_flag_overrun_invisible_at_cent_precision(tmp_path):
    from custom_components.eleconomy.ui_data import dashboard

    db, fin, epoch = build(tmp_path)
    contract(fin,monthly="30")
    first,today = date(2026,11,1),date(2026,11,2)
    assert import_day(db,epoch["energy"],first,[(None,None,"10")])
    for quantity,level in ((".02","near"),(".03","over")):
        assert import_day(db,epoch["energy"],today,[(None,"12:00",quantity)], correct=True)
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
    assert import_day(db,epoch["energy"],today,[(None,"12:00","10")])
    data=dashboard(fin,"grid",today,{"budget":"16"},point(today,"13:00"))
    # A model of 5 kWh for today contradicts its 10 kWh already measured.
    assert data["month"]["total"] is None
    assert data["month"]["actual"]["total"]==14
    assert data["budget"]["actual"]==17 and data["budget"]["monthly_exceeded"]
    assert data["budget"]["projected_overrun"] is None
    start,end=bounds(today,PARIS)
    assert official(db, today, 15)
    next_day=dashboard(fin,"grid",today+ONE,{"budget":"16"},end)
    assert next_day["observed"]["month"]["closed_total"]==18  # replaced 10 kWh, not added to 15 kWh.
    assert next_day["budget"]["actual"] == 19 and next_day["budget"]["actual_status"] == "partial"
    assert next_day["budget"]["dated_level"] == "over"  # known expenses alone exceed the goal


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
    assert read(fin, DAY+ONE)["total"] == Fraction(".65") and read(fin, DAY+ONE)["status"] == "partial"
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
    result = read(fin)
    assert result["categories_kwh"] == {"base": 4}
    assert result["energy"] is None and result["total"] == 1 and result["status"] == "partial"
    assert result["unpriced_kwh"] == 4 and result["unallocated_kwh"] == 0
    assert result["subscription"] == 1
    missing = read(fin, DAY+ONE)
    assert missing["kwh"] is None and missing["energy"] is None and missing["total"] == missing["subscription"] == 1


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
    assert result["summary"]["total"] == Fraction("19.50") and result["summary"]["status"] == "partial"
    assert read(fin, end)["subscription"] is None
    assert import_day(db, ids["energy"], start, [(None, None, "0")])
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
    assert import_day(db, ids[b.role], DAY, [(None, "06:00", "2"), ("06:00", "22:00", "3"), ("22:00", None, "0")],
                      correct=True)
    graph["devices"][a.scope]["include"] = False
    residual = analysis(fin, "grid", DAY, DAY+ONE, graph)["unidentified"][str(DAY)]
    assert residual["status"] == "inconsistent" and residual["overlap_kwh"] == 2 and residual["kwh"] is None


def test_official_revision_snapshot_and_unventilated_total(tmp_path):
    db, fin, ids = build(tmp_path, mode="hybrid")
    from custom_components.eleconomy.nucleus_remote import NucleusLedger

    ledger = NucleusLedger(db, "conso_api", 7)
    ledger.activate("00000000000001", "credential")
    ledger.attest_epochs("00000000000001", [ids["energy"]])
    contract(fin, regime="hphc", prices={"hc": ".16", "hp": ".25"}, monthly="30", hc="22:00-06:00")
    assert import_day(db, ids["energy"], DAY, [
        (None, "06:00", "3"), ("06:00", "22:00", "6"), ("22:00", None, "0"),
    ])
    meter = db.epochs_by_id[ids["energy"]]["meter"]
    official(db, DAY, 10, version=0, meter=meter)
    row = read(fin)
    assert row["kwh"] == 10 and row["energy"] is None and row["total"] == 1 and row["status"] == "partial"
    assert row["local_reference"]["energy"] == Fraction("1.98")
    assert row["local_reference"]["difference_kwh"] == 1

    def update():
        official(db, DAY, 12, version=1, meter=meter)

    with ThreadPoolExecutor(1) as pool:
        old = fin.history("grid", DAY, DAY+ONE, before_read=lambda: pool.submit(update).result())
    assert old["days"][0]["kwh"] == 10  # coherent read of generation 1, not a queued publication
    assert not read(fin)["pending"]
    assert read(fin)["kwh"] == 12 and read(fin)["local_reference"]["difference_kwh"] == 3
    contract(fin, "2024-01-01", regime="base", prices={"base": ".25"}, monthly="30", correct=True)
    assert read(fin)["total"] == 4
    assert official(db, DAY, 12, version=1, meter=meter) == 0


def test_unrounded_durable_tariff_evidence_replay_and_new_boundary(tmp_path):
    db, fin, ids = build(tmp_path, policy=Policy(half_days=1))
    contract(fin, regime="hphc", prices={"hc": ".10", "hp": ".30"}, hc="22:00-06:15")
    shape = [(None, "06:15", "3"), ("06:15", "22:00", "5"), ("22:00", None, "0")]
    assert import_day(db, ids["energy"], DAY, shape)
    assert read(fin)["energy"] == Fraction("1.80")
    db.maintain(point(DAY+ONE*4, "00:00"))
    assert not db.detail(DAY, "grid")["half"]
    assert read(fin)["energy"] == Fraction("1.80")
    assert not import_day(db, ids["energy"], DAY, shape)
    assert import_day(db, ids["energy"], DAY, [
        (None, "06:15", "4"), ("06:15", "22:00", "4"), ("22:00", None, "0"),
    ], correct=True)
    assert read(fin)["energy"] == Fraction("1.60")
    assert not db.detail(DAY, "grid")["half"]
    contract(fin, regime="hphc", prices={"hc": ".15", "hp": ".25"}, hc="22:00-06:15", correct=True)
    assert read(fin)["energy"] == Fraction("1.60")
    contract(fin, "2026-11-12T10:00", regime="hphc", prices={"hc": ".15", "hp": ".50"}, hc="22:00-06:15")
    row = read(fin)
    assert row["energy_status"] == "partial" and row["priced_kwh"] == 4 and row["total"] == Fraction("1.25")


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
    assert monthly["total"] == 180 and monthly["historical_estimated_energy"] == 5
    assert row["budget"]["remaining"] == 45 and row["budget"]["actual_status"] == "partial"
    import_day(db, ids["energy"], first+ONE*3, [(None, None, "10")])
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
    db.maintain(point(date(2026, 1, 1), "00:00"))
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


def test_live_writes_survive_purge_and_restart(tmp_path):
    db, fin, ids = build(tmp_path, policy=Policy(half_days=1))
    contract(fin, regime="hphc", hc="22:00-06:00", prices={"hc": ".10", "hp": ".25"})
    db.ingest([(ids["energy"], Reading(point(DAY, tm), Decimal(str(kwh)))) for tm, kwh in (
        ("05:40", 0), ("06:00", 2), ("06:20", 5),
    )])
    db.maintain(point(DAY+ONE*4, "00:00"))
    with db.transaction(write=False) as cx:
        assert not db.half_rows(cx, catalog_from(cx, PARIS), "grid", DAY, point(DAY+ONE*4, "00:00"))
    restarted = store_at(db.path, PARIS.key, policy=Policy(half_days=1))
    restarted.initialize()
    row = read(Finance(restarted))
    assert row["energy"] == Fraction(".95") and row["status"] == "partial"
    assert row["coverage_us"] == 2 * HOUR // 3 and row["total"] == Fraction("1.60") and row["status"] == "partial"
    with restarted.transaction(write=False) as cx:
        assert not cx.execute("SELECT 1 FROM detail WHERE at>=? AND at<?", bounds(DAY, PARIS)).fetchone()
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
    assert read(fin)["energy"] == Fraction("1.98")
    contract(fin, "2026-11-12T12:00", regime="hphc", prices={"hc": ".16", "hp": ".30"})
    row = read(fin)
    assert row["energy"] == Fraction(".48") and row["unpriced_kwh"] == 6
    assert row["total"] == Fraction("1.13") and row["status"] == "partial"


def test_site_load_not_mistaken_for_bought_energy(tmp_path):
    other = Source("equipment:site", "sensor.site", "site", "energy", "site_load")
    db, fin, ids = build(tmp_path, extra=[other])
    contract(fin, prices={"base": ".20"}, monthly="30")
    import_day(db, ids[other.role], DAY, [(None, None, "10")])
    result = read(fin, scope="site_load")
    assert result["kwh"] == 10 and result["total"] == result["subscription"] == 1 and result["status"] == "partial"
    assert result["energy"] is None and result["valuation"] == "site_load_not_grid_import"


def test_purge_keeps_priced_span_crossing_subscription_only_edit(tmp_path):
    db, fin, ids = build(tmp_path, policy=Policy(half_days=1))
    for label, amount in (("2024-01-01", "30"), ("2026-11-12T06:15", "60")):
        contract(fin, label, regime="hphc", monthly=amount, prices={"hc": ".10", "hp": ".25"}, hc="22:00-06:00")
    assert import_day(db, ids["energy"], DAY, [
        (None, "05:30", "0"), ("05:30", "06:00", "2"), ("06:00", "06:30", "3"), ("06:30", None, "0"),
    ])
    assert read(fin)["energy"] == Fraction(".95")
    db.maintain(point(DAY+ONE*4, "00:00"))
    with db.transaction(write=False) as cx:
        assert not db.half_rows(cx, catalog_from(cx, PARIS), "grid", DAY, point(DAY+ONE*4, "00:00"))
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
    row = read(fin)
    assert row["energy"] == Fraction("2.25") and row["total"] == Fraction("2.90") and row["status"] == "partial"
    assert row["energy_status"] == "conflict" and row["tariff_conflict"]["excess_kwh"] == 9


def test_prior_regime_zero_not_admitted_as_forecast_baseline(tmp_path):
    db, fin, ids = build(tmp_path)
    contract(fin, regime="tempo", prices=TEMPO)
    contract(fin, "2026-02-01", prices={"base": ".20"})
    february = date(2026, 2, 1)
    for i in range(1, 8):
        day = february-ONE*i
        import_day(db, ids["energy"], day, [(None, None, "0")])
    old = read(fin, february-ONE)
    assert old["kwh"] == 0 and old["energy"] is None  # a zero is not a known Tempo price
    month = overview(fin, "grid", february, {})["month"]
    assert month["status"] == "insufficient_data" and month["modeled_energy_days"] == 0
    assert month["total"] is None and month["future_subscription"] == Fraction("19.50")


def test_overview_live_and_daily_share_snapshot_during_price_edit(tmp_path, monkeypatch):
    db, fin, ids = build(tmp_path)
    contract(fin, prices={"base": ".20"})
    assert import_day(db, ids["energy"], DAY, [(None, None, "10")])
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
