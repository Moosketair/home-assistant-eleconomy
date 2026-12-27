import { css, html, nothing } from "lit";
import { balance, enedisCheck, indicator, metricStyles, paymentProgress } from "./metrics.ts";
import { cycleForecastHelp, expenseText, financeHelp, financeQuality, forecastHelp, helpAction, rowFinanceHelp } from "./finance-ux.ts";
import type { HelpLink } from "./finance-ux.ts";
import { civilDate, clock, labelOf, metricFor, num, powerText, tabPath, tone, tr } from "./model.ts";
import type { Context, Dashboard, Decimal, Live, Metric, Row, Sample, Timeline, Unit } from "./model.ts";
import type { Comparison } from "./analysis-view.ts";
import { chip, common, definitions, graph, missing, precision, recorderEstimate, tariffEvidence } from "./views.ts";
import { indicatorNames } from "./lovelace-config.ts";
import type { CardOptions, Indicator } from "./lovelace-config.ts";

const label = (id: Indicator, l: string) => tr(l,indicatorNames[id][0],indicatorNames[id][1]);
const shown = (cfg: CardOptions, id: Indicator) => cfg.indicators.includes(id);
function datum(title: string, value: unknown, detail?: unknown) {
  return html`<div class="datum"><div class="quiet">${title}</div><div class="reading">${value}</div>${detail??nothing}</div>`;
}
const money = (value: Decimal, l: string, unit = "€", decimals?: number) =>
  num(value) === null ? missing(l) : precision(value,unit,l,decimals);

export function liveView(v: Live, samples: Sample[], c: Context, cfg: CardOptions, l: string, link:HelpLink) {
  const rate = v.tariff;
  return html`<div class=${`items ${cfg.layout}`}>
    ${shown(cfg,"power") ? datum(label("power",l),v.power ? powerText(v.power.value,l) : missing(l)) : nothing}
    ${shown(cfg,"hourly_cost") ? datum(label("hourly_cost",l),money(rate.eur_per_hour,l,"€/h")) : nothing}
    ${shown(cfg,"tariff") ? datum(label("tariff",l),rate.category ? chip(labelOf(rate.category,l),tone[rate.category]) : missing(l)) : nothing}
    ${shown(cfg,"price") ? datum(label("price",l),money(rate.price_eur_per_kwh,l,"€/kWh",8)) : nothing}
    ${shown(cfg,"next_tariff") ? datum(label("next_tariff",l),rate.next_at == null ? missing(l) :
      `${clock(rate.next_at,l,c.zone,true)} · ${labelOf(rate.next_category??undefined,l)}`) : nothing}
    ${shown(cfg,"availability") ? datum(label("availability",l),v.power ?
      `${tr(l,"Puissance disponible","Power available")} · ${clock(v.power.observed_at,l,c.zone)}` :
      tr(l,"Aucune puissance active fraîche","No fresh active power reading")) : nothing}
  </div>
  ${(shown(cfg,"tariff") || shown(cfg,"price") || shown(cfg,"hourly_cost")) &&
    (rate.category_conflict || shown(cfg,"availability") || !rate.category || rate.price_eur_per_kwh==null)
     ? tariffEvidence(rate,l,link) : nothing}
  ${shown(cfg,"power_chart") ? html`<eleconomy-curve .samples=${samples} .minutes=${cfg.minutes}
    .lang=${l} .zone=${c.zone} .end=${rate.as_of} .picker=${false}></eleconomy-curve>` : nothing}`;
}

function quality(row: Row, metric: Metric, l: string) {
  const text=financeQuality(row,metric,l);
  return text?html`<p class="quiet qualification">${text}</p>`:nothing;
}

function tariffBreakdown(row: Row, l: string, cost: boolean, quantity: boolean) {
  const keys = new Set([...(quantity?Object.keys(row.categories_kwh??{}):[]),
    ...(cost?Object.keys(row.category_cost??{}):[])]);
  return keys.size ? html`<details><summary>${tr(l,"Ventilation tarifaire connue","Known tariff breakdown")}</summary>
    ${definitions([...keys].map(cat=>[labelOf(cat,l),
      [quantity?precision(row.categories_kwh?.[cat],"kWh",l):null,
        cost?precision(row.category_cost?.[cat],"€",l):null].filter(x=>x!==null).join(" · ")]))}</details>` :
    html`<small>${tr(l,"Ventilation indisponible","Breakdown unavailable")}</small>`;
}

export function historyView(v: Timeline, cmp: Comparison | undefined, cfg: CardOptions, l: string, fixed: boolean,
                            options?: {legend?:boolean; stacked?:boolean; quality?:boolean; link?:HelpLink}) {
  const unit = cfg.unit;
  const key = metricFor(unit,fixed);
  return html`${options?.quality!==false ? html`${quality(v.summary,key,l)}${rowFinanceHelp(v.summary,key,l,undefined,undefined,true,options?.link)}` : nothing}
    ${graph(v,l,unit,fixed,"auto","auto",undefined,undefined,{
      reference:cmp?.points, legend: options?.legend, stacked: options?.stacked,
    })}`;
}

export function periodView(title: string | undefined, row: Row, c: Context, cfg: CardOptions, l: string, fixed: boolean,
                            timeline?: Timeline, cmp?: Comparison, share?: Decimal, link?:HelpLink) {
  const cost = shown(cfg,"spending"), consumption = shown(cfg,"consumption");
  const unit: Unit = cost ? "€" : "kWh", key = metricFor(unit,fixed);
  const graphCfg = fixed && (cost || consumption) ? {...cfg,unit} : cfg;
  const checked = Boolean(title && cfg.show_title && row.enedis && shown(cfg,"enedis"));
  const estimate = row.enedis && cost && row[key]!=null && !row.estimated && row.status!=="estimated"
    ? html`<p class="quiet">${tr(l,"Montant estimé d’après la consommation Enedis","Estimated cost from Enedis consumption")}</p>` : nothing;
  return html`<section class="period-block">
    ${title ? html`<h3>${title}${checked?enedisCheck(l):nothing}</h3>` : nothing}
    ${cost || consumption ? html`<div class="money"><strong class="amount">${row[key]==null?missing(l):expenseText(row,key,unit,l)}</strong>
      ${shown(cfg,"comparison")?indicator(cmp,unit,c,l):nothing}</div>${quality(row,key,l)}${estimate}
       ${rowFinanceHelp(row,key,l,c,undefined,true,link)}` : nothing}
    ${cost && consumption?html`<b class="secondary-value">${money(row.kwh,l,"kWh")}</b>${quality(row,"kwh",l)}`:nothing}
    ${cost && !fixed?html`<small>${tr(l,"Coût énergétique hors abonnement","Energy cost excluding subscription")}</small>`:nothing}
    ${shown(cfg,"comparison") && !cost && !consumption ? html`<div class="money">
      <small>${tr(l,"Évolution","Change")}</small>${cmp ? indicator(cmp,cfg.unit,c,l) : nothing}
      ${!cmp || (cfg.unit==="kWh" ? cmp.kwh?.percent : cmp.eur?.percent)==null ?
        html`<small>${missing(l)}</small>` : nothing}</div>` : nothing}
    ${shown(cfg,"comparison") && cost && cmp?.eur_status==="partial" && cmp.eur?.difference!=null ?
      html`<p class="quiet">${tr(l,"Écart partiel","Partial change")} · ${precision(cmp.eur.difference,"€",l)}</p>` : nothing}
     ${shown(cfg,"chart") && timeline ? historyView(timeline,undefined,graphCfg,l,fixed,{quality:!cost&&!consumption,link}) : nothing}
    ${shown(cfg,"chart") && !timeline ? html`<p class="quiet">${tr(l,"Graphique indisponible","Chart unavailable")}</p>` : nothing}
    ${recorderEstimate(timeline?.statistical_reference,l,consumption,cost)}
    ${shown(cfg,"breakdown") ? tariffBreakdown(row,l,cost||!consumption,consumption||!cost) : nothing}
    ${shown(cfg,"share") ? datum(label("share",l),num(share)===null?missing(l):precision(share,"%",l,1)) : nothing}
    ${shown(cfg,"reliability") ? html`<p class="quiet">${tr(l,"Provenance","Origin")} · ${
      [...new Set([...(row.origins??[]),...(row.origin?[row.origin]:[])])].map(o=>labelOf(o,l)).join(" · ") || missing(l)}</p>` : nothing}
  </section>`;
}

export function budgetView(d: Dashboard, cfg: CardOptions, l: string, link:HelpLink) {
  const b = d.settlement;
  const estimate = tr(l,"Estimation","Estimate");
  const recommendationHelp=d.annual.recommended!=null?nothing:
     d.annual.recommendation_blocked==="next_cycle"?
       html`<small>${tr(l,"Conseil indisponible pour le prochain cycle","No recommendation available for the next cycle")}</small>`:
     d.annual.total==null&&d.year?forecastHelp(d.year,l,"year",link):
    d.annual.count==null?html`<small>${tr(l,"Nombre de versements à préciser","Number of instalments not set")}
       · ${helpAction(tr(l,"Vérifier l’échéancier","Check the payment schedule"),tabPath("configuration")+"?task=payments",link)}</small>`:
     html`<small>${helpAction(tr(l,"Voir les éléments connus","View known information"),tabPath("contrat"),link)}</small>`;
  return html`<div class=${`items ${cfg.layout}`}>
     ${shown(cfg,"settlement") ? datum(label("settlement",l),balance(b.settlement,l),financeHelp(d,l,link)) : nothing}
    ${shown(cfg,"cycle_cost") ? datum(label("cycle_cost",l),money(d.billing?.total,l),
       d.billing?.total==null?cycleForecastHelp(d,l,link):html`<small>${estimate}</small>`) : nothing}
    ${shown(cfg,"current_payment") ? datum(label("current_payment",l),money(d.annual.current,l)) : nothing}
    ${shown(cfg,"recommended_payment") ? datum(label("recommended_payment",l),money(d.annual.recommended,l),
      d.annual.recommended==null?recommendationHelp:
        html`<small>${estimate} · ${tr(l,"Aucun changement de paiement","No payment changes")}</small>`) : nothing}
    ${shown(cfg,"next_payment") ? datum(label("next_payment",l),b.next_payment ?
      `${civilDate(b.next_payment,l)} · ${money(d.next_amount,l)}` : missing(l),
      html`<small>${tr(l,"Selon l’échéancier · aucun débit confirmé","From the payment schedule · no confirmed debit")}</small>`) : nothing}
    ${shown(cfg,"remaining") ? datum(label("remaining",l),money(d.remaining,l),
       d.remaining!=null?html`<small>${estimate}${d.billing?.observed?.status==="partial" ? ` · ${tr(l,"Dépenses observées partielles","Partial observed spending")}`:""}</small>`:
        d.billing?.total==null?(shown(cfg,"cycle_cost")?nothing:cycleForecastHelp(d,l,link)):
        rowFinanceHelp(d.billing.observed??d.billing.actual,"total",l,undefined,`${tabPath("historique")}?period=billing`,true,link)) : nothing}
    ${shown(cfg,"payment_progress") ? html`<div class="datum">${paymentProgress(b,l) || missing(l)}</div>` : nothing}
  </div>`;
}

export const lovelaceStyles = [common,metricStyles,css`
  :host{display:block;height:100%;min-height:0;min-width:0;max-width:100%;
    --positive:color-mix(in srgb,#10b981 62%,var(--primary-text-color));
    --negative:color-mix(in srgb,#fb4767 62%,var(--primary-text-color));
    --reference:color-mix(in srgb,#829ab7 73%,var(--primary-text-color))}
  ha-card{height:100%;padding:clamp(7px,2.4%,16px);min-width:0;min-height:0;max-width:100%;overflow:auto;
    container-type:inline-size;overflow-wrap:anywhere;position:relative;scrollbar-width:thin}
  header,h3{display:flex;align-items:center;gap:6px;min-width:0;flex-wrap:wrap}
  header h2{margin:0;font-size:1.04rem;min-width:0}header{margin-bottom:6px}
  .items,.periods{display:grid;grid-template-columns:minmax(0,1fr);gap:8px;align-items:start}
  .items.horizontal,.periods.horizontal{grid-template-columns:repeat(auto-fit,minmax(min(100%,145px),1fr))}
  .items.horizontal{grid-template-columns:repeat(auto-fit,minmax(min(100%,104px),1fr))}
  .period-block{position:relative;min-width:0}
  .periods>.period-block:not(:last-child){border-block-end:1px solid var(--divider-color);padding-block:5px}
  .period-block h3,.datum .quiet{font-size:.87rem}
  .money{flex-wrap:wrap;margin:3px 0;gap:5px 8px}
  .amount{font-size:clamp(1.05rem,7cqi,1.9rem);min-width:0}.reading{font-size:1.04em;font-weight:650;font-variant-numeric:tabular-nums}
  .datum small,.secondary-value{display:block}.qualification{font-size:.86em}.tip{max-width:unset}
  progress{width:100%;accent-color:var(--primary-color)}.foot{margin-top:7px;display:flex;gap:6px;flex-wrap:wrap}
  .foot a{font-size:.82rem;padding:4px 7px;min-height:28px}.foot details{margin:0}
  eleconomy-bars{--econ-chart-min:clamp(40px,14cqi,96px);--econ-chart-max:clamp(58px,27cqi,245px)}
  eleconomy-curve{--econ-power-height:clamp(48px,24cqi,180px)}
  @container(max-width:175px){.amount{font-size:1.03rem}.foot a{padding:3px}.quiet{line-height:1.35}}
  @container(max-width:115px){
    .single-live header{margin-block-end:2px}.single-live h2{font-size:.87rem}
    .single-live header+.items .datum>.quiet{
      position:absolute;inline-size:1px;block-size:1px;overflow:hidden;clip-path:inset(50%)}
  }
`];
