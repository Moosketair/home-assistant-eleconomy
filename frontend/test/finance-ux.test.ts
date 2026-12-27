import assert from "node:assert/strict";
import {test} from "node:test";
import {nothing} from "lit";
import {expenseText, financeHelp, financeQuality, forecastHelp, rowFinanceHelp} from "../src/finance-ux.ts";
import {budgetView, periodView} from "../src/lovelace-views.ts";
import {balance, metric} from "../src/metrics.ts";
import {financeRow, observedBill, splitBill} from "../src/views.ts";
import type {Context, Dashboard, Forecast, Row} from "../src/model.ts";
import type {CardOptions} from "../src/lovelace-config.ts";

const render=(value:unknown)=>JSON.stringify(value)??"";
const when="2026-12-12";
const missing:Forecast={total:null,status:"insufficient_data",start:"2026-12-01",end_exclusive:"2027-01-01",
  as_of:when,actual:{},future_days:20,modeled_energy_days:0,future_energy:null,future_subscription:null,
  methods:{},historical_missing_days:0,historical_modeled_days:0,historical_estimated_energy:null,historical_methods:{}};
const billing={start:"2026-12-01",end:"2027-01-01",mode:"manual",confirmed:true};
const dashboard=(overrides:Partial<Dashboard>={}):Dashboard=>({billing:missing,cycle:billing,
  settlement:{status:"insufficient_data",settlement:null,paid:null,planned:null,replacement:null,rounding_balance:null,
    remaining_installments:null},...overrides} as Dashboard);
const context={today:when,zone:"Europe/Paris"} as Context;
const cfg={indicators:["spending","consumption"],show_title:true} as CardOptions;

test("continuous statistical prefixes agree with the dedicated projection on the classic card",()=>{
  const day:Row={open:true,since:10,through:20,coverage_us:0,statistical_coverage_us:10,
    day_us:24,kwh:"2",total:"1",energy:"0.5",status:"provisional"};
  const {since,...month}=day;
  for(const row of [day,{...month,expected_days:14}]){
    assert.equal(financeQuality(row,"kwh","fr"),"Provisoire");
    assert.equal(render(observedBill(row,"fr",context.zone)),render(observedBill({...row,kwh_status:"provisional"},"fr",context.zone)));
    assert.doesNotMatch(render(observedBill(row,"fr",context.zone)),/Couverture des relevés partielle/);
  }
  assert.match(render(observedBill({...day,through:21},"fr",context.zone)),/Couverture des relevés partielle/);
});

test("subscription alone, including known zero, is explicit in homes and cards without changing kWh quality",()=>{
  const row:Row={energy:null,total:"0.84",subscription:"0.84",kwh:"62",status:"partial",kwh_status:"complete"};
  assert.match(expenseText(row,"total","€","fr"),/Abonnement seul : 0,84/);
  assert.match(expenseText({...row,total:0,subscription:0},"total","€","fr"),/Abonnement seul : 0,00/);
  assert.equal(expenseText({...row,energy:"0.00"},"total","€","fr"),"0,84\u00a0€");
  assert.equal(financeQuality(row,"kwh","fr"),"");
  assert.match(financeQuality({...row,kwh_status:"partial"},"kwh","fr"),/Partiel/);
  for(const out of [financeRow(row,"fr"),observedBill(row,"fr",context.zone),splitBill(row,"fr"),
    metric("Aujourd’hui","mdi:flash",row,undefined,context,"fr"),periodView("Aujourd’hui",row,context,cfg,"fr",true)])
    assert.match(render(out),/Abonnement seul/);
  assert.doesNotMatch(render(periodView("Appareil",row,context,cfg,"fr",false)),/Abonnement seul|Abonnement incomplet/);
});

test("absent or unfamiliar evidence uses a neutral fallback, never an inferred price or outage",()=>{
  assert.match(render(forecastHelp(missing,"fr","month")),/Montant non calculable pour cette période/);
  assert.doesNotMatch(render(rowFinanceHelp({status:"partial",total:2,unpriced_kwh:4},"total","fr")),
    /Prix inconnu|compteur sans réponse/);
  assert.match(render(rowFinanceHelp({energy_status:"conflict",status:"partial",total:2},"total","fr")),
    /Répartition incohérente.*Comparer les compteurs/);
  assert.equal(rowFinanceHelp({energy:0,energy_status:"complete",subscription_complete:false},"energy","fr"),nothing);
  assert.match(render(rowFinanceHelp({kwh_status:"unavailable",day:when},"kwh","fr")),/Mesure indisponible/);
  const local={...context,mode:"local",scope:"grid_import",
    sources:[{role:"energy",scope:"grid_import",status:"unavailable",issue:null}]} as Context;
  assert.match(render(rowFinanceHelp({kwh_status:"unavailable",day:when},"kwh","fr",local)),/Mesure indisponible/);
  assert.doesNotMatch(render(rowFinanceHelp({kwh_status:"unavailable",day:when},"kwh","fr",local)),/sans réponse/);
});

test("pending comes before evidenced coverage or price, and absence is not zero",()=>{
  const projected={...missing,blockers:{missing_price:when,closed_coverage:when,pending:when}};
  const text=render(forecastHelp(projected,"fr","month"));
  assert.ok(text.indexOf("Calcul en cours")<text.indexOf("Des jours clos"));
  assert.match(text,/Prix inconnu pour le 12 déc\./);
  assert.match(text,/\/eleconomy\/contrat/);
  assert.equal(forecastHelp({...projected,total:0},"fr","month"),nothing);
  assert.match(render(forecastHelp({...missing,reason:"observed_exceeds_forecast"},"fr","year")),
    /profil estimé ne respecte pas les relevés/);
  assert.match(render(forecastHelp({...missing,cost_minimum:"4.60"},"fr","year")),/Dépenses d’au moins.*4,60/s);
});

test("settlement follows distinct cycle and payment evidence and leaves a real zero intact",()=>{
  const d=dashboard(), s=d.settlement;
  assert.match(render(financeHelp({...d,billing:null,cycle:{mode:"automatic",confirmed:false,reason:"missing_contract_start"}},"fr")),
    /Début du contrat inconnu/);
  const unlinked=render(financeHelp({...d,billing:{...missing,blockers:{comparable:when}},
    settlement:{...s,cycle_not_linked:true}},"fr"));
  assert.ok(unlinked.indexOf("Versements à associer")<unlinked.indexOf("Pas assez de jours clos comparables"));
  assert.match(render(financeHelp({...d,billing:{...missing,total:80},
    settlement:{...s,payment_states:{[when]:"check_date"},unresolved_past:true}},"fr")),/Versement à vérifier.*12 déc\./);
  assert.match(render(financeHelp({...d,billing:{...missing,total:80},
    settlement:{...s,payment_plan_configured:false}},"fr")),/Échéancier manquant/);
  assert.match(render(financeHelp({...d,billing:{...missing,total:80},
    settlement:{...s,unknown_future_payment:when}},"fr")),/Vérifier le montant du versement/);
  assert.equal(financeHelp({...d,settlement:{...s,settlement:"0.00"}},"fr"),nothing);
  assert.match(render(financeHelp({...d,settlement:{...s,settlement:"-2.00",presumed_paid:"3.00"}},"fr")),
    /Sous réserve/);
  assert.match(render(financeHelp({...d,settlement:{...s,balance_direction:"due",balance_minimum:"0.60"}},"fr")),
    /Au moins.*0,60.*à payer/s);
  assert.match(render(financeHelp({...d,settlement:{...s,balance_direction:"credit",balance_maximum:"-1.00"}},"fr")),
    /Au moins.*1,00.*à récupérer/s);
  assert.equal(balance("0","fr"),"Équilibre estimé");
});

test("cycle cost alone on the budget card does not get a payment-specific diagnosis",()=>{
  const d=dashboard({annual:{total:0} as Dashboard["annual"]});
  d.billing={...missing,blockers:{subscription:when}};
  d.settlement={...d.settlement,cycle_not_linked:true};
  const card={indicators:["cycle_cost"],layout:"horizontal"} as CardOptions;
  const text=render(budgetView(d,card,"fr"));
  assert.match(text,/Abonnement incomplet/);
  assert.doesNotMatch(text,/Versements à associer/);
});

test("the card reports unavailable cycle advice independently of the civil-year scenario",()=>{
  const d=dashboard({annual:{
    total:"365.00",recommended:null,recommendation_blocked:"next_cycle",
  } as Dashboard["annual"]});
  const card={indicators:["recommended_payment"],layout:"horizontal"} as CardOptions;
  assert.match(render(budgetView(d,card,"fr")),/Conseil indisponible pour le prochain cycle/);
});
