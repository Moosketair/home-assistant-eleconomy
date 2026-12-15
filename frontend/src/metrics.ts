import {css, html, nothing, svg} from "lit";
import {addDays, civil, civilDate, civilLabel, clock, fmt, labelOf, num, tr} from "./model.ts";
import type {Context, Dashboard, Decimal, Row, Settlement, Unit} from "./model.ts";
import type {Comparison} from "./analysis-view.ts";
import {icon, precision, missing} from "./views.ts";
import {expenseText, financeQuality, rowFinanceHelp} from "./finance-ux.ts";

export const metricStyles = css`
  .money{display:flex;align-items:center;gap:7px;margin:9px 0 5px}
  .tip,.tip:hover{padding:0;background:none;min-height:24px;border:0;line-height:1.12;min-width:0;
    font-weight:650;z-index:2;max-width:42%;font-size:.92rem}
  .tip.lower,.check{color:var(--positive)}.tip.higher{color:var(--negative)}
  .tip.check{width:22px;font-size:1.12rem}
  .tip span{display:none;position:absolute;left:4px;right:4px;top:calc(100% - 8px);padding:10px;
    color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);
    border-radius:8px;line-height:1.45;font-size:.85rem;box-shadow:0 5px 16px #09153125;overflow-wrap:anywhere}
  .tip:not([data-dismissed]):is(:hover,:focus) span{display:block}
`;

function tip(text:string, body:unknown, kind:string) {
  const reveal=(e:Event)=>(e.currentTarget as HTMLElement).removeAttribute("data-dismissed");
  return html`<button type="button" class="tip ${kind}" aria-label=${text}
    @pointerenter=${reveal} @focus=${reveal}
    @click=${(e:Event)=>{e.stopPropagation();reveal(e);(e.currentTarget as HTMLElement).focus();}}
    @keydown=${(e:KeyboardEvent)=>{
      if(e.key==="Escape")(e.currentTarget as HTMLElement).setAttribute("data-dismissed","");
    }}>
    ${body}<span role="tooltip">${text}</span></button>`;
}

export function indicator(cmp:Comparison|undefined, unit:Unit, c:Context, l:string) {
  const delta=unit==="€"?cmp?.eur:cmp?.kwh;
  const percent=num(delta?.percent);
  if(!cmp||!delta||percent===null||!num(delta.reference)||unit==="€"&&cmp.eur_status==="partial")return nothing;
  const when=(start:string,end:string,until:number|null)=>civilLabel({start,end},l)+(until?` · ${clock(until,l,c.zone,false,true)}`:"");
  const text=`${when(cmp.start,cmp.end,cmp.through)} : ${precision(delta.current,unit,l)} / ${
    when(cmp.reference_start,cmp.reference_end,cmp.reference_through)} : ${precision(delta.reference,unit,l)} · ${
    precision(delta.difference,unit,l)} (${fmt(percent,"%",l,2)})${cmp.estimated||cmp.eur_status==="estimated"?" · "+labelOf("estimated",l):""}`;
  const arrow={higher:"↑",lower:"↓",equal:"→",unknown:""}[delta.direction];
  return tip(text,`${arrow} ${fmt(Math.abs(percent),"%",l,1)}`,`variation ${delta.direction}`);
}

export const enedisCheck = (l:string) => tip(tr(l,
  "Consommation entièrement issue d’Enedis. Le montant reste une estimation.",
  "All consumption comes from Enedis. Cost is still an estimate."),"✓","check");

export function metric(title:string, ico:string, row:Row, cmp:Comparison|undefined,c:Context,l:string,
                       unit:Unit="€",secondary=true,device=false,href?:string,showHelp=true) {
  const key=unit==="kWh"?"kwh":device?"energy":"total";
  const quality=financeQuality(row,key,l);
  const kwhQuality=financeQuality(row,"kwh",l);
  const provenance=row.enedis&&enedisCheck(l);
  return html`<section class="tile metric">
    <h3>${icon(ico)}${title}${provenance||nothing}</h3>
    <div class="money"><strong class="amount">${row[key]==null?missing(l):expenseText(row,key,unit,l)}</strong>${indicator(cmp,unit,c,l)}</div>
    ${quality&&(!secondary||key==="kwh"||quality!==kwhQuality)?html`<p class="quiet">${quality}</p>`:nothing}
    ${secondary&&key!=="kwh"?html`<p class="quiet">${precision(row.kwh,"kWh",l)}${kwhQuality?html` · ${kwhQuality}`:nothing}</p>`:nothing}
    ${showHelp?rowFinanceHelp(row,key,l,c,href):nothing}
    ${href?html`<a class="open-card" aria-label=${title} href=${href}></a>`:nothing}
  </section>`;
}

export function balance(value:Decimal,l:string) {
  const n=num(value);
  return n===null?missing(l):n===0?tr(l,"Équilibre estimé","Estimated balance"):
    `${precision(Math.abs(n),"€",l)} ${n>0?tr(l,"à payer","to pay"):tr(l,"à récupérer","to receive")} · ${tr(l,"estimation","estimate")}`;
}

export function paymentProgress(s:Settlement,l:string) {
  const paid=(num(s.presumed_paid)??0)+(num(s.confirmed_paid)??0);
  const remaining=num(s.future_planned);
  if(remaining==null || paid+remaining<=0 || s.unresolved_past)return undefined;
  const label=tr(l,"Versements présumés ou déclarés payés","Payments presumed or declared paid");
  return html`<p class="quiet">${label} · ${fmt(100*paid/(paid+remaining),"%",l,0)}</p>
    <progress aria-label=${label} .value=${paid} .max=${paid+remaining}></progress>`;
}
export function cycleChart(d:Dashboard,c:Context,l:string) {
  const lines=d.cycle_lines,bill=d.billing;
  if(!bill||!lines)return nothing;
  const t=(fr:string,en:string)=>tr(l,fr,en);
  const start=[bill.start,...lines.payments.map(p=>p.day)].sort()[0];
  const end=[bill.end_exclusive,...lines.payments.map(p=>p.day)].sort().at(-1)!;
  const x=(day:string)=>Math.max(0,Math.min(800,800*(+civil(day)-+civil(start))/(+civil(end)-+civil(start))));
  const max=Math.max(1,num(bill.total)!,num(lines.payments.at(-1)?.paid)??0);
  const y=(value:Decimal)=>200-190*num(value)!/max;
  const cut=x(c.today), past=lines.costs.filter(p=>p.known!=null);
  const future=lines.costs.filter(p=>p.future!=null);
  const expenses=(key:"known"|"estimated"|"future")=>
    (key==="future"?`M${x(future[0]?.day??bill.end_exclusive)},${y(lines.past)}`:"M0,200")+
      (key==="future"?future:past).map(p=>`L${x(addDays(p.day,1))},${y(p[key])}`).join("");
  const payments=(future:boolean)=>{
    const paid=lines.payments.filter(p=>["confirmed","presumed"].includes(p.state)===!future);
    return (future?`M${cut},${y(d.settlement.paid)}`:"M0,200")+paid.map(p=>`H${x(p.day)}V${y(p.paid)}`).join("")+`H${future?800:cut}`;
  };
  const showEstimates=past.some(p=>p.modeled);
  return html`<div class="cycle">
    <div class="ends"><small>${precision(max,"€",l)}</small><b>${t("Aujourd’hui","Today")} · ${civilDate(c.today,l)}</b></div>
    <svg viewBox="0 0 800 205" preserveAspectRatio="none" role="img" aria-label=${t("Dépenses et versements cumulés","Cumulative expenses and payments")}>
      ${[10,105,200].map(h=>svg`<path class="guide" d="M0,${h}H800"/>`)}
      <path class="today" d="M${cut},0V205"/>
      <path d=${expenses("known")}/>
      ${showEstimates?svg`<path class="estimate" d=${expenses("estimated")}/>`:nothing}
      <path class="future" d=${expenses("future")}/>
      <path class="paid" d=${payments(false)}/><path class="paid future" d=${payments(true)}/>
    </svg>
    <div class="ends"><small>${civilDate(start,l)}</small><small>${civilDate(end,l)}</small></div>
    <div class="tools keys"><span>${t("Dépenses calculables","Calculable expenses")}</span>
      ${showEstimates?html`<span class="estimate">${t("Avec estimations historiques","With historical estimates")}</span>`:nothing}
       <span class="paid">${t("Versements présumés ou déclarés payés","Payments presumed or declared paid")}</span>
      <span class="future">${t("Prévision et versements programmés","Forecast and scheduled payments")}</span></div>
    ${bill.actual.trans_civil?.length?html`<small>${t("Historique indivisible : seul le cumul est disponible.","Indivisible history: only the total is available.")}</small>`:nothing}
  </div>`;
}
