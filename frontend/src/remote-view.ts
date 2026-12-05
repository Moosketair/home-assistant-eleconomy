import {LitElement, css, html, nothing, svg} from "lit";
import {clock, fmt, labelOf, num, tone, tr} from "./model.ts";
import type {Curve} from "./model.ts";
import {definitions, precision} from "./views.ts";
import {niceMax} from "./charts.ts";

type Interval = Curve["intervals"][number];
const categoryColor = (p:Interval) => p.category ? tone[p.category] ?? "currentColor" : "currentColor";
const intervalTime = (p:Interval,l:string,z:string) => `${clock(p.start,l,z,false,true)} → ${clock(p.end,l,z,false,true)}`;

export class LoadCurve extends LitElement {
  static properties = {data:{},lang:{},zone:{},selected:{state:true}};
  data?: Curve;
  lang="fr";
  zone="UTC";
  private selected?: number;
  protected willUpdate(changed:Map<PropertyKey,unknown>) {
    const previous=changed.get("data") as Curve|undefined;
    if (changed.has("data") && previous?.start!==this.data?.start) this.selected=undefined;
  }
  private pick(e:PointerEvent,curve:Curve) {
    const box=(e.currentTarget as SVGElement).getBoundingClientRect();
    const at=curve.start+(e.clientX-box.left)/box.width*(curve.end-curve.start);
    this.selected=curve.intervals.find(p=>p.start<=at&&at<p.end)?.start ?? -1;
  }
  protected render() {
    const curve=this.data, l=this.lang, z=this.zone, t=(fr:string,en:string)=>tr(l,fr,en);
    if (!curve?.intervals.length) return html`<p>${t("Aucun intervalle disponible.","No intervals available.")}</p>`;
    const span=curve.end-curve.start, x=(at:number)=>(at-curve.start)/span*640;
    const max=niceMax(Math.max(...curve.intervals.map(p=>num(p.kwh)??0)));
    const tickPrecision=Math.max(2,2-Math.floor(Math.log10(max)));
    const pick=curve.intervals.find(p=>p.start===this.selected);
    const categories=[...new Set(curve.intervals.map(p=>p.category))];
    const watts=num(pick?.watts);
    const price=precision(pick?.price,"€/kWh",l,5);
    const unknown=t("Tarif non établi","Unverified tariff");
    const time=(at:number)=>clock(at,l,z);
    return html`
      <div class="chart">
        <div class="axis" aria-hidden="true">${[max,max/2,0].map(v=>html`<span>${fmt(v,"kWh",l,tickPrecision)}</span>`)}</div>
        <div class="plot">
          <svg viewBox="0 0 640 120" preserveAspectRatio="none" aria-hidden="true"
            @pointermove=${(e:PointerEvent)=>{if(e.pointerType==="mouse")this.pick(e,curve);}}
            @pointerdown=${(e:PointerEvent)=>this.pick(e,curve)}>
            <path class="grid" d="M0 1h640M0 60h640M0 119h640" vector-effect="non-scaling-stroke"/>
            ${curve.intervals.map(p=>{
              const height=Math.max(1.5,(num(p.kwh)??0)/max*118), width=x(p.end)-x(p.start), inset=Math.min(1.5,width*.11);
              return svg`<rect class=${p.category?"proven":"unknown"} x=${x(p.start)+inset} width=${width-2*inset}
                y=${119-height} height=${height} rx=${Math.min(3,width/4)} fill=${categoryColor(p)} opacity=${p.category?1:.42}
                stroke=${p===pick?"var(--primary-text-color)":"var(--divider-color)"} vector-effect="non-scaling-stroke"/>`;
            })}
          </svg>
          <div class="ticks" aria-hidden="true">${[curve.start,...[6,12,18].map(h=>curve.start+h*3_600_000_000),curve.end]
            .filter(at=>at<=curve.end).map(at=>html`<span style="left:${x(at)/6.4}%">${time(at)}</span>`)}</div>
        </div>
      </div>
      <div class="legend">${categories.map(key=>html`<span><i style="background:${key?tone[key]??"currentColor":"currentColor"}"
        class=${key?"":"unknown"}></i>${key?labelOf(key,l):unknown}</span>`)}</div>
      <label>${t("Intervalle","Interval")}
        <select .value=${pick?String(pick.start):""} @change=${(e:Event)=>{this.selected=Number((e.target as HTMLSelectElement).value);}}>
          <option value="" disabled .selected=${!pick}>${t("Choisir un intervalle","Choose an interval")}</option>
          ${curve.intervals.map(p=>html`<option value=${p.start} .selected=${p===pick}>${intervalTime(p,l,z)}</option>`)}
        </select>
      </label>
      <div class="detail" role="status">${pick?html`<b>${intervalTime(pick,l,z)} · ${precision(pick.kwh,"kWh",l,5)}</b>
        ${watts!==null?html` · ${watts>=1000?fmt(watts/1000,"kW",l,3):fmt(watts,"W",l,2)} ${t("en moyenne","average")}`:nothing}
        · ${pick.category?labelOf(pick.category,l):unknown}
        ${pick.price!=null?html` · ${price} · ${precision(pick.energy,"€",l)}`:nothing}
        · ${labelOf(curve.origin,l)} · ${labelOf(pick.quality,l)}`:
        this.selected===-1?t("Aucune mesure à cette heure.","No reading at this time."):
          t("Survoler, toucher ou choisir une barre.","Hover, touch or choose a bar.")}</div>`;
  }
  static styles=css`
    :host{display:block;min-width:0;color:var(--primary-text-color);font-variant-numeric:tabular-nums}
    .chart{display:grid;grid-template-columns:auto minmax(0,1fr);gap:7px}.axis,.ticks{color:var(--secondary-text-color);font-size:.68rem}
    .axis{height:var(--econ-load-height,124px);display:flex;flex-direction:column;justify-content:space-between;text-align:end}
    .plot{min-width:0}.ticks{position:relative;height:1.55em;white-space:nowrap}
    .ticks span{position:absolute;transform:translateX(-50%)}.ticks span:first-child{transform:none}
    .ticks span:last-child{transform:translateX(-100%)}
    svg{display:block;width:100%;height:var(--econ-load-height,124px);touch-action:pan-y;pointer-events:all}
    .grid{stroke:var(--divider-color);fill:none}
    .unknown{stroke-dasharray:2 2}.legend{display:flex;flex-wrap:wrap;gap:4px 12px;margin:6px 0}
    .legend i{display:inline-block;width:.7em;height:.7em;margin-inline-end:4px;border-radius:3px;border:1px solid var(--secondary-text-color)}
    .legend i.unknown{opacity:.42;border-style:dashed}.legend,.detail,label{font-size:.8rem}
    label{display:flex;align-items:center;gap:6px;flex-wrap:wrap}select{font:inherit;background:var(--card-background-color);
      color:inherit;border:1px solid var(--divider-color);border-radius:6px;padding:4px;max-width:100%;min-width:0}
    .detail{min-height:1.6em;margin-top:4px;color:var(--secondary-text-color)}
    @media(max-width:500px){.ticks span:nth-child(even){display:none}}
  `;
}

export function curveView(curve:Curve|null|undefined,l:string,zone:string,expected=false) {
  if (!curve) return expected?html`<p class="quiet">${tr(l,"Aucune courbe Enedis disponible pour ce jour.",
    "No Enedis load curve available for this day.")}</p>`:nothing;
  const t=(fr:string,en:string)=>tr(l,fr,en);
  const elapsed=curve.end-curve.start;
  const min=curve.resolution_min/60e6, max=curve.resolution_max/60e6;
  const resolution=(min:number,max:number)=>min===max?fmt(min,"min",l,2):
    `${fmt(min,"",l,2).trim()}–${fmt(max,"min",l,2)}`;
  const minutes=curve.compacted?curve.intervals.map(p=>(p.end-p.start)/60e6):[];
  const headline=t("Courbe de charge historique","Historical load curve");
  return html`<section class="remote-curve" data-start=${curve.start} aria-label=${headline}>
    <h3>${headline}</h3>
    ${definitions([
      [t("Provenance","Source"),labelOf(curve.origin,l)],
      [t("Couverture","Coverage"),`${fmt(curve.coverage/elapsed*100,"%",l,1)} · ${labelOf(curve.complete?"complete":"partial",l)}`],
      [t("Énergie des intervalles","Interval energy"),precision(curve.value,"kWh",l)],
       [t("Résolution native","Native resolution"),resolution(min,max)],
       ...(minutes.length?[[t("Résolution affichée","Displayed resolution"),resolution(Math.min(...minutes),Math.max(...minutes))]] as [string,string][]:[]),
      [t("Qualité","Quality"),labelOf(curve.curve_quality,l)],
    ])}
    ${curve.difference_kwh != null && num(curve.difference_kwh)!==0?html`<p class="callout" role="status">
      ${t("Écart : journalier Enedis moins courbe","Difference: Enedis daily total minus load curve")} :
      ${precision(curve.difference_kwh,"kWh",l)}.
      ${t("Le journalier est retenu ; la courbe ne ventile pas ce total.","The daily total is used; this curve does not allocate it.")}</p>`:nothing}
    ${!curve.detail_retained?html`<p class="quiet">${t("Détail purgé ; aucun intervalle recréé.","Detail expired; no intervals recreated.")}</p>`:html`
      ${curve.compacted?html`<p class="quiet">${t("Seuls les agrégats démontrés sont affichés après expiration du détail fin.",
        "Only proven aggregates are shown after fine detail expires.")}</p>`:nothing}
      <p class="quiet">${t("Énergie par intervalle, pas une puissance instantanée. Une zone vide est inconnue.",
        "Energy per interval, not live power. A blank region is unknown.")}</p>
       <eleconomy-load-curve .data=${curve} .lang=${l} .zone=${zone}></eleconomy-load-curve>
      <details><summary>${t("Intervalles, tarifs et coûts","Intervals, tariffs and costs")}</summary>
        <p class="quiet">${curve.used_for_tariff?t("Preuve retenue pour le jour, lorsque le prix et la catégorie sont connus.",
          "Evidence used for the day where the price and category are known."):
          t("Coût des intervalles observés, distinct du total retenu.","Observed interval costs, separate from the selected total.")}</p>
         <ul>${curve.intervals.map(p=>html`<li>${intervalTime(p,l,zone)} ·
          ${precision(p.kwh,"kWh",l)} · ${labelOf(p.category??"unavailable",l)} ·
          ${precision(p.energy,"€",l)} · ${labelOf(p.quality,l)}</li>`)}</ul>
      </details>`}
  </section>`;
}
