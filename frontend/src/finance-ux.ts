import {html, nothing} from "lit";
import {civilDate, fmt, labelOf, metricStatus, num, tabPath, tr} from "./model.ts";
import type {Context, Dashboard, Forecast, ForecastBlocker, Metric, Row} from "./model.ts";

type Issue = {cause:string; action:string; href?:string};
export type HelpLink = (href:string)=>string|undefined;
export const noHelpLink:HelpLink=()=>undefined;
const contract = tabPath("contrat");
const settings = tabPath("configuration");
const payments = `${settings}?task=payments`;
const history = tabPath("historique");

export function subscriptionOnly(row:Row, metric:Metric) {
  return metric==="total" && row.status==="partial" && num(row.total)!=null &&
    row.energy==null && num(row.subscription)!=null;
}

export function expenseText(row:Row, metric:Metric, unit:string, l:string, decimals?:number) {
  const value = fmt(row[metric],unit,l,decimals ?? (unit==="€"?2:3),unit==="€"?2:0);
  return subscriptionOnly(row,metric) ? `${tr(l,"Abonnement seul","Subscription only")} : ${value}` : value;
}

export function financeQuality(row:Row, metric:Metric, l:string) {
  const status=metricStatus(row,metric);
  const tags:string[]=[];
  if(status==="partial" && metric==="total" && !subscriptionOnly(row,metric) && num(row.total)!=null)
    tags.push(tr(l,"Dépenses connues · partiel","Known spending · partial"));
  else if(status && status!=="complete") tags.push(labelOf(status,l));
  if(row.open && status!=="provisional") tags.push(labelOf("provisional",l));
  const estimated=(metric!=="kwh" && (row.estimated || row.estimated_energy!=null)) ||
    (row.qualities??[row.quality]).some(q=>q?.startsWith("estimated"));
  if(estimated && status!=="estimated") tags.push(labelOf("estimated",l));
  return tags.join(" · ");
}

export function helpAction(action:string, href:string, link?:HelpLink) {
  const target=link?link(href):href;
  return target?html`<a href=${target}>${action}</a>`:action;
}

function issues(items:Issue[], l:string, link?:HelpLink) {
  const row=({cause,action,href}:Issue)=>html`<p class="quiet">${cause} · ${href?helpAction(action,href,link):action}</p>`;
  return items.length?html`<div class="finance-help">${row(items[0])}${items.length>1?html`
    <details><summary>${tr(l,"Autres éléments à vérifier","Other items to review")}</summary>
      ${items.slice(1).map(row)}</details>`:nothing}</div>`:nothing;
}

const pending = (l:string):Issue => ({
  cause:tr(l,"Calcul en cours","Calculation in progress"),
  action:tr(l,"Attendre le résultat","Wait for the result"),
});
const unknown = (l:string, href=contract):Issue => ({
  cause:tr(l,"Montant non calculable pour cette période","Amount cannot be calculated for this period"),
  action:tr(l,"Voir les éléments connus","View known information"),href,
});
const waiting = (row:Row) => row.pending || (row.pending_days ?? 0)>0 || row.status==="pending";

export function rowFinanceHelp(row:Row, metric:Metric, l:string, c?:Context, readings=history, showMeasure=true, link?:HelpLink) {
  if(waiting(row) || metric==="kwh" && row.kwh_status==="pending") return issues([pending(l)],l);
  const t=(fr:string,en:string)=>tr(l,fr,en);
  const found:Issue[]=[];
  const measure=row.kwh_status ?? (row.kwh!==undefined?metricStatus(row,"kwh"):undefined);
  const amount=metricStatus(row,metric);
  const read=t("Voir les relevés","View readings");
  if(measure==="unavailable"){
    const today=row.day??row.label;
    const incompatible=c?.mode==="local" && today===c.today &&
      c.sources.some(s=>s.scope===c.scope && s.role==="energy" && s.issue==="incompatible");
    found.push(incompatible?{cause:t("Mesure du compteur incompatible","Incompatible meter reading"),
      action:t("Vérifier le compteur","Check the meter"),href:tabPath("fiabilite")}:
      {cause:t("Mesure indisponible","Reading unavailable"),action:read,href:readings});
  } else if(measure==="partial"){
    found.push({cause:t("Couverture des relevés partielle","Partial reading coverage"),action:read,href:readings});
  }
  const measurement=found.length;
  if(metric!=="kwh"){
    if(row.energy_status==="conflict" || (row.tariff_conflict_days??0)>0 || (num(row.partition_excess_kwh)??0)>0){
      found.push({cause:t("Répartition incohérente · sous-total indicatif","Inconsistent breakdown · indicative subtotal"),
        action:t("Comparer les compteurs","Compare meters"),href:tabPath("fiabilite")});
    } else if((num(row.unpriced_kwh)??0)>0){
      found.push({cause:t("Une partie des kWh n’a pas de montant","Some kWh have no cost"),
        action:t("Examiner la ventilation et les tarifs","Review the breakdown and rates"),href:contract});
    }
    if(metric==="total" && (row.subscription_complete===false ||
      row.subscription_complete===undefined && row.expected_days!=null && row.subscription_complete_days!=null &&
      row.subscription_complete_days<row.expected_days)){
      found.push({cause:t("Abonnement incomplet","Incomplete subscription"),
        action:t("Vérifier la part fixe sur cette période","Check the fixed charge for this period"),href:contract});
    }
    if(!found.length && (amount==="partial" || amount==="unavailable" || row[metric]==null))
      found.push(amount==="partial" && num(row[metric])!=null?
        {cause:t("Une partie des dépenses reste inconnue","Some spending is still unknown"),action:read,href:readings}:
        unknown(l,readings));
  }
  return issues(showMeasure?found:found.slice(measurement),l,link);
}

const blockerOrder:ForecastBlocker[]=["pending","scope","closed_coverage","power_only","breakdown",
  "missing_contract","incompatible_rates","missing_price","unpriced","subscription","comparable"];

function forecastIssues(data:Forecast, l:string, period:"month"|"year"|"billing"):Issue[] {
  if(num(data.total)!=null) return [];
  const t=(fr:string,en:string)=>tr(l,fr,en);
  const readings=`${history}?period=${period}`;
  const review=t("Voir les relevés","View readings");
  const rates=t("Vérifier le barème à cette date","Check the rates for that date");
  const found:Issue[]=[];
  for(const key of blockerOrder){
    const day=data.blockers?.[key];
    if(!day) continue;
    const date=civilDate(day,l);
    const example=t(`Par exemple : ${date}`,`For example: ${date}`);
    const messages:Record<Exclude<ForecastBlocker,"pending">,Issue>={
      scope:{cause:t("La consommation du logement n’est pas l’achat au réseau","Household consumption is not grid import"),
        action:t("Vérifier le périmètre du compteur","Check the meter’s scope"),href:settings},
      closed_coverage:{cause:t("Des jours clos ne peuvent pas être complétés par l’estimation","Some closed days cannot be filled by the estimate"),
        action:`${review} · ${example}`,href:readings},
      power_only:{cause:t("Des jours estimés à partir de la puissance ne suffisent pas à la prévision","Days estimated from power are not enough for the forecast"),
        action:`${review} · ${example}`,href:readings},
      breakdown:{cause:t(`Répartition incohérente le ${date}`,`Inconsistent breakdown on ${date}`),
        action:t("Comparer les compteurs","Compare meters"),href:tabPath("fiabilite")},
      missing_contract:{cause:t(`Aucun barème ne couvre toute la journée du ${date}`,`No tariff covers the whole day on ${date}`),
        action:t("Renseigner le barème applicable à cette date","Enter the tariff applicable on that date"),href:contract},
      incompatible_rates:{cause:t(`Le barème change en cours de journée le ${date}`,`Rates change within the day on ${date}`),
        action:rates,href:contract},
      missing_price:{cause:t(`Prix inconnu pour le ${date}`,`Price unknown for ${date}`),
        action:t("Renseigner le prix applicable à cette date","Enter the price applicable on that date"),href:contract},
      unpriced:{cause:t(`Des kWh ne sont pas valorisés le ${date}`,`Some kWh could not be priced on ${date}`),
        action:t("Examiner la ventilation et les tarifs","Review the breakdown and rates"),href:contract},
      subscription:{cause:t(`Abonnement incomplet le ${date}`,`Incomplete subscription on ${date}`),
        action:t("Vérifier la part fixe applicable","Check the applicable fixed charge"),href:contract},
      comparable:{cause:t("Pas assez de jours clos comparables pour le même régime","Not enough comparable closed days on the same tariff plan"),
        action:t("Voir la couverture ; attendre si les relevés arrivent normalement","Check coverage; wait if readings are arriving normally"),
        href:readings},
    };
    found.push(key==="pending"?pending(l):messages[key]);
  }
  if(data.reason==="observed_exceeds_forecast")
    found.push({cause:t("Le profil estimé ne respecte pas les relevés ou les coûts établis",
                       "The estimated profile is incompatible with readings or established costs"),
      action:t("Voir la couverture et les tarifs","Review coverage and rates"),href:readings});
  if(!found.length && data.actual && waiting(data.actual)) found.push(pending(l));
  return found;
}

export function forecastHelp(data:Forecast, l:string, period:"month"|"year"|"billing", link?:HelpLink) {
  if(num(data.total)!=null) return nothing;
  const found=forecastIssues(data,l,period);
  const help=issues(found.length?found:[unknown(l,`${history}?period=${period}`)],l,link);
  return (num(data.cost_minimum)??0)>0 ? html`<p class="quiet">${tr(l,"Dépenses d’au moins","Spending of at least")}
    ${fmt(data.cost_minimum,"€",l,2,2)}</p>${help}` : help;
}

function cycleIssue(d:Dashboard, l:string):Issue|undefined {
  const t=(fr:string,en:string)=>tr(l,fr,en);
  if(!d.cycle || d.cycle.start && d.cycle.end) return;
  const cause=d.cycle.reason==="missing_contract_start"?t("Début du contrat inconnu","Contract start unknown"):
    d.cycle.reason==="conflicting_cycle_dates"?t("Dates du cycle incompatibles","Billing cycle dates are incompatible"):
    t("Période facturée à renseigner","Billing period not set");
  return {cause,action:d.cycle.reason==="conflicting_cycle_dates"?
    t("Vérifier les dates du contrat et de l’échéancier","Check contract and payment schedule dates"):
    t("Renseigner la période réellement facturée","Enter the actual billing period"),href:payments};
}

export function cycleForecastHelp(d:Dashboard, l:string, link?:HelpLink) {
  return d.billing?forecastHelp(d.billing,l,"billing",link):issues([cycleIssue(d,l)??unknown(l)],l,link);
}

export function financeHelp(d:Dashboard, l:string, link?:HelpLink) {
  const s=d.settlement;
  const t=(fr:string,en:string)=>tr(l,fr,en);
  if(num(s.settlement)!=null) {
    return (num(s.presumed_paid)??0)>0 || (num(s.future_planned)??0)>0 ?
      html`<p class="quiet">${t("Sous réserve des versements présumés et programmés",
                                 "Subject to presumed and scheduled payments")}</p>` : nothing;
  }
  const cycle=d.billing?undefined:cycleIssue(d,l);
  const found=d.billing?forecastIssues(d.billing,l,"billing"):cycle?[cycle]:[];
  if(s.cycle_not_linked && (d.billing || d.cycle?.start && d.cycle.end)){
    const association={cause:t("Estimation suspendue · Versements à associer à la période","Estimate paused · Payments are not linked to the billing period"),
      action:t("Vérifier les dates et confirmer l’association","Check dates and confirm the association"),href:payments};
    found.splice(d.billing && (d.billing.blockers?.pending || waiting(d.billing.actual))?1:0,0,association);
  }
  if(s.payment_plan_configured===false){
    found.push({cause:t("Échéancier manquant","No payment schedule"),
      action:t("Renseigner les versements","Enter payments"),href:payments});
  }
  const payment=Object.entries(s.payment_states??{}).find(([,state])=>["check_date","unknown_amount"].includes(state));
  if(s.unresolved_past || payment){
    const day=payment?.[0];
    const action=payment?.[1]==="check_date"?t("Vérifier la date et l’état du versement","Check the payment’s date and status"):
      day?t("Vérifier le montant du versement","Check the payment amount"):
        t("Vérifier les dates, les états et les montants","Check dates, statuses and amounts");
    found.push({cause:day?t(`Versement à vérifier : ${civilDate(day,l)}`,`Review payment: ${civilDate(day,l)}`):
      t("Versement à vérifier","Payment needs review"),action,href:payments});
  }
  if(s.unknown_future_payment){
    found.push({cause:t(`Versement à vérifier : ${civilDate(s.unknown_future_payment,l)}`,
      `Review payment: ${civilDate(s.unknown_future_payment,l)}`),
      action:t("Vérifier le montant du versement","Check the payment amount"),href:payments});
  }
  const help=issues(found.length?found:[unknown(l)],l,link);
  if(s.balance_direction==="due" && s.balance_minimum!=null)
    return html`<p class="quiet">${t("Au moins","At least")} ${fmt(s.balance_minimum,"€",l,2,2)}
      ${t("à payer","to pay")}</p>${help}`;
  if(s.balance_direction==="credit" && s.balance_maximum!=null)
    return html`<p class="quiet">${t("Au moins","At least")} ${fmt(Math.abs(num(s.balance_maximum)??0),"€",l,2,2)}
      ${t("à récupérer","to receive")}</p>${help}`;
  return help;
}
