import { LitElement, css, html, nothing } from "lit";
import { repeat } from "lit/directives/repeat.js";
import { styleMap } from "lit/directives/style-map.js";
import { Reads, Polls, invalidates, ui } from "./client.ts";
import { addDays, civilLabel, clock, closedRange, labelOf, langOf, metricFor, observedRange, rangeFor, resolutionFor, safeColor, tabPath, tabs, tone, tr } from "./model.ts";
import type { Context, Dashboard, Equipment, Hass, Live, Range, ReliabilityDay, Row, Sample, Timeline } from "./model.ts";
import { minuteOptions } from "./preferences.ts";
import { financeHelp, noHelpLink } from "./finance-ux.ts";
import { cardBlocks, cardStyles, configOf, models, paletteKeys, presets } from "./card-config.ts";
import type { CardBlock, CardConfig, Model } from "./card-config.ts";
import { analysisStyles, backgroundView, comparisonView } from "./analysis-view.ts";
import type { Background, Comparison } from "./analysis-view.ts";
import { budget, common, comparisonTable, devices, financeRow, forecast, graph, icon, link,
  observedBill, power, precision, sourceList, splitBill, tabsText, tariff, tile, wait } from "./views.ts";

const modelNames: Record<Model,[string,string]> = {
  consumption:["Consommation","Consumption"],budget:["Dépenses et budget","Costs and budget"],tariff:["Tarif actuel","Current tariff"],
  devices:["Équipements","Devices"],history:["Historique","History"],reliability:["Fiabilité","Reliability"],
};
const blockNames:Record<CardBlock,[string,string,string]> = {
  power:["Puissance","Power","mdi:flash-outline"],today:["Aujourd’hui","Today","mdi:calendar-today"],month:["Dépenses du mois","Month-to-date costs","mdi:calendar-month"],
  budget:["Budget","Budget","mdi:wallet-outline"],forecast:["Prévision de fin de mois","Month-end forecast","mdi:chart-line"],
  settlement:["Régularisation estimée","Estimated balance","mdi:scale-balance"],tariff:["Tarif actuel","Current tariff","mdi:cash-multiple"],
  devices:["Équipements","Devices","mdi:layers-triple-outline"],history:["Historique","History","mdi:chart-bar"],
  sources:["Sources","Sources","mdi:database-outline"],comparison:["Comparaison","Comparison","mdi:shield-check-outline"],
  historical_delta:["Évolution historique","Historical change","mdi:compare-horizontal"],
  background:["Consommation de fond","Background consumption","mdi:power-plug-outline"],
};
function deviceRange(today: string, cfg: CardConfig): Range {
  const period=cfg.period==="year"?"month":cfg.period;
  return cfg.graph && cfg.device_view==="ring" ? closedRange(today,period,-cfg.period_offset)
    : observedRange(rangeFor(today,period,-cfg.period_offset),today);
}
const themeAccent="var(--accent-color,var(--primary-color,#14b8a6))";
const appliedPalette=(cfg:CardConfig)=>({...cfg.palette,...Object.fromEntries(cfg.palette_theme.map(key=>[key,themeAccent]))});

export class Card extends LitElement {
  static properties = {hass:{},preview:{type:Boolean}, config:{state:true}};
  hass?: Hass;
  preview = false;
  private config?: CardConfig;
  private reads = new Reads(() => this.requestUpdate());
  private poll = new Polls();
  private viewport = false;
  private observer?: IntersectionObserver;
  private hadPanel = false;
  private get l(){return langOf(this.hass);}
  static getStubConfig() { return {preset:"consumption"}; }
  static getConfigElement() { return document.createElement("eleconomy-card-editor"); }
  setConfig(config:Record<string,unknown>) {
    if (!config || typeof config !== "object") throw new Error("Invalid Eleconomy card configuration");
    const next = configOf(config);
    if (JSON.stringify(this.config) === JSON.stringify(next)) return;
    this.reads.retain(["context"]);
    this.config = next;
    if (this.isConnected) { this.start(); void this.fetchAll(); }
  }
  getGridOptions() { return {columns:6,min_columns:3,rows:"auto"}; }
  getCardSize() {
    const cfg = this.config;
    return Math.max(2, (cfg?.blocks.length ?? 2) * 2 + (cfg?.graph && cfg.blocks.includes("history") ? 3 : 0));
  }
  connectedCallback() {
    super.connectedCallback();
    this.viewport = false;
    this.observer = new IntersectionObserver(([entry]) => {
      this.viewport = entry.isIntersecting;
      if (this.viewport) void this.fetchAll(true);
      else this.reads.retain(["context"]);
    });
    this.observer.observe(this);
    this.reads.update(this.hass);
    this.start();
    void this.fetchAll();
  }
  disconnectedCallback() {
    this.poll.stop();
    this.observer?.disconnect();
    this.reads.update();
    super.disconnectedCallback();
  }
  protected willUpdate(changed: Map<PropertyKey,unknown>) {
    if (!changed.has("hass")) return;
    const panel = Boolean(this.hass?.panels?.eleconomy);
    if (this.hadPanel && !panel) this.reads.clear();
    const panelChanged = panel !== this.hadPanel;
    this.hadPanel = panel;
    if (this.isConnected) this.poll.sync(this.hass);
    if (this.reads.update(this.hass) || panelChanged) void this.fetchAll();
  }
  protected updated() {
    // Lovelace can attach the card and publish its first context while its
    // live lane is still empty. Start that lane once the card can render it.
    if (!this.reads.has("live") && this.reads.read<Context>("context").state==="ready")
      void this.fetchLive();
  }
  private start() {
    const n=this.config?.refresh??30;
    this.poll.start(n || 45,Math.max(n*4,120),() => void this.fetchLive(true),() => void this.fetchAll(true), change=>{
      const current=this.reads.read<Context>("context").data;
      if (invalidates(change) && (!current || current.entry_id===change.entry_id)) {
        this.reads.invalidate([],false);
        if(!document.hidden) void this.fetchAll();
        return;
      }
      if (current?.entry_id !== change.entry_id || change.kind==="import") return;
      if(change.kind==="days"){
        const changed=this.reads.invalidateDays(change.days!,current.today);
        if (changed && this.usable()&&!document.hidden) void this.fetchAll(false,false);
        return;
      }
      if(!this.usable()) return;
      if (change.kind==="live") void this.fetchLive(true,false);
    },()=>this.requestUpdate());
    this.poll.sync(this.hass);
  }
  private usable() {
    return this.isConnected && this.viewport && this.hass?.user?.is_admin && this.hass.connected !== false &&
      (!this.hass.panels || Boolean(this.hass.panels.eleconomy));
  }
  private async fetchLive(refresh = false, curve = true) {
    const cfg=this.config;
    if (!this.usable() || !cfg || !cfg.blocks.some(b=>b==="power"||b==="tariff")) return;
    const ctx=this.reads.read<Context>("context").data;
    if (!ctx) return;
    const props={entry_id:ctx.entry_id};
    void this.reads.load("live",ui("instant",props),refresh);
    if (curve&&cfg.blocks.includes("power")&&cfg.graph&&ctx.recorder_ok)
      void this.reads.load("power",ui("power",{...props,minutes:cfg.summary_period}),refresh);
  }
  private async fetchAll(refresh = false, live = true) {
    const cfg=this.config;
    if (!this.usable() || !cfg) return;
    const ctx=(await this.reads.load<Context>("context",ui("context"),refresh))??this.reads.read<Context>("context").data;
    if (!ctx || this.reads.read("context").staleSince!==undefined || !this.usable() || cfg !== this.config) return;
    const entry_id=ctx.entry_id,today=ctx.today;
    if (cfg.blocks.includes("today"))
      void this.reads.load("today",ui("home_observed",{entry_id,periods:["today"], compare:false}),refresh);
    if (cfg.blocks.some(b=>["month","budget","forecast","settlement"].includes(b)))
      void this.reads.load("dashboard",ui("dashboard",{entry_id}),refresh);
    if (cfg.blocks.includes("history")) {
      const span=observedRange(rangeFor(today,cfg.period,-cfg.period_offset),today);
      void this.reads.load("history",ui("timeline",{entry_id,...span,resolution:resolutionFor(cfg.period,span)}),refresh);
    }
    if (cfg.blocks.includes("historical_delta")) {
      const span=observedRange(rangeFor(today,cfg.period,-cfg.period_offset),today);
      void this.reads.load("historical_delta",ui("comparison",{entry_id,...span,lag:cfg.period}),refresh);
    }
    if (cfg.blocks.includes("background"))
      void this.reads.load("background",ui("background",{entry_id}),refresh);
    if (cfg.blocks.includes("devices")) {
      void this.reads.load("equipment",ui("equipment",{entry_id,...deviceRange(today,cfg)}),refresh);
    }
    if (cfg.blocks.includes("comparison"))
      void this.reads.load("reliable",ui("reliability",{entry_id,start:addDays(today,-6),end:addDays(today,1)}),refresh);
    if (live||!this.reads.has("live")) void this.fetchLive(refresh);
  }
  private show(key:CardBlock,ctx:Context,c:CardConfig) {
    const l=this.l;
    const [fr,en,ico]=blockNames[key];
    const help=this.preview||c.action==="none"?noHelpLink:undefined;
    const readings=`${tabPath("historique")}?period=${c.period}${c.period_offset?`&offset=${c.period_offset}`:""}`;
    const money=(data:Dashboard)=>{
      if(key==="month")return observedBill(data.observed.month,l,ctx.zone,true,c.decimals,help);
      if(key==="budget")return budget(data,l,c.decimals,c.indicators,ctx.zone,help);
      if(key==="forecast")return forecast(data.month,l,c.decimals,undefined,help);
      if(data.settlement.settlement==null)return financeHelp(data,l,help);
      return html`<div class="amount">${precision(data.settlement.settlement,"€",l,c.decimals)}</div>
        <p class="quiet">${labelOf(data.settlement.status,l)} · ${tr(l,"À mensualité inchangée","With unchanged payments")}</p>`;
    };
    const body=key==="power"?wait(this.reads.read<Live>("live"),l,x=>{
      const sampleRead=this.reads.read<{samples:Sample[]}>("power");
      const samples=sampleRead.data?.samples??[];
      return html`${power(x,samples,l,ctx.zone,c.summary_period,c.graph,c.show_power_picker)}
        ${c.style==="technical"&&c.graph&&sampleRead.state==="ready"?html`<p class="technical-note">Recorder ·
          ${samples.length} ${tr(l,"points tracés","points plotted")} · ${c.summary_period} min
          ${samples.length>1?html` · ${samples.slice(1).filter(s=>s.break).length} ${tr(l,"coupures","gaps")}`:nothing}</p>`:nothing}`;}):
       key==="tariff"?wait(this.reads.read<Live>("live"),l,x=>html`${tariff(x,l,ctx.zone,c.decimals??(c.style==="legacy"?5:undefined),c.indicators,help)}
        ${c.style==="technical"?html`<p class="technical-note">${tr(l,"Vue à","Viewed at")} ${clock(x.tariff.as_of,l,ctx.zone,true)} · ${x.tariff.tariff_zone}</p>`:nothing}`):
      key==="devices"?wait(this.reads.read<Equipment>("equipment"),l,x=>{
        const span=deviceRange(ctx.today,c);
         return html`${c.show_secondary?html`<p class="quiet">${civilLabel(span,l)}</p>`:nothing}
        ${devices(x,ctx,this.hass,l,{unit:c.unit,
           view:c.graph?c.device_view:"list",decimals:c.decimals,filter:c.devices,palette:appliedPalette(c),compact:true})}`;}):
      key==="history"?wait(this.reads.read<Timeline>("history"),l,x=>html`
          ${c.graph?graph(x,l,c.unit,true,c.labels,c.orientation,c.decimals,appliedPalette(c)):nothing}
           ${splitBill(x.summary,l,c.decimals,true,ctx.zone,c.unit,readings,help)}
          ${c.style==="technical"?html`<p class="technical-note">${x.bars.length} ${tr(l,"points affichés","displayed points")}
            · ${x.summary.origins?.map(o=>labelOf(o,l)).join(" / ")||tr(l,"Source non déterminée","Source not established")}
            ${x.summary.expected_days?html` · ${x.summary.complete_days??0}/${x.summary.expected_days} ${tr(l,"jours de coût complet","days with complete cost")}`:nothing}
            </p>`:nothing}`):
       key==="sources"?sourceList(ctx,l,6,true,help):
      key==="comparison"?wait(this.reads.read<{days:ReliabilityDay[]}>("reliable"),l,x=>comparisonTable(x.days,ctx,l)):
      key==="historical_delta"?wait(this.reads.read<Comparison>("historical_delta"),l,x=>comparisonView(x,l,ctx.zone,c.indicators)):
      key==="background"?wait(this.reads.read<Background>("background"),l,x=>backgroundView(x,l)):
       key==="today"?wait(this.reads.read<{today:{row:Row}}>("today"),l,x=>observedBill(x.today.row,l,ctx.zone,false,c.decimals,help)):
      wait(this.reads.read<Dashboard>("dashboard"),l,money);
    return tile(tr(l,fr,en),ico,body,key==="forecast"?"forecast":"",nothing,c.show_titles);
  }
  protected render() {
    const c=this.config,l=this.l;
    if (!c) return nothing;
    const result = this.hass?.user?.is_admin && this.hass.panels && !this.hass.panels.eleconomy
      ? {state:"not_found" as const} : this.reads.read<Context>("context");
    const clickable=c.action==="navigate"&&!this.preview&&result.state==="ready";
    return html`<ha-card class=${`${c.transparent?"transparent":""} ${c.style} ${c.style==="legacy"&&c.compact?"compact":""}`} style=${styleMap({
      "--card-padding":`${c.style==="legacy"?c.padding:12}px`,"--card-gap":`${c.style==="legacy"?c.gap:8}px`,
      "--card-font":c.font_size==null?`${c.text_size}%`:`${c.font_size}px`,
      "--econ-power-color":appliedPalette(c).power,
    })} @click=${(e:MouseEvent)=>{
      if(!clickable||e.button!==0||e.ctrlKey||e.shiftKey||e.metaKey||e.altKey||e.defaultPrevented)return;
      if(e.composedPath().some(x=>x instanceof Element&&x.matches("a,button,input,select,details,svg")))return;
      location.assign(tabPath(c.tab));
    }}>
       ${c.show_header?html`<header class="card-title">${icon(c.icon)}<h2>${c.title || tr(l,...modelNames[c.preset])}</h2></header>`:nothing}
      ${wait(result,l,ctx=>html`<div class=${`card-body ${c.columns}`}>${repeat(c.blocks,b=>b,b=>this.show(b,ctx,c))}</div>
        ${clickable?link(c.tab,`${tr(l,"Ouvrir Eleconomy","Open Eleconomy")} · ${tabsText(tabs.indexOf(c.tab),l)}`):nothing}`)}
    </ha-card>`;
  }
  static styles=[common,analysisStyles,css`
     :host{display:block;min-width:0;min-height:0;max-width:100%;height:100%;--econ-chart-max:98px;--econ-power-height:66px}
     ha-card{box-sizing:border-box;min-width:0;min-height:0;max-width:100%;height:100%;overflow:auto;
      padding:var(--card-padding);font-size:var(--card-font);container-type:inline-size}
    ha-card.transparent{--ha-card-background:transparent;--ha-card-box-shadow:none;background:transparent}
    .card-title{display:flex;gap:7px;align-items:center;margin-bottom:5px;overflow-wrap:anywhere}
     .card-title h2{margin:0;font-size:1.15em}.card-body{display:grid;min-width:0;gap:var(--card-gap)}
    .card-body.grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,190px),1fr))}
    .tile{padding:4px 0;min-width:0;box-shadow:none;background:transparent;border:0;border-radius:0}
    .tile+.tile{border-top:1px solid var(--divider-color)}.tile-heading{margin-bottom:4px}.tile-heading h3{font-size:.95em}
    .amount{font-size:1.52em}.button{margin-top:4px}.secondary-value{margin-top:2px}
     .quiet{line-height:1.35}.source-line,.device{margin-block:4px}.tile dl{margin-block:5px;gap:3px 8px}
      .classic .tile-heading h3{font-weight:500}
      .classic .chip{background:transparent;border:1px solid var(--divider-color)}
      .classic .card-title{padding-block:3px 7px;border-bottom:1px solid var(--divider-color)}
      .premium .card-title{padding:9px 10px;border-inline-start:4px solid var(--econ-accent);
        background:linear-gradient(110deg,color-mix(in srgb,var(--econ-accent) 23%,transparent),transparent);border-radius:10px}
      .premium .tile{padding:10px;background:color-mix(in srgb,var(--econ-accent) 5%,transparent);border-radius:10px}
      .premium .amount{font-size:1.75em;font-weight:720}
      .minimal,.compact{padding:min(var(--card-padding),8px);--econ-chart-min:50px;--econ-chart-max:66px;--econ-power-height:42px}
      .minimal .card-title{font-size:.9em;margin-bottom:2px}.minimal .tile-heading h3{font-weight:500}
      .minimal .chip{box-shadow:inset 2px 0 var(--econ-accent);background:transparent;padding-block:0}
      .minimal .card-body,.compact .card-body{gap:min(var(--card-gap),4px)}
      .minimal .tile,.compact .tile{padding-block:2px}
      .minimal .tile-heading,.compact .tile-heading{margin-bottom:1px}
      .compact .source-line,.compact .device{margin-block:2px}
      .compact .quiet,.minimal .quiet{line-height:1.22}.compact dl,.minimal dl{margin-block:3px}
      .technical .amount,.technical dd{font-variant-numeric:tabular-nums}
      .technical .tile{border:1px solid var(--divider-color);border-radius:4px;padding:6px}
      .technical .tile-heading h3,.technical-note{font-family:ui-monospace,monospace}
      .technical-note{font-size:.81em;border-top:1px dashed var(--divider-color);margin-top:5px;padding-top:4px;overflow-wrap:anywhere}
     .technical .chip{border:1px solid var(--divider-color);border-radius:4px}
    details{margin-top:4px}summary{min-height:24px;padding-block:3px}
    @container(max-width:205px){.tile-heading h3{gap:4px}.amount{font-size:1.30em}}
    @container(max-width:180px){dl{grid-template-columns:1fr;gap:2px}dd{text-align:start;margin-bottom:4px}
      .tile{padding-inline:0}.tariff-amount .nowrap{display:block;font-size:.8em}}
     @container(max-width:110px){
       .card-title,.tile-heading h3{align-items:flex-start;flex-wrap:wrap}
       .card-title h2{font-size:1em}
       .tile-heading h3,.secondary-value,.quiet,small,summary,.button{min-width:0;overflow-wrap:anywhere}
       .nowrap{white-space:normal}
     }
  `];
}

type Field = {name:string;selector:object};
export class CardEditor extends LitElement {
  static properties = {hass:{},raw:{state:true},page:{state:true}};
  hass?:Hass;
  private raw:Record<string,unknown> = {};
  private page="home";
  private dragged?:CardBlock;
  private readonly reads=new Reads(()=>this.requestUpdate());
  private readonly polls=new Polls();
  setConfig(config:Record<string,unknown>) {this.raw=config??{};}
  connectedCallback(){
    super.connectedCallback();
    this.polls.start(0,0,()=>{},()=>{},change=>{
      const current=this.reads.read<Context>("context").data;
      if(change.kind==="cut" && (!current || current.entry_id===change.entry_id))this.reads.clear();
    },()=>{});
  }
  disconnectedCallback(){this.polls.stop();this.reads.update();super.disconnectedCallback();}
  protected updated(){
    this.reads.update(this.hass);
    this.polls.sync(this.isConnected ? this.hass : undefined);
    const cfg=configOf(this.raw);
    if(this.page!=="appearance" || !cfg.graph || !cfg.blocks.includes("history"))return;
    void this.loadChartSeries(cfg);
  }
  private async loadChartSeries(cfg:CardConfig) {
    const context=await this.reads.load<Context>("context",ui("context"));
    if(!context || this.page!=="appearance" || !this.isConnected || configOf(this.raw).period!==cfg.period ||
       configOf(this.raw).period_offset!==cfg.period_offset)return;
    const span=observedRange(rangeFor(context.today,cfg.period,-cfg.period_offset),context.today);
    void this.reads.load("color-timeline",ui("timeline",{entry_id:context.entry_id,...span,resolution:resolutionFor(cfg.period,span)}));
    if(span.end>context.today)void this.reads.load("color-live",ui("live",{entry_id:context.entry_id}));
    else this.reads.drop("color-live");
  }
  private get l(){return langOf(this.hass);}
  private emit(values:Record<string,unknown>) {
    this.raw={...this.raw,...values};
    this.dispatchEvent(new CustomEvent("config-changed",{detail:{config:this.raw},bubbles:true,composed:true}));
  }
  private options(key:string,choices:[string,string][]):Field {
    return {name:key,selector:{select:{mode:"dropdown",options:choices.map(([value,label])=>({value,label}))}}};
  }
  private form(fields: Field[],cfg:CardConfig,labels:Record<string,string>,data:Record<string,unknown>) {
    if (!fields.length) return nothing;
    const shown=Object.fromEntries(fields.filter(x=>data[x.name]!==undefined).map(x=>[x.name,data[x.name]]));
    return html`<ha-form .hass=${this.hass} .schema=${fields} .data=${shown}
      .computeLabel=${(field:Field)=>labels[field.name]??field.name} @value-changed=${(e:CustomEvent)=>{
        e.stopPropagation();
         const values:Record<string,unknown>={};
         for(const {name} of fields) if (JSON.stringify(shown[name])!==JSON.stringify(e.detail.value[name]))
           values[name]=e.detail.value[name];
        if (values.preset && values.preset!==cfg.preset) {
          const next=configOf({preset:values.preset});
          Object.assign(values,{blocks:next.blocks,tab:next.tab,icon:next.icon});
        }
        for(const key of ["summary_period","refresh"]) if(typeof values[key]==="string")values[key]=Number(values[key]);
         if (Object.keys(values).length) this.emit(values);
      }}></ha-form>`;
  }
  protected render() {
    const cfg=configOf(this.raw),l=this.l,t=(fr:string,en:string)=>tr(l,fr,en);
    const picker=(name:string,keys:string[],names:string[])=>this.options(name,keys.map((k,i)=>[k,names[i]]));
    const bool=(name:string):Field=>({name,selector:{boolean:{}}});
    const home:Field[]=[
      picker("preset",[...models],models.map(m=>tr(l,...modelNames[m]))),
      picker("style",[...cardStyles],[t("Présentation existante","Existing presentation"),t("Classique","Classic"),
        "Premium",t("Minimaliste","Minimal"),t("Technique","Technical")]),
      bool("show_header"),
      ...(cfg.show_header?[{name:"title",selector:{text:{}}},{name:"icon",selector:{icon:{}}}]:[]),
    ];
    const dated=cfg.blocks.some(b=>["history","historical_delta","devices"].includes(b));
    const hasChart=cfg.blocks.some(b=>["history","devices","power"].includes(b));
    const visuals:Field[]=[
      ...(dated?[
      picker("period",["day","week","month","year"],["day","week","month","year"].map(k=>labelOf(k,l))),
      {name:"period_offset",selector:{number:{min:0,max:24,step:1,mode:"box"}}}]:[]),
      ...(cfg.blocks.some(b=>["history","devices"].includes(b))?[picker("unit",["€","kWh"],["€","kWh"])]:[]),
       ...(cfg.blocks.includes("devices")?[
       ...(cfg.graph?[picker("device_view",["bars","ring","list"],[t("Barres horizontales","Horizontal bars"),t("Anneau","Ring"),t("Liste","List")])]:[]),
      {name:"devices",selector:{entity:{multiple:true,filter:[{domain:"sensor",device_class:["energy","power"]}]}}},
      ]:[]),
      ...(hasChart?[bool("graph")]:[]),
      ...(cfg.graph&&cfg.blocks.includes("power")?[picker("summary_period",minuteOptions.map(String),minuteOptions.map(n=>n<60?`${n} min`:`${n/60} h`)),
        bool("show_power_picker")]:[]),
      ...(cfg.graph&&cfg.blocks.includes("history")?[
        picker("labels",["auto","always","never"],[t("Automatique","Automatic"),t("Toujours","Always"),t("Jamais","Never")]),
        picker("orientation",["auto","horizontal","tilted"],[t("Adaptative","Adaptive"),t("Horizontale","Horizontal"),t("Inclinée","Tilted")]),
      ]:[]),
    ];
    const layout:Field[]=[picker("columns",["list","grid"],[t("Liste","List"),t("Grille","Grid")]),
      bool("show_titles"),bool("show_secondary")];
    const appearance:Field[]=[
      picker("indicators",["arrows","amounts","neutral"],[t("Flèches et pourcentages","Arrows and percentages"),t("Montants","Amounts"),t("Neutre","Neutral")]),
      {name:"font_size",selector:{number:{min:10,max:28,step:1,mode:"box"}}},
      bool("transparent"),
    ];
    const advanced:Field[]=[
      {name:"decimals",selector:{number:{min:0,max:6,step:1,mode:"box"}}},
      picker("action",["none","navigate"],[t("Aucune","None"),t("Ouvrir un onglet","Open a tab")]),
      ...(cfg.action==="navigate"?[picker("tab",[...tabs],tabs.map((_,i)=>tabsText(i,l)))]:[]),
    ];
    const labels={preset:t("Modèle de départ","Starting model"),style:t("Style d’affichage","Display style"),
      show_header:t("Afficher l’en-tête","Show header"),show_titles:t("Afficher les titres des éléments","Show item titles"),
      show_secondary:t("Afficher les informations secondaires","Show secondary information"),compact:t("Affichage compact","Compact display"),
      title:t("Titre","Title"),icon:t("Icône","Icon"),period:t("Période","Period"),
      period_offset:t("Nombre de périodes à remonter (0 = actuelle)","Periods back (0 = current)"),
      unit:t("Unité","Unit"),columns:t("Organisation interne","Internal layout"),device_view:t("Présentation des équipements","Device presentation"),
      devices:t("Filtrer les équipements configurés","Filter configured devices"),graph:t("Afficher les graphiques","Show charts"),
      show_power_picker:t("Afficher le sélecteur de relevé","Show sample picker"),
      summary_period:t("Fenêtre de puissance","Power window"),
      labels:t("Valeurs au-dessus des barres","Values above bars"),orientation:t("Orientation des valeurs","Label orientation"),
      indicators:t("Couleurs des comparaisons","Comparison colors"),
      decimals:t("Décimales (affichage seul)","Decimals (display only)"),font_size:t("Taille du texte (px)","Text size (px)"),
      transparent:t("Fond transparent","Transparent background"),
      action:t("Action au clic","Tap action"),tab:t("Onglet ouvert","Target tab")};
    const data={...cfg,summary_period:String(cfg.summary_period),font_size:cfg.font_size??Math.round(cfg.text_size*14/100)};
    const pages = {
      layout:[t("Disposition des éléments","Item layout"),t("En-tête, titres et grille","Header, titles and grid"),"mdi:view-grid-outline"],
      content:[t("Contenu et ordre","Content and order"),t("Sélection et réorganisation","Selection and ordering"),"mdi:format-list-checks"],
      charts:[t("Graphiques et périodes","Charts and periods"),t("Unités, fenêtres et relevés","Units, windows and readings"),"mdi:chart-bar"],
      appearance:[t("Apparence et couleurs","Appearance and colors"),t("Texte, fond et palettes","Text, surface and palettes"),"mdi:palette-outline"],
      advanced:[t("Réglages avancés","Advanced settings"),t("Décimales et action au clic","Decimals and tap action"),"mdi:cog-outline"],
    };
    const title=pages[this.page as keyof typeof pages]?.[0];
    const go=(page:string)=>{ const previous=this.page; this.page=page; void this.updateComplete.then(()=>{
      this.renderRoot.querySelector<HTMLElement>(page==="home"?`nav [data-page="${previous}"]`:"h2")?.focus();
    }); };
    const series=paletteKeys.filter(key=>cfg.graph && (
      (key==="power"&&cfg.blocks.includes("power")) || (key==="base"&&cfg.blocks.includes("devices")) ||
      (cfg.blocks.includes("history")&&(key==="kwh"?cfg.unit==="kWh":key==="energy"?cfg.unit==="€":
        key==="subscription"?cfg.unit==="€":key!=="power"))
    ));
     const editColor=(keys:string[],mode:"default"|"theme"|"custom",value?:string)=>{
       const palette={...(this.raw.palette && typeof this.raw.palette==="object"?this.raw.palette:{})} as Record<string,unknown>;
       const theme=new Set(Array.isArray(this.raw.palette_theme)?this.raw.palette_theme:[]);
       for(const key of keys){
         if(mode==="theme") theme.add(key);
         else theme.delete(key);
         if(mode==="custom"&&value)palette[key]=value;
         else if(mode==="default")delete palette[key];
       }
       this.emit({palette,palette_theme:[...theme]});
     };
     const realized=new Set([
       ...Object.keys(this.reads.read<Live>("color-live").data?.tariff.contract?.prices??{}),
       ...(this.reads.read<Timeline>("color-timeline").data?.bars??[]).flatMap(
          row=>(row.segments?.[metricFor(cfg.unit,true)]??[]).map(s=>s.key)),
     ]);
     const tariffColors=new Set(paletteKeys.slice(0,9));
     const primary=series.filter(key=>!tariffColors.has(key)||realized.has(key)||key==="base"&&cfg.blocks.includes("devices"));
     const other=series.filter(key=>!primary.includes(key));
     const colors=(keys:string[])=>html`
       ${keys.map(key=>{
         const name=key==="power"?t("Puissance","Power"):labelOf(key,l);
         const mode=cfg.palette_theme.includes(key)?"theme":cfg.palette[key]?"custom":"default";
         const hex=cfg.palette[key]??tone[key]??"#14b8a6";
         const update=(event:Event)=>{
           const input=event.currentTarget as HTMLInputElement;
           const value=safeColor(input.value.trim());
           if (value) editColor([key],"custom",value);
           else input.value=hex;
         };
         return html`<div class="color-field">
           <label>${name}<select .value=${mode} @change=${(event:Event)=>{
             const next=(event.currentTarget as HTMLSelectElement).value as typeof mode;
             editColor([key],next,hex);
           }}>
             <option value="default">${t("Palette par défaut","Default palette")}</option>
             <option value="theme">${t("Thème Home Assistant","Home Assistant theme")}</option>
             <option value="custom">${t("Personnalisée","Custom")}</option>
           </select></label>
           <div class="color-pair">
             <span class="swatch" style=${styleMap({"--swatch":mode==="theme"?themeAccent:hex})}>
               <input type="color" aria-label=${name} .value=${hex} @change=${update}>
             </span>
             <input type="text" aria-label=${`${name} — HEX`} maxlength="7" pattern="#[0-9a-fA-F]{6}"
               placeholder=${mode==="theme"?t("Couleur du thème","Theme color"):hex} .value=${mode==="theme"?"":hex} @change=${update}>
             ${mode!=="default"?html`<button class="icon-action" type="button" aria-label=${`${t("Réinitialiser","Reset")} ${name}`}
               @click=${()=>editColor([key],"default")}>${icon("mdi:restore")}</button>`:nothing}
           </div></div>`;
       })}
       ${keys.some(key=>cfg.palette[key]||cfg.palette_theme.includes(key))?html`<button type="button" @click=${()=>editColor(keys,"default")}>
         ${t("Réinitialiser les couleurs de ce groupe","Reset colors in this group")}</button>`:nothing}`;
    return html`<div class="editor">${!title?html`<h2>${t("Configurer la carte","Configure card")}</h2>${this.form(home,cfg,labels,data)}
       <nav aria-label=${t("Réglages détaillés","Detailed settings")}>
         ${Object.entries(pages).map(([id,[label,description,ico]])=>html`<button type="button" data-page=${id} @click=${()=>go(id)}>
           ${icon(ico)}<span title=${description}><strong>${label}</strong></span></button>`)}
       </nav>`:html`<button class="back" type="button" @click=${()=>go("home")}>${t("← Accueil","← Home")}</button><h2 tabindex="-1">${title}</h2>`}
       ${this.page==="layout"?html`${this.form(layout,cfg,labels,data)}<small>${t("Les dimensions se règlent dans la mise en page de Home Assistant.",
         "Set card dimensions in Home Assistant’s Layout tab.")}</small>`:nothing}
      ${this.page==="charts"?this.form(visuals,cfg,labels,data):nothing}
      ${this.page==="advanced"?this.form(advanced,cfg,labels,data):nothing}
      ${this.page==="content"?html`
      ${repeat([...cfg.blocks,...cardBlocks.filter(b=>!cfg.blocks.includes(b))],b=>b,(b,i)=>{
        const block=tr(l,blockNames[b][0],blockNames[b][1]);
        const contains=cfg.blocks.includes(b);
        const move=(d:number)=>{const a=[...cfg.blocks];[a[i],a[i+d]]=[a[i+d],a[i]];this.emit({blocks:a});};
         return html`<div class="editor-row" @dragover=${(ev:DragEvent)=>{if(contains&&this.dragged)ev.preventDefault();}}
           @drop=${(ev:DragEvent)=>{
             ev.preventDefault();
             if(!contains||!this.dragged||this.dragged===b)return;
             const order=[...cfg.blocks], from=order.indexOf(this.dragged);
             if(from<0)return;
             order.splice(from,1); order.splice(i,0,this.dragged);
             this.dragged=undefined;this.emit({blocks:order});
           }}>
           ${contains?html`<span class="grip" aria-hidden="true" draggable="true"
             @dragstart=${(ev:DragEvent)=>{this.dragged=b;ev.dataTransfer?.setData("text/plain",b);}}
             @dragend=${()=>{this.dragged=undefined;}}>${icon("mdi:drag-vertical")}</span>`:nothing}
           <label><input type="checkbox" .checked=${contains} @change=${()=>this.emit({blocks:contains?
           cfg.blocks.filter(x=>x!==b):[...cfg.blocks,b]})}>${block}</label>
           ${contains?html`<button class="icon-action" aria-label="${t("Monter","Move up")} ${block}" ?disabled=${i===0} @click=${()=>move(-1)}>↑</button>
             <button class="icon-action" aria-label="${t("Descendre","Move down")} ${block}" ?disabled=${i===cfg.blocks.length-1} @click=${()=>move(1)}>↓</button>`:nothing}
        </div>`;
       })}`:nothing}
       ${this.page==="appearance"?html`${this.form(appearance,cfg,labels,data)}
         ${series.length?html`<fieldset><legend>${t("Couleurs du graphique","Chart colors")}</legend>
           ${colors(primary)}
           ${other.length?html`<details><summary>${t("Autres couleurs historiques ou de contrat","Other historical or contract colors")}</summary>
             ${colors(other)}</details>`:nothing}
         </fieldset>`:nothing}`:nothing}</div>`;
  }
  static styles=[common,css`
    :host{display:block;min-width:0;container-type:inline-size;font:inherit}
    .editor{display:grid;gap:10px;padding-block:8px;min-width:0;overflow-wrap:anywhere;--editor-action:34px}
    .editor h2{font-size:1.35em;margin:0}.back{justify-self:start}
    .editor button{background:var(--secondary-background-color,transparent)}
    ha-form{display:block;min-width:0}
    fieldset{margin:0;padding:0;min-inline-size:0;border:0}
    legend{padding:10px 0 7px;font-size:14px;font-weight:700}
    details{border:1px solid var(--divider-color,#8886);border-radius:10px;padding:8px}
    details[open] summary{padding-bottom:8px;border-bottom:1px solid var(--divider-color,#8886)}
    .editor-row{display:flex;gap:5px;align-items:center;border:1px solid var(--divider-color,#8886);border-radius:7px;padding:2px 4px;font-size:13px}
    .editor-row label{display:flex;align-items:center;gap:5px;flex:1;min-width:0;min-block-size:var(--editor-action)}
    .grip{cursor:grab}
    nav{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;padding-top:12px;border-top:1px solid var(--divider-color,#8886)}
    nav button{text-align:start;min-height:38px;display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;gap:8px}
    nav small{display:block;font-size:11px}
    .color-field{display:grid;gap:5px;font-size:13px;padding:7px 0;border-bottom:1px solid var(--divider-color,#8885)}
    .color-field label{display:grid;gap:5px}
    .color-pair{display:grid;grid-template-columns:var(--editor-action) minmax(0,1fr) auto;align-items:center;gap:8px}
    .color-pair input[type=text]{min-width:0;padding:7px;border-radius:7px}
    .swatch{position:relative;display:block;aspect-ratio:1;border:1px solid var(--divider-color,#888);border-radius:7px;
      background:var(--swatch);box-shadow:inset 0 0 0 1px #fff6,inset 0 0 0 2px #0004}
    .swatch input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:pointer}
    .swatch:has(:focus-visible){outline:2px solid var(--accent-color,var(--primary-color,#14b8a6));outline-offset:2px}
    .icon-action{width:var(--editor-action);height:var(--editor-action);min-height:0;padding:0}
    @container(max-width:340px){nav{grid-template-columns:minmax(0,1fr)}}
    @media(any-pointer:coarse),(max-width:600px){.editor{--editor-action:44px}}
  `];
}
