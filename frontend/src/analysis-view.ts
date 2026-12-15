import { css, html, nothing, svg } from "lit";
import { subscriptionOnly } from "./finance-ux.ts";
import { civil, civilLabel, clock, labelDate, labelOf, num, tr } from "./model.ts";
import type { Context, Decimal, Row, Unit } from "./model.ts";
import { definitions, precision } from "./views.ts";

type Delta = {difference: Decimal; current?:Decimal; reference?:Decimal; percent: Decimal; direction: "higher"|"lower"|"equal"|"unknown"};
export type Comparison = {
  points?:Row[];
  start:string; end:string; reference_start:string; reference_end:string;
  through:number|null; reference_through:number|null; method:string; estimated:boolean; kwh:Delta; eur:Delta; eur_status?:string;
};
export type IndicatorMode = "amounts"|"arrows"|"neutral";
export type CalendarRow = Row & {label:string; outdoor_c?:Decimal};
export type CalendarMonth = {
  start:string; end:string; month_closed:boolean; days:CalendarRow[]; summary:Row;
  devices:Record<string,Row>; device_end:string; comparison:Comparison; budget_goal:Decimal; budget_actual:Decimal;
};
export type CalendarDetail = {row:Row; devices:Record<string,Row>; outdoor_c:Decimal; bars:CalendarRow[];
  curve?:import("./model.ts").Curve|null};
export type Background = {watts:Decimal; nights:number; remote_nights?:number; eur_day:Decimal; eur_month:Decimal; eur_year:Decimal};

export function comparisonView(value:Comparison,l:string,zone:string,mode:IndicatorMode,detailsOnly=false) {
  const {reference_start:a,reference_end:b,start,end} = value;
  const prefix = value.method === "energy_prefix";
  const ranges = prefix ? `${labelDate(start,l)} · ${clock(value.through,l,zone,false,true)} / ${labelDate(a,l)} · ${clock(value.reference_through,l,zone,false,true)}`
    : start===end || a===b ? tr(l,"aucune période équivalente","no equivalent period")
      : `${civilLabel({start,end},l)} / ${civilLabel({start:a,end:b},l)}`;
  const delta = (d:Delta,unit:Unit,semantic:boolean,partial=false) => {
    if(partial) return precision(d.difference,unit,l);
    if(detailsOnly)return `${precision(d.current,unit,l)} / ${precision(d.reference,unit,l)}`;
    const tone = semantic && mode!=="neutral" ? ({higher:"bad",lower:"good",equal:"",unknown:""}[d.direction]) : "";
    const arrow = {higher:"↑",lower:"↓",equal:"→",unknown:""}[d.direction];
    return html`${d.current!=null&&d.reference!=null?html`${precision(d.current,unit,l)} / ${precision(d.reference,unit,l)} · `:nothing}
      <span class=${mode==="amounts"?tone:""}><b class=${mode==="arrows"?tone:""}>${arrow}
      ${d.percent == null ? "" : precision(d.percent,"%",l)}</b> ${precision(d.difference,unit,l)}</span>`;
  };
  return html`<div class="comparison-result"><p class="quiet">${tr(l,"Référence","Reference")} : ${ranges}
    · ${prefix ? tr(l,"même heure, part journalière d’abonnement comprise","same time, including the daily subscription share")
       : tr(l,"jours clos","closed days")}
    ${value.estimated ? ` · ${tr(l,"estimé","estimated")}` : ""}</p>
    ${definitions([[detailsOnly?tr(l,"Consommation","Consumption"):tr(l,"Écart de consommation","Consumption change"),delta(value.kwh,"kWh",false)],
      [detailsOnly&&value.eur_status!=="partial"?tr(l,"Dépenses","Spending"):tr(l,"Écart de dépenses","Cost change"),html`${delta(value.eur,"€",value.eur_status!=="estimated",value.eur_status==="partial")}${
        value.eur_status==="partial"||value.eur_status==="estimated"?` · ${labelOf(value.eur_status,l)}`:""}`]])}</div>`;
}

export function backgroundView(data:Background,l:string) {
  return html`<div class="amount">${precision(data.watts,"W",l)}</div>
    <p class="quiet">${tr(l,"Puissance moyenne dérivée · estimation incluse dans le total",
       "Derived average power · estimate already included in the total")} · ${data.nights} ${tr(l,"nuits","nights")}</p>
    ${data.remote_nights?html`<p class="quiet">${data.remote_nights} ${tr(l,
      "nuits issues de courbes de charge · pas de mesure instantanée",
      "nights from load curves · not an instantaneous measurement")}</p>`:nothing}
    ${data.watts != null ? definitions([
      [tr(l,"Par jour","Per day"),precision(data.eur_day,"€",l)],
      [tr(l,"Par mois","Per month"),precision(data.eur_month,"€",l)],
      [tr(l,"Par an","Per year"),precision(data.eur_year,"€",l)],
    ]) : nothing}
    <p class="quiet">${tr(l,"Hors abonnement ; extrapolation des 28 derniers jours tarifés.",
      "Excludes subscription; extrapolates the last 28 priced days.")}</p>`;
}

export function calendarView(data:CalendarMonth,unit:Unit,l:string,day:string,select:(day:string)=>void) {
  const get = (r:CalendarRow) => unit==="kWh" ? r.kwh : r.total;
  const maximum = Math.max(0,...data.days.map(r=>num(get(r))??0));
  const complete = (r:CalendarRow) => ["complete","estimated"].includes((unit==="kWh"?r.kwh_status:r.status)??"");
  const weekday = (n:number) => new Intl.DateTimeFormat(l,{weekday:"short",timeZone:"UTC"}).format(Date.UTC(2024,0,n+1));
  return html`<div class="energy-calendar">${Array.from({length:7},(_,i)=>html`<span class="quiet">${weekday(i)}</span>`)}
    ${Array.from({length:(civil(data.start).getUTCDay()+6)%7},()=>html`<span></span>`)}
    ${data.days.map(r=>{
      const state = (unit==="kWh"?r.kwh_status:r.status)??"unavailable";
      const value = get(r);
      const fixed=unit==="€"&&subscriptionOnly(r,"total");
      const shown=fixed?`${tr(l,"Abonnement seul","Subscription only")} · ${precision(value,unit,l)}`:precision(value,unit,l);
      const strength = complete(r) && value != null && maximum ? Math.round((num(value)??0)*70/maximum)+10 : 0;
      return html`<button class="energy-day" data-quality=${state} aria-pressed=${day===r.label}
        aria-label=${`${labelDate(r.label,l)} · ${shown} · ${labelOf(state,l)}`}
        style=${`--strength:${strength}%`} ?disabled=${state==="future"} @click=${()=>select(r.label)}>
        <strong>${Number(r.label.slice(-2))}</strong><small>${fixed?tr(l,"Abon.","Sub."):precision(value,unit,l)}</small>
        <small aria-hidden="true">${state==="future"?"·":complete(r)?state==="estimated"?"≈":"":value!=null?"◐":"—"}</small></button>`;
    })}</div>
    <p class="quiet">${tr(l,"≈ estimé · ◐ partiel · — manquant · · futur",
      "≈ estimated · ◐ partial · — missing · · future")}
      ${unit==="€"&&data.days.some(r=>subscriptionOnly(r,"total"))?tr(l," · Abon. : abonnement seul"," · Sub.: subscription only"):nothing}</p>`;
}

export function deviceRows(rows:Record<string,Row>,c:Context,l:string) {
  return definitions(Object.entries(rows).map(([id,row])=>[
    c.sources.find(s=>s.scope===id)?.name??tr(l,"Équipement","Device"),
    `${precision(row.kwh,"kWh",l)} · ${precision(row.energy,"€",l)}`,
  ]));
}

export function climateView(rows:CalendarRow[],l:string) {
  const points = rows.map(r=>num(r.outdoor_c));
  const present = points.filter((p):p is number=>p!=null);
  if (!present.length) return html`<p class="quiet">${tr(l,"Aucune moyenne de température extérieure couverte.",
    "No fully covered outdoor temperature average.")}</p>`;
  const low=Math.floor(Math.min(...present)), high=Math.max(low+1,Math.ceil(Math.max(...present)));
  const energy=rows.map(r=>["complete","estimated"].includes(r.kwh_status??"")?num(r.kwh):null);
  const top=Math.max(1,...energy.map(v=>v??0));
  const x=(i:number)=>42+i*416/Math.max(1,rows.length-1);
  const y=(value:number,min:number,max:number)=>95-75*(value-min)/(max-min);
  return html`<svg class="climate" viewBox="0 0 500 112" role="img"
    aria-label=${tr(l,"Consommation et température extérieure, axes séparés","Consumption and outdoor temperature, separate axes")}>
    <path d="M37 18 V95 H462 V18" fill="none" stroke="currentColor" opacity=".4"/>
    <text x="0" y="16">${top.toFixed(1)}</text><text x="0" y="35">kWh</text><text x="0" y="96">0</text>
    <text x="468" y="16">${high}</text><text x="468" y="35">°C</text><text x="468" y="96">${low}</text>
    ${energy.map((v,i)=>v==null?nothing:svg`<rect x=${x(i)-3} y=${y(v,0,top)} width="6" height=${95-y(v,0,top)} fill="var(--el-accent,#14b8a6)"/>`)}
    ${points.map((v,i)=>{
      const next=points[i+1];
       return v==null?nothing:svg`<circle cx=${x(i)} cy=${y(v,low,high)} r="2" fill="var(--warning-color,#c47710)"><title>${labelDate(rows[i].label,l)} : ${precision(v,"°C",l,1)}</title></circle>
        ${next==null?nothing:svg`<line x1=${x(i)} y1=${y(v,low,high)} x2=${x(i+1)} y2=${y(next,low,high)} stroke="var(--warning-color,#c47710)" stroke-width="2"/>`}`;
    })}
    </svg><p class="quiet">${tr(l,"Comparaison descriptive, sans conclusion de causalité.",
      "Descriptive comparison only; it does not establish causation.")}</p>`;
}

export const analysisStyles = css`
  .energy-calendar {display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px;text-align:center}
  .energy-day {min-width:0;padding:4px 1px;display:grid;place-items:center;gap:2px;
    background:color-mix(in srgb,var(--primary-color,#14b8a6) var(--strength), transparent)}
  .energy-day[data-quality="partial"], .energy-day[data-quality="provisional"], .energy-day[data-quality="unavailable"] {border-style:dashed}
  .energy-day small {font-size:clamp(.65rem,1.3vw,.82rem);overflow-wrap:anywhere;line-height:1.15}
  .climate {display:block;width:100%;max-width:680px;fill:currentColor;font:11px system-ui}
  .comparison-result {margin-top:.65rem}
  .good {color:var(--success-color,#16804c)} .bad {color:var(--error-color,#c63d39)}
  .near {color:var(--warning-color,#a96109)}
`;
