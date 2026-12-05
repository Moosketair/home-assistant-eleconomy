"""Synthetic 04.E contracts: no real meter, file or service."""

import asyncio
import base64
import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from custom_components.eleconomy.engine.curves import STEPS
from custom_components.eleconomy.engine.file_import import FileImport
from custom_components.eleconomy.engine.finance import Finance, rounded
from custom_components.eleconomy.engine.gateways import ConsoAPI, Credentials, DailyMeasurement, GatewayError, MyElectricalData
from custom_components.eleconomy.engine.model import HALF, HOUR, TEMPO_ZONE, bounds, instant
from custom_components.eleconomy.engine.remote_sync import RemoteLedger
from custom_components.eleconomy.engine.store import IncompatibleSchema, Store
from custom_components.eleconomy.ui_analysis import background, comparison, export_csv
from custom_components.eleconomy.ui_data import timeline
from tests.test_completion import FixtureTransport, METER, TOKEN

DAY = date(2026, 12, 1)
NEXT = DAY + timedelta(days=1)
NOW = bounds(NEXT, TEMPO_ZONE)[0] + HOUR
SCOPE = "grid_import"


def fixture_curve(day=DAY, watts=500, *, begin=None, end=None, naive=False, step="PT30M"):
    """With a value at the end of its integration interval, as in MED's fixture."""
    begin = begin or day
    end = end or day+timedelta(days=1)
    a, b = bounds(day, TEMPO_ZONE)
    p = STEPS[step]
    points = []
    for at in range(a+p, b+1, p):
        clock = instant(at).astimezone(TEMPO_ZONE)
        if naive:
            clock = clock.replace(tzinfo=None)
        points.append({"d":clock.isoformat(sep=" "), "v":str(watts), "p":step, "n":"B", "iv":"0", "ec":"0"})
    return {"idPrm":METER, "modeCalcul":"MESURE", "etapeMetier":"BRUT",
            "periode":{"dateDebut":str(begin),"dateFin":str(end)}, "grandeur":[{
                "grandeurMetier":"CONS","grandeurPhysique":"PA","unite":"W","points":points,
            }]}


def read_curve(payload, start=DAY, end=NEXT, gateway=ConsoAPI):
    if gateway is MyElectricalData:
        payload = {"success":True,"data":payload}
    transport = FixtureTransport((200,None,payload))
    provider = gateway(transport,Credentials(METER,TOKEN))
    rows = asyncio.run(provider.read("curve",start,end))
    return rows, transport


@pytest.mark.parametrize("day, count", [(date(2026,3,29),46),(DAY,48),(date(2026,10,25),50)])
@pytest.mark.parametrize("gateway", [ConsoAPI,MyElectricalData])
def test_v2_curve_utc_elapsed_real_midnight_and_dst(day, count, gateway):
    end = day+timedelta(days=1)
    payload = fixture_curve(day, watts=1000)
    if gateway is MyElectricalData:
        # MED's reconstructed response omits these top-level fields.
        del payload["modeCalcul"], payload["etapeMetier"]
    (curve,), transport = read_curve(payload,day,end,gateway)
    a,b = bounds(day,TEMPO_ZONE)
    assert curve.complete and curve.coverage==b-a and len(curve.intervals)==count
    assert (curve.intervals[0].start,curve.intervals[-1].end)==(a,b)
    assert curve.kwh==Decimal(count)/2
    request = str(transport.calls)
    assert ("consumption/detail" if gateway is MyElectricalData else "courbe_de_charge_consommation") in request


def test_curve_naive_ambiguous_never_resolved_by_position():
    day=date(2026,10,25)
    (curve,),_ = read_curve(fixture_curve(day,naive=True),day,day+timedelta(days=1))
    assert not curve.complete and len(curve.intervals)==46 and curve.kwh==Decimal("11.5")
    spring=date(2026,3,29)
    (spring_curve,),_=read_curve(fixture_curve(spring,naive=True),spring,spring+timedelta(days=1))
    assert spring_curve.complete and len(spring_curve.intervals)==46


def test_curve_irregular_gap_duplicate_overlap_and_rational_amount():
    payload=fixture_curve(watts=1001,step="PT5M")
    measure=payload["grandeur"][0]
    p=measure["points"]
    p[5]["p"]="PT10M"
    del p[4]
    p.reverse()
    p.append(dict(p[0]))
    (curve,),_=read_curve(payload)
    assert curve.complete and len(curve.intervals)==287 and curve.exact_kwh==Fraction(1001*24,1000)
    p.remove(p[8])
    (partial,),_=read_curve(payload)
    assert not partial.complete
    p.append({**p[0],"v":"2"})
    with pytest.raises(GatewayError,match="invalid_payload"):
        read_curve(payload)


@pytest.mark.parametrize("day,hours", [(date(2026,3,29),23),(DAY,24),(date(2026,10,25),25)])
def test_load_curve_projection_keeps_elapsed_intervals_and_proven_prices(tmp_path, day, hours):
    a,b=bounds(day,TEMPO_ZONE)
    store=Store(tmp_path/"load.sqlite","Europe/Paris","enedis",managed=True)
    store.initialize()
    fin=Finance(store)
    fin.apply({"id":"fixture-tariff","contract":{"effective":a-HOUR,"regime":"hphc","payload":{
        "supplier":"Fixture","monthly":"31","prices":{"hp":".30","hc":".15"},"hc":"22:00-06:00"}}})
    assert timeline(fin,SCOPE,day,day+timedelta(days=1),"half")["curve"] is None
    add_curve(store,b+HOUR,day=day,watts=1200)
    graph=timeline(fin,SCOPE,day,day+timedelta(days=1),"half")["curve"]
    assert graph["coverage"]==hours*HOUR and len(graph["intervals"])==hours*2
    assert graph["intervals"][0]=={
        "start":a,"end":a+HALF,"kwh":Decimal(".6"),"watts":1200,"quality":"measured",
        "category":"hc","price":Decimal(".15"),"energy":Fraction(".09"),
    }
    assert graph["intervals"][-1]["end"]==b
    if hours==25:
        repeated=[p["start"] for p in graph["intervals"]
                  if (local:=instant(p["start"]).astimezone(TEMPO_ZONE)).hour==2 and local.minute==0]
        assert len(repeated)==2 and repeated[1]-repeated[0]==HOUR
    if hours==23:
        assert all(instant(p["start"]).astimezone(TEMPO_ZONE).hour!=2 for p in graph["intervals"])


@pytest.mark.parametrize("field,value",[
    ("idPrm","99999999999999"),("modeCalcul","CALCUL"),("periode",{}),
    ("unite","VA"),("grandeurPhysique","EA"),("grandeurMetier","PROD"),
    ("v","nan"),("p","P1D"),("d","2026-12-01"),("d","2026-12-01 00:00:00"),
])
def test_reject_unsafe_wire_contract(field,value):
    payload=fixture_curve()
    measure=payload["grandeur"][0]
    target=payload if field in payload else measure if field in measure else measure["points"][0]
    target[field]=value
    with pytest.raises(GatewayError,match="invalid_payload"):
        read_curve(payload)


def setup(tmp_path, regime="hphc", hc="22:00-06:00", mode="enedis", base_price=".25"):
    store=Store(tmp_path/"history.sqlite","Europe/Paris",mode,managed=True)
    store.initialize(str(DAY))
    finance=Finance(store)
    a,_=bounds(DAY,TEMPO_ZONE)
    prices={"base":{"base":base_price},"hphc":{"hp":".30","hc":".15"},
            "tempo":{f"{c}_{p}":".30" if c=="red" and p=="hp" else ".10"
                     for c in ("blue","white","red") for p in ("hp","hc")}}[regime]
    finance.apply({"id":"fixture-tariff","contract":{"effective":a-HOUR*24,"regime":regime,
                   "payload":{"supplier":"Fixture","monthly":"31","prices":prices,**({"hc":hc} if regime=="hphc" else {})}}})
    return store, finance


def add_curve(store, now=NOW, watts=500, *, gateway="conso_api", day=DAY, step="PT30M", partial=False):
    ledger=RemoteLedger(store,gateway,90)
    ledger.activate(METER,"fixture")
    window=ledger.reserve(now, "curve")
    payload=fixture_curve(day,watts,begin=window.start,end=window.end,step=step)
    if partial:
        payload["grandeur"][0]["points"].pop()
    rows,_=read_curve(payload,window.start,window.end)
    assert ledger.complete(window,rows,now,METER)
    store.recalculate(str(day))
    return ledger


def report(finance):
    return finance.history(SCOPE,DAY,NEXT)["days"][0]


def test_consolidation_duplicate_revision_switch_divergence_and_purge(tmp_path):
    store,finance=setup(tmp_path)
    conso=add_curve(store)
    row=report(finance)
    assert row["origin"]=="conso_api_curve" and row["energy"]==3
    assert row["categories_kwh"]=={"hp":8,"hc":4} and row["total"]==4
    add_curve(store,NOW+24*HOUR)  # same proof after restart
    med=RemoteLedger(store,"myelectricaldata",7)
    med.activate(METER,"med")
    w=med.reserve(NOW+24*HOUR,"daily")
    med.complete(w,(DailyMeasurement(DAY,Decimal(12)),),NOW+24*HOUR,METER)
    store.recalculate(str(DAY))
    assert report(finance)["origin"]=="myelectricaldata" and report(finance)["energy"]==3
    w=med.reserve(NOW+48*HOUR,"daily")
    med.complete(w,(DailyMeasurement(DAY,Decimal(13)),),NOW+48*HOUR,METER)
    store.recalculate(str(DAY))
    row=report(finance)
    assert row["kwh"]==13 and row["curve_difference_kwh"]=="1"
    assert row["energy"] is None and not row["categories_kwh"]
    historical=NOW+200*24*HOUR
    assert store.purge(historical)==1
    curve=timeline(finance,SCOPE,DAY,NEXT,"half")["curve"]
    assert curve["value"]=="12" and curve["intervals"]==[] and not curve["detail_retained"]
    with store.transaction(write=False) as db:
        assert db.execute("SELECT count(*) FROM curve_days").fetchone()==(1,)
        assert db.execute("SELECT count(*) FROM revisions").fetchone()==(2,)
    assert conso.check_meter(METER) and not conso.check_meter("00000000000009")


def test_irregular_boundary_remains_unpriced_and_fine_detail_expires(tmp_path):
    store,finance=setup(tmp_path,hc="22:03-06:03")
    add_curve(store,watts=1001,step="PT5M")
    row=report(finance)
    assert row["kwh"]==Decimal("24.024") and row["energy_status"]=="partial"
    assert row["total"] is None and row["priced_kwh"]<row["kwh"]
    before=row["energy"]
    store.purge(NOW+4*24*HOUR)
    curve=timeline(finance,SCOPE,DAY,NEXT,"half")["curve"]
    assert curve["compacted"] and len(curve["intervals"])==48 and report(finance)["energy"]==before
    store.purge(NOW+100*24*HOUR)
    assert timeline(finance,SCOPE,DAY,NEXT,"half")["curve"]["intervals"]==[]
    assert report(finance)["energy"]==before


def test_finance_keeps_later_tariff_on_expiry_of_already_compacted_curve(tmp_path):
    store=Store(tmp_path/"history.sqlite","Europe/Paris","enedis",managed=True)
    store.initialize(str(DAY))
    add_curve(store,watts=1000,step="PT5M")
    store.purge(NOW+4*24*HOUR)
    finance=Finance(store)
    assert report(finance)["energy"] is None
    a,_=bounds(DAY,TEMPO_ZONE)
    finance.apply({"id":"late-hc","contract":{"effective":a,"regime":"hphc","payload":{
        "supplier":"Fixture","monthly":"31","hc":"22:00-06:00","prices":{"hp":".30","hc":".15"},
    }}})
    assert report(finance)["energy"]==6
    store.purge(NOW+100*24*HOUR)
    reopened=Store(store.path,"Europe/Paris","enedis",managed=True)
    reopened.initialize(str(DAY))
    row=report(Finance(reopened))
    assert row["energy"]==6 and row["categories_kwh"]=={"hp":16,"hc":8}
    assert not timeline(Finance(reopened),SCOPE,DAY,NEXT,"half")["curve"]["detail_retained"]


@pytest.mark.parametrize("change_before_raw_expiry", [False, True])
def test_purge_keeps_earlier_native_and_new_half_hour_proofs_separate(tmp_path, change_before_raw_expiry):
    store,finance=setup(tmp_path,hc="22:05-06:05")
    add_curve(store,watts=1000,step="PT5M")
    a,_=bounds(DAY,TEMPO_ZONE)
    original=report(finance)["categories_kwh"]
    assert original=={"hp":16,"hc":8}
    def correct(command, hc):
        finance.apply({"id":command,"contract":{"effective":a-HOUR*24,"regime":"hphc","correct":True,
                       "payload":{"supplier":"Fixture","monthly":"31","hc":hc,"prices":{"hp":".30","hc":".15"}}}})
    if change_before_raw_expiry:
        correct("aligned","22:00-06:00")
    store.purge(NOW+4*24*HOUR)
    if not change_before_raw_expiry:
        correct("aligned","22:00-06:00")
    assert report(finance)["energy"]==6
    store.purge(NOW+100*24*HOUR)
    assert report(finance)["energy"]==6
    correct("shifted","22:05-06:05")
    assert report(finance)["categories_kwh"]==original and report(finance)["energy"]==6


@pytest.mark.parametrize("with_half_evidence", [False, True])
@pytest.mark.parametrize("current_marker", [False, True])
def test_incompatible_populated_preclosure_v9_refused_before_any_mutation(tmp_path, with_half_evidence, current_marker):
    from custom_components.eleconomy.engine.schema import APPLICATION_ID, CREATE_SCHEMA

    path=tmp_path/"preclosure-v9.sqlite"
    # Exact shape of the two pre-closure DDL stages: their only structural
    # difference was adding half_evidence without yet changing user_version.
    with sqlite3.connect(path) as old:
        for statement in CREATE_SCHEMA:
            if statement.startswith("CREATE TABLE curve_days"):
                statement=statement.replace(" native_expiry_evidence TEXT NOT NULL DEFAULT '[]',", "")
                if not with_half_evidence:
                    statement=statement.replace(" half_evidence TEXT NOT NULL DEFAULT '[]',", "")
            old.execute(statement)
        old.execute(f"PRAGMA application_id={APPLICATION_ID}")
        # A current version marker alone must not bypass the curve shape check.
        old.execute(f"PRAGMA user_version={10 if current_marker else 9}")
        key=(str(DAY),"conso_api",1)
        old.execute("""INSERT INTO curve_days(day,origin,revision,digest,quality,kwh,exact_kwh,
            coverage,complete,resolution_min,resolution_max,points,received,evidence)
            VALUES (?,?,?,'synthetic','measured','24','24',86400000000,1,300000000,300000000,288,?, '[]')""",
            (*key,NOW))
        old.execute("INSERT INTO curve_detail VALUES (?,?,?,'[]',1)",key)
    before=path.read_bytes()
    with pytest.raises(IncompatibleSchema,match="Unrecognized" if current_marker else "development database v9"):
        Store(path,"Europe/Paris").initialize()
    assert path.read_bytes()==before and list(tmp_path.iterdir())==[path]


def test_exact_base_curve_rounds_half_cent_correctly_through_purge(tmp_path):
    store,finance=setup(tmp_path,"base",base_price=".30")
    ledger=RemoteLedger(store,"conso_api",7)
    ledger.activate(METER,"fixture")
    slot=ledger.reserve(NOW)
    payload=fixture_curve(watts=0,step="PT5M",begin=slot.start,end=slot.end)
    payload["grandeur"][0]["points"][0]["v"]="1000"
    rows,_=read_curve(payload,slot.start,slot.end)
    ledger.complete(slot,rows,NOW,METER)
    store.recalculate(str(DAY))
    for now in (NOW,NOW+100*24*HOUR):
        store.purge(now)
        row=timeline(finance,SCOPE,DAY,NEXT,"day")["bars"][0]
        assert row["energy_status"]=="complete" and rounded(row["energy"])=="0.03"
        csv=export_csv(finance,SCOPE,DAY,NEXT,now,{},False)["csv"]
        assert ",energy_cost,EUR,0.03," in csv


def test_comparison_recognizes_two_canonical_curves_for_same_bound_meter(tmp_path):
    store,finance=setup(tmp_path,"base")
    add_curve(store,watts=500)
    add_curve(store,NOW+24*HOUR,watts=1000,day=NEXT)
    end=NEXT+timedelta(days=1)
    result=comparison(finance,SCOPE,NEXT,end,NOW+24*HOUR,"day")
    assert result["kwh"]["difference"]==12 and result["eur"]["difference"]==3


def test_tempo_previous_day_color_unavailable_then_available_through_restart(tmp_path):
    store,finance=setup(tmp_path,"tempo")
    finance.observe_color(DAY,"red","ha")
    add_curve(store,watts=1000)
    row=report(finance)
    assert row["categories_kwh"]=={"red_hp":16,"red_hc":2} and row["energy_status"]=="partial"
    finance.observe_color(DAY-timedelta(days=1),"blue","ha")
    store.purge(NOW+100*24*HOUR)
    reopened=Store(store.path,"Europe/Paris","enedis",managed=True)
    reopened.initialize(str(DAY))
    row=report(Finance(reopened))
    assert row["categories_kwh"]=={"blue_hc":6,"red_hp":16,"red_hc":2}
    assert row["energy"]==Fraction("5.60") and row["energy_status"]=="complete"


def test_partial_does_not_displace_complete_and_quota_reboot(tmp_path):
    store,finance=setup(tmp_path,"base")
    ledger=add_curve(store)
    add_curve(store,NOW+24*HOUR,800,partial=True)
    assert report(finance)["kwh"]==12
    reopened=RemoteLedger(store,"conso_api",90)
    assert reopened.reserve(NOW+47*HOUR,"index") is None
    fallback=reopened.reserve(NOW+48*HOUR)
    assert fallback.kind=="daily" and (fallback.end-fallback.start).days==7
    assert ledger.reserve(NOW+48*HOUR,"index") is None
    add_curve(store,NOW+72*HOUR)
    with store.transaction(write=False) as db:
        assert db.execute("SELECT count(*) FROM curve_days").fetchone()==(2,)


def test_med_bounded_history_independent_cursors_and_interrupted_reservation(tmp_path):
    store,_=setup(tmp_path)
    ledger=RemoteLedger(store,"myelectricaldata",365)
    ledger.activate(METER,"med")
    first=ledger.reserve(NOW)
    assert first.kind=="daily" and not first.backfill
    assert ledger.complete(first,(DailyMeasurement(DAY,Decimal(13)),),NOW,METER)
    old=ledger.reserve(NOW+12*HOUR)
    assert old.backfill and old.kind=="daily" and (old.end-old.start).days==31
    restart=RemoteLedger(store,"myelectricaldata",365)
    assert restart.reserve(NOW+23*HOUR) is None
    retry=restart.reserve(NOW+24*HOUR)
    assert (retry.start,retry.end)==(old.start,old.end) and retry.serial!=old.serial
    assert not restart.complete(old,(),NOW,METER)
    restart.complete(retry,(),NOW+24*HOUR,METER)
    recent=restart.reserve(NOW+36*HOUR)
    assert recent.kind=="curve" and not recent.backfill
    restart.complete(recent,(),NOW+36*HOUR,METER)
    detail=restart.reserve(NOW+48*HOUR)
    assert detail.kind=="curve" and detail.backfill and (detail.end-detail.start).days==7
    restart.fail(detail,"limited",NOW+48*HOUR,24*3600)
    assert restart.reserve(NOW+60*HOUR) is None
    assert restart.status()["curve_cursor"]==str(first.start)
    assert restart.status()["cursor"]==str(old.start)


def test_optional_request_waits_for_same_quota_and_survives_restart(tmp_path):
    store,_=setup(tmp_path)
    ledger=RemoteLedger(store,"conso_api",7)
    ledger.activate(METER,"fixture")
    assert ledger.reserve(NOW).kind=="curve"
    ledger.request_optional("index")
    ledger.request_optional("index")
    restarted=RemoteLedger(store,"conso_api",7)
    assert restarted.status()["queued"]=="index"
    assert restarted.reserve(NOW+23*HOUR) is None
    slot=restarted.reserve(NOW+24*HOUR)
    assert slot.kind=="index" and restarted.status()["queued"]=="index"
    assert restarted.reserve(NOW+24*HOUR) is None
    resumed=restarted.reserve(NOW+48*HOUR)
    assert resumed.kind=="index" and resumed.serial!=slot.serial
    restarted.fail(resumed,"forbidden",NOW+48*HOUR)
    restarted.request_optional("index")
    assert restarted.status()["queued"] is None


def test_preview_stale_after_gateway_commit_and_old_file_never_restores_detail(tmp_path):
    store,finance=setup(tmp_path,"base")
    importer=FileImport()
    now=NOW+200*24*HOUR
    csv=encode("Début;Fin;Valeur (en kW)\n01/12/2026 00:00:00;01/12/2026 00:30:00;1")
    p=importer.run(store,csv,METER,None,now,"admin")
    assert importer.run(store,csv,METER,None,now,"admin",p["receipt"])["imported"]==1
    store.recalculate(str(DAY))
    assert not timeline(finance,SCOPE,DAY,NEXT,"half")["curve"]["detail_retained"]
    second=encode("Date;Valeur (en kWh)\n02/12/2026;8")
    p=importer.run(store,second,METER,None,now,"admin")
    moved=RemoteLedger(store,"myelectricaldata",7)
    moved.activate(METER,"fixture")
    w=moved.reserve(NOW+24*HOUR,"daily")
    assert moved.complete(w,(DailyMeasurement(NEXT,Decimal(9)),),NOW+24*HOUR,METER)
    assert importer.run(store,second,METER,None,now,"admin",p["receipt"])=={"stale":True}


def encode(text,encoding="utf-8"):
    return base64.b64encode(text.encode(encoding)).decode()


@pytest.mark.parametrize("mode",["local","enedis","hybrid"])
def test_file_preview_conflict_duplicate_stale_and_historic_price(tmp_path,mode):
    store,finance=setup(tmp_path,"base",mode=mode)
    importer=FileImport()
    encoded=encode("Date;Valeur (en kWh)\n01/12/2026;10,2\n01/12/2026;10,20\n")
    p=importer.run(store,encoded,METER,None,NOW,"admin")
    assert p["identity"]=="user_attestation" and p["duplicate_rows"]==1 and p["new"]==1
    assert store.day(DAY,SCOPE) is None
    assert importer.run(store,encoded,METER,None,NOW,"other",p["receipt"])=={"stale":True}
    assert importer.run(store,encoded,METER,None,NOW,"admin",p["receipt"])["imported"]==1
    store.recalculate(str(DAY))
    assert report(finance)["kwh"]==Decimal("10.2") and report(finance)["energy"]==Fraction("2.55")
    assert importer.run(store,encoded,METER,None,NOW,"admin",p["receipt"])=={"stale":True}
    repeat=importer.run(store,encoded,METER,None,NOW,"admin")
    assert repeat["duplicate"]==1 and repeat["new"]==0
    conflicting=encode("Date,Valeur (en kWh),PRM\n01/12/2026,11,"+METER+"\n30/11/2026,7,"+METER+"\n")
    p2=importer.run(store,conflicting,METER,None,NOW,"admin")
    assert p2["conflict_days"]==[str(DAY)] and p2["identity"]=="file_prm_matches"
    assert importer.run(store,conflicting,METER,None,NOW,"admin",p2["receipt"])["imported"]==1
    with pytest.raises(ValueError):
        importer.run(store,encoded,"00000000000002",None,NOW,"admin")


def test_partial_curve_file_cp1252_quote_and_atomic_rollback(tmp_path,monkeypatch):
    store,finance=setup(tmp_path,mode="local")
    importer=FileImport()
    csv=encode('Début,Fin,Valeur (en kW)\n01/12/2026 00:00:00,01/12/2026 00:30:00,"0,8"\n',"cp1252")
    p=importer.run(store,csv,METER,None,NOW,"admin")
    assert p["partial_days"]==1 and p["intervals"]==1 and p["kwh"]==Decimal("0.4")
    def interrupt(*args):
        raise OSError("synthetic transaction interruption")
    with monkeypatch.context() as monkey:
        monkey.setattr(store,"_dirty",interrupt)
        with pytest.raises(OSError):
            importer.run(store,csv,METER,None,NOW,"admin",p["receipt"])
    assert store.day(DAY,SCOPE) is None and not store.pending()
    assert importer.run(store,csv,METER,None,NOW,"admin",p["receipt"])["imported"]==1
    assert store.recalculate(str(DAY))
    assert report(finance)["energy_status"]=="partial"


@pytest.mark.parametrize("text",[
    "Date,Valeur (en kWh)\n01/12/2026,-1\n",
    "Date,Valeur (en kWh)\n01/12/2026,=SUM(10)\n",
    "Date;Valeur (en kWh)\n01/12/2026;10;excess\n",
    "Date;Valeur (en kWh)\n01/12/2026;10\n01/12/2026;11",
    "Date;Valeur (en kWh);PRM\n01/12/2026;10;12345678901234",
    "Début;Fin;Valeur (en kW)\n25/10/2026 02:00:00;25/10/2026 02:30:00;1",
    "Début;Fin;Valeur (en kW)\n01/12/2026 00:00:00;01/12/2026 00:00:00;0",
    "Début;Fin;Valeur (en kW)\n01/12/2026 00:00:00;01/12/2026 00:30:00;0\0",
])
def test_file_rejects_bad_input_without_activity(tmp_path,text):
    store,_=setup(tmp_path)
    with pytest.raises(ValueError):
        FileImport().run(store,encode(text),METER,None,NOW,"admin")
    assert not store.pending()


def test_metadata_only_does_not_enrol_new_meter_or_derive_deltas(tmp_path):
    store,finance=setup(tmp_path)
    med=RemoteLedger(store,"myelectricaldata",7)
    med.activate(METER,"fixture")
    w=med.reserve(NOW,"contract")
    payload={"success":True,"data":{"situation_contrat":[
        {"contract_type":"Contrat GRD-A","segment":"P4","usage_point_id":METER},
        {"contract_type":"Contrat GRD-F","segment":"C5","usage_point_id":METER,"person":"PRIVATE",
         "contract_start":"2026-10-25T00:00:00+0200",
         "distribution_tariff":"Heures Pleines Heures Creuses associées à deux saisons"}],
        "comptage":{"relais":{"plageHeuresCreuses":"HC (22H00-6H00)"}}}}
    transport=FixtureTransport((200,None,payload))
    provider=MyElectricalData(transport,Credentials(METER,TOKEN))
    rows=asyncio.run(provider.read(w.kind,w.start,w.end))
    assert med.complete(w,rows,NOW,METER)
    c=med.status()["contract"]
    assert c["calendar"]=="confirm" and c["hc"]==["22:00-06:00"] and c["effective"] is None
    assert c["contract_started"]=="2026-10-25" and c["distribution"]=="two_season_hphc"
    assert "PRIVATE" not in repr(c) and not store.pending() and med.check_meter("00000000000002")

    conso=RemoteLedger(store,"conso_api",7)
    conso.activate(METER,"fixture")
    w=conso.reserve(NOW,"index")
    payload={"idPrm":METER,"periode":{"dateDebut":str(w.start),"dateFin":str(w.end)},"grandeur":[],
             "contexte":[{"typeReleve":"LC","contexteReleve":"COL","etapeMetier":"BRUT","grandeur":[{
                 "grandeurMetier":"CONS","grandeurPhysique":"EA","unite":"Wh","points":[],
                 "cadranTotalisateur":{"codeCadran":"BASE","valeur":[{"v":11000,"d":f"{DAY} 00:00:00","iv":0},
                     {"v":1000,"d":f"{DAY} 23:00:00","iv":0}]},
             }]}]}
    provider=ConsoAPI(FixtureTransport((200,None,payload)),Credentials(METER,TOKEN))
    rows=asyncio.run(provider.read(w.kind,w.start,w.end))
    assert conso.complete(w,rows,NOW,METER)
    assert conso.status()["index_count"]==2
    assert store.day(DAY,SCOPE) is None and report(finance)["kwh"] is None


def test_background_uses_complete_nights_not_live_power(tmp_path):
    store,finance=setup(tmp_path,"base")
    add_curve(store,now=NOW)
    ledger=RemoteLedger(store,"conso_api",90)
    for i in range(1,8):
        now=NOW+i*24*HOUR
        w=ledger.reserve(now,"curve")
        day=DAY+i*timedelta(days=1)
        payload=fixture_curve(day,begin=w.start,end=w.end)
        rows,_=read_curve(payload,w.start,w.end)
        ledger.complete(w,rows,now,METER)
        store.recalculate(str(day))
    result=background(finance,SCOPE,NOW+7*24*HOUR)
    assert result["watts"]==500 and result["remote_nights"]==8
