"""Functional completion witnesses; no real meter, secrets or network."""

import asyncio
import csv
import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from io import StringIO

import pytest

from custom_components.eleconomy.nucleus_ha import HAFinance as Finance
from custom_components.eleconomy.engine.evidence import catalog_from
from custom_components.eleconomy.engine.forecast import predict
from custom_components.eleconomy.engine.gateways import ConsoAPI, Credentials, GatewayError, MyElectricalData
from custom_components.eleconomy.engine.model import HALF, HOUR, Source, Span, bounds
from custom_components.eleconomy.nucleus_remote import NucleusLedger as RemoteLedger
from tests.nucleus_fixture import configure, publish_day, replace_day, store_at
from custom_components.eleconomy.engine.tariffs import effective_at
from custom_components.eleconomy.engine.tempo_feed import published
from custom_components.eleconomy.ui_analysis import background, calendar_detail, calendar_month, comparison, export_csv
from custom_components.eleconomy.ui_data import reliability

SCOPE = "grid_import"
DAY = date(2026, 12, 3)
METER = "00000000000001"
TOKEN = "fixture-only"


def fixture_measure(day, value, meter=METER):
    return {"idPrm": meter, "pas": "P1D", "etapeMetier": "BEST", "typeValeur": "GLOBALE",
            "grandeur": [{"grandeurMetier": "CONS", "grandeurPhysique": "EA", "unite": "Wh",
                          "points": [{"d": str(day), "v": value}]}]}


class FixtureTransport:
    def __init__(self, value):
        self.value = value
        self.calls = []

    async def get_json(self, url, *, headers, params):
        self.calls.append((url, headers, params))
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


@pytest.mark.parametrize("adapter", [MyElectricalData, ConsoAPI])
def test_mesures_v2_never_invents_zero_or_accepts_different_meter(adapter):
    end = DAY + timedelta(days=2)
    sample = fixture_measure(DAY, "14420")
    transport = FixtureTransport((200, None, {"success": True, "data": sample} if adapter is MyElectricalData else sample))
    credentials = Credentials(METER, TOKEN)
    provider = adapter(transport, credentials)
    result, = asyncio.run(provider.read_days(DAY, end))
    assert result.day == DAY and result.kwh == Decimal("14.42")
    assert TOKEN not in repr(credentials) and METER not in repr(credentials)
    url, headers, params = transport.calls[0]
    assert headers["Authorization"] == "Bearer " + TOKEN
    if adapter is MyElectricalData:
        assert headers["X-MED-Format"] == "2026" and url.endswith(f"/daily/{METER}") and params["use_cache"] == "false"
    else:
        assert params == {"pointId": METER, "dateDebut": str(DAY), "dateFin": str(end)}
    for edit in ({"idPrm": "00000000000002"}, {"pas": "PT30M"}, {"grandeur": []}, {"etapeMetier": ""}):
        bad = {**sample, **edit}
        transport.value = (200, None, {"success": True, "data": bad} if adapter is MyElectricalData else bad)
        with pytest.raises(GatewayError, match="invalid_payload"):
            asyncio.run(provider.read_days(DAY, end))


@pytest.mark.parametrize("status,code", [(401, "reauth"), (403, "forbidden"), (404, "unavailable"),
                                         (429, "limited"), (503, "temporary"), (302, "unexpected_status")])
def test_gateway_failure_codes_are_safe(status, code):
    transport = FixtureTransport((status, 3600, {"err": TOKEN}))
    with pytest.raises(GatewayError, match=code) as exc:
        asyncio.run(ConsoAPI(transport, Credentials(METER, TOKEN)).read_days(DAY, DAY+timedelta(days=1)))
    assert TOKEN not in str(exc.value)
    if code == "limited":
        assert exc.value.retry_after == 3600


def setup(tmp_path, *, date_=DAY, mode="local"):
    store = store_at(tmp_path/"analysis.sqlite", "Europe/Paris", mode)
    store.initialize(str(date_))
    at, _ = bounds(date_-timedelta(days=60), store.zone)
    epoch = configure(store, [Source("energy", "fixture", "fixture", "energy", SCOPE)], at)["energy"]
    finance = Finance(store)
    finance.apply({"id":"initial", "contract":{"effective":at, "regime":"base", "payload":{
        "supplier":"Fixture","monthly":"31","prices":{"base":".25"},
    }}})
    return store, finance, epoch


def publish(store, epoch, day, kwh, cells=0, prefix=None):
    a,b = bounds(day,store.zone)
    b = a + prefix if prefix else b
    spans = ([Span(left, left+HALF, Decimal(kwh) if i < 10 else Decimal(kwh)*2)
              for i,left in enumerate(range(a,b,HALF))]
             if cells else [Span(a,b,Decimal(kwh))])
    assert publish_day(store, epoch, day, "recorder", spans)


def test_remote_resume_revision_no_duplicate_and_no_identity_merge(tmp_path):
    store, finance, epoch = setup(tmp_path, mode="hybrid")
    yesterday = DAY-timedelta(days=1)
    publish(store, epoch, yesterday, "9")
    now, _ = bounds(DAY, store.zone)
    ledger = RemoteLedger(store, "conso_api", 7)
    ledger.activate(METER, "cred")
    abandoned = ledger.reserve(now, "daily")
    assert abandoned and ledger.reserve(now+23*HOUR) is None
    transport = FixtureTransport((200, None, fixture_measure(yesterday, "10000")))
    gateway = ConsoAPI(transport, Credentials(METER, TOKEN))
    window = RemoteLedger(store, "conso_api", 7).reserve(now+24*HOUR, "daily")
    rows = asyncio.run(gateway.read_days(window.start, window.end))
    assert not ledger.complete(abandoned, rows, now, METER)
    assert ledger.complete(window, rows, now, METER)
    assert not ledger.complete(window, rows, now, METER)
    report = store.day(yesterday, SCOPE)
    assert report["total"]["value"] == "10" and report["total"]["origin"] == "conso_api"
    assert report["local"][0]["value"] == "9"
    assert finance.history(SCOPE, yesterday, DAY)["summary"]["energy"] == Fraction("2.50")
    assert not ledger.check_meter("00000000000002")
    other = RemoteLedger(store, "myelectricaldata", 10)
    with pytest.raises(ValueError, match="Different meter"):
        other.activate("00000000000002", "other")
    other.activate(METER, "same")
    new = other.reserve(now+24*HOUR)
    med_data = FixtureTransport((200, None, {"success": True, "data": fixture_measure(yesterday, "12000")}))
    med_rows = asyncio.run(MyElectricalData(med_data, Credentials(METER,TOKEN)).read_days(new.start,new.end))
    assert other.complete(new, med_rows, now, METER)
    assert store.day(yesterday,SCOPE)["total"]["origin"] == "myelectricaldata"
    assert store.day(yesterday,SCOPE)["total"]["value"] == "12"
    assert TOKEN not in str(other.status()) and METER not in str(other.status())


def test_throttling_and_reauthorization_persist(tmp_path):
    store, _, _ = setup(tmp_path, mode="enedis")
    now, _ = bounds(DAY, store.zone)
    ledger = RemoteLedger(store,"conso_api",0)
    ledger.activate(METER,"first")
    request = ledger.reserve(now)
    ledger.fail(request, "limited", now, 48*3600)
    assert ledger.reserve(now+47*HOUR) is None
    request = ledger.reserve(now+48*HOUR)
    ledger.fail(request, "reauth", now+48*HOUR)
    assert ledger.reserve(now+120*HOUR) is None
    ledger.activate(METER,"next")
    assert ledger.reserve(now+120*HOUR)


def test_med_depth_can_expand_after_completed_short_import(tmp_path):
    store, _, _ = setup(tmp_path, mode="hybrid")
    now, _ = bounds(DAY, store.zone)
    only_recent = RemoteLedger(store, "myelectricaldata", 7)
    only_recent.activate(METER, "first")
    recent = only_recent.reserve(now)
    from custom_components.eleconomy.engine.gateways import DailyMeasurement

    only_recent.complete(recent, (DailyMeasurement(DAY-timedelta(days=1), Decimal(5)),), now, METER)
    assert only_recent.reserve(now+12*HOUR) is None
    wider = RemoteLedger(store, "myelectricaldata", 90)
    wider.activate(METER, "again")
    assert wider.reserve(now+23*HOUR) is None
    old = wider.reserve(now+24*HOUR)
    assert old.backfill and old.end == recent.start
    assert old.end-old.start == timedelta(days=31)


def test_historical_comparison_refuses_unattested_meter_even_with_complete_rows(tmp_path):
    store, finance, epoch = setup(tmp_path, mode="hybrid")
    yesterday = DAY-timedelta(days=1)
    now, end = bounds(DAY, store.zone)
    ledger = RemoteLedger(store, "conso_api", 7)
    ledger.activate(METER, "cred")
    window = ledger.reserve(now, "daily")
    from custom_components.eleconomy.engine.gateways import DailyMeasurement
    assert ledger.complete(window, (DailyMeasurement(yesterday, Decimal(10)),), now, METER)
    publish(store, epoch, DAY, "9")
    span = DAY, DAY+timedelta(days=1), end, "day"
    result = comparison(finance,SCOPE,*span)
    assert result["kwh"]["difference"] is None and result["eur"]["difference"] is None
    assert finance.history(SCOPE, yesterday, DAY)["days"][0]["kwh"] == 10


def test_pre_delivery_attestation_stays_bound_to_original_meter(tmp_path):
    from custom_components.eleconomy.engine.gateways import DailyMeasurement

    store, finance, source_a = setup(tmp_path, mode="hybrid")
    previous=DAY-timedelta(days=2)
    remote_day=DAY-timedelta(days=1)
    a,_=bounds(remote_day,store.zone)
    now,_=bounds(DAY,store.zone)
    meter_b="00000000000002"
    ledger=RemoteLedger(store,"conso_api",7)
    ledger.activate(METER,"first")
    ledger.attest_epochs(METER,[source_a])
    publish(store,source_a,previous,"9")
    # No remote day for A was ever accepted, so a change of meter is allowed.
    ledger.activate(meter_b,"second")
    source_b=configure(store, [Source("energy","fixture-b","different-meter","energy",SCOPE)], a)["energy"]
    with pytest.raises(ValueError, match="Cannot transfer"):
        ledger.attest_epochs(meter_b,[source_a,source_b])
    ledger.attest_epochs(meter_b,[source_b])
    with store.transaction(write=False) as db:
        assert not store._remote_epochs(db)
    window=ledger.reserve(now, "daily")
    assert ledger.complete(window,(DailyMeasurement(remote_day,Decimal(10)),),now,meter_b)
    with store.transaction(write=False) as db:
        assert store._remote_epochs(db)==(source_b,)
    out=comparison(finance,SCOPE,remote_day,DAY,now,"day")
    assert out["kwh"]["difference"] is None and out["eur"]["difference"] is None


@pytest.mark.parametrize("start,n", [(date(2023,2,1),28),(date(2024,2,1),29),(date(2026,4,1),30),(date(2026,12,1),31)])
def test_calendar_cardinality_and_missing_data(tmp_path,start,n):
    store, finance, epoch = setup(tmp_path,date_=start)
    publish(store,epoch,start,"10")
    _,now=bounds(start,store.zone)
    month=calendar_month(finance,SCOPE,start,now,{})
    assert len(month["days"])==n and month["days"][0]["kwh"]==10
    assert month["days"][1]["kwh"] is None and month["days"][2]["status"]=="future"
    assert not month["month_closed"] and month["summary"]["status"] == "partial"
    assert month["summary"]["total"] == Fraction("2.50") + Fraction(62,n)
    detail=calendar_detail(finance,SCOPE,start,now,{})
    assert detail["row"]["total"] is not None and detail["bars"] and detail["outdoor_c"] is None
    assert all(r["kwh"] is None for r in detail["bars"])


def test_comparison_purged_or_zero_reference_and_no_energy_cost_mix(tmp_path):
    store,finance,epoch=setup(tmp_path)
    yesterday=DAY-timedelta(days=1)
    publish(store,epoch,yesterday,"0",cells=1)
    # Positive half-hours on both days to witness a correct same-hour pairing.
    publish(store,epoch,DAY,".5",cells=1,prefix=2*HOUR)
    a,b=bounds(DAY,store.zone)
    result=comparison(finance,SCOPE,DAY,DAY+timedelta(days=1),a+3*HOUR,"day")
    assert result["method"]=="energy_prefix"
    assert result["kwh"]["difference"]==2 and result["kwh"]["percent"] is None
    assert result["eur"]["difference"]==Fraction(".5")
    # A replacement proof covering the entire civil day cannot be sliced at 03:00.
    left, right = bounds(yesterday, store.zone)
    assert replace_day(store, epoch, yesterday, "recorder", [Span(left, right, Decimal(0))])
    assert comparison(finance,SCOPE,DAY,DAY+timedelta(days=1),a+3*HOUR,"day")["kwh"]["difference"] is None
    result = comparison(finance,SCOPE,yesterday,DAY,b,"day")
    assert result["eur"]["difference"] == 0 and result["eur_status"] == "partial"


def test_background_and_export_are_qualified_and_keep_missing_blank(tmp_path):
    store,finance,epoch=setup(tmp_path)
    for i in range(1,9):
        publish(store,epoch,DAY-timedelta(days=i),".1",cells=1)
    now,_=bounds(DAY,store.zone)
    data=background(finance,SCOPE,now)
    assert data["watts"]==200 and data["nights"]==8 and data["eur_day"]==Fraction("1.2")
    result=export_csv(finance,SCOPE,DAY-timedelta(days=1),DAY+timedelta(days=1),now,
                      {"equipment:fixture":"\t =unsafe"},True)
    records=list(csv.DictReader(StringIO(result["csv"]),delimiter=";"))
    assert any(r["scope"].startswith("'") for r in records)
    assert any(r["date"]==str(DAY) and r["metric"]=="consumption" and r["value"]=="" for r in records)
    assert any(r["metric"]=="energy_cost" and "," in r["value"] for r in records)


def test_background_accepts_covered_nights_even_if_the_rest_of_days_is_missing(tmp_path):
    store,finance,epoch=setup(tmp_path)
    for i in range(1,8):
        publish(store,epoch,DAY-timedelta(days=i),".1",cells=1,prefix=5*HOUR)
    now,_=bounds(DAY,store.zone)
    assert background(finance,SCOPE,now)["watts"] == 200
    publish(store,epoch,DAY-timedelta(days=8),".1",cells=1,prefix=4*HOUR)
    assert background(finance,SCOPE,now)["nights"] == 7


def test_reliability_only_exposes_energy_comparators_not_temperature_values(tmp_path):
    store,finance,epoch=setup(tmp_path)
    start,end=bounds(DAY,store.zone)
    src=Source("temperature","outside","fixture","temperature",SCOPE)
    ids=configure(store, [Source("energy","fixture","fixture","energy",SCOPE),src], start)
    publish(store,epoch,DAY,"23")
    with store.transaction() as db:
        db.execute("INSERT INTO detail VALUES(?,?,?,?)", (
            start, f"point:temperature:{ids['temperature']}", "temperature",
            json.dumps([end-start, str(12*(end-start))])))
    assert calendar_detail(finance,SCOPE,DAY,end,{})["outdoor_c"] == "12"
    assert [r["kind"] for r in reliability(store,SCOPE,DAY,DAY+timedelta(days=1))[0]["sources"]]==["energy"]


def test_automatic_price_cannot_extend_the_last_manual_contract(tmp_path):
    store,finance,_=setup(tmp_path)
    a,_=bounds(DAY,store.zone)
    end=a+15*24*HOUR
    finance.apply({"id":"end", "contract":{"effective":a,"regime":"base","payload":{
        "supplier":"Fixture","end":end,"monthly":"31","prices":{"base":".25"},
    }}})
    at=a+24*HOUR
    rate=lambda start,stop:(start,stop,"Fixture","base",{"base":Decimal(".30")},Decimal(31))
    assert not finance.apply_publication(rate(at,end+24*HOUR))
    assert finance.apply_publication(rate(at,at+24*HOUR))
    assert not finance.apply_publication(rate(at+24*HOUR,end+24*HOUR))
    assert finance.apply_publication(rate(at+24*HOUR,end))
    assert finance.live(end+24*HOUR,None)["price_eur_per_kwh"] is None


def test_manual_end_correction_bounds_already_scheduled_automatic_rates(tmp_path):
    store,finance,_=setup(tmp_path)
    start,_=bounds(DAY,store.zone)
    labels = lambda n: start+n*24*HOUR
    payload={"supplier":"Fixture","end":labels(15),"monthly":"31","prices":{"base":".25"}}
    finance.apply({"id":"contract","contract":{"effective":start,"regime":"base","payload":payload}})
    def rate(a,b):
        return (labels(a),labels(b),"Fixture","base",{"base":Decimal(".30")},Decimal(31))
    assert finance.apply_publication(rate(5,12))
    assert finance.apply_publication(rate(12,14))
    finance.apply({"id":"correction","contract":{"effective":start,"regime":"base","correct":True,
                                                 "payload":{**payload,"end":labels(10)}}})
    assert finance.live(labels(9),"1000")["price_eur_per_kwh"]==Decimal(".30")
    for day in (10,11,12,13,14):
        assert finance.live(labels(day),"1000")["price_eur_per_kwh"] is None
    assert not finance.apply_publication(rate(12,14))
    automatic=finance.revisions()["contracts"][:2]
    assert [r["action"] for r in automatic]==["automatic","automatic"]
    assert automatic[0]["automatic_status"]=="excluded"
    assert automatic[1]["effective_end"]==labels(10)


def test_04r1_price_edit_does_not_restore_clipped_end_of_ha_publication(tmp_path):
    store, finance, _ = setup(tmp_path)
    def at(offset):
        return bounds(DAY+timedelta(days=offset), store.zone)[0]

    terms = {"supplier": "Fixture", "end": at(15), "monthly": "31", "prices": {"base": ".25"}}
    finance.apply({"id": "manual", "contract": {"effective": at(0), "regime": "base", "payload": terms}})
    assert finance.apply_publication((at(5), at(12), "Fixture", "base", {"base": Decimal(".30")}, Decimal(31)))
    assert finance.apply_publication((at(12), at(14), "Fixture", "base", {"base": Decimal(".35")}, Decimal(31)))
    finance.apply({"id": "shorten", "contract": {"effective": at(0), "regime": "base",
                  "correct": True, "payload": {**terms, "end": at(10)}}})
    row = next(r for r in finance.revisions()["contracts"] if r["effective"] == at(5))
    assert (row["end"], row["effective_end"]) == (at(12), at(10))
    assert finance.live(at(11), None)["price_eur_per_kwh"] is None

    # Manual panel edit, available when automatic following is disabled.
    result = finance.edit_tariff("reschedule", at(5), [at(5), 1], {"prices": {"base": ".32"}}, True, at(1))
    assert result["revision"] == 2
    assert finance.live(at(9), None)["price_eur_per_kwh"] == Decimal(".32")
    assert finance.live(at(11), None)["price_eur_per_kwh"] is None


def test_04r1_scheduled_ha_publication_uses_corrected_off_peak_hours(tmp_path):
    store, finance, _ = setup(tmp_path)
    start = bounds(DAY, store.zone)[0]
    at = start + 5*24*HOUR
    end = start + 12*24*HOUR
    terms = {"supplier": "Fixture", "end": end, "monthly": "31", "prices": {"hp": ".25", "hc": ".15"},
             "hc": "22:00-06:00"}
    finance.apply({"id": "manual", "contract": {"effective": start, "regime": "hphc", "payload": terms}})
    assert finance.apply_publication((at, end, "Fixture", "hphc", {"hp": Decimal(".30"), "hc": Decimal(".16")},
                                      Decimal(31)))
    probe = at + 22*HOUR + HALF
    assert finance.live(probe, None)["category"] == "hc"
    finance.apply({"id": "hours", "contract": {"effective": start, "regime": "hphc", "correct": True,
                                               "payload": {**terms, "hc": "23:00-07:00"}}})
    assert finance.live(probe, "1000") == {
        "category": "hp", "price_eur_per_kwh": Decimal(".30"), "eur_per_hour": Fraction(".30"),
    }


def test_04r1_repeated_edits_keep_ceiling_and_successors_across_restart(tmp_path):
    store, finance, epoch = setup(tmp_path)
    def day(n):
        return DAY + timedelta(days=n)
    def at(n):
        return bounds(day(n), store.zone)[0]
    def manual(end, *, correct=False):
        finance.apply({"id": f"manual-{end}-{correct}", "contract": {"effective": at(0), "regime": "base",
                      "correct": correct, "payload": {"supplier": "Fixture", "end": at(end),
                      "monthly": "31", "prices": {"base": ".25"}}}})
    def publication(a, b, price):
        return (at(a), at(b), "Fixture", "base", {"base": Decimal(price)}, Decimal(31))

    manual(15)
    assert finance.apply_publication(publication(5, 12, ".30"))
    assert finance.apply_publication(publication(12, 14, ".35"))
    manual(10, correct=True)
    with pytest.raises(ValueError, match="excluded"):
        finance.edit_tariff("reschedule", at(12), [at(12), 1], {"prices": {"base": ".01"}}, True, at(1))
    for rev, price in ((1, ".32"), (2, ".34")):
        finance.edit_tariff("reschedule", at(5), [at(5), rev], {"prices": {"base": price}}, True, at(1))
    with pytest.raises(ValueError, match="changed"):
        finance.edit_tariff("reschedule", at(5), [at(5), 2], {"prices": {"base": ".99"}}, True, at(1))
    assert not finance.apply_publication(publication(5, 12, ".30"))
    for i in range(-8, 4):
        publish(store, epoch, day(i), "10")

    reopened = store_at(store.path, store.zone.key)
    reopened.initialize(str(DAY))
    finance = Finance(reopened)
    with reopened.transaction(write=False) as db:
        forecast = predict(db, finance, catalog_from(db, reopened.zone), SCOPE,
                           day(5), day(11), day(4), seasonal=False)
    assert forecast["future_energy"] == 17  # five 10-kWh days at 0.34 €/kWh
    assert forecast["future_subscription"] == 5  # 31 €/31 days in December
    assert forecast["modeled_energy_days"] == 5 and forecast["total"] is None

    manual(15, correct=True)  # same original manual values; distinct, explicit correction
    assert finance.live(at(9), None)["price_eur_per_kwh"] == Decimal(".34")
    assert finance.live(at(10), None)["price_eur_per_kwh"] is None  # price edit pinned the shorter end
    assert finance.live(at(12), None)["price_eur_per_kwh"] == Decimal(".35")
    assert finance.apply_publication(publication(14, 15, ".36"))
    finance.edit_tariff("cancel", at(5), [at(5), 3], {}, True, at(1))
    assert finance.live(at(5), None)["price_eur_per_kwh"] == Decimal(".25")
    assert finance.live(at(12), None)["price_eur_per_kwh"] == Decimal(".35")
    first = next(r for r in finance.revisions()["contracts"] if r["effective"] == at(5) and r["revision"] == 1)
    assert first["end"] == at(12) and first["prices"]["base"] == "0.30"


def test_04r1_native_price_correction_keeps_link_and_corrected_technical_terms(tmp_path):
    store, finance, _ = setup(tmp_path)
    start = bounds(DAY, store.zone)[0]
    def at(n):
        return start + n*24*HOUR

    terms = {"supplier": "Fixture", "monthly": "31", "prices": {"hp": ".25", "hc": ".15"},
             "hc": "22:00-06:00", "end": at(15)}
    finance.apply({"id": "manual", "contract": {"effective": at(2), "regime": "hphc", "payload": terms}})
    assert finance.apply_publication((at(5), at(12), "Fixture", "hphc", {"hp": Decimal(".30"), "hc": Decimal(".16")},
                                      Decimal(31)))
    finance.apply({"id": "contract-correction", "contract": {"effective": at(2), "regime": "hphc", "correct": True,
                  "payload": {**terms, "end": at(10), "hc": "23:00-07:00"}}})
    command = {"id": "native-price-only", "contract": {"effective": at(5), "regime": "hphc", "correct": True,
               "payload": {**terms, "end": None, "hc": "23:00-07:00", "prices": {"hp": ".32", "hc": ".16"}}}}
    for edit, message in (({"end": at(12)}, "effective end"), ({"hc": "22:00-06:00"}, "technical terms")):
        rejected = {"id": "rejected", "contract": {**command["contract"],
                    "payload": {**command["contract"]["payload"], **edit}}}
        with pytest.raises(ValueError, match=message):
            finance.validate(rejected)
    finance.validate(command)
    assert finance.apply(command)
    assert finance.live(at(6)+22*HOUR+HALF, None)["price_eur_per_kwh"] == Decimal(".32")
    assert finance.live(at(11), None)["price_eur_per_kwh"] is None


def test_04r1_future_manual_schedule_does_not_change_previous_hours_or_revive_later_ha_rate(tmp_path):
    store, finance, _ = setup(tmp_path)
    start = bounds(DAY, store.zone)[0]
    def at(n):
        return start + n*24*HOUR
    terms = {"supplier": "Fixture", "monthly": "31", "prices": {"hp": ".25", "hc": ".15"},
             "hc": "22:00-06:00", "end": at(15)}
    finance.apply({"id": "manual", "contract": {"effective": at(1), "regime": "hphc", "payload": terms}})
    for a, b in ((5, 12), (12, 14)):
        assert finance.apply_publication((at(a), at(b), "Fixture", "hphc",
                                          {"hp": Decimal(".30"), "hc": Decimal(".16")}, Decimal(31)))
    finance.apply({"id": "future", "contract": {"effective": at(8), "regime": "hphc",
                  "payload": {**terms, "hc": "23:00-07:00"}}})
    finance.edit_tariff("reschedule", at(5), [at(5), 1], {"prices": {"hc": ".18"}}, True, at(2))
    for n, category, price in ((4, "hc", ".15"), (7, "hc", ".18"), (8, "hp", ".25"), (12, "hp", ".25")):
        rate = finance.live(at(n)+22*HOUR+HALF, None)
        assert (rate["category"],rate["price_eur_per_kwh"]) == (category, Decimal(price))
    row = next(r for r in finance.revisions()["contracts"] if r["effective"] == at(5))
    assert row["end"] == at(8)
    # Cancelling the staged successor cannot extend the prior price-only edit.
    finance.edit_tariff("cancel", at(8), [at(8), 1], {}, True, at(2))
    assert finance.live(at(9), None)["price_eur_per_kwh"] is None


def test_04r1_off_peak_correction_reuses_proven_energy_only_after_purge(tmp_path):
    today = date(2026, 12, 1)
    store, finance, epoch = setup(tmp_path, date_=today)
    def day(n):
        return today + timedelta(days=n)
    def at(n):
        return bounds(day(n), store.zone)[0]
    terms = {"supplier": "Fixture", "monthly": "31", "prices": {"hp": ".25", "hc": ".15"},
             "hc": "22:00-06:00"}
    finance.apply({"id": "older", "contract": {"effective": at(-5), "regime": "hphc", "payload": terms}})
    finance.apply({"id": "current", "contract": {"effective": at(0), "regime": "hphc", "payload": terms}})
    assert finance.apply_publication((at(2), at(7), "Fixture", "hphc",
                                      {"hp": Decimal(".30"), "hc": Decimal(".16")}, Decimal(31)))
    for n, offset in ((-1, 22*HOUR), (3, 22*HOUR), (4, 22*HOUR+HALF)):
        left, right = at(n)+offset, at(n)+offset+HOUR
        assert publish_day(store, epoch, day(n), "recorder", [
            Span(at(n), left, Decimal(0)), Span(left, right, Decimal(2)),
            Span(right, at(n+1), Decimal(0)),
        ])
    assert finance.history(SCOPE, day(3), day(5))["summary"]["energy"] == Fraction(".64")
    store.maintain(at(120))
    with store.transaction(write=False) as db:
        assert not store.half_rows(db, catalog_from(db, store.zone), SCOPE, day(3), at(120))
    finance.apply({"id": "hours", "contract": {"effective": at(0), "regime": "hphc", "correct": True,
                                               "payload": {**terms, "hc": "23:00-07:00"}}})
    unchanged = finance.history(SCOPE, day(-1), day(0))["days"][0]
    assert unchanged["energy"] == Fraction(".30") and unchanged["categories_kwh"] == {"hc": 2}
    exact, ambiguous = finance.history(SCOPE, day(3), day(5))["days"]
    assert exact["energy"] == Fraction(".60") and exact["total"] == Fraction("1.60")
    assert exact["categories_kwh"] == {"hp": 2, "hc": 0}
    assert ambiguous["kwh"] == 2 and ambiguous["unallocated_kwh"] == 2
    assert ambiguous["energy"] is None and ambiguous["total"] == 1 and ambiguous["status"] == "partial"


def test_04r1_clipped_intraday_subscription_prorates_the_short_dst_day(tmp_path):
    store = store_at(tmp_path/"prices.db", "Europe/Paris")
    day = date(2027, 3, 28)
    store.initialize(str(day))
    finance = Finance(store)
    def at(label):
        return effective_at(label, store.zone)
    manual = at("2027-03-26")
    start, end = at("2027-03-27"), at("2027-03-30")
    cutoff = at("2027-03-28T12:00")
    payload = {"supplier": "Fixture", "monthly": "31", "prices": {"base": ".25"}, "end": end}
    finance.apply({"id": "terms", "contract": {"effective": manual, "regime": "base", "payload": payload}})
    assert finance.apply_publication((start, end, "Fixture", "base", {"base": Decimal(".30")}, Decimal(31)))
    finance.apply({"id": "shorten", "contract": {"effective": manual, "regime": "base", "correct": True,
                                                "payload": {**payload, "end": cutoff}}})
    finance.edit_tariff("reschedule", start, [start, 1], {"prices": {"base": ".32"}}, True, manual)
    row, = finance.history(SCOPE, day, day+timedelta(days=1))["days"]
    # Paris changes from UTC+1 to UTC+2 at 02:00: 11 of the 23 elapsed hours.
    assert row["subscription"] == Fraction(11, 23)
    assert not row["subscription_complete"] and row["total"] == Fraction(11,23) and row["status"] == "partial"


def test_v8_price_link_never_crosses_contract_cancellations(tmp_path):
    store, finance, _ = setup(tmp_path)
    def at(n):
        return bounds(DAY+timedelta(days=n), store.zone)[0]
    terms = {"supplier": "Fixture", "monthly": "31", "prices": {"base": ".25"}, "end": at(15)}
    def manual(ident, price):
        finance.apply({"id": ident, "contract": {"effective": at(2), "regime": "base",
                      "payload": {**terms, "prices": {"base": price}}}})
    def observed(n):
        return finance.live(at(n), None)["price_eur_per_kwh"]

    manual("original", ".25")
    assert finance.apply_publication((at(4), at(6), "Fixture", "base", {"base": Decimal(".30")}, Decimal(31)))
    assert observed(5) == Decimal(".30")
    finance.edit_tariff("cancel", at(2), [at(2), 1], {}, True, at(1))
    manual("replacement", ".32")
    assert observed(5) == Decimal(".32")
    assert finance.apply_publication((at(6), at(8), "Fixture", "base", {"base": Decimal(".33")}, Decimal(31)))
    assert finance.apply_publication((at(8), at(10), "Fixture", "base", {"base": Decimal(".34")}, Decimal(31)))
    finance.edit_tariff("reschedule", at(6), [at(6), 1], {"prices": {"base": ".35"}}, True, at(1))
    command = {"id": "native-price-only-after-replacement", "contract": {"effective": at(8), "regime": "base",
               "correct": True, "payload": {**terms, "end": None, "prices": {"base": ".36"}}}}
    assert finance.apply(command, finance.validate(command))

    restarted = store_at(store.path, store.zone.key)
    restarted.initialize(str(DAY))
    finance = Finance(restarted)
    assert [observed(n) for n in (5, 7, 9)] == [Decimal(".32"), Decimal(".35"), Decimal(".36")]
    finance.edit_tariff("cancel", at(2), [at(2), 3], {}, True, at(1))
    finance.edit_tariff("contract", at(2), [at(-60), 1], {"supplier": "Fixture", "regime": "base",
                        "monthly": "31", "prices": {"base": ".37"}}, True, at(1))
    assert [observed(n) for n in (5, 7, 9)] == [Decimal(".37")]*3
    data = finance.revisions()["contracts"]
    terms_ids = {row["contract_id"] for row in data if row["effective"] == at(2)}
    assert len(terms_ids) == 3
    for day, revisions in ((4, 1), (6, 2), (8, 2)):
        rows = [row for row in data if row["effective"] == at(day)]
        assert len(rows) == revisions
        assert len({row["contract_id"] for row in rows}) == 1
        assert rows[0]["contract_id"] in terms_ids and rows[0]["automatic_status"] == "excluded"


@pytest.mark.parametrize("old_accepted", [False, True], ids=["original-too-short", "old-same-price"])
def test_v8_contract_recreation_keeps_financial_history_and_explicit_links(tmp_path, old_accepted):
    store, finance, epoch = setup(tmp_path)
    def day(n):
        return DAY + timedelta(days=n)
    def at(n):
        return bounds(day(n), store.zone)[0]
    def terms(command, end, price):
        return {"id": command, "contract": {"effective": at(5), "regime": "base",
                "payload": {"supplier": "Fixture", "monthly": "31", "end": at(end), "prices": {"base": price}}}}
    def publication(start, end):
        return at(start), at(end), "Fixture", "base", {"base": Decimal(".30")}, Decimal(31)

    original = terms("original", 15 if old_accepted else 6, ".32")
    assert finance.apply(original) and not finance.apply(original)
    old_ident = finance.revisions()["contracts"][0]["contract_id"]
    if old_accepted:
        assert finance.apply_publication(publication(6, 7))
    else:
        assert not finance.apply_publication(publication(7, 10))
    publish(store, epoch, day(4), "10")
    finance.edit_tariff("cancel", at(5), [at(5), 1], {}, True, at(1))
    assert finance.apply(terms("replacement", 15, ".32"))
    if old_accepted:
        assert not finance.apply_publication(publication(6, 7))
    assert finance.apply_publication(publication(7, 10))
    assert finance.apply_publication(publication(7, 10))
    for n in (6, 8, 11):
        publish(store, epoch, day(n), "10")

    def check(f):
        # Independent day-level oracle: a full measured day has one unit
        # price below, or no established price; it is never charged zero.
        for n, price in ((4, ".25"), (6, ".32"), (8, ".30"), (11, None)):
            row, = f.history(SCOPE, day(n), day(n+1))["days"]
            assert row["kwh"] == 10
            assert row["energy"] == (10 * Fraction(price) if price else None)
            assert (row["status"] == "complete") == (price is not None)
            assert f.live(at(n), None)["price_eur_per_kwh"] == (Decimal(price) if price else None)
        history = f.revisions()["contracts"]
        new = next(row for row in history if row["effective"] == at(5))
        assert new["contract_id"] != old_ident and new["revision"] == 3
        assert [row["contract_id"] for row in history if row["effective"] == at(5)][1:] == [old_ident] * 2
        price, = [row for row in history if row["effective"] == at(7)]
        assert (price["contract_id"], price["requested_end"], price["effective_end"]) == (
            new["contract_id"], at(10), at(10))
        if old_accepted:
            old, = [row for row in history if row["effective"] == at(6)]
            assert old["contract_id"] == old_ident and old["automatic_status"] == "excluded"

    check(finance)
    reopened = store_at(store.path, store.zone.key)
    reopened.initialize()
    check(Finance(reopened))
    reopened.maintain(at(130))
    check(Finance(reopened))
    restored = tmp_path / "restored"
    restored.mkdir()
    with (
        closing(sqlite3.connect(reopened.path)) as source,
        closing(sqlite3.connect(restored/reopened.path.name)) as target,
    ):
        source.backup(target)
    recovered = store_at(restored, store.zone.key)
    recovered.initialize()
    check(Finance(recovered))


def test_v8_foreign_key_and_period_constraints_reject_invalid_ledger_entries(tmp_path):
    store, _, _ = setup(tmp_path)
    with store.transaction() as db:
        ident, start = db.execute("SELECT id,started_at FROM contracts").fetchone()
        def append(at, owner, owner_start, kind, end, ceiling):
            db.execute("""INSERT INTO contract_revisions
                (effective,revision,contract_id,contract_start,kind,action,regime,requested_end,ceiling,payload)
                VALUES (?,2,?,?,?,'correct','base',?,?,?)""",
                (at, owner, owner_start, kind, end, ceiling, '{"supplier":"Fixture","prices":{"base":".25"}}'))
        for args in ((start+1, ident+1, start, "price", None, None),
                     (start+2, ident, start+1, "price", None, None),
                     (start+1, ident, start, "contract", None, None),
                     (start+1, ident, start, "price", start+2, start+3)):
            with pytest.raises(sqlite3.IntegrityError):
                append(*args)
        assert db.execute("SELECT count(*) FROM contract_revisions").fetchone() == (1,)


def test_v8_new_publication_can_reuse_old_slot_without_replaying_old_payload(tmp_path):
    store, finance, _ = setup(tmp_path)
    def at(n):
        return bounds(DAY+timedelta(days=n), store.zone)[0]
    request = {"effective": at(5), "regime": "base",
               "payload": {"supplier": "Fixture", "monthly": "31", "prices": {"base": ".32"}}}
    old = (at(7), at(10), "Fixture", "base", {"base": Decimal(".30")}, Decimal(31))
    revised = (*old[:-1], Decimal(62))  # equal kWh price, different subscription
    finance.apply({"id": "create", "contract": request})
    assert finance.apply_publication(old)
    finance.edit_tariff("cancel", at(5), [at(5), 1], {}, True, at(1))
    finance.apply({"id": "replace", "contract": request})
    assert not finance.apply_publication(old)
    assert finance.apply_publication(revised)
    assert finance.apply_publication(revised)
    reopened = store_at(store.path, store.zone.key)
    reopened.initialize()
    f = Finance(reopened)
    assert not f.apply_publication(old)
    assert f.apply_publication(revised)
    newest, earlier = [r for r in f.revisions()["contracts"] if r["effective"] == at(7)]
    assert newest["contract_id"] != earlier["contract_id"]
    assert (newest["revision"], earlier["revision"], earlier["automatic_status"]) == (2, 1, "excluded")
    assert f.history(SCOPE, DAY+timedelta(days=8), DAY+timedelta(days=9))["days"][0]["subscription"] == 2


@pytest.mark.parametrize("cancel_first", [True, False], ids=["manual-tombstone", "valid-first-price"])
def test_v8_price_slot_is_resolved_for_its_own_contract_after_successor_cancelled(tmp_path, cancel_first):
    store, finance, epoch = setup(tmp_path)
    def day(n):
        return DAY+timedelta(days=n)
    def at(n):
        return bounds(day(n), store.zone)[0]
    def publication(price):
        return at(7), at(10), "Fixture", "base", {"base": Decimal(price)}, Decimal(31)

    original = finance.revisions()["contracts"][0]["contract_id"]
    assert finance.apply_publication(publication(".28"))
    if cancel_first:
        finance.edit_tariff("cancel", at(7), [at(7), 1], {}, True, at(1))
    finance.apply({"id": "future-contract", "contract": {"effective": at(5), "regime": "base",
                  "payload": {"supplier": "Fixture", "monthly": "31", "prices": {"base": ".32"}}}})
    assert finance.apply_publication(publication(".30"))
    finance.edit_tariff("cancel", at(5), [at(5), 1], {}, True, at(1))
    assert not finance.apply_publication(publication(".36"))
    publish(store, epoch, day(8), "10")
    reopened = store_at(store.path, store.zone.key)
    reopened.initialize()
    f = Finance(reopened)
    costs, = f.history(SCOPE, day(8), day(9))["days"]
    assert (costs["status"], costs["energy"]) == ("complete", Fraction("2.50" if cancel_first else "2.80"))
    excluded, state, *_ = [r for r in f.revisions()["contracts"] if r["effective"] == at(7)]
    assert excluded["contract_id"] != original == state["contract_id"]
    assert excluded["automatic_status"] == "excluded"
    assert (state["action"] == "cancel") == cancel_first
    if not cancel_first:
        assert state["editable"] and not excluded["editable"]
        f.edit_tariff("reschedule", at(7), [at(7), 1], {"prices": {"base": ".29"}}, True, at(1))
        assert f.live(at(8), None)["price_eur_per_kwh"] == Decimal(".29")


def test_v8_regime_changes_and_confirmed_historical_correction(tmp_path):
    store, finance, epoch = setup(tmp_path)
    def day(n):
        return DAY + timedelta(days=n)
    def at(n):
        return bounds(day(n), store.zone)[0]
    def create(n, payload):
        return finance.edit_tariff("contract", at(n), [at(-60), 1], payload, True, at(0))

    create(2, {"supplier": "Another supplier", "regime": "hphc", "hc": "22:00-06:00",
               "prices": {"hp": ".30", "hc": ".15"}, "monthly": "31"})
    assert finance.apply_publication((at(3), at(4), "Another supplier", "hphc",
                                      {"hp": Decimal(".32"), "hc": Decimal(".21")}, Decimal(62)))
    create(4, {"supplier": "Another supplier", "regime": "tempo", "monthly": "93",
               "prices": {f"{color}_{window}": ".40" if window == "hp" else ".20"
                          for color in ("blue", "white", "red") for window in ("hp", "hc")}})
    finance.observe_color(day(4), "red", "ha")
    initial = finance.revisions()["contracts"]
    assert len({r["contract_id"] for r in initial}) == 3
    with pytest.raises(ValueError, match="retroactive"):
        finance.edit_tariff("correct", at(2), [at(2), 1], {"prices": {"hp": ".34"}}, False, at(5))
    finance.edit_tariff("correct", at(2), [at(2), 1], {"prices": {"hp": ".34"}}, True, at(5))
    for n in (1, 2, 3, 4):
        a, b = bounds(day(n), store.zone)
        assert publish_day(store, epoch, day(n), "recorder",
                           [Span(a, a+12*HOUR, Decimal(0)), Span(a+12*HOUR, a+13*HOUR, Decimal(10)),
                            Span(a+13*HOUR, b, Decimal(0))])
    reopened = store_at(store.path, store.zone.key)
    reopened.initialize()
    f = Finance(reopened)
    for n, price, cat, abon in ((1, ".25", "base", 1), (2, ".34", "hp", 1),
                                (3, ".32", "hp", 2), (4, ".40", "red_hp", 3)):
        live = f.live(at(n)+12*HOUR, None)
        assert (live["category"], live["price_eur_per_kwh"]) == (cat, Decimal(price))
        row, = f.history(SCOPE, day(n), day(n+1))["days"]
        assert row["energy"] == 10 * Fraction(price) and row["status"] == "complete"
        assert row["subscription"] == abon
    assert f.live(at(5)+12*HOUR, None)["price_eur_per_kwh"] is None


def test_scheduled_manual_version_persists_and_can_be_revised_or_cancelled(tmp_path):
    store,finance,_=setup(tmp_path)
    now,_=bounds(DAY,store.zone)
    current=finance.revisions()["contracts"][0]
    at=now+48*HOUR
    assert finance.edit_tariff("prices",at,[current["effective"],1],{"prices":{"base":".30"}},True,now)["revision"]==1
    finance=Finance(store)
    assert finance.live(at-1,"1000")["price_eur_per_kwh"]==Decimal(".25")
    assert finance.live(at,"1000")["price_eur_per_kwh"]==Decimal(".30")
    finance.edit_tariff("reschedule",at,[at,1],{"prices":{"base":".32"}},True,now)
    assert finance.live(at,"1000")["price_eur_per_kwh"]==Decimal(".32")
    with pytest.raises(ValueError):
        finance.edit_tariff("cancel",at,[at,1],{},True,now)
    finance.edit_tariff("cancel",at,[at,2],{},True,now)
    assert finance.live(at,"1000")["price_eur_per_kwh"]==Decimal(".25")
    assert [r["action"] for r in finance.revisions()["contracts"]][:3]==["cancel","reschedule","prices"]


def test_tempo_expiry_and_manual_override(tmp_path):
    store, finance, _ = setup(tmp_path)
    now=effective_at("2026-12-03T11:00",store.zone)
    payload={"api":"v1","verifie_le":"2026-12-03T10:58:00+01:00","perime_apres":"2026-12-04T10:00:00+01:00",
             "calendrier":{"2026-12-03":"blanc"},"aujourdhui":{"date":"2026-12-03","code":"blanc"},
             "demain":{"date":"2026-12-04","code":"inconnu"}}
    assert published(payload,now)=={DAY:"white"}
    finance.apply({"id":"manual", "colors":{str(DAY):"blue"}})
    finance.tempo_feed(published(payload,now),False)
    assert finance.revisions()["colors"][0]["color"]=="blue"
    with pytest.raises(ValueError):
        published(payload,now+24*HOUR)
