import { css, html, nothing } from "lit";
import { styleMap } from "lit/directives/style-map.js";
import { expenseText, financeQuality, forecastHelp, helpAction, rowFinanceHelp, subscriptionOnly } from "./finance-ux.ts";
import type { HelpLink } from "./finance-ux.ts";
import type { Result } from "./client.ts";
import { civilDate, civilLabel, clock, coverageLabel, fmt, labelDate, labelOf, metricFor, metricStatus, num, powerText, rangeFor, safeIcon, safeColor, tabPath, tone, tr } from "./model.ts";
import type { Context, Dashboard, Decimal, Equipment, Forecast, Hass, Labels, Live, Orientation, ReliabilityDay, Row, Sample, Source, Tab, Timeline, Unit } from "./model.ts";

export function recorderEstimate(estimate: Timeline["statistical_reference"], l: string,
                                 showEnergy = true, showCost = true) {
  if (estimate?.nature !== "estimated" || !(showEnergy || showCost)) return nothing;
  return html`<section class="tile" data-reference="ha-statistics">
    <h3>${tr(l,"Estimation Home Assistant","Home Assistant estimate")}</h3>
    <p>${estimate.shared_with_observed?
      tr(l,"Le bilan utilise aussi des statistiques Home Assistant comme estimation.",
           "The totals also use Home Assistant statistics as an estimate."):
      tr(l,"Statistiques indépendantes du bilan constaté.","Statistics shown separately from observed totals.")}
      ${estimate.coverage==="partial"?tr(l,"Couverture partielle.","Partial coverage."):""}</p>
    ${estimate.start&&estimate.end_exclusive?
      html`<p class="quiet">${civilLabel({start:estimate.start,end:estimate.end_exclusive},l)}</p>`:nothing}
    <p>${showEnergy?precision(estimate.kwh,"kWh",l):nothing}
      ${showCost?html`${showEnergy&&estimate.energy!=null?" · ":""}${precision(estimate.energy,"€",l)}`:nothing}</p>
    ${estimate.days&&estimate.days.length>1?html`<details>
      <summary>${tr(l,"Estimation par jour","Daily estimates")}</summary>
      <ul>${estimate.days.map(row=>html`<li><time datetime=${row.day}>${row.day}</time>
        ${showEnergy?html` · ${precision(row.kwh,"kWh",l)}`:nothing}
        ${showCost&&row.energy!=null?html` · ${precision(row.energy,"€",l)}`:nothing}</li>`)}</ul>
    </details>`:nothing}
  </section>`;
}

export const common = css`
  :host{--econ-accent:#14b8a6;--econ-blue:#5288db;--econ-yellow:#facc15;--econ-forecast:#a78bfa;
    color:var(--primary-text-color,#20262c);font-family:var(--ha-font-family-body,system-ui,sans-serif);box-sizing:border-box}
  *,*:before,*:after{box-sizing:border-box}
  h1,h2,h3,p{margin:0}h2{font-size:1.26rem;margin-bottom:.6em;line-height:1.25}h3{font-size:1.03rem;line-height:1.3}
  p{line-height:1.55}.quiet,small{color:var(--secondary-text-color,#535f69)}.quiet{font-size:.87em}
  a{color:inherit;text-underline-offset:3px}ha-icon{--mdc-icon-size:20px;flex-shrink:0;vertical-align:middle}
  button,input,select{font:inherit;color:inherit}button,select{cursor:pointer}button:disabled,select:disabled{opacity:.55;cursor:default}
  button,input,select,.button{border:1px solid var(--divider-color,#9ba4ad);border-radius:8px;
    background:var(--card-background-color,#fff);padding:7px 10px;min-height:38px;max-width:100%}
  .button{display:inline-flex;align-items:center;text-decoration:none}.action{font-weight:650;background:color-mix(in srgb,var(--econ-accent) 15%,var(--card-background-color,#fff))}
  :focus-visible{outline:2px solid var(--primary-text-color,#20262c);outline-offset:2px}
  .tools,.chips{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .tools{margin-block:8px 12px}.tools label{display:flex;align-items:center;gap:6px;max-width:100%;flex-wrap:wrap}
  input[type=checkbox]{min-height:initial;accent-color:var(--econ-accent)}
  input[type=color]{padding:4px 6px;min-width:40px}.nowrap{white-space:nowrap}.wrap{overflow-wrap:anywhere}
  button[aria-pressed=true]{background:color-mix(in srgb,var(--econ-accent) 22%,var(--card-background-color,#fff));font-weight:650}
  .tile{display:block;min-width:0;padding:16px;border:1px solid color-mix(in srgb,var(--secondary-text-color,#666) 33%,transparent);
    border-radius:15px;background:var(--card-background-color,var(--ha-card-background,#fff));box-shadow:0 2px 6px #0000000c}
  .tile.accent,.tile.blue,.tile.yellow,.tile.forecast{background:linear-gradient(155deg,
    color-mix(in srgb,var(--mark) 10%,var(--card-background-color,#fff)),var(--card-background-color,#fff) 82%);
    border-color:color-mix(in srgb,var(--mark) 55%,var(--divider-color,#bbb))}
  .accent{--mark:var(--econ-accent)}.blue{--mark:var(--econ-blue)}.yellow{--mark:var(--econ-yellow)}.forecast{--mark:var(--econ-forecast)}
  .tile-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px}
  .tile-heading h3{display:flex;align-items:center;gap:8px}.tile-heading ha-icon{color:color-mix(in srgb,var(--mark,var(--econ-accent)) 69%,var(--primary-text-color))}
  .amount{font-size:clamp(1.48em,4vw,2.38em);line-height:1.16;font-weight:730;font-variant-numeric:tabular-nums;letter-spacing:-.03em;overflow-wrap:anywhere}
  .secondary-value{margin-top:5px;font-weight:600}.lines{display:grid;gap:5px;margin-block:8px 0}
  .chip{display:inline-flex;gap:5px;align-items:center;max-width:100%;font-size:.76em;line-height:1.3;
    font-weight:650;background:color-mix(in srgb,var(--econ-accent) 12%,var(--card-background-color,#fff));
    color:var(--primary-text-color);border:1px solid var(--divider-color,#aaa);border-radius:14px;padding:4px 8px;overflow-wrap:anywhere}
  .chip i{width:.68em;height:.68em;border-radius:50%;border:1px solid var(--secondary-text-color);display:inline-block;flex-shrink:0}
  dl{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);margin:8px 0;gap:7px 14px;font-size:.86em}
  dt{color:var(--secondary-text-color);overflow-wrap:anywhere}dd{margin:0;font-variant-numeric:tabular-nums;text-align:right;overflow-wrap:anywhere}
  details{margin-block:8px 0;font-size:.92em}summary{cursor:pointer;font-weight:600}
  .table-wrap{overflow:auto;max-width:100%}table{border-collapse:collapse;width:100%;font-size:.86em}
  th,td{border-bottom:1px solid var(--divider-color,#bbb);padding:8px 7px;text-align:start;vertical-align:top}
  th{color:var(--secondary-text-color)}tbody tr:last-child td{border-bottom:none}
   .device-list{container:devices / inline-size}
   .device{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:3px 10px;align-items:center;margin-block:7px}
   .device-name{display:flex;gap:6px;align-items:baseline;min-width:0;overflow-wrap:anywhere;text-align:start}
   .device button{border:0;background:none;padding:3px 4px;justify-self:start}
   .device-name span{min-width:0}
   @container devices (max-width:290px){
     .device{grid-template-columns:minmax(0,1fr);gap:2px}
     .device .device-meta{text-align:start;padding-inline-start:24px}
     .device .device-meta b{display:inline;margin-inline-end:6px}
   }
   .device ha-icon{color:var(--device-color,var(--econ-accent));flex-shrink:0;--mdc-icon-size:18px}
  .meter{height:7px;border-radius:8px;background:color-mix(in srgb,var(--secondary-text-color,#666) 22%,transparent);grid-column:1/-1}
   .meter i{height:100%;display:block;border-radius:inherit}.device-meta{text-align:right;font-size:.82em;line-height:1.5;overflow-wrap:anywhere}
   .device-meta b{display:block;font-size:1.16em;font-variant-numeric:tabular-nums}.donut{margin:12px auto;width:min(56%,150px);aspect-ratio:1;border-radius:50%;
    mask:radial-gradient(closest-side,transparent 65%,black 66%);border:1px solid var(--divider-color,#888)}
  .source-line{display:flex;justify-content:space-between;align-items:baseline;gap:10px;margin-top:8px;flex-wrap:wrap;overflow-wrap:anywhere}
  .section-stack{display:grid;gap:12px}.callout{border-inline-start:3px solid var(--econ-accent);padding:8px 12px;color:var(--secondary-text-color);font-size:.88em}
  .finance-help{position:relative;z-index:1;margin-block:5px}
  .read-stale{position:absolute;inset:auto 0 0 auto;z-index:1;pointer-events:none;padding:2px 6px;
    background:var(--card-background-color,#fff);color:var(--secondary-text-color,#535f69);
    border:1px solid var(--divider-color,#aaa);border-radius:8px;font-size:.72em}
  .read-stale-anchor{position:relative;display:block;height:0}
  @media(prefers-reduced-motion:no-preference){button,.button{transition:background .12s ease}button:hover,.button:hover{background:color-mix(in srgb,var(--econ-accent) 10%,var(--card-background-color,#fff))}}
`;

export const tabsText = (index: number, l: string) => [
  tr(l,"Accueil","Home"), tr(l,"Historique","History"), tr(l,"Appareils","Devices"),
  "Budget", tr(l,"État des données","Data health"),tr(l,"Réglages","Settings"),
][index];
export const missing = (l: string) => tr(l,"Indisponible","Unavailable");

export function staleNote(data:Result<unknown>,l:string) {
  return data.staleSince===undefined ? nothing : html`
    <span class="read-stale-anchor"><span class="read-stale" role="status">${tr(l,"Dernière valeur connue","Last known value")}
      · ${new Intl.DateTimeFormat(l,{hour:"2-digit",minute:"2-digit"}).format(data.staleSince)}</span></span>`;
}

export function wait<T>(data: Result<T>, l: string, render: (value: T) => unknown) {
  if (data.state === "ready" && data.data) return html`${staleNote(data,l)}${render(data.data)}`;
  return html`<p class="quiet" role="status">${({
    loading: tr(l,"Chargement…","Loading…"),
    denied: tr(l,"Accès non autorisé · administrateur Home Assistant requis.","Access denied · Home Assistant administrator required."),
    offline: tr(l,"Connexion à Home Assistant interrompue.","Disconnected from Home Assistant."),
    not_found: tr(l,"Intégration Eleconomy non chargée.","Eleconomy integration not loaded."),
    error: tr(l,"Lecture impossible. Réessayez.","Could not load. Try again."),
    ready: missing(l),
  })[data.state]}</p>`;
}
export const chip = (label: string, color?: string) =>
  html`<span class="chip">${color ? html`<i style=${styleMap({background: color})} aria-hidden="true"></i>` : nothing}${label}</span>`;
export const icon = (value: string) => html`<ha-icon .icon=${value} aria-hidden="true"></ha-icon>`;
export const link = (tab: Tab, label: string) => html`<a class="button" href=${tabPath(tab)}>${label}</a>`;
export const manageLink = (l: string, title?: string,task?:"budget"|"devices"|"groups") =>
  html`<a class="button action" href=${tabPath("configuration")+(task?`?task=${task}`:"")}>${title ?? tr(l,"Réglages","Settings")}</a>`;
export function tile(title: string, ico: string, body: unknown, accent = "", extra = nothing as unknown, heading = true) {
  return html`<section class="tile ${accent}" aria-label=${title}>${heading
    ?html`<header class="tile-heading"><h3>${icon(ico)}${title}</h3>${extra}</header>`:nothing}${body}</section>`;
}
export const definitions = (items: [string, unknown][]) =>
  html`<dl>${items.map(([a,b]) => html`<dt>${a}</dt><dd>${b}</dd>`)}</dl>`;
export const precision = (value: Decimal, unit: string, l: string, decimals?: number) =>
  fmt(value,unit,l,decimals ?? (unit === "€" || unit === "€/h" ? 2 : 3), unit === "€" ? 2 : 0);

function costEvidence(row:Row,l:string) {
  if ((num(row.partition_excess_kwh)??0)>0) return html`<p class="quiet">
    ${tr(l,"Excès constaté","Demonstrated excess")} · ${precision(row.partition_excess_kwh,"kWh",l)}</p>`;
  return row.estimated_energy!=null ? html`<p class="quiet">${tr(l,"Part du coût estimée","Estimated share of cost")}
    · ${precision(row.estimated_energy,"€",l)}</p>` : nothing;
}

export function financeRow(row: Row, l: string, fixed = true, decimals?: number) {
  const metric=fixed?"total":"energy";
  return html`<div class="amount">${expenseText(row,metric,"€",l,decimals)}</div>
    <p class="secondary-value">${precision(row.kwh,"kWh",l,decimals)}
      ${financeQuality(row,"kwh",l)?html` · <small>${financeQuality(row,"kwh",l)}</small>`:nothing}</p>
    ${costEvidence(row,l)}
    <div class="chips">${financeQuality(row,metric,l)?chip(financeQuality(row,metric,l)):nothing}
      ${row.quality ? chip(labelOf(row.quality,l)) : nothing}</div>
    ${rowFinanceHelp(row,metric,l)}
    <details><summary>${tr(l,"Détail TTC","Tax-inclusive details")}</summary>${splitBill(row,l,decimals,fixed)}</details>`;
}
export function observedBill(row: Row, l: string, zone: string, monthly = false, decimals?: number, link?:HelpLink) {
  const provisional = row.status === "provisional";
  return html`<div class="amount">${expenseText(row,"total","€",l,decimals)}</div>
    ${row.kwh!=null?html`<p class="secondary-value">${fmt(row.kwh,"kWh",l,decimals??2)} ·
      ${tr(l,"Consommation","Consumption")}${financeQuality(row,"kwh",l)?html` · ${financeQuality(row,"kwh",l)}`:nothing}</p>`:
      html`<p class="quiet">${tr(l,"Consommation indisponible","Consumption unavailable")}</p>`}
    <p class="quiet">${provisional && monthly ? html`${tr(l,"Aujourd’hui inclus","Today included")} · `:nothing}
      ${financeQuality(row,"total",l)}</p>
    ${row.through ? html`<small>${tr(l,"Relevés jusqu’à","Readings through")} ${clock(row.through,l,zone,true,true)}</small>` : nothing}
    ${costEvidence(row,l)}
    ${rowFinanceHelp(row,"total",l,undefined,`${tabPath("historique")}?period=${monthly?"month":"day"}`,true,link)}
    <details><summary>${tr(l,"Détails","Details")}</summary>
      ${splitBill(row,l,decimals)}
      ${definitions([
        [tr(l,"Provenance","Origin"),row.origins?.length ? row.origins.map(o=>labelOf(o,l)).join(" · ") : labelOf(row.origin,l)],
        [tr(l,"Qualité","Quality"),row.qualities?.length ? row.qualities.map(q=>labelOf(q,l)).join(" · ") : labelOf(row.quality,l)],
        ...coverageDetails(row,l),
        ...(monthly ? [[tr(l,"Dépenses calculables des jours clos","Calculable closed-day expenses"),precision(row.closed_total,"€",l,decimals)] as [string,string]] : []),
      ])}</details>`;
}
export function coverageDetails(row:Row,l:string):[string,string][] {
  if (!row.day_us || row.kwh==null) return [];
  const percent=(n:number|undefined)=>n==null?"—":fmt(100*n/row.day_us!,"%",l,1);
  return [[tr(l,"Intervalles statistiques (non vérifiés)","Statistical intervals (unverified)"),percent(row.statistical_coverage_us)],
    [tr(l,"Mesures directes","Direct measurements"),percent(row.direct_coverage_us)],
    [coverageLabel(row,l),percent(row.coverage_us)],
    ...(row.power_coverage_us && row.power_coverage_us!==row.coverage_us ?
      [[tr(l,"Couverture des relevés de puissance","Power reading coverage"),percent(row.power_coverage_us)] as [string,string]] : [])];
}
function pricedShare(row:Row,l:string) {
  const known=num(row.kwh), priced=num(row.priced_kwh);
  return known && priced!=null ? fmt(100*priced/known,"%",l,1) : null;
}
export function splitBill(row: Row, l: string, decimals?: number, fixed = true, zone?: string, compactUnit?:Unit,
                          readings?:string, link?:HelpLink) {
  const cost = (v: Decimal) => precision(v,"€",l,decimals);
  const provisional = row.status === "provisional";
  const qualities = row.qualities ?? (row.quality ? [row.quality] : []);
  const powerEstimate = qualities.includes("estimated_power");
  const estimated = powerEstimate || row.estimated || row.status === "estimated" ||
    row.energy_status === "estimated" || qualities.some(q=>q.startsWith("estimated"));
  const detail = definitions([
    [row.energy!=null&&(row.energy_status??row.status)==="partial"?
      tr(l,"Coût énergétique partiel","Partial energy cost"):tr(l,"Coût de l’énergie","Energy cost"),cost(row.energy)],
    ...(fixed ? [[labelOf("subscription",l), `${cost(row.subscription)}${
      row.subscription_complete === false || (row.subscription_complete === undefined && row.expected_days !== undefined &&
        row.subscription_complete_days !== undefined && row.expected_days !== row.subscription_complete_days)
         ? ` · ${labelOf("partial",l)}` : ""}`]] as [string,unknown][] : []),
    ...(fixed && compactUnit!=="€"?[[subscriptionOnly(row,"total")?tr(l,"Abonnement seul","Subscription only"):
           row.status==="partial" ? tr(l,"Dépenses calculables (partielles)","Calculable expenses (partial)") :
          provisional ? tr(l,"Total TTC provisoire","Provisional total incl. tax") :
         estimated && row.total != null ? tr(l,"Total TTC estimé","Estimated total incl. tax") : labelOf("total",l), cost(row.total)]] as [string,unknown][] : []),
    [tr(l,"Consommation couverte","Covered consumption"), html`${precision(row.kwh,"",l,decimals)}${row.kwh!=null?html` <span class="nowrap">kWh</span>`:nothing}`],
    ...(row.kwh!=null?[[
      tr(l,"Énergie valorisée","Priced energy"),
      `${precision(row.priced_kwh,"kWh",l,decimals)}${pricedShare(row,l)?` · ${pricedShare(row,l)}`:""}`,
    ],[tr(l,"Énergie non valorisée","Unpriced energy"),precision(row.unpriced_kwh,"kWh",l,decimals)]] as [string,string][]:[]),
    ...(row.index_difference_kwh!=null?[[
      tr(l,"Compteur − index tarifaires","Meter minus tariff indexes"),
      `${precision(row.index_difference_kwh,"kWh",l)} · ${row.index_status==="unmatched"?
        tr(l,"Index non retenus","Indexes not used"):row.index_status==="residual"?
        tr(l,"Écart non attribué","Unassigned difference"):tr(l,"Concordance des quantités","Quantities agree")}`,
    ]] as [string,string][]:[]),
    ...(row.expected_days != null ? [[row.open ? tr(l,"Jours clos avec total TTC","Closed days with total cost") :
      tr(l,"Jours avec total TTC exploitable","Days with usable total cost"),`${row.complete_days ?? 0}/${row.expected_days-(row.open?1:0)}`]] as [string,unknown][] : []),
  ]);
  const metric = compactUnit ? metricFor(compactUnit,fixed) : undefined;
  const status = metric && metricStatus(row,metric);
  return html`${metric?html`<div class="amount">${expenseText(row,metric,compactUnit!,l,decimals)}</div>
    <p class="quiet">${metric==="energy"?tr(l,"Coût de l’énergie, hors abonnement","Energy cost excluding subscription"):
         metric==="total"?(subscriptionOnly(row,"total")?"":row.status==="partial"?tr(l,"Dépenses calculables","Calculable expenses"):
         provisional?tr(l,"Total TTC provisoire","Provisional total incl. tax"):
        estimated&&row.total!=null?tr(l,"Total TTC estimé","Estimated total incl. tax"):labelOf("total",l)):
        tr(l,"Consommation couverte","Covered consumption")}
        ${!row.open&&status&&!(metric==="total"&&status==="estimated")?
          html`${subscriptionOnly(row,"total")&&metric==="total"?"":" · "}${labelOf(status,l)}`:nothing}</p>
     ${rowFinanceHelp(row,metric,l,undefined,readings,true,link)}`:nothing}
    ${row.open && zone ? html`<p class="quiet">${metric==="kwh" ? (status==="provisional"?
      tr(l,"Consommation provisoire","Provisional consumption"):labelOf(status,l)):
      provisional ? tr(l,"Cumul provisoire","Provisional total") :
        financeQuality(row,"total",l)}${row.through != null ? html` · ${tr(l,"Relevés jusqu’à","Readings through")}
    ${clock(row.through,l,zone,true,true)}` : nothing}</p>` : nothing}
    ${estimated && zone ? html`<p class="quiet">${powerEstimate ?
    tr(l,"Inclut des estimations par intégration de puissance","Includes estimates from power integration") :
    tr(l,"Inclut des valeurs estimées","Includes estimated values")}</p>` : nothing}
    ${compactUnit?html`<details><summary>${tr(l,"Consommation et coûts","Consumption and costs")}</summary>${detail}</details>`:detail}`;
}
export function tariffEvidence(v:Live["tariff"],l:string,link?:HelpLink) {
  const origin=v.category_origin;
  const label=origin==="sensor"?(v.period_status==="persistent"
    ?tr(l,"État conservé par Home Assistant, sans rapport récent","State retained by Home Assistant, no recent report")
    :tr(l,"Rapport récent du capteur dans Home Assistant","Recent sensor report in Home Assistant"))
    :origin==="manual_schedule"?tr(l,"Selon les horaires saisis, sans confirmation du capteur","From configured hours, not confirmed by the sensor")
    :origin==="tempo_calendar"?tr(l,"Selon le calendrier Tempo, sans confirmation du capteur","From the Tempo calendar, not confirmed by the sensor")
    :origin==="contract"?tr(l,"Tarif unique du barème","Single rate from the tariff")
    :v.regime&&["awaiting_report","expired","unmapped","unknown","identity_changed"].includes(v.period_status??"")
      ?tr(l,"Période tarifaire non confirmée","Tariff period not confirmed")
      :tr(l,"Tarif actuel indisponible","Current tariff unavailable");
  const rates=tabPath("contrat"), sources=tabPath("configuration");
  return html`<p class="quiet" data-provenance=${origin??"unknown"}>${label}</p>
    ${v.category_conflict ? html`<p role="status">${tr(l,"Capteur et horaires différents","Sensor and schedule disagree")}
       · ${helpAction(tr(l,"Vérifier le signal et les associations","Check the signal and mappings"),sources,link)}</p>` :
      v.category && v.contract && v.contract.prices[v.category]===null ? html`<p class="quiet">
        ${tr(l,"Prix inconnu pour le","Price unknown for")} ${civilDate(v.day,l)} ·
         ${helpAction(tr(l,"Vérifier le barème à cette date","Check the rates for that date"),rates,link)}</p>` :
      v.regime && !v.category ? html`<p class="quiet">${tr(l,"Période tarifaire inconnue","Tariff period unknown")}
         · ${helpAction(v.regime==="tempo"?
           tr(l,"Vérifier le calendrier Tempo","Check the Tempo calendar"):
           tr(l,"Vérifier les associations et horaires","Check mappings and schedules"),v.regime==="tempo"?rates:sources,link)}</p>`:nothing}`;
}

const firstRendered = new WeakMap<object,number>();
export function tariff(live: Live, l: string, zone: string, decimals?: number, mode = "arrows", link?:HelpLink) {
  const v = live.tariff;
  const tick=performance.now();
  if (!firstRendered.has(v)) firstRendered.set(v,tick);
  const next = v.next_at ? Math.ceil((v.next_at - v.as_of - 1000*(tick-firstRendered.get(v)!)) / 60_000_000) : 0;
  return html`<div class="chips">${v.regime ? chip(labelOf(v.regime,l)) : nothing}
      ${v.category && v.category !== v.regime ? chip(labelOf(v.category,l),tone[v.category]) : nothing}</div>
    <div class=${`amount tariff-amount ${mode==="amounts"?v.price_level==="low"?"good":v.price_level==="high"?"bad":"":""}`}>${fmt(v.price_eur_per_kwh,"",l,decimals ?? 8)}${v.price_eur_per_kwh!=null ? html` <span class="nowrap">€/kWh</span>`:nothing}</div>
    <p class="quiet">${tr(l,"Prix TTC","Price incl. tax")}
      ${v.price_level==="low"?html`· <b class=${mode==="arrows"?"good":""}>↓ ${tr(l,"minimum du contrat","contract minimum")}</b>`:
        v.price_level==="high"?html`· <b class=${mode==="arrows"?"bad":""}>↑ ${tr(l,"maximum du contrat","contract maximum")}</b>`:nothing}</p>
     ${tariffEvidence(v,l,link)}
    ${v.regime === "tempo" ? html`<div class="lines">
      <span>${tr(l,"Jour tarifaire","Tariff day")} ${civilDate(v.tempo_day,l)} · ${v.tempo_today ? chip(labelOf(v.tempo_today,l),tone[`${v.tempo_today}_hp`]) : missing(l)}</span>
      ${v.tempo_tomorrow ? html`<span>${tr(l,"Demain","Tomorrow")} · ${chip(labelOf(v.tempo_tomorrow,l),tone[`${v.tempo_tomorrow}_hp`])}</span>` : nothing}
      ${v.tempo_remaining?html`<span>${tr(l,"Jours restants","Days remaining")} · ${Object.entries(v.tempo_remaining)
        .map(([col,n])=>`${labelOf(col,l)} ${n}`).join(" · ")}</span>`:nothing}</div>` : nothing}
    ${v.next_at && next > 0 ? html`<p class="secondary-value">${tr(l,"Prévu au calendrier","Scheduled")} · ${labelOf(v.next_category,l)} · ${clock(v.next_at,l,v.tariff_zone || zone)}
      ${v.regime==="tempo"?html`<small>Europe/Paris</small>`:nothing}
      ${v.next_price!=null?html` · ${precision(v.next_price,"€/kWh",l,8)}`:nothing}
      <span class="quiet">(${Math.floor(next / 60)} h ${next % 60} min)</span></p>` : nothing}`;
}
export function power(live: Live, samples: Sample[], l: string, zone: string, minutes: number, graph = true, picker = true) {
  return html`<div class="amount">${live.power ? powerText(live.power.value,l) : "—"}</div>
    ${live.power ? html`<p class="secondary-value">${precision(live.tariff.eur_per_hour,"€/h",l)}
      <small> · ${clock(live.power.observed_at,l,zone)}</small></p>` :
      html`<p class="quiet">${tr(l,"Aucune puissance active fraîche.","No fresh active power reading.")}</p>`}
    ${graph ? html`<eleconomy-curve .samples=${samples} .minutes=${minutes} .lang=${l} .zone=${zone} .end=${live.tariff.as_of}
      .picker=${picker}></eleconomy-curve>` : nothing}`;
}
export function graph(result: Timeline, l: string, unit: Unit, fixed: boolean, labels: Labels,
                      orientation: Orientation, decimals?: number, palette?: Record<string,string>,
                      options?: { reference?: Row[]; legend?: boolean; stacked?: boolean }) {
  const crossings=result.summary.trans_civil;
  return html`${crossings?.length?html`<p class="quiet">${tr(l,
    "Relevés traversant minuit inclus dans le bilan de la période, sans répartition par jour.",
    "Readings spanning midnight are included in the period report, without splitting them into days.")}</p>`:nothing}
     ${fixed&&unit==="€"&&result.bars.some(row=>subscriptionOnly(row,"total"))?html`<p class="quiet">${tr(l,
        "Les montants affichés sans coût d’énergie connu représentent l’abonnement seul.",
        "Amounts shown without a known energy cost represent the subscription only.")}</p>`:nothing}
     <eleconomy-bars .rows=${result.bars} .lang=${l} .unit=${unit} .fixed=${fixed}
        .labels=${labels} .orientation=${orientation} .decimals=${decimals} .palette=${palette ?? {}}
        .reference=${options?.reference} .legend=${options?.legend??true} .stacked=${options?.stacked??true}></eleconomy-bars>`;
}
export function forecast(data: Forecast | null, l: string, decimals?: number, kind?: "month"|"year"|"billing", link?:HelpLink) {
  if (!data) return html`<p class="quiet">${missing(l)}</p>`;
  const isPeriod=(p:"month"|"year")=>{
    const span=rangeFor(data.start,p);
    return span.start===data.start && span.end===data.end_exclusive;
  };
  const period=kind??(isPeriod("month")?"month":isPeriod("year")?"year":"billing");
  return html`<div class="amount">${precision(data.total,"€",l,decimals)}</div>
    <p class="quiet">${labelOf(data.status,l)} · ${civilLabel({start:data.start,end:data.end_exclusive},l)}</p>
     ${forecastHelp(data,l,period,link)}
    <details><summary>${tr(l,"Constat, scénario et couverture","Actuals, scenario and coverage")}</summary>
      ${definitions([
        [tr(l,"Dépenses calculables des jours clos","Calculable closed-day expenses"),expenseText(data.actual,"total","€",l,decimals)],
        [tr(l,"Abonnement des jours clos","Closed-day subscription"),precision(data.actual.subscription,"€",l,decimals)],
        [tr(l,"Complément historique estimé (hors mesures)","Estimated historical expenses (not measurements)"),precision(data.historical_estimated_energy,"€",l,decimals)],
        [tr(l,"Énergie future modélisée","Modelled future energy cost"),precision(data.future_energy,"€",l,decimals)],
        [tr(l,"Abonnement futur","Future subscription"),precision(data.future_subscription,"€",l,decimals)],
        [tr(l,"Jours clos incomplets","Incomplete closed days"),data.historical_missing_days],
        [tr(l,"Dont jours avec estimation","Of which estimated"),data.historical_modeled_days ?? 0],
        ...(data.historical_modeled_days?[[tr(l,"Méthodes du complément historique","Historical estimate methods"),
          Object.entries(data.historical_methods ?? {}).map(([m,n])=>`${labelOf(m,l)} (${n})`).join(" · ")]] as [string,unknown][]:[]),
        [tr(l,"Jours modélisés","Modelled days"),`${data.modeled_energy_days}/${data.future_days}`],
        ...(data.subscription_days!=null?[[tr(l,"Jours avec abonnement modélisé","Days with modelled subscription"),
          `${data.subscription_days}/${data.future_days}`]] as [string,unknown][]:[]),
        [tr(l,"Méthodes","Methods"),Object.entries(data.methods).map(([m,n]) => `${labelOf(m,l)} (${n})`).join(" · ") || "—"],
      ])}${data.historical_modeled_days?html`<p class="quiet">${tr(l,
        "Seules les dépenses manquantes sont estimées, d’après des jours comparables ou les bornes tarifaires. Aucune mesure n’est ajoutée.",
        "Only missing expenses are estimated, from comparable days or tariff bounds. No readings are added.")}</p>`:nothing}</details>`;
}
export function budget(data: Dashboard, l: string, decimals?: number, mode = "arrows", zone = "UTC", link?:HelpLink) {
  const b = data.budget;
  if(b.goal==null) return html`<h3>${tr(l,"Prévision de fin de mois","Month-end forecast")}</h3>
     ${forecast(data.month,l,decimals,"month",link)}
     ${link?helpAction(tr(l,"Définir un objectif mensuel","Set a monthly goal"),`${tabPath("configuration")}?task=budget`,link):
       manageLink(l,tr(l,"Définir un objectif mensuel","Set a monthly goal"),"budget")}`;
  const actual = data.observed.month;
  const tagged=(value:Row["total"], status:string, exceeded:string)=>{
    const color=status==="over"?"bad":status==="near"?"near":status==="under"?"good":"";
    const label=status==="over"?`↑ ${exceeded}`:status==="near"?tr(l,"≈ Proche du seuil","≈ Near limit"):
      status==="under"?tr(l,"↓ Sous le seuil","↓ Under"):status==="under_provisional"?
        tr(l,"Sous le prorata à ce relevé","Below budget to date at this reading"):"";
    return html`<span class=${mode==="amounts"?color:""}>${precision(value,"€",l,decimals)}</span>
      ${label?html` <b class=${mode==="arrows"?color:""}>${label}</b>`:nothing}`;
  };
  return html`<div class="amount">${precision(b.goal,"€",l,decimals)}</div>${definitions([
    [subscriptionOnly(actual,"total")?tr(l,"Abonnement seul","Subscription only"):tr(l,"Dépenses du mois","Month-to-date costs"),tagged(b.actual,b.monthly_exceeded?"over":b.dated_level,
      b.monthly_exceeded?tr(l,"Budget du mois dépassé","Monthly budget exceeded"):tr(l,"Au-dessus du budget à ce jour","Above budget to date"))],
    [tr(l,"Budget à ce jour (aujourd’hui inclus)","Budget to date (including today)"),precision(b.dated_goal,"€",l,decimals)],
    [tr(l,"Prévision de fin de mois","Month-end forecast"),tagged(data.month.total,b.projected_level,
      tr(l,"Dépassement prévu","Projected overrun"))],
  ])}
   <p class="quiet">${financeQuality(actual,"total",l)}
    ${actual.through!=null?html` · ${tr(l,"Relevés jusqu’à","Readings through")} ${clock(actual.through,l,zone,true,true)}`:nothing}
    </p>
   ${rowFinanceHelp(actual,"total",l,undefined,`${tabPath("historique")}?period=month`,true,link)}
   ${forecastHelp(data.month,l,"month",link)}
  ${decimals!=null&&decimals<2?html`<p class="quiet">${tr(l,"Seuils comparés au centime","Thresholds compared to the cent")}</p>`:nothing}
  <details><summary>${tr(l,"Détails du budget","Budget details")}</summary>${definitions([
    [tr(l,"Dépenses des jours clos","Closed-day costs"),precision(actual.closed_total,"€",l,decimals)],
    [tr(l,"Solde provisoire du budget","Provisional budget balance"),precision(b.remaining,"€",l,decimals)],
    [tr(l,"Dépassement prévu","Projected overrun"),precision(b.projected_overrun,"€",l,decimals)],
  ])}<p class="quiet">${tr(l,"Le budget à ce jour inclut une part par jour civil, comme l’abonnement. La prévision modélise aujourd’hui en entier, sans ajouter deux fois ses dépenses.",
    "The budget to date allocates one share per civil day, like the subscription. The forecast models all of today without adding its costs twice.")}</p></details>`;
}

export type Display = "bars" | "list" | "ring" | "cards";
export type Group = "device" | "room" | "category";
export type Rank = "auto" | "cost" | "energy" | "name" | "change";
export type Appearance = {name?: string; icon?: string; color?: string; hidden?: boolean};
export const sourceName = (source: Source | undefined, l: string) => source?.name || tr(l,"Source historique","Historical source");
const deviceColors = ["#14B8A6","#5288DB","#A78BFA","#3E9F9F","#7B8FDB"];
export function devices(data: Equipment, context: Context, hass: Hass | undefined, l: string, options: {
  unit: Unit; view: Display; group?: Group; rank?: Rank; decimals?: number; limit?: number; filter?: string[];
  appearance?: Record<string, Appearance>; pick?: (id: string) => void; palette?: Record<string,string>; compact?:boolean;
  search?:string; availability?:"all"|"known"|"missing";
}) {
  const {unit, view, decimals, group="device", rank="auto", filter = [], appearance = {}} = options;
  const assetSources = new Map(context.sources.filter(s => s.role.startsWith("equipment:")).map(s => [s.scope,s]));
  const value = (row: Row | null, by: Rank) => num(by === "energy" ? row?.kwh : row?.energy);
  const rows = (group === "device" ? Object.entries(data.devices).filter(([id]) => !appearance[id]?.hidden &&
    (!filter.length || filter.includes(id) || filter.includes(assetSources.get(id)?.entity ?? "")))
    .map(([id,row]) => {
      const source = assetSources.get(id);
      return {id,row,name:appearance[id]?.name || sourceName(source,l),
        ico:safeIcon(appearance[id]?.icon) ?? safeIcon(hass?.states?.[source?.entity ?? ""]?.attributes.icon) ?? "mdi:power-plug-outline",
         color:safeColor(appearance[id]?.color) ?? options.palette?.base ?? deviceColors[parseInt(id.slice(-2),16)%deviceColors.length] ?? tone.base,
         status:metricStatus(row,metricFor(unit,false)), share:data.shares?.[id]};
    }) : Object.entries(data.groups[group] ?? {}).map(([id, r]) => ({
      id,row:r.summary,name:id,ico:group==="room" ? "mdi:floor-plan" : "mdi:tag-outline",
      color:options.palette?.base ?? tone.base,status:r.status,share:data.shares?.[`${group}:${id}`],
    })));
   const fold=(s:string)=>s.normalize("NFD").replace(/\p{M}/gu,"").toLowerCase();
   const key=fold(options.search?.trim()??"");
   const metric = unit === "€" ? "cost" : "energy";
   const filtered=rows.filter(r=>(!key || fold(r.name).includes(key)) &&
     (options.availability==="known"?value(r.row,metric)!==null:
      options.availability==="missing"?value(r.row,metric)===null:true));
   const comparable = (row:Row|null)=>row?.energy!=null&&row.status==="complete";
   const costComparable=filtered.length>0&&filtered.every(r=>comparable(r.row));
   const actualRank = rank==="auto" ? (unit==="€"&&costComparable?"cost":"energy") : rank;
    const change=(id:string)=>num(data.comparisons?.[group==="device"?id:`${group}:${id}`]?.eur.percent);
    filtered.sort((a,b) => (actualRank === "name" ? 0 : actualRank==="change"?
      (change(b.id)??-Infinity)-(change(a.id)??-Infinity)
      : (value(b.row,actualRank) ?? -Infinity) - (value(a.row,actualRank) ?? -Infinity)) || a.name.localeCompare(b.name,l));
   const visible = filtered.slice(0,options.limit ?? filtered.length);
  const max = Math.max(0, ...visible.map(r => value(r.row,metric) ?? 0));
  // An annular chart of unrelated values would falsely suggest an additive
  // whole. Only render proven shares; otherwise keep the individual list.
  const slices = group === "device" ? visible.filter(r => num(r.share) !== null) : [];
  const sum = slices.reduce((a,r) => a+(num(r.share) ?? 0),0);
  let running = 0;
  const donut = view === "ring" && slices.length > 0 && sum > 0 && sum <= 100.00001
    ? `conic-gradient(${slices.map(r => {
      const start = running; running += num(r.share) ?? 0;
      return `${r.color} ${start}% ${running}%`;
    }).concat(`var(--divider-color,#888) ${Math.min(100,running)}% 100%`).join(",")})` : undefined;
  const device = (r:typeof visible[number]) => html`<div class="device" style=${styleMap({"--device-color":r.color})}>
      ${options.pick && (group==="device"||r.row) ? html`<button class="device-name" @click=${() => options.pick!(group==="device"?r.id:`${group}:${r.id}`)}>${icon(r.ico)}<span>${r.name}</span></button>` :
        html`<span class="device-name">${icon(r.ico)}<span>${r.name}</span></span>`}
      <div class="device-meta">
         <b>${value(r.row,metric)===null?missing(l):precision(value(r.row,metric),unit,l,decimals)}</b>
        ${precision(unit === "€" ? r.row?.kwh : r.row?.energy,unit === "€" ? "kWh" : "€",l,decimals)}
          ${r.row?.energy!=null&&r.row.status!=="complete"?html`<small> · ${
            r.row.status==="estimated"?tr(l,"Coût estimé","Estimated cost"):tr(l,"Coût partiel","Partial cost")
          }${pricedShare(r.row,l)?` · ${pricedShare(r.row,l)} ${tr(l,"valorisés","priced")}`:""}</small>`:nothing}
          ${r.status&&r.status!=="complete"&&unit!=="€" ? html`<small> · ${labelOf(r.status,l)}</small>` : nothing}
         ${group!=="device"&&!r.row?html`<small>${labelOf(r.status,l)}</small>`:nothing}
         ${actualRank==="change"&&change(r.id)!=null?html`<small> · ${precision(change(r.id),"%",l)}</small>`:nothing}
         ${!options.compact&&r.row?.expected_days?html`<small> · ${r.row.complete_days??0}/${r.row.expected_days}
           ${tr(l,"jours avec coût complet","days with complete cost")}</small>`:nothing}
        ${num(r.share) !== null ? html`<br>${fmt(r.share,"%",l,2)} ${tr(l,"du logement","of home use")}` : nothing}</div>
       ${view === "bars" && max > 0 && value(r.row,metric) !== null ?
        html`<span class="meter" aria-hidden="true"><i style=${styleMap({width:`${value(r.row,metric)!/max*100}%`,background:r.color})}></i></span>` : nothing}
    </div>`;
  const inline=options.compact&&view!=="ring"?4:visible.length;
  if (!visible.length) return html`<p class="quiet" role="status">${tr(l,"Aucun équipement dans cette sélection.","No devices in this selection.")}</p>`;
  return html`
    ${unit==="€"&&rank==="auto"&&actualRank==="energy"?html`<p class="quiet">${
       tr(l,"Coûts non comparables : classement par consommation","Costs not comparable: ranked by consumption")}</p>`:nothing}
    ${view === "ring" ? donut ? html`<div class="donut" style=${styleMap({background:donut})} aria-hidden="true"></div>
      <p class="quiet">${tr(l,"Anneau des parts de consommation attestées (gris : reste).","Verified consumption shares (grey: remaining share).")}</p>` :
      html`<p class="quiet">${tr(l,"Anneau indisponible : parts disjointes non démontrées.","Ring unavailable: disjoint shares not established.")}</p>` : nothing}
    ${!costComparable?html`<small>${tr(l,"Couverture variable · classement indicatif","Coverage varies · indicative ranking")}</small>`:nothing}
    <div class="device-list ${view}">${visible.slice(0,inline).map(device)}
    ${visible.length>inline?html`<details><summary>${tr(l,"Autres équipements","More devices")} (${visible.length-inline})</summary>
       ${visible.slice(inline).map(device)}</details>`:nothing}</div>`;
}

export function sourceList(context: Context, l: string, limit = 100, includeMode = true, link?:HelpLink) {
  const validity: Record<string,string> = {
    persistent: tr(l,"État persistant, pas de rapport récent","Persistent state, no recent report"),
    reported: tr(l,"Rapport récent","Recent report"),
    awaiting_report: tr(l,"Attend un nouveau relevé du capteur depuis le démarrage","Waiting for a new sensor report since startup"),
    expired: tr(l,"État trop ancien ou transition attendue","Expired state or expected transition"),
    unmapped: tr(l,"État non associé","Unmapped state"),
    unknown: tr(l,"État inconnu dans Home Assistant","Unknown state in Home Assistant"),
    unavailable: tr(l,"Indisponible dans Home Assistant","Unavailable in Home Assistant"),
    identity_changed: tr(l,"Identité à vérifier","Check source identity"),
  };
  return html`${context.sources.slice(0,limit).map(s => html`<div class="source-line"><b>${sourceName(s,l)}</b>
    ${chip(labelOf(s.issue??s.status,l),s.status==="available"?"good":"bad")}
     ${s.scope.startsWith("equipment:")?helpAction(tr(l,"Fiche","Details"),
       `${tabPath("equipements")}?asset=${encodeURIComponent(s.scope)}`,link):nothing}
    ${s.period_status ? html`<small>${validity[s.period_status]}</small>` : nothing}
    ${s.last_report != null ? html`<small>${tr(l,"Dernier rapport","Last report")} · ${clock(s.last_report,l,context.zone,true)}</small>` : nothing}</div>`)}
    ${context.sources.length > limit ? html`<p class="quiet">+${context.sources.length-limit}</p>` : nothing}
     ${includeMode?html`<p class="quiet">${context.mode==="enedis"?tr(l,"Enedis · collecte locale en pause","Enedis · local collection paused"):
        context.mode==="hybrid"?tr(l,"Hybride · voir l’état de la passerelle dans Fiabilité","Hybrid · see gateway status in Reliability"):
        tr(l,"Local · Enedis non connecté","Local · Enedis not connected")}</p>`:nothing}`;
}
export function comparisonTable(days: ReliabilityDay[], context: Context, l: string) {
  const name = (epoch: number) => sourceName(context.sources.find(s => s.epoch === epoch),l);
  const entries = days.flatMap(d => Object.entries(d.differences).map(([key, r]) => ({day:d.day,key,...r}))).reverse();
  return entries.length ? html`<div class="table-wrap" tabindex="0"><table>
    <thead><tr>${[tr(l,"Jour","Day"),tr(l,"Référence / comparaison","Reference / comparison"),tr(l,"Écart absolu","Absolute difference"),tr(l,"Écart relatif signé","Relative signed difference"),tr(l,"État","State")].map(s => html`<th scope="col">${s}</th>`)}</tr></thead>
    <tbody>${entries.map(r => html`<tr><td class="nowrap">${labelDate(r.day,l)}</td>
      <td>${name(r.reference_epoch)} · ${fmt(r.reference_kwh,"kWh",l,3)}<br>
      ${/^\d+$/.test(r.key.split("/")[1]) ? name(Number(r.key.split("/")[1])) : labelOf(r.key.split("/")[1],l)} · ${fmt(r.other_kwh,"kWh",l,3)}</td>
      <td>${fmt(r.absolute_kwh,"kWh",l,3)}</td><td>${fmt(r.relative_percent,"%",l,2)}</td>
      <td>${labelOf(r.concordance,l)}${r.persistent ? ` · ${tr(l,"persistante","persistent")}` : ""}</td></tr>`)}</tbody></table></div>` :
    html`<p class="quiet">${tr(l,"Pas de paire de sources suffisamment couverte sur des jours équivalents.","No equally covered source pairs on comparable days.")}</p>`;
}
