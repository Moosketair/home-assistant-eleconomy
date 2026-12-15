import { LitElement, css, html, nothing, svg } from "lit";
import { styleMap } from "lit/directives/style-map.js";
import { repeat } from "lit/directives/repeat.js";
import { chartStamp, clock, coverageLabel, fmt, labelDate, labelOf, metricFor, metricStatus, num, tone, tr } from "./model.ts";
import { subscriptionOnly } from "./finance-ux.ts";
import type { Labels, Metric, Orientation, Row, Sample, Unit } from "./model.ts";

export function labelPlan(n: number, width: number, mode: Labels, orientation: Orientation, chars: number) {
  const horizontal = Math.max(52, chars * 8 + 14);
  const angled = Math.max(45, Math.ceil(horizontal * .8 + 9));
  const tilted = orientation === "tilted" || (orientation === "auto" && n * horizontal > width);
  const cell = tilted ? angled : horizontal;
  const step = Math.max(1, Math.ceil(n * cell / Math.max(1, width)));
  return {tilted, step: mode === "auto" ? step : 1, scroll: mode === "always" ? Math.max(width, n * cell) : width};
}

// Do not label a measured fraction as zero. Keep dense labels short and
// retain the configured precision in the detail and in custom cards.
export function barLabel(v:number|null,unit:Unit,lang:string,precise=false,decimals?:number) {
  if(decimals!=null)return fmt(v,unit,lang,decimals);
  const magnitude=Math.abs(v??0);
  const digits=unit==="€"?2:precise?5:3;
  const threshold=10**-digits;
  if(magnitude>0&&magnitude<threshold)
    return (v!<0?"> −":"< ")+fmt(threshold,unit,lang,digits);
  return fmt(v,unit,lang,precise||magnitude<.1?digits:magnitude<1?2:1);
}

export function powerRuns(samples: Sample[]) {
  const runs: Sample[][] = [];
  for (const p of samples) {
    if (p.break || !runs.length) runs.push([]);
    runs.at(-1)!.push(p);
  }
  return runs;
}

export function powerPick(samples:Sample[], at:number, tolerance:number) {
  const runs=powerRuns(samples);
  const run=runs.find(r=>r[0].at<=at && at<=r.at(-1)!.at);
  const candidates=run ?? runs.filter(r=>r.length===1 && Math.abs(r[0].at-at)<=tolerance).map(r=>r[0]);
  return candidates.reduce<Sample|undefined>((best,p)=>!best||Math.abs(p.at-at)<Math.abs(best.at-at)?p:best,undefined);
}

type Point = [number, number];
export function monotoneSegments(points: Point[]) {
  const widths = points.slice(1).map(([x],i)=> x-points[i][0]);
  const delta = points.slice(1).map(([,y],i) => widths[i] > 0 ? (y-points[i][1])/widths[i] : 0);
  const slopes = points.map((_,i) => {
    const a=delta[i-1] ?? 0,b=delta[i] ?? 0;
    if (a*b<=0) return 0;
    const w=2*widths[i]+widths[i-1], v=widths[i]+2*widths[i-1];
    return Math.sign(a)*Math.min(Math.abs((w+v)/(w/a+v/b)),1.5*Math.min(Math.abs(a),Math.abs(b)));
  });
  return points.slice(1).map(([x,y],i) => {
    const [a,b]=points[i], h=(x-a)/3;
    return [a+h,b+h*slopes[i],x-h,y-h*slopes[i+1],x,y];
  });
}
export function niceMax(value: number) {
  if (!(value > 0)) return 1;
  const scale = 10 ** Math.floor(Math.log10(value));
  return ([1, 2, 2.5, 5, 10].find(v => scale * v >= value) ?? 10) * scale;
}

export class Bars extends LitElement {
  static properties = {rows: {}, lang: {}, unit: {}, fixed: {}, labels: {}, orientation: {}, decimals: {},
    palette: {}, selected: {state: true}, width: {state: true}, metric: {}, reference:{}, drill:{}, legend:{}, stacked:{}};
  reference?:Row[];
  drill?:(label:string)=>void;
  rows: Row[] = [];
  lang = "fr";
  unit: Unit = "€";
  fixed = true;
  legend = true;
  stacked = true;
  labels: Labels = "auto";
  orientation: Orientation = "auto";
  decimals?: number;
  metric?: Metric;
  palette: Record<string, string> = {};
  private selected = -1;
  private width = 300;
  private observer?: ResizeObserver;
  connectedCallback() {
    super.connectedCallback();
    this.observer = new ResizeObserver(entries => { this.width = Math.max(32, entries[0].contentRect.width - 48); });
    this.observer.observe(this);
  }
  disconnectedCallback() { this.observer?.disconnect(); super.disconnectedCallback(); }
  protected willUpdate(changed: Map<PropertyKey, unknown>) {
    if (changed.has("rows") && this.selected >= this.rows.length) this.selected = -1;
  }
  protected render() {
    const t = (fr: string, en: string) => tr(this.lang, fr, en);
    const metric = this.metric ?? metricFor(this.unit, this.fixed);
    const points = this.rows.map(r => num(r[metric]));
    if (!points.some(v => v !== null)) return html`<p class="quiet">${t("Aucune valeur exploitable sur ce graphique.", "No usable values for this chart.")}</p>`;
    const refs=this.rows.map((_,i)=>num(this.reference?.[i]?.[metric]));
    const max = niceMax(Math.max(0, ...points.map(v => v ?? 0),...refs.map(v=>v??0)));
    const minVal = Math.min(0, ...points.map(v => v ?? 0));
    const min = minVal < 0 ? -niceMax(-minVal) : 0;
    const vertical = max - min;
    const zero = -min / vertical * 100;
    const format = (v: number | null, precise = false) => barLabel(v,this.unit,this.lang,precise,this.decimals);
    // Scale ticks are coordinates, not rounded observations or inequalities.
    const tick=(v:number)=>fmt(v,this.unit,this.lang,this.decimals??
      Math.min(20,Math.max(0,2-Math.floor(Math.log10(Math.abs(v)||1)))));
    const status = (r: Row) => metricStatus(r,metric);
    const qualifier=(r:Row)=>subscriptionOnly(r,metric)?t("Abonnement seul","Subscription only"):labelOf(status(r),this.lang);
    const dense=points.length*58>this.width;
    const display = points.map(n => dense?format(n).replace(`\u00a0${this.unit}`,""):format(n));
    const layout = labelPlan(points.length, this.width, this.labels, this.orientation, Math.max(...display.map(v => v.length)));
    const dayStep = Math.max(1, Math.ceil(points.length * 62 / layout.scroll));
    const undivided = metric === "total" ? "undivided_total" : metric;
    const legend = new Set(this.rows.flatMap((r, i) => points[i] === null ? [] :
      this.stacked && r.segments?.[metric]?.length ? r.segments[metric]!.map(s => s.key) : [undivided]));
    const pick = this.rows[this.selected];
    const ref=this.reference?.[this.selected];
    const runs:Point[][]=[];
    refs.forEach((v,i)=>{
      if(v==null)return;
      if(i===0||refs[i-1]==null)runs.push([]);
      runs.at(-1)!.push([(i+.5)*1000/points.length,(max-v)*200/vertical]);
    });
    const color = (key: string) => this.palette[key] ?? tone[key] ?? "var(--econ-accent, #14b8a6)";
    const keys = [...legend];
    return html`
      ${layout.scroll>this.width ? html`<div class="scroll-tools">
        <button type="button" aria-label=${t("Défiler à gauche","Scroll left")} @click=${()=>this.scrollPlot(-1)}>‹</button>
        <small>${t("Défilement horizontal","Scroll horizontally")}</small>
        <button type="button" aria-label=${t("Défiler à droite","Scroll right")} @click=${()=>this.scrollPlot(1)}>›</button>
      </div>`:nothing}
      <div class="chart">
        <div class="axis" aria-hidden="true">${[max, min + vertical/2, min].map(v => html`<span>${tick(v)}</span>`)}</div>
        <div class="scroll" tabindex=${this.labels === "always" && layout.scroll > this.width ? "0" : "-1"}
             aria-label=${t("Graphique, défilement horizontal si nécessaire", "Chart, scroll horizontally if needed")}>
          <div class="plot ${layout.tilted&&this.labels!=="never"?"angled":""}" style=${styleMap({"--count": String(points.length), minWidth: this.labels === "always" ? `${layout.scroll}px` : "0"})}>
            ${repeat(this.rows, (r, i) => `${r.label ?? r.day ?? ""}/${i}`, (r, i) => {
              const v = points[i];
              const label = r.label ?? r.day ?? String(i + 1);
              const val = v ?? 0;
               const seg = this.stacked && r.segments?.[metric]?.length ? r.segments[metric]! : [{key:undivided, ratio:1, value:v}];
               const show = v !== null && this.labels !== "never" && i % layout.step === 0 &&
                 (i===0||this.labels==="always"||points.length-i>layout.step/2);
              const y = Math.max(0, Math.min(100, (Math.max(0, val) - min) / vertical * 100));
               const info = `${chartStamp(label,this.lang)} · ${v === null ? t("Indisponible", "Unavailable") : format(v, true)} · ${qualifier(r)}`;
               return html`<button type="button" class="column ${i === this.selected ? "selected" : ""}" data-label=${label} aria-label=${info}
                  tabindex=${i===Math.max(this.selected,0)?"0":"-1"}
                  aria-pressed=${i === this.selected ? "true" : "false"} @focus=${() => this.selected = i}
                  @pointerenter=${(e: PointerEvent) => {if (e.pointerType === "mouse") this.selected = i;}}
                  @click=${() => this.selected = i} @keydown=${(e: KeyboardEvent) => this.move(e)}>
                 ${v !== null ? html`<span class="stack ${status(r)==="provisional"?"provisional":""}" style=${styleMap({bottom: `${val >= 0 ? zero : zero + val / vertical * 100}%`,
                    height: val === 0 ? "2px" : `${Math.abs(val) / vertical * 100}%`})}>
                  ${seg.map(s => html`<i style=${styleMap({height: `${s.ratio*100}%`, background: color(s.key)})}></i>`)}
                </span>` : html`<span class="missing" style=${styleMap({bottom:`${zero}%`})}>·</span>`}
                ${show ? html`<span class="value ${layout.tilted ? "tilted" : ""}" style=${styleMap({bottom:`${y}%`})}>${display[i]}</span>` : nothing}
                 ${i % dayStep === 0&&(i===0||points.length-i>dayStep/2) ? html`<span class="stamp">${labelDate(label, this.lang)}</span>` : nothing}
              </button>`;
            })}
            ${this.reference?html`<svg class="reference" viewBox="0 0 1000 200" preserveAspectRatio="none" aria-hidden="true">
              ${runs.filter(run=>run.length>1).map(run=>svg`<path d=${`M${run[0]}${monotoneSegments(run).map(s=>"C"+s.join(",")).join("")}`} vector-effect="non-scaling-stroke"/>`)}
            </svg>`:nothing}
          </div>
        </div>
      </div>
       ${this.legend && keys.length ? html`<div class="legend">${this.reference?html`<span>┄ ${refs.some(v=>v!=null)?t("Référence","Reference"):t("Référence indisponible","Reference unavailable")}</span>`:nothing}${keys.map(key => html`<span><i style=${styleMap({background: color(key)})}></i>
        ${key === "energy" ? t("Énergie sans ventilation", "Energy without breakdown")
          : key === "undivided_total" ? t("Total TTC sans ventilation", "Total incl. tax without breakdown")
          : key === "kwh" ? t("Consommation sans ventilation", "Consumption without breakdown") : labelOf(key, this.lang)}</span>`)}</div>` : nothing}
      ${this.rows.some(r=>status(r)==="provisional") ? html`<small class="provisional-key">${t("Barre pointillée : cumul provisoire","Dashed bar: provisional total")}</small>` : nothing}
       <div class="detail" role="status">${pick ? html`<b>${chartStamp(pick.label ?? pick.day ?? "",this.lang)} · ${format(points[this.selected], true)}</b>
         · ${qualifier(pick)}
        ${this.reference?html`<span>${t("Référence","Reference")} ${chartStamp(ref?.label??"",this.lang)}
          ${ref?.last&&ref.last!==ref.label?` – ${chartStamp(ref.last,this.lang)}`:""} : ${format(refs[this.selected],true)}</span>`:nothing}
        ${this.drill&&pick.label&&points[this.selected]!=null?html`<button @click=${()=>this.drill!(pick.label!)}>${t("Explorer","Explore")}</button>`:nothing}
        ${pick.origin || pick.origins?.length ? html` · ${(pick.origins ?? [pick.origin!]).map(o => labelOf(o, this.lang)).join(", ")}` : nothing}
        ${pick.quality || pick.qualities?.length ? html` · ${(pick.qualities ?? [pick.quality!]).map(q => labelOf(q, this.lang)).join(", ")}` : nothing}
         ${pick.day_us ? html`
           ${pick.statistical_coverage_us ? html`<span>${t("Intervalles statistiques","Statistical intervals")} :
             ${fmt(pick.statistical_coverage_us/pick.day_us*100,"%",this.lang,1)} · ${t("non vérifiés","unverified")}</span>` : nothing}
           ${pick.coverage_us != null ? html`<span>${coverageLabel(pick,this.lang)} :
             ${fmt(pick.coverage_us/pick.day_us*100,"%",this.lang,1)}</span>` : nothing}
           ${pick.power_coverage_us && pick.power_coverage_us!==pick.coverage_us ? html`<span>
             ${t("Couverture des relevés de puissance","Power reading coverage")} :
             ${fmt(pick.power_coverage_us/pick.day_us*100,"%",this.lang,1)}</span>` : nothing}
           ${pick.direct_coverage_us != null && pick.direct_coverage_us !== pick.coverage_us ? html`<span>
             ${t("Mesures directes","Direct measurements")} : ${fmt(pick.direct_coverage_us/pick.day_us*100,"%",this.lang,1)}</span>` : nothing}
         ` : nothing}
        ${(pick.segments?.[metric] ?? []).map(s => html`<span>${labelOf(s.key, this.lang)} : ${format(num(s.value), true)}</span>`)}` :
      t("Sélectionnez une barre.", "Select a bar.")}</div>`;
  }
  private scrollPlot(direction: number) {
    const port=this.renderRoot.querySelector(".scroll");
    port?.scrollBy({left:direction*port.clientWidth*.8});
  }
  private move(e: KeyboardEvent) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    const buttons = this.renderRoot.querySelectorAll<HTMLButtonElement>(".column");
    const i = Array.from(buttons).indexOf(e.currentTarget as HTMLButtonElement);
    const target = e.key === "Home" ? 0 : e.key === "End" ? buttons.length - 1 : i + (e.key === "ArrowLeft" ? -1 : 1);
    if (buttons[target]) { e.preventDefault(); buttons[target].focus(); }
  }
  static styles = css`
    .reference{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;fill:none;stroke:var(--reference,#64748b);
      stroke-width:1.5;stroke-dasharray:4 5;stroke-linecap:round;opacity:.68}
    .detail button{min-height:36px;color:inherit;background:transparent;border:1px solid currentColor;border-radius:8px;cursor:pointer}
    :host{display:block;min-width:0;color:var(--primary-text-color);font-variant-numeric:tabular-nums}
    .chart{display:grid;grid-template-columns:minmax(48px,max-content) minmax(0,1fr);margin-top:5px}
    .axis{display:flex;flex-direction:column;justify-content:space-between;padding:35px 4px 27px 0;
      text-align:right;color:var(--secondary-text-color);font-size:.8rem;line-height:1;white-space:nowrap}
    .scroll{overflow-x:auto;padding:40px 3px 30px;scrollbar-width:thin}
    .chart:has(.angled) .axis{padding-top:45px}.scroll:has(.angled){padding-top:50px}
    .scroll-tools{display:flex;gap:7px;align-items:center;justify-content:flex-end}
    .scroll-tools button{cursor:pointer;background:var(--card-background-color);color:inherit;border:1px solid var(--divider-color);border-radius:6px;min-width:30px;min-height:28px}
    .stack.provisional{outline:2px dashed var(--primary-text-color);outline-offset:-2px;opacity:.82}
    .provisional-key{display:block;margin-top:3px}
    .plot{position:relative;display:grid;grid-template-columns:repeat(var(--count),minmax(0,1fr));height:clamp(var(--econ-chart-min,90px),18vw,var(--econ-chart-max,146px));
      border-block:1px solid var(--divider-color,#aaa);background:linear-gradient(transparent calc(50% - .5px),var(--divider-color,#aaa) 50%,transparent calc(50% + .5px))}
    .column{display:block;position:relative;min-width:0;margin:0;padding:0;border:0;cursor:pointer;background:transparent;color:inherit;font:inherit}
    .column.selected,.column:focus-visible{background:color-mix(in srgb,var(--econ-accent,#14b8a6) 13%,transparent)}
    .column:focus-visible,.scroll:focus-visible{outline:2px solid var(--primary-text-color);outline-offset:-2px}
    .stack{position:absolute;inset-inline:11%;border-radius:5px 5px 1px 1px;outline:1px solid color-mix(in srgb,currentColor 22%,transparent);
      outline-offset:-1px;overflow:hidden;display:flex;flex-direction:column-reverse;pointer-events:none}
    .stack i{display:block;flex-shrink:0}.value,.stamp,.missing{position:absolute;left:50%;transform:translateX(-50%);white-space:nowrap;pointer-events:none}
    .value{padding-bottom:4px;font-size:.8rem;font-weight:650;line-height:1.2;z-index:1;
      text-shadow:0 0 3px var(--card-background-color,#fff)}
    .value.tilted{transform:translateX(-46%) rotate(-38deg);transform-origin:left bottom}
    .stamp{color:var(--secondary-text-color);top:calc(100% + 6px);font-size:.79rem;max-width:60px;overflow:hidden;text-overflow:ellipsis}
    .column:first-child :is(.stamp,.value){left:max(50%,28px)}
    .column:last-of-type .value.tilted{left:min(50%,calc(100% - 34px))}
    .missing{color:var(--secondary-text-color)}
    .legend,.detail,.provisional-key{font-size:.87rem;line-height:1.45}
    .legend,.detail{display:flex;flex-wrap:wrap;gap:6px 12px}
    .legend{justify-content:center}.legend i{display:inline-block;width:.7em;height:.7em;border-radius:2px;border:1px solid var(--secondary-text-color);margin-right:4px}
    .detail{display:block;min-height:2em;margin-top:8px;color:var(--secondary-text-color)}.detail span{display:inline-block;margin-left:8px}
    .quiet{color:var(--secondary-text-color);font-size:.88rem}
  `;
}

export class Curve extends LitElement {
  static properties = {samples: {}, lang: {}, zone: {}, minutes: {}, end: {}, selected: {state: true}, picker:{}};
  picker = true;
  samples: Sample[] = [];
  minutes = 60;
  end?: number;
  lang = "fr";
  zone = "UTC";
  private selected?: number|null;
  private get visibleSamples() {
    const right = this.end ?? this.samples.at(-1)?.at ?? 0;
    return this.samples.filter(p=>p.at<=right && p.at>=right-this.minutes*60_000_000);
  }
  private pick(e: PointerEvent) {
    const box = (e.currentTarget as SVGElement).getBoundingClientRect();
    const fraction = Math.max(0, Math.min(1, (e.clientX - box.left) / box.width));
    const visible = this.visibleSamples;
    if (!visible.length) return;
    const right = this.end ?? visible.at(-1)!.at;
    const at = right - (1 - fraction) * this.minutes * 60_000_000;
    // Let isolated observations be selected within a few pixels of their dot.
    const close = this.minutes * 60_000_000 * 4 / Math.max(1,box.width);
    this.selected = powerPick(visible,at,close)?.at ?? null;
  }
  protected render() {
    const samples = this.visibleSamples;
    if (!samples.length) return html`<p class="quiet">${tr(this.lang,"Historique de puissance indisponible.", "Power history unavailable.")}</p>`;
    const right = this.end ?? samples.at(-1)!.at;
    const span = this.minutes * 60_000_000;
    const max = niceMax(Math.max(...samples.map(p => Number(p.watts))));
    const min = 0;
    const x = (p: Sample) => Math.max(0, Math.min(480, 480 * (1 - (right-p.at)/span)));
    const y = (p: Sample) => 70 - 64 * (Number(p.watts)-min)/(max-min);
    const current = this.selected===null ? undefined : samples.find(p => p.at === this.selected) ?? samples.at(-1)!;
    const describe = (p: Sample) => `${clock(p.at, this.lang, this.zone, this.minutes>=180, true)} · ${fmt(p.watts,"W",this.lang,3)}`;
    const axisLabel=(v:number)=>max>=1000?fmt(v/1000,"kW",this.lang,3):fmt(v,"W",this.lang,3);
    return html`<div class="curve">
      <div class="axis" aria-hidden="true">${[max,max/2,min].map(v=>html`<span>${axisLabel(v)}</span>`)}</div>
      <svg viewBox="0 0 480 74" preserveAspectRatio="none" @pointermove=${(e: PointerEvent) => {if (e.pointerType === "mouse") this.pick(e);}}
          @pointerdown=${(e: PointerEvent) => this.pick(e)} aria-hidden="true">
        <path class="grid" d="M0 6h480M0 38h480M0 70h480" vector-effect="non-scaling-stroke"/>
        ${powerRuns(samples).map(run => {
          const points: Point[] = run.map(p=>[x(p),y(p)]);
          const d = `M${points[0].join(",")} `+monotoneSegments(points).map(s=>`C${s.join(",")}`).join(" ");
          return run.length < 2 ? svg`<circle class="point" cx=${x(run[0])} cy=${y(run[0])} r="2.4"/>` :
            svg`<path class="area" d="${d} L${x(run.at(-1)!)},70 L${x(run[0])},70 Z"/>
                <path class="line" d=${d} vector-effect="non-scaling-stroke"/>`;
        })}
        ${current?svg`<line x1=${x(current)} x2=${x(current)} y1="0" y2="73" class="cursor" vector-effect="non-scaling-stroke"/>
        <circle class="point" cx=${x(current)} cy=${y(current)} r="3.5"/>`:nothing}
      </svg></div>
      <div class="time">${[right-span,right-span/2,right].map(at=>html`<span>${clock(at,this.lang,this.zone)}</span>`)}</div>
       ${this.picker?html`<label class="picker">${tr(this.lang,"Relevé", "Sample")}
        <select @change=${(e: Event) => this.selected = Number((e.target as HTMLSelectElement).value)} .value=${current?String(current.at):""}>
          <option value="" disabled .selected=${!current}>${tr(this.lang,"Aucun relevé ici","No reading here")}</option>
          ${repeat(samples, p => p.at, p => html`<option value=${p.at} .selected=${p === current}>${describe(p)}</option>`)}
         </select></label>`:nothing}`;
  }
  static styles = css`
    :host{display:block;min-width:0}.curve{display:grid;grid-template-columns:auto minmax(0,1fr);gap:6px;margin-top:8px}
    .axis,.time{color:var(--secondary-text-color);font-size:.68rem;display:flex;justify-content:space-between}.axis{flex-direction:column;text-align:right}
    svg{width:100%;height:var(--econ-power-height,78px);overflow:visible;touch-action:pan-y}
    .line{fill:none;stroke:var(--econ-power-color,var(--econ-accent,#14b8a6));stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
    .area{fill:var(--econ-power-color,var(--econ-accent,#14b8a6));opacity:.10}
    .point{fill:var(--econ-power-color,var(--econ-accent,#14b8a6))}
    .grid,.cursor{stroke:var(--divider-color,#b0b0b0);stroke-width:1}.cursor{stroke:var(--secondary-text-color);stroke-dasharray:3 2}
    .picker{color:var(--secondary-text-color);font-size:.75rem;display:flex;align-items:center;gap:6px;margin-top:7px}
    select{font:inherit;background:var(--card-background-color);color:var(--primary-text-color);max-width:100%;min-width:0;border:1px solid var(--divider-color);border-radius:6px;padding:4px}
    .quiet{color:var(--secondary-text-color);font-size:.85rem}
  `;
}
