import { LitElement, css, html, nothing } from "lit";
import { repeat } from "lit/directives/repeat.js";
import { keyed } from "lit/directives/keyed.js";
import { cache } from "lit/directives/cache.js";
import { elec, onomy } from "../tools/brand.mjs";
import { Reads, Polls, invalidates, ui } from "./client.ts";
import { addDays, civilDate, civilLabel, clock, closedRange, fmt, labelDate, labelOf, langOf, num, observedRange, periods, powerText, rangeFor, readTab, tone, wallTime,
  resolutionFor, safeColor, safeIcon, tabIcons, tabPath, tabs, tr, validRange } from "./model.ts";
import type { Context, Contract, Contracts, Dashboard, Device, Equipment, Hass, Live, Range, ReliabilityDay, Row, Sample, Settlement, Tab, Timeline, Unit } from "./model.ts";
import { available, blocks, homeLayout, minuteOptions, readPrefs, sanitizePrefs, sizes, writePrefs } from "./preferences.ts";
import { expenseText, financeHelp, financeQuality, rowFinanceHelp } from "./finance-ux.ts";
import {dayCount, civil} from "./model.ts";
import type {Annual,Period} from "./model.ts";
import {metric,balance,cycleChart,indicator,paymentProgress} from "./metrics.ts";
import {design} from "./design.ts";
import {rowStyles,settingRow} from "./options.ts";
import type { Block, Preferences } from "./preferences.ts";
import { budget, chip, common, comparisonTable, definitions, devices, financeRow, forecast, graph, icon, link,
  manageLink, missing, observedBill, power, precision, recorderEstimate, sourceList, sourceName, splitBill, staleNote, tabsText, tariff, tariffEvidence, tile, wait } from "./views.ts";
import type { Appearance } from "./views.ts";
import { analysisStyles, backgroundView, calendarView, climateView, comparisonView, deviceRows } from "./analysis-view.ts";
import type { Background, CalendarDetail, CalendarMonth, Comparison } from "./analysis-view.ts";
import { curveView } from "./remote-view.ts";
import "./maintenance-view.ts";

const blockTitles: Record<Block,[string,string,string]> = {
  power:["Puissance actuelle","Current power","mdi:flash-outline"], today:["Aujourd’hui","Today","mdi:calendar-today"],
  month:["Ce mois-ci","This month","mdi:calendar-month-outline"], tariff:["Tarif actuel","Current tariff","mdi:cash-multiple"],
  history:["Dépenses et consommation · 7 jours","Costs and consumption · 7 days","mdi:chart-bar"],
  devices:["Appareils · ce mois-ci","Devices · this month","mdi:layers-triple-outline"],
  monthForecast:["Prévision de fin de mois","Month-end forecast","mdi:chart-line"],
  yearForecast:["Prévision annuelle","Yearly forecast","mdi:chart-timeline-variant"],
  budget:["Budget mensuel","Monthly budget","mdi:wallet-outline"],
  settlement:["Régularisation estimée","Estimated balance","mdi:scale-balance"],
  yesterday:["Hier","Yesterday","mdi:calendar-arrow-left"],
  year:["Cette année","This year","mdi:calendar-range"],
  sources:["État des sources","Source status","mdi:shield-check-outline"],
  background:["Consommation de fond","Background consumption","mdi:power-plug-outline"],
};
type Asset = {scope:string; role:string; entity:string; closed:number|null};
type Remote = {gateway:string; busy:boolean; error:string|null; next:number|null; cursor:string|null; attempted:number|null;
  success:number|null; latest:string|null; curve_cursor:string|null; curve_latest:string|null;
  outcomes:Record<string,string>|null; curve_complete:number|null; index_count:number|null; index_at:number|null;
  operation:string|null; floor:string|null; queued:string|null;
  contract:{hc:string[];calendar:string;segment:string;observed:number;effective:null;
    distribution:string|null;contract_started:string|null}|null};
type ImportResult = {kind:"daily"|"curve";format?:string;first:string;last:string;days:number;gaps:number;intervals:number;
  partial_days:number;kwh:string;new_kwh:string;new_intervals:number;encoding:string;identity:string;existing:number;conflict_days:string[];
  resolution_min:number|null;resolution_max:number|null;local_overlap:number;
  duplicate_rows:number;new:number;duplicate:number;redundant:number;conflict:number;receipt?:string;imported?:number};
type HistorySource = { role:string; reason:string; tariff_day?:boolean; identity_since?:number; latest_statistic?:string;
  identity_proof?:string; first?:string; last?:string; complete_days?:number; partial_days?:number; missing_days?:number;
  gaps?:[string,string][]; gaps_truncated?:boolean; kwh?:string; earlier_excluded?:boolean;
  retained_first?:string; retained_last?:string; retained_kwh?:string; written_days?:number; unchanged_days?:number; rejected_days?:number };
const categories = {base:["base"],hphc:["hp","hc"],tempo:["blue_hp","blue_hc","white_hp","white_hc","red_hp","red_hc"]};
type EditAction = "prices"|"contract"|"correct"|"reschedule"|"cancel";

export class Panel extends LitElement {
  static properties = {hass: {}, narrow: {}, route: {}, active: {state:true}, prefs: {state:true}, offset: {state:true},
    deviceOffset:{state:true}, deviceSearch:{state:true}, deviceAvailability:{state:true}, reliableOffset:{state:true}, detail:{state:true},
    sim:{state:true}, trialRequested:{state:true}, selectedReliability:{state:true}, comparisonPair:{state:true}, past:{state:true}, archive:{state:true}, archiveCursor:{state:true},
    archivedScope:{state:true}, moreContracts:{state:true}, moreColors:{state:true},
    calendarMode:{state:true}, calendarOffset:{state:true}, calendarDay:{state:true}, historyLag:{state:true},
    groupFilter:{state:true}, count:{state:true}, reference:{state:true},
    tariffDialog:{state:true}, tariffRegime:{state:true}, tariffDraft:{state:true}, tariffFeedback:{state:true},savingRate:{state:true}};
  hass?: Hass;
  narrow = false;
  route?: {path?: string; prefix?: string};
  private active: Tab = readTab(location.pathname);
  private prefs = sanitizePrefs(null);
  private prefUser?: string;
  private savedGrid?: Pick<Preferences,"summary"|"widths">;
  private offset = 0;
  private calendarMode = false;
  private calendarOffset = 0;
  private calendarDay = "";
  private historyLag: "previous"|"year"|"custom" = "previous";
  private reference = "";
  private groupFilter = "";
  private count?: number;
  private editOnArrival=false;
  private deviceObservedRange=false;
  protected updated(){
    if(this.editOnArrival&&this.active==="resume"){
      const el=this.shadowRoot?.querySelector<HTMLDetailsElement>(".personalize");
      if(el){el.open=true;this.editOnArrival=false;}
    }
  }
  private tariffDialog?: {action:EditAction; current:Contract|null; target:Contract|null};
  private tariffRegime:keyof typeof categories = "base";
  private tariffDraft?: {message:object;changes:string[]};
  private tariffFeedback = "";
  private savingRate=false;
  private deviceOffset = 0;
  private deviceSearch = "";
  private deviceAvailability: "all"|"known"|"missing" = "all";
  private reliableOffset = 0;
  private detail?: string;
  private sim = "";
  private simTimer?: number;
  private trialRequested=false;
  private selectedReliability = "";
  private comparisonPair = "";
  private past = false;
  private archive: Asset[] = [];
  private archiveCursor?: number | null;
  private archivedScope = "";
  private moreContracts: Contracts["contracts"] = [];
  private moreColors: Contracts["colors"] = [];
  private contractCursor?: Contracts["next_contract"];
  private colorCursor?: Contracts["next_color"];
  private reads = new Reads(() => this.requestUpdate());
  private poll = new Polls();
  private detailsKey = "";
  private pageGeneration = 0;
  private homeGeneration = 0;
  private importOpen = false;
  private importing = false;
  private importPreview?: ImportResult & {correct:boolean};
  private importName = "";
  private importMessage = "";
  private importGeneration = 0;

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener("popstate", this.onRoute);
    window.addEventListener("location-changed", this.onRoute);
    this.onRoute();
    this.poll.start(30,120,() => void this.fetchLive(true),() => void this.fetchPage(true),change=>{
      if (invalidates(change) && (!this.context || this.context.entry_id===change.entry_id)) {
        this.reads.invalidate(change.kind==="plan"?["rate-edit"]:[],false);
        if(change.kind==="cut"||change.kind==="proof"){
          this.homeGeneration++;
          this.resetDetails();
        }
        if(!document.hidden) void this.fetchPage();
        return;
      }
      if(change.kind==="days" && this.context?.entry_id===change.entry_id){
        const changed=this.reads.invalidateDays(change.days!,this.context.today);
        if(changed && !document.hidden && this.visible()) void this.fetchPage(false,false);
        return;
      }
      if (!this.visible() || this.context?.entry_id!==change.entry_id) return;
      if (change.kind==="live") void this.fetchLive(true,false);
      // Reliability also shows the import status from its own read, not only the context.
      else if (change.kind==="import" && this.active!=="fiabilite") void this.reads.load("context",ui("context"),true);
      else if (this.active!=="contrat") void this.fetchPage(true,false);
    },()=>this.requestUpdate());
    this.poll.sync(this.hass);
    if (this.hass) { this.reads.update(this.hass); void this.fetchPage(); }
  }
  disconnectedCallback() {
    this.poll.stop();
    window.removeEventListener("popstate", this.onRoute);
    window.removeEventListener("location-changed", this.onRoute);
    this.reads.update();
    this.homeGeneration++;
    this.resetDetails();
    super.disconnectedCallback();
  }
  protected willUpdate(changed: Map<PropertyKey, unknown>) {
    if (changed.has("hass")) {
      if (this.isConnected) this.poll.sync(this.hass);
      const id = this.hass?.user?.id;
      if (id !== this.prefUser) {
        this.prefUser = id;
        this.savedGrid=undefined;
        this.prefs = id ? readPrefs(id) : sanitizePrefs(null);
      }
      if (this.reads.update(this.hass)) {
        this.homeGeneration++;
        this.resetDetails();
        void this.fetchPage();
      }
    }
    if (changed.has("route")) this.onRoute();
  }
  private get l() { return langOf(this.hass); }
  private t(fr: string, en: string) { return tr(this.l,fr,en); }
  private get context() { return this.reads.read<Context>("context").data; }
  private visible() { return this.isConnected && /^\/eleconomy(?:\/|$)/.test(location.pathname); }
  private resetDetails() {
    this.groupFilter="";this.count=undefined;
    this.deviceSearch="";
    this.deviceAvailability="all";
    window.clearTimeout(this.simTimer);
    this.trialRequested=false;
    this.detail = undefined; this.sim = ""; this.selectedReliability = ""; this.comparisonPair = ""; this.past = false;
    this.calendarDay = "";
    this.cancelImport();
    this.tariffDialog=undefined;this.tariffDraft=undefined;this.tariffFeedback="";
    this.archive = []; this.archiveCursor = undefined; this.archivedScope = "";
    this.moreContracts = []; this.moreColors = []; this.contractCursor = this.colorCursor = undefined;
  }
  private onRoute = () => {
    if (!this.visible()) { this.reads.clear(); this.resetDetails(); return; }
    const active = readTab(location.pathname);
    const url=new URL(location.href);
    if (active !== this.active) {
      if(this.active==="resume"){
        const customize=this.shadowRoot?.querySelector<HTMLDetailsElement>(".personalize");
        if(customize)customize.open=false;
      }
      this.scrollTop=0;
      this.active = active;
      this.reads.retain(["context"]);
      this.resetDetails();
    }
    const period=url.searchParams.get("period") as Period;
    const requestedOffset=url.searchParams.get("offset")??"";
    const offset=url.searchParams.get("previous")==="1"?-1:
      /^(?:[1-9]|1[0-9]|2[0-4])$/.test(requestedOffset)?-Number(requestedOffset):0;
    if(active==="historique"){
      if(periods.includes(period)){
        this.calendarMode=false;
        this.offset=offset;
        this.prefs={...this.prefs,period};
      }
    }
    if(active==="equipements"){
      this.detail=url.searchParams.get("asset")||undefined;
      const observed=periods.includes(period)&&period!=="billing";
      this.deviceObservedRange=observed;
      if(observed){
        this.deviceOffset=offset;
        this.prefs={...this.prefs,equipmentPeriod:period};
      }
    }
    void this.fetchPage();
  };
  private goto(ev: MouseEvent, tab: Tab) {
    if (ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;
    ev.preventDefault();
    this.navigate(tabPath(tab));
  }
  private navigate(target:string){
    if (location.pathname+location.search === target) return;
    history.pushState({from:location.pathname + location.search}, "", target);
    window.dispatchEvent(new CustomEvent("location-changed",{detail:{replace:false}}));
  }
  private change(patch: Partial<Preferences>) {
    this.prefs = sanitizePrefs({...this.prefs,...patch});
    if (this.prefUser) writePrefs(this.prefUser,{...this.prefs,...this.savedGrid});
    void this.fetchPage();
  }
  private async fetchLive(refresh = false, curve = true) {
    if (!this.visible() || !this.context) return;
    if (!(this.active === "contrat" || this.active === "fiabilite"
      || (this.active === "resume" && this.prefs.summary.some(b => b === "power" || b === "tariff")))) return;
    const {entry_id} = this.context;
    void this.reads.load("live",ui("instant",{entry_id}),refresh);
    if (curve && this.active === "resume" && this.prefs.summary.includes("power") && this.context.recorder_ok)
      void this.reads.load("power",ui("power",{entry_id,minutes:this.prefs.power}),refresh);
  }
  private range(context: Context) {
    if (this.prefs.period === "custom") return this.prefs.custom ?? rangeFor(context.today,"week");
    if (this.prefs.period === "billing") return context.billing as Range;
    return rangeFor(context.today,this.prefs.period,this.offset);
  }
  private reliabilityRange(today: string) {
    if (this.prefs.reliabilityPeriod === "month") return observedRange(rangeFor(today,"month",this.reliableOffset),today);
    const end=addDays(today,this.reliableOffset*7+1);
    return {start:addDays(end,-7),end};
  }
  private equipmentRange(today: string) {
    const p=this.prefs.equipmentPeriod;
    if(p==="custom")return observedRange(this.prefs.custom??rangeFor(today,"week"),today);
    return this.closedEquipmentRange()&&p!=="year" ? closedRange(today,p,this.deviceOffset)
      : observedRange(rangeFor(today,p,this.deviceOffset),today);
  }
  private closedEquipmentRange() {
    return this.prefs.devices==="ring"&&!this.deviceObservedRange;
  }
  private async fetchPage(refresh = false, live = true) {
    if (!this.visible() || !this.hass?.user?.is_admin || this.hass.connected === false) return;
    const tab = this.active;
    const generation=++this.pageGeneration;
    // Replace incompatible block keys synchronously when preferences change.
    const context = !refresh&&!this.reads.needsRefresh("context")&&this.context
      || await this.reads.load<Context>("context",ui("context"),refresh) || this.context;
    if (!context || this.reads.read("context").staleSince!==undefined
        || this.pageGeneration!==generation || this.active !== tab || !this.visible()) return;
    const {today,entry_id} = context;
    if (this.detailsKey && this.detailsKey !== entry_id) this.resetDetails();
    this.detailsKey = entry_id;
    const getTimeline = (key: string, range: Range, resolution: Timeline["resolution"]) =>
      this.reads.load(key,ui("timeline",{entry_id,...range,resolution,
        ...(key==="history"?{include_statistics:true}:{})}),refresh);
    const compare=(key:string,range:Range,period:Period,choice=this.historyLag)=>{
      if(!this.prefs.compare){this.reads.drop(key);return;}
      const lag=choice==="previous"?(period==="billing"?"custom":period):choice;
      const reference=lag==="custom"?(choice==="custom"&&this.reference||addDays(range.start,-dayCount(range))):null;
      if(reference&&reference>addDays(range.start,-dayCount(range))){this.reads.drop(key);return;}
      void this.reads.load(key,ui("compare_series",{entry_id,...range,lag,reference,resolution:resolutionFor(period,range)}),refresh);
    };
    if (tab === "resume") {
      const selection = this.prefs.summary;
      const periods=(["today","yesterday","month","year"] as const).filter(period=>selection.includes(period));
      if(live||!this.reads.has("live")) void this.fetchLive(refresh);
      if(selection.includes("today")){
        const daily=this.reads.load("observed-today",ui("home_observed",{entry_id,periods:["today"],compare:false}),refresh);
        // load() restores a compatible cached result synchronously, including
        // on return from another tab. Only a genuinely empty view waits.
        if(!this.reads.read("observed-today").data){
          // Give the isolated daily read a head start without making the
          // rest of Home depend on it succeeding or even returning.
          let timer:ReturnType<typeof setTimeout>|undefined;
          await Promise.race([daily,new Promise<void>(resolve=>{timer=setTimeout(resolve,150);})]);
          clearTimeout(timer);
          if(this.pageGeneration!==generation||this.active!==tab||!this.visible()||
             this.context?.entry_id!==entry_id||this.context.today!==today)return;
        }
      }
      else this.reads.drop("observed-today");
      if(periods.length) void this.reads.load("observed",ui("home_observed",{entry_id,periods}),refresh);
      else this.reads.drop("observed");
      if (selection.includes("history"))
        void getTimeline("last7",{start:addDays(today,-6),end:addDays(today,1)},"day");
      else {this.reads.drop("last7");this.reads.drop("last-ref");}
      if (selection.includes("devices")) void this.reads.load("equipment",ui("equipment",{entry_id,...observedRange(rangeFor(today,"month"),today)}),refresh);
      else this.reads.drop("equipment");
      if (selection.includes("background")) void this.reads.load("background",ui("background",{entry_id}),refresh);
      else this.reads.drop("background");
      if(selection.includes("history"))compare("last-ref",{start:addDays(today,-6),end:addDays(today,1)},"week","previous");
      const forecasts=[
        ...(selection.includes("monthForecast")||selection.includes("budget")?["month"]:[]),
        ...(selection.includes("yearForecast")?["year"]:[]),...(selection.includes("settlement")?["cycle"]:[]),
      ];
      if(forecasts.length) void this.reads.load("home-forecast",ui("home_forecast",{entry_id,forecasts}),refresh);
      else this.reads.drop("home-forecast");
    } else if (tab === "historique") {
      if (this.calendarMode) {
        this.reads.drop("history"); this.reads.drop("history-comparison");
        const month=rangeFor(today,"month",this.calendarOffset);
        void this.reads.load("calendar",ui("calendar",{entry_id,day:month.start}),refresh);
        if (this.calendarOffset===0) void this.reads.load("background",ui("background",{entry_id}),refresh);
        if (this.calendarDay && month.start<=this.calendarDay && this.calendarDay<month.end)
          void this.reads.load("calendar_detail",ui("calendar_detail",{entry_id,day:this.calendarDay}),refresh);
        return;
      }
      this.reads.drop("calendar"); this.reads.drop("calendar_detail"); this.reads.drop("background");
      const span = this.range(context);
      if (validRange(span)) {
        const range = observedRange(span,today);
        if (validRange(range)) {
          void getTimeline("history",range,resolutionFor(this.prefs.period,range));
          compare("history-comparison",range,this.prefs.period);
        }
      }
      if(!validRange(span)||!validRange(observedRange(span,today))) {
        this.reads.drop("history");this.reads.drop("history-comparison");
      }
    } else if (tab === "equipements") {
      const span = this.equipmentRange(today);
      if (validRange(span)) void this.reads.load("equipment",ui("equipment_report",{entry_id,...span,
        lag:this.prefs.equipmentPeriod,resolution:resolutionFor(this.prefs.equipmentPeriod,span),detail:this.detail??""}),refresh);
      else this.reads.drop("equipment");
      if (this.detail?.startsWith("equipment:")) void this.reads.load("device",ui("device",{entry_id,asset:this.detail,share_only:true}),refresh);
      else this.reads.drop("device");
      if (this.archivedScope && validRange(span,31)) void this.reads.load("archived",{
        type:"eleconomy/finance",view:"history",entry_id,scope:this.archivedScope,...span,
      },refresh);
      else this.reads.drop("archived");
    } else if (tab === "configuration") {
      void this.reads.load("settings-summary",ui("settings",{entry_id}),refresh);
    } else if (tab === "contrat") {
      void this.reads.load("dashboard",ui("dashboard",{entry_id}),refresh);
      void this.reads.load("contracts",{type:"eleconomy/finance",view:"contracts",entry_id},refresh);
      if (context.mode!=="local") void this.reads.load("remote",ui("remote_status",{entry_id}),refresh);
      if (live||!this.reads.has("live")) void this.fetchLive(refresh);
    } else if(tab==="fiabilite") {
       void this.reads.load("provenance",ui("provenance",{entry_id,day:rangeFor(today,"month",this.calendarOffset).start}),refresh);
       if(this.calendarDay)void this.reads.load("calendar_detail",ui("calendar_detail",{entry_id,day:this.calendarDay,include_curve:false}),refresh);
      const span = this.reliabilityRange(today);
      if (validRange(span,31)) void this.reads.load("reliable",ui("reliability",{entry_id,...span}),refresh);
      if (live||!this.reads.has("live")) void this.fetchLive(refresh);
      if (context.mode && context.mode!=="local")
        void this.reads.load("remote",ui("remote_status",{entry_id}),refresh);
    }
  }

  private select<T extends string | number>(label: string, value: T, options: [T,string][], change: (value: T) => void, disabled = false) {
    return html`<label>${label}<select .disabled=${disabled} @change=${(e: Event) => {
      const picked = options.find(([key]) => String(key) === (e.target as HTMLSelectElement).value);
      if (picked) change(picked[0]);
    }}>${options.map(([id,text]) => html`<option value=${id} .selected=${value === id}>${text}</option>`)}</select></label>`;
  }
  private toggle(label: string, value: boolean, change: (value:boolean) => void) {
    return html`<label><input type="checkbox" .checked=${value} @change=${(e: Event) => change((e.target as HTMLInputElement).checked)}>${label}</label>`;
  }
  private graphTools(withUnits=true) {
    return html`<div class="tools">${withUnits?this.units():nothing}
      ${this.select(this.t("Valeurs","Values"),this.prefs.labels,[["auto",this.t("Automatique","Automatic")],["always",this.t("Toujours","Always")],["never",this.t("Jamais","Never")]],labels => this.change({labels}))}
      ${this.select(this.t("Orientation","Orientation"),this.prefs.orientation,[["auto",this.t("Adaptative","Adaptive")],["horizontal",this.t("Horizontale","Horizontal")],["tilted",this.t("Inclinée","Tilted")]],orientation => this.change({orientation}))}</div>`;
  }
  private units() {
    return (["€","kWh"] as Unit[]).map(unit => html`<button aria-pressed=${this.prefs.unit === unit} @click=${() => this.change({unit})}>${unit}</button>`);
  }
  private timeline(result: Timeline, key?:string,device=false) {
    const ref=key&&this.prefs.compare?this.reads.read<Comparison>(key).data:undefined;
    const drill=(label:string)=>{
      const month=label.length===7, day=month?label+"-01":label;
      const period=month?"month":"day", today=this.context!.today;
      const anchor=device&&this.closedEquipmentRange()?closedRange(today,period).start:today;
      const offset=month?(+day.slice(0,4)- +anchor.slice(0,4))*12+ +day.slice(5,7)- +anchor.slice(5,7)
        :dayCount({start:anchor,end:day});
      if(device){this.deviceOffset=offset;this.change({equipmentPeriod:period});}
      else{
        if(this.active==="historique"&&location.search)history.replaceState(history.state,"",location.pathname);
        this.reference="";
        this.offset=offset;this.change({period});
        if(this.active!=="historique")this.navigate(tabPath("historique"));
      }
    };
    return html`<eleconomy-bars .rows=${result.bars} .lang=${this.l} .unit=${this.prefs.unit} .fixed=${!device}
      .reference=${ref?.points} .drill=${result.resolution!=="half"&&(key||device)?drill:undefined}
      .labels=${this.prefs.labels} .orientation=${this.prefs.orientation}></eleconomy-bars>`;
  }
  private compareToggle(){
    return this.toggle(this.t("Comparer","Compare"),this.prefs.compare,compare=>this.change({compare}));
  }
  private showBlock(b: Block, c: Context) {
    const l = this.l;
    const [fr,en,ico] = blockTitles[b];
    const title = this.t(fr,en);
    const d = this.reads.read<Dashboard>("home-forecast");
    const live = this.reads.read<Live>("live");
    const accent = ({power:"accent",today:"accent",month:"blue",tariff:"yellow",
      monthForecast:"forecast",yearForecast:"forecast"} as Partial<Record<Block,string>>)[b] ?? "";
    let body;
    if (b === "power") {
      const samples = this.reads.read<{samples:Sample[]}>("power");
      body = html`<div class="power-window">${this.select(this.t("Fenêtre","Window"),this.prefs.power,minuteOptions.map(v => [v,v<60?`${v} min`:`${v/60} h`]),v => {
        this.reads.drop("power"); this.change({power:v}); void this.fetchLive();
      })}</div>
      ${wait(live,l,x=>html`${power(x,[],l,c.zone,this.prefs.power,false)}
        ${c.recorder_ok?wait(samples,l,data=>html`<eleconomy-curve .samples=${data.samples} .minutes=${this.prefs.power}
          .lang=${l} .zone=${c.zone} .end=${x.tariff.as_of}></eleconomy-curve>`):
          html`<p class="quiet">${this.t("Historique de puissance indisponible.","Power history unavailable.")}</p>`}`)}`;
    } else if (b === "tariff") body = wait(live,l,v => tariff(v,l,c.zone,undefined,this.prefs.indicators));
    else if (b === "today" || b === "month" || b === "year" || b==="yesterday"){
      const period=b==="today"||b==="yesterday"?"day":b;
      const href=`${tabPath("historique")}?period=${period}${b==="yesterday"?"&previous=1":""}`;
      type Observed=Partial<Record<typeof b,{row:Row;comparison?:Comparison}>>;
      const observed=this.reads.read<Observed>("observed");
      const actual=b==="today"?this.reads.read<Observed>("observed-today"):observed;
      return wait(actual,l,v=>{
        const period=v[b];
        if(!period) return wait({state:"loading"},l,()=>nothing);
        // The slow snapshot also carries the exact row used by the comparison.
        // Do not mix two different open prefixes, even during a manual refresh.
        const paired=observed.data?.[b];
        const comparison=b!=="today"?period.comparison:
          !actual.staleSince&&!observed.staleSince&&JSON.stringify(period.row)===JSON.stringify(paired?.row)
            ? paired?.comparison : undefined;
        return metric(title,ico,period.row,comparison,c,l,"€",true,false,href);
      });
    }
    else if (b === "history") body = html`<div class="tools">${this.units()}${this.compareToggle()}</div>
      ${wait(this.reads.read<Timeline>("last7"),l,v => this.timeline(v,"last-ref"))}`;
    else if (b === "devices") body = html`${wait(this.reads.read<Equipment>("equipment"),l,v => devices(v,c,this.hass,l,
      {unit:"€",view:"bars",rank:"auto",limit:4,compact:true,appearance:this.prefs.appearance,pick:id=>{
        this.deviceOffset=0;this.change({equipmentPeriod:"month",group:"device"});
        this.navigate(`${tabPath("equipements")}?asset=${encodeURIComponent(id)}`);
      }}))}
      ${c.sources.some(s=>s.role.startsWith("equipment:"))?link("equipements",this.t("Voir les appareils","See devices")):
        manageLink(l,this.t("Ajouter un appareil","Add a device"),"devices")}`;
    else if (b === "sources") body = html`${sourceList(c,l,4)}${link("fiabilite",this.t("Voir la fiabilité","See reliability"))}`;
    else if (b === "budget") body = wait(d,l,v => budget(v,l,undefined,this.prefs.indicators,c.zone));
    else if (b === "background") body = wait(this.reads.read<Background>("background"),l,v=>backgroundView(v,l));
    else if (b === "settlement") body = wait(d,l,v => html`<div class="amount">${balance(v.settlement.settlement,l)}</div>
      ${v.settlement.settlement==null?html`<small>${this.t("Voir le détail du budget","View budget details")}</small>`:nothing}
      <a class="open-card" href=${tabPath("contrat")} aria-label=${tabsText(3,l)}></a>`);
    else body = wait(d,l,v => forecast(b === "monthForecast" ? v.month : v.year,l));
    return tile(title,ico,body,accent);
  }
  private order(b: Block, delta: number) {
    const list = [...this.prefs.summary];
    const from = list.indexOf(b);
    if (from < 0 || !list[from+delta]) return;
    [list[from],list[from+delta]] = [list[from+delta],list[from]];
    this.change({summary:list});
  }
  private summary(c: Context) {
    const title = (b: Block) => this.t(blockTitles[b][0],blockTitles[b][1]);
    const selected = this.prefs.summary;
    const {spans,stacked}=homeLayout(this.prefs);
    return html`${!c.imports?.some(j=>j.kind==="recorder")&&c.history_status&&c.history_attention?html`<p class="callout" role="status">
      <a href=${tabPath("fiabilite")} @click=${(e:MouseEvent)=>this.goto(e,"fiabilite")}>${this.t("Import Home Assistant","Home Assistant import")}</a>
      · ${this.historyState(c.history_status)}${c.history_attention?html` · ${this.t("Voir les périodes à vérifier","See periods to review")}`:nothing}</p>`:nothing}
       <details class="personalize"><summary>${icon("mdi:tune-variant")} ${this.t("Personnaliser","Customize")}</summary>
       <div class="custom-list">${repeat([...selected,...available.filter(b => !selected.includes(b))], b => b, (b,i) => html`
        <div class="tools" data-block=${b}>${this.toggle(title(b),selected.includes(b),v => this.change({summary:v?[...selected,b]:selected.filter(k => k!==b)}))}
          ${selected.includes(b)?this.select(this.t("Largeur","Width"),this.prefs.widths[b]??0,
            [[0,this.prefs.widths[b]?"Auto":`Auto · ${spans[i]}/12`],...sizes(b).map((n):[number,string]=>[n,`${n}/12`])],
            n=>this.change({widths:{...this.prefs.widths,[b]:n||undefined}})):nothing}
          ${selected.includes(b)?html`<button aria-label="${this.t("Monter","Move up")} ${title(b)}" ?disabled=${i===0} @click=${() => this.order(b,-1)}>↑</button>
            <button aria-label="${this.t("Descendre","Move down")} ${title(b)}" ?disabled=${i===selected.length-1} @click=${() => this.order(b,1)}>↓</button>`:nothing}</div>`)}
      </div>${this.select(this.t("Couleurs des comparaisons","Comparison colors"),this.prefs.indicators,[
        ["arrows",this.t("Flèches et pourcentages","Arrows and percentages")],
        ["amounts",this.t("Montants","Amounts")],["neutral",this.t("Neutre","Neutral")],
      ],indicators=>this.change({indicators}))}
      ${this.savedGrid?html`<button @click=${()=>{this.savedGrid=undefined;this.change({});}}>${this.t("Adopter cette disposition","Keep layout")}</button>
        <button @click=${()=>{const grid=this.savedGrid;this.savedGrid=undefined;this.change(grid!);}}>${this.t("Revenir à ma disposition","Restore my layout")}</button>`:
        html`<button @click=${()=>{
          this.savedGrid={summary:selected,widths:this.prefs.widths};
          this.change({summary:["today","power","month","tariff","devices"],widths:{today:6,month:4,tariff:4,devices:4}});
        }}>${this.t("Essayer l’accueil simplifié","Try simplified home")}</button>`}
       <button @click=${() => this.change({summary:[...blocks],widths:{}})}>${this.t("Restaurer la disposition","Restore layout")}</button></details>
      <div class="tiles ${stacked?"stacked":""}">${repeat(selected,b=>b,(b,i)=>html`<div class="slot ${b}" style="--span:${spans[i]}">${this.showBlock(b,c)}</div>`)}</div>`;
  }
  private historyState(status:string) {
    return ({
      running:this.t("En cours","Running"),paused:this.t("En pause","Paused"),
      failed:this.t("Interrompu : relancez depuis les options","Failed: restart in options"),
      complete:this.t("Terminé","Finished"),
      active:this.t("En cours","Running"),
      interrupted:this.t("Interrompu · rechargez l’intégration pour reprendre","Interrupted · reload the integration to resume"),
      cancelled:this.t("Annulé","Cancelled"),
      success:this.t("Terminé","Finished"),
      partial:this.t("Terminé avec des données partielles","Finished with partial data"),
    } as Record<string,string>)[status] ?? missing(this.l);
  }
  private historyDetails(rows:Record<string,HistorySource>, c:Context, previous=false) {
    const l=this.l, reasons:Record<string,string>={
      not_selected:this.t("Non sélectionnée","Not selected"),
      unsupported_measurement:this.t("Type de mesure non importé","Measurement type not imported"),
      unsupported_statistics:this.t("Statistique non prise en charge","Unsupported statistics"),
      no_history:this.t("Pas d’historique détecté","No history detected"),
      identity_limit:this.t("Période bloquée par la borne d’identité","Period restricted by identity boundary"),
      identity_changed:this.t("Identité ou série modifiée","Identity or series changed"),
      no_closed_days:this.t("Aucun jour clos à relire","No closed day to scan"),
      invalid_statistics:this.t("Pas de paire horaire admissible","No eligible hourly pair"),
      pending:this.t("Traitement non terminé","Processing not finished"),
      partial:this.t("Import partiel","Partial import"),
      imported:this.t("Intervalles importés","Intervals imported"),
      rejected_snapshot:this.t("Nouvelle lecture écartée, données existantes conservées","New read rejected; existing data kept"),
    };
    const priority = (role:string)=>role==="energy"?0:role.startsWith("tariff:")?1:role.startsWith("equipment:")?2:3;
    const ordered=Object.entries(rows).sort(([,a],[,b])=>priority(a.role)-priority(b.role));
    const row=([key,r]:[string,HistorySource])=>{
         const s=c.sources.find(s=>s.epoch===Number(key.split(":")[0]));
         const proof=r.identity_proof==="declared_replacement"?this.t("Remplacement déclaré","Declared replacement"):
           r.identity_proof==="administrator"?this.t("Continuité déclarée","Continuity attested"):this.t("Borne du registre","Registry boundary");
          return html`<div class="import-row"><b>${sourceName(s,l)}${r.tariff_day?" · Tempo 06 h–06 h":""}</b>
            <span>${chip(reasons[r.reason]??missing(l),r.reason==="imported"?"var(--success-color,#357d3d)":
              r.reason==="partial"?"var(--warning-color,#e4a344)":"var(--disabled-text-color,#777)")}</span>
           ${r.retained_first&&r.retained_last?html`<span>
             ${civilDate(r.retained_first,l)} – ${civilDate(r.retained_last,l)} ·
             ${(r.written_days??0)+(r.unchanged_days??0)} ${this.t("jours avec données retenues","days with data kept")}
             ${r.reason==="imported"?this.t(" · Couverture complète sur la période relue"," · Full coverage for the reread period"):
             r.reason==="partial"?this.t(" · Couverture partielle"," · Partial coverage"):nothing}
            </span>`:html`<span>—</span>`}
           ${r.earlier_excluded?html`<small>${this.t("Des dates plus anciennes restent protégées.",
             "Earlier dates remain protected.")}</small>`:nothing}
           <details><summary>${this.t("Détail des lectures et des écritures","Read and write details")}</summary>
          ${r.first && r.last?html`<small>${this.t("Lecture","Read")} · ${civilDate(r.first,l)} – ${civilDate(r.last,l)} ·
            ${r.complete_days} ${this.t("jours complets","complete days")} · ${r.partial_days} ${this.t("partiels","partial")}
              · ${fmt(r.kwh,"kWh",l,3)} · ${proof}</small>`:nothing}
          ${r.retained_first&&r.retained_last?html`<small>${this.t("Retenu","Kept")} · ${civilDate(r.retained_first,l)} –
            ${civilDate(r.retained_last,l)} · ${fmt(r.retained_kwh,"kWh",l,3)} ·
            ${r.written_days??0} ${this.t("jours écrits","days written")} · ${r.unchanged_days??0} ${this.t("inchangés","unchanged")}</small>`:nothing}
          ${r.rejected_days?html`<small>${r.rejected_days} ${this.t("jours relus mais écartés","days reread but rejected")}</small>`:nothing}
          ${r.latest_statistic?html`<small>${this.t("Dernière statistique détectée","Latest statistic detected")} · ${civilDate(r.latest_statistic,l)}</small>`:nothing}
           ${r.identity_since?html`<small>${proof} · ${clock(r.identity_since,l,c.zone,true,true)}</small>`:nothing}
          ${r.earlier_excluded?html`<small>${this.t("Les statistiques antérieures à cette borne ne sont pas importées.",
            "Statistics before this boundary are not imported.")}</small>`:nothing}
          ${r.missing_days?html`<small>${r.missing_days} ${this.t("jours sans intervalle","days without intervals")}
            ${r.gaps?.map(([a,b])=>html` · ${civilDate(a,l)}${b!==addDays(a,1)?` – ${civilDate(addDays(b,-1),l)}`:""}`)}
            ${r.gaps_truncated?this.t(" · Liste incomplète"," · Partial list"):nothing}</small>`:nothing}</details></div>`;
    };
    const unselected=ordered.filter(([,r])=>r.reason==="not_selected");
    return html`<details><summary>${previous?this.t("Bilans conservés des autres sources","Retained reports for other sources"):
      this.t("Bilan par source","Report by source")}</summary>
      <p class="quiet">${this.t("Les jours statistiques complets ne sont pas des jours de mesure vérifiée. Le calcul du total peut encore être en attente.",
        "Complete statistical days are not verified measurement days. The combined total may still be recalculating.")}</p>
      <p>${this.recoveryLink()}</p>
      ${ordered.filter(([,r])=>r.reason!=="not_selected").map(row)}
      ${unselected.length?html`<details><summary>${this.t("Sources non sélectionnées","Unselected sources")} (${unselected.length})</summary>
        ${unselected.map(row)}</details>`:nothing}</details>`;
  }
  private recoveryLink(day?:string,last=day){
    if(this.context?.mode==="enedis")return this.active==="fiabilite"?nothing:link("fiabilite",this.t("Vérifier la passerelle","Check gateway"));
    const dates=day&&last?`&day=${encodeURIComponent(day)}&last=${encodeURIComponent(last)}`:"";
    return html`<a class="button action" href=${"/eleconomy/configuration?task=history"+dates}>${this.t("Relire les relevés Home Assistant","Recover Home Assistant readings")}${day?` · ${civilDate(day,this.l)}`:""}${last&&last!==day?` – ${civilDate(last,this.l)}`:""}</a>`;
  }
  private dateControls(offset: number, set: (v:number)=>void, text: string, disabled = false) {
    return html`<button aria-label=${this.t("Période précédente","Previous period")} ?disabled=${disabled} @click=${() => set(offset-1)}>‹</button>
      <b class="quiet">${text}</b><button aria-label=${this.t("Période suivante","Next period")} ?disabled=${disabled||offset>=0} @click=${() => set(offset+1)}>›</button>
      <button ?disabled=${offset===0||disabled} @click=${() => set(0)}>${this.t("Période actuelle","Current period")}</button>`;
  }
  private periodTools(c:Context,device=false){
    const l=this.l, period=device?this.prefs.equipmentPeriod:this.prefs.period;
    const span=device?this.equipmentRange(c.today):this.range(c);
    const offset=device?this.deviceOffset:this.offset;
    const clear=()=>{
      if(!device&&location.search)history.replaceState(history.state,"",location.pathname);
      this.reference="";this.archivedScope="";
    };
    const choose=(p:Period)=>{
      if(p===period)return;
      clear();
      if(device&&p!=="billing"){this.deviceOffset=0;this.change({equipmentPeriod:p});}
      else {this.offset=0;this.change({period:p});}
    };
    const button=(key:Period)=>html`<button data-period=${key} aria-pressed=${key===period}
      @click=${()=>choose(key)}>${labelOf(key,l)}</button>`;
    return html`<div class="tools periods" role="group" aria-label=${this.t("Période","Period")}>
        <div class="quick-period">${periods.slice(0,4).map(button)}</div>
        ${button("custom")}${!device&&c.billing?.start?button("billing"):nothing}
        ${!device?html`<button @click=${()=>{this.calendarMode=true;void this.fetchPage();}}>${this.t("Calendrier","Calendar")}</button>`:nothing}
        <div class="date-nav">${this.dateControls(period==="custom"?(span.end>c.today?0:-1):offset,v=>{
          clear();
          if(period==="custom"){
            const n=dayCount(span)*(v<(span.end>c.today?0:-1)?-1:1);
            const start=addDays(span.start,n);
            this.change({custom:{start:start>c.today?addDays(c.today,1-dayCount(span)):start,
              end:start>c.today?addDays(c.today,1):addDays(span.end,n)}});
          }else{if(device)this.deviceOffset=v;else this.offset=v;void this.fetchPage();}
        },civilLabel(span,l),period==="billing")}</div>
        ${period === "custom" ? html`<form class="tools" @submit=${(e:SubmitEvent) => {
          e.preventDefault();
          const form = new FormData(e.target as HTMLFormElement);
          const last=String(form.get("end"));
          const next = {start:String(form.get("start")),end:addDays(last,1)};
          if (!validRange(next) || last > c.today) {
            const end = (e.target as HTMLFormElement).elements.namedItem("end") as HTMLInputElement;
            end.setCustomValidity(this.t("Plage valide de 1 à 366 jours requise.","A valid 1–366 day range is required."));
            end.reportValidity();
          } else {clear();this.change({custom:next});}
        }} @input=${(e:Event) => {
          ((e.currentTarget as HTMLFormElement).elements.namedItem("end") as HTMLInputElement).setCustomValidity("");
        }}>
          <label>${this.t("Début","Start")}<input name="start" type="date" required .value=${span.start}></label>
          <label>${this.t("Dernier jour inclus","Last day included")}<input name="end" type="date" required max=${c.today} .value=${span.end>c.today?c.today:addDays(span.end,-1)}></label>
          <button type="submit">${this.t("Appliquer","Apply")}</button>
        </form>` : nothing}
      </div>`;
  }
  private history(c: Context) {
    const l=this.l;
    if(this.calendarMode)return this.calendar(c);
    const span=this.range(c);
    const range=validRange(span)&&observedRange(span,c.today);
    const good=range&&validRange(range),fixedDay=this.prefs.period==="day";
    const cmp=this.prefs.compare?this.reads.read<Comparison>("history-comparison").data:undefined;
    return html`<div class="section-stack">${this.periodTools(c)}
      ${good?wait(this.reads.read<Timeline>("history"),l,v => {
         const gap=v.recovery_gap;
        return html`
        <div class="split history-totals">${metric(this.t("Dépenses","Spending"),"mdi:wallet-outline",v.summary,cmp,c,l,"€",false,false,undefined,false)}
          ${metric(this.t("Consommation","Consumption"),"mdi:flash-outline",v.summary,cmp,c,l,"kWh",false,false,undefined,false)}</div>
         ${gap?html`<div class="tools">${this.t("Relevés absents ou partiels","Missing or partial readings")}
           ${this.recoveryLink(gap.start,gap.last)}</div>`:nothing}
         ${rowFinanceHelp(v.summary,"total",l,c,undefined,!gap)}
          ${recorderEstimate(v.statistical_reference,l)}
        <section class="tile"><div class="tools">${this.units()}${this.compareToggle()}
        ${this.prefs.compare?html`${this.select(this.t("Référence","Reference"),this.historyLag,[
          ["previous",this.t("Période précédente","Previous period")],["year",this.t("Même période N−1","Same period last year")],
          ["custom",labelOf("custom",l)]],v=>{this.historyLag=v;void this.fetchPage();})}
          ${this.historyLag==="custom"?html`<label>${this.t("Début de référence","Reference start")}
            <input type="date" max=${addDays(range.start,-dayCount(range))} .value=${this.reference||addDays(range.start,-dayCount(range))}
            @change=${(e:Event)=>{const input=e.target as HTMLInputElement;if(input.reportValidity()){this.reference=input.value;void this.fetchPage();}}}></label>`:nothing}`:nothing}
        ${this.exportButton(c,range)}</div>${this.timeline(v,"history-comparison")}
        <details><summary>${this.t("Présentation du graphique","Chart settings")}</summary>${this.graphTools(false)}</details>
        ${v.summary.trans_civil?.length?html`<small>${this.t("Blocs traversant minuit inclus sans ventilation journalière.","Cross-midnight blocks included without daily allocation.")}</small>`:nothing}
        </section><div class="split"><section class="tile">
        <h3>${civilLabel(range,l)}</h3>${splitBill(v.summary,l,undefined,true,c.zone)}
        ${v.summary.daily_kwh!=null?html`<p>${this.t("Par jour","Daily average")} · ${precision(v.summary.daily_kwh,"kWh",l)}
           ${v.summary.daily_total!=null?` · ${precision(v.summary.daily_total,"€",l)}`:""}</p>`:nothing}
         ${this.breakdown(v.summary)}
         ${curveView(v.curve,l,c.zone,fixedDay&&c.mode!=="local"&&span.start<c.today)}
        </section>${this.prefs.compare?tile(this.t("Comparaison","Comparison"),"mdi:compare-horizontal",
          wait(this.reads.read<Comparison>("history-comparison"),l,r=>comparisonView(r,l,c.zone,this.prefs.indicators,true))):nothing}</div>
       `;}):html`<p class="quiet">${this.t("Aucune période constatée disponible pour ce choix.","No observed period available for this choice.")}</p>`}
       </div>`;
  }
  private exportButton(c:Context,span:Range) {
    const download=async()=>{
      const request=ui("csv",{entry_id:c.entry_id,...span,language:this.l.startsWith("fr")?"fr":"en"});
      this.reads.drop("csv");
      const result=await this.reads.load<{csv:string;filename:string}>("csv",request);
      if (!result || this.active!=="historique" || this.context?.entry_id!==c.entry_id) return;
      const url=URL.createObjectURL(new Blob(["\ufeff",result.csv],{type:"text/csv;charset=utf-8"}));
      const anchor=document.createElement("a");
      anchor.href=url;anchor.download=result.filename;anchor.click();
      window.setTimeout(()=>URL.revokeObjectURL(url),2000);
      this.reads.drop("csv");
    };
    const state=this.reads.read("csv").state;
    return html`<button @click=${()=>void download()}>${this.t("Exporter en CSV","Export CSV")}</button>
      ${state==="error"?html`<span role="alert">${this.t("Export indisponible","Export unavailable")}</span>`:nothing}`;
  }
  private calendar(c:Context) {
    const l=this.l, span=rangeFor(c.today,"month",this.calendarOffset);
    return html`<div class="section-stack"><section class="tile">
      <h2>${this.t("Calendrier énergétique","Energy calendar")}</h2><div class="tools">
      <button @click=${()=>{this.calendarMode=false;void this.fetchPage();}}>${this.t("Graphiques","Charts")}</button>
      ${this.dateControls(this.calendarOffset,v=>{this.calendarOffset=v;this.calendarDay="";void this.fetchPage();},
        civilLabel(span,l,"month"))}${this.units()}
      ${this.exportButton(c,observedRange(span,c.today))}</div>
      ${wait(this.reads.read<CalendarMonth>("calendar"),l,v=>html`
        ${calendarView(v,this.prefs.unit,l,this.calendarDay,d=>{this.calendarDay=d;void this.fetchPage();})}
        ${this.calendarDay?wait(this.reads.read<CalendarDetail>("calendar_detail"),l,d=>html`
          <h3>${labelDate(this.calendarDay,l)}</h3>${splitBill(d.row,l,undefined,true,c.zone)}
          ${this.breakdown(d.row)}
          <p class="quiet">${labelOf(d.row.status??"unavailable",l)} · ${labelOf(d.row.origin??"unavailable",l)}
            ${d.row.quality?` · ${labelOf(d.row.quality,l)}`:""}</p>
          ${this.calendarDay<c.today&&(d.row.kwh==null||d.row.kwh_status==="partial")?this.recoveryLink(this.calendarDay):nothing}
          ${deviceRows(d.devices,c,l)}
           ${d.bars.length?this.timeline({summary:d.row,bars:d.bars,resolution:"half"}):nothing}
            ${curveView(d.curve,l,c.zone,c.mode!=="local"&&this.calendarDay<c.today)}
        `):nothing}
        <details><summary>${this.t("Bilan mensuel","Monthly report")}</summary>
          <p class="quiet">${v.month_closed?this.t("Mois clos · vérifier la couverture","Closed month · check coverage"):
            this.t("Mois en cours · bilan provisoire","Current month · provisional report")}</p>
          ${splitBill(v.summary,l,undefined,true,c.zone)}${this.breakdown(v.summary)}
          ${comparisonView(v.comparison,l,c.zone,this.prefs.indicators)}
          ${v.budget_goal!=null?definitions([[this.t("Budget mensuel","Monthly budget"),precision(v.budget_goal,"€",l)],
             [this.t("Dépenses du mois (provisoires)","Month-to-date costs (provisional)"),precision(v.budget_actual,"€",l)]]):nothing}
           <p class="quiet">${this.t("Principaux équipements, jours clos","Top devices, closed days")} · ${civilLabel({start:v.start,end:v.device_end},l)}</p>
          ${deviceRows(v.devices,c,l)}
          ${!v.month_closed && this.reads.read<Background>("background").data?.watts!=null?
            html`<h4>${this.t("Consommation de fond récente","Recent background consumption")}</h4>
            ${backgroundView(this.reads.read<Background>("background").data!,l)}`:nothing}
        </details>
        ${c.sources.some(s=>s.role==="temperature")?html`<details><summary>${this.t("Température extérieure","Outdoor temperature")}</summary>
          ${climateView(v.days,l)}</details>`:nothing}
      `)}</section></div>`;
  }
  private breakdown(row: Row) {
    const cats = new Set([...Object.keys(row.categories_kwh ?? {}),...Object.keys(row.category_cost ?? {})]);
    return cats.size ? html`<details><summary>${this.t("Ventilation tarifaire connue","Known tariff breakdown")}</summary>${definitions([...cats].map(c => [
      labelOf(c,this.l),`${precision(row.categories_kwh?.[c],"kWh",this.l)} · ${precision(row.category_cost?.[c],"€",this.l)}${
        num(row.kwh)&&row.categories_kwh?.[c]!=null&&!row.partition_excess_kwh?` · ${fmt(100*Number(row.categories_kwh[c])/Number(row.kwh),"%",this.l,1)}`:""}`,
    ]))}</details>` : nothing;
  }
  private cancelImport() {
    this.importGeneration++;
    this.importOpen=false;
    this.importing=false;
    this.importPreview=undefined;
    this.importName="";
    this.importMessage="";
    this.requestUpdate();
  }
  private async importFile(event:SubmitEvent,c:Context) {
    event.preventDefault();
    const form=event.currentTarget as HTMLFormElement, api=this.hass;
    if (this.importing || !api?.callApi || !api.user?.is_admin) return;
    const input=new FormData(form), file=input.get("file"), meter=String(input.get("meter")??"");
    const confirm=(event.submitter as HTMLButtonElement|null)?.value==="commit";
    const receipt=confirm?this.importPreview?.receipt:undefined;
    if (!(file instanceof File) || !file.size || file.size>6*1024*1024
        || !/^[0-9]{14}$/.test(meter) || !input.has("attested") || (confirm&&!receipt)) {
      this.importMessage=this.t("Vérifiez le fichier (6 Mio maximum), le PRM et l’attestation.",
        "Check the file (6 MiB maximum), meter ID and attestation.");
      this.requestUpdate();
      return;
    }
    this.importing=true;
    this.importMessage="";
    const generation=this.importGeneration;
    this.requestUpdate();
    try {
      const encoded=await new Promise<string>((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(String(reader.result).split(",",2)[1]??"");
        reader.onerror=reject;
        reader.readAsDataURL(file);
      });
      if (generation!==this.importGeneration || !this.visible()) return;
      const result=await api.callApi<ImportResult>("POST","eleconomy/history_import",{
         entry:c.entry_id,csv:encoded,meter,attested:true,correct:input.has("correct"),...(receipt?{receipt}:{}),
        ...(/^historique_conso_\d{14}_\d{4}-\d{2}-\d{2}\.csv$/.test(file.name)?{filename:file.name}:{}),
      });
      if (generation!==this.importGeneration) return;
      this.importPreview={...result,correct:input.has("correct")};
      this.importName=file.name;
      if (confirm) {
        form.reset();
        void this.fetchPage(true);
      }
    } catch (error) {
      if (generation!==this.importGeneration) return;
      this.importPreview=undefined;
      const status=(error as {status?:number}|null)?.status;
      this.importMessage=status===409?this.t("L’état a changé ou un import est en cours. Refaites l’aperçu.",
        "The history changed or an import is in progress. Preview the file again."):
        this.t("Import non confirmé. Vérifiez le format et le compteur, puis refaites l’aperçu.",
          "Import not confirmed. Check the format and meter, then preview again.");
    } finally {
      if (generation===this.importGeneration) {this.importing=false;this.requestUpdate();}
    }
  }
  private fileImport(c:Context) {
    if (c.scope!=="grid_import" || c.zone!=="Europe/Paris") return nothing;
    const p=this.importPreview, l=this.l;
    const days=(n:number)=>`${n} ${n===1?this.t("jour","day"):this.t("jours","days")}`;
    return html`<section class="tile import-tile">
      ${!this.importOpen?html`<button @click=${()=>{this.importOpen=true;this.requestUpdate();}}>
        ${this.t("Importer un historique Enedis","Import Enedis history")}</button>`:html`
      <h2>${this.t("Importer un historique Enedis","Import Enedis history")}</h2>
      <p class="quiet">${this.t("CSV de soutirage : journalier, courbe avec début et fin ou fichier Conso Downloader d’origine. Traitement local.",
        "Grid import CSV: daily totals, a curve with explicit start and end, or an original Conso Downloader file. Processed locally.")}
        <a href="https://www.enedis.fr/jaccede-mes-donnees-de-consommation-et-de-production-delectricite" target="_blank" rel="noopener noreferrer">
          ${this.t("Récupérer ses données chez Enedis","Download data from Enedis")}</a></p>
       <form id="file-import" @submit=${(e:SubmitEvent)=>void this.importFile(e,c)}
        @change=${()=>{this.importPreview=undefined;this.importMessage="";this.requestUpdate();}}>
        <fieldset ?disabled=${this.importing}><div class="tools">
          <label>${this.t("Fichier CSV","CSV file")} <input name="file" type="file" accept=".csv,text/csv" required></label>
          <label>${this.t("PRM du compteur · 14 chiffres","Meter ID (PRM) · 14 digits")} <input name="meter" type="password" inputmode="numeric"
            autocomplete="off" maxlength="14" pattern="[0-9]{14}" required></label></div>
           <label><input name="attested" type="checkbox" required>
             ${this.t("J’atteste que ce fichier décrit le soutirage de ce compteur.","I confirm this file describes grid import for this meter.")}</label>
           <label><input name="correct" type="checkbox">
             ${this.t("Autoriser la correction des jours déjà importés depuis un fichier du même type.",
               "Allow correction of days already imported from the same file type.")}</label>
          <div class="tools"><button type="submit" value="preview">${this.t("Analyser sans écrire","Preview without writing")}</button>
            <button type="button" @click=${()=>this.cancelImport()}>${this.t("Fermer","Close")}</button></div>
        </fieldset>
      </form>
      ${this.importing?html`<p aria-live="polite">${this.t("Traitement…","Processing…")}</p>`:nothing}
      ${this.importMessage?html`<p role="alert">${this.importMessage}</p>`:nothing}
      ${p?html`<div aria-live="polite" class="import-result">
        <h3>${p.imported==null?this.t("Aperçu de l’import","Import preview"):this.t("Résultat de l’import","Import result")}</h3>
         <p class="wrap"><b>${p.format==="conso_downloader"?"Conso Downloader":this.importName}</b> · ${civilDate(p.first,l)}${p.first!==p.last?` – ${civilDate(p.last,l)}`:""}</p>
         ${definitions([
           [this.t("Consommation du fichier","Consumption in file"),precision(p.kwh,"kWh",l,5)],
           [p.correct?(p.imported==null?this.t("Jours à traiter","Days to process"):this.t("Jours traités","Days processed")):
             p.imported==null?this.t("Données à importer","Data to import"):this.t("Données importées","Imported data"),
             `${days(p.imported??p.new)} · ${precision(p.new_kwh,"kWh",l,5)}`],
           ...(p.kind==="curve"?[[this.t("Intervalles dans le fichier pour ces jours","Intervals in the file for these days"),
             p.new_intervals]] as [string,number][]:[]),
           [this.t("Jours manquants / incomplets","Missing / incomplete days"),`${p.gaps} / ${p.partial_days}`],
           [this.t("Jours déjà présents à l’identique","Days already present with matching values"),p.duplicate+p.redundant],
           [this.t("Jours en conflit (ignorés)","Conflicting days (skipped)"),p.conflict],
           [this.t("Identité du compteur","Meter identity"),p.identity==="user_attestation"?this.t("Attestée, non vérifiée dans le fichier","Attested, not verified in the file"):
             this.t("Identifiant du fichier concordant ; authenticité non vérifiée","File meter ID matches; authenticity unverified")],
         ])}
         ${p.conflict_days.length?html`<p class="callout">${this.t("Premiers conflits","First conflicts")} :
           ${p.conflict_days.map(d=>civilDate(d,l)).join(" · ")}</p>`:nothing}
          ${p.correct?html`<p class="callout" role="alert">${this.t("Correction autorisée : des jours déjà importés par fichier du même type peuvent être remplacés.",
            "Corrections allowed: days previously imported from the same file type may be replaced.")}</p>`:
            html`<p>${this.t("Les données existantes sont conservées.","Existing data is kept.")}</p>`}
         ${p.kind==="curve"?html`<p class="quiet">${this.t("Selon leur âge, les intervalles sont regroupés ou seul le total de la journée est conservé.",
           "Depending on their age, intervals are grouped or only the daily total is kept.")}</p>`:nothing}
         <details><summary>${this.t("Détails du fichier et des recoupements","File and overlap details")}</summary>${definitions([
           [this.t("Format CSV","CSV format"),`${p.kind==="daily"?this.t("Journalier","Daily totals"):this.t("Courbe","Load curve")} · ${p.encoding}`],
           [this.t("Jours / intervalles du fichier","Days / intervals in file"),`${p.days} / ${p.intervals}`],
          [this.t("Résolution native","Native resolution"),p.resolution_min==null?labelOf("day",l):
            p.resolution_min===p.resolution_max?`${p.resolution_min/60e6} min`:
            `${p.resolution_min/60e6}–${(p.resolution_max??p.resolution_min)/60e6} min`],
          [this.t("Jours déjà enregistrés","Days already recorded"),p.existing],
          [this.t("Jours aussi présents en local, non fusionnés","Days also present locally, not merged"),p.local_overlap],
           [this.t("Doublons du fichier / concordances avec la passerelle","Repeated imports / matches with gateway data"),`${p.duplicate} / ${p.redundant}`],
          [this.t("Lignes identiques ignorées","Identical lines ignored"),p.duplicate_rows],
         ])}</details>
         ${p.receipt&&p.new?html`<button class="action" type="submit" form="file-import" value="commit" data-import-confirm ?disabled=${this.importing}>
           ${p.correct?this.t("Importer avec corrections","Import with corrections"):this.t("Importer uniquement les nouvelles données","Import new data only")}</button>`:nothing}
      </div>`:nothing}`}
    </section>`;
  }
  private async archivePage(c: Context) {
    const page = await this.reads.load<{assets:Record<string,Asset>;next_before:number|null}>("assets",
      {type:"eleconomy/history",entry_id:c.entry_id,assets:true,...(this.archiveCursor ? {assets_before:this.archiveCursor} : {})},true);
    if (!page || this.active !== "equipements" || this.context?.entry_id !== c.entry_id) return;
    this.archive = [...this.archive,...Object.values(page.assets).filter(a => a.closed !== null &&
      a.role.startsWith("equipment:") && !c.sources.some(s=>s.scope===a.scope))];
    this.archiveCursor=page.next_before;
  }
  private equipment(c: Context) {
    const l = this.l;
    const span = this.equipmentRange(c.today);
    const body = this.reads.read<Equipment>("equipment");
    const appearance = this.prefs.appearance;
    const visibleId = this.detail;
    const data=body.data, detail=data?.detail;
    const group=visibleId?.startsWith("room:")||visibleId?.startsWith("category:");
    const title=visibleId&&(group?visibleId.slice(visibleId.indexOf(":")+1):appearance[visibleId]?.name || sourceName(c.sources.find(s=>s.scope===visibleId),l));
    const members=[...Object.entries(data?.groups.room??{}),...Object.entries(data?.groups.category??{})];
    const filterable=c.sources.filter(s=>s.role.startsWith("equipment:")).length>1;
    const searchLabel=this.t("Rechercher par nom","Search by name");
    const field=visibleId?data?.metadata[visibleId]:undefined;
    const display = (id: string, patch: Appearance) => this.change({appearance:{...appearance,[id]:{...appearance[id],...patch}}});
    const pastScope = this.archivedScope;
    return html`<div class="section-stack">
      ${this.periodTools(c,true)}
      ${staleNote(body,l)}
      ${visibleId?html`<section class="tile device-sheet"><header class="tile-heading"><h2>${icon(appearance[visibleId]?.icon??"mdi:power-plug-outline")} ${title}</h2>
        <button @click=${()=>this.navigate(tabPath("equipements"))}>${this.t("Fermer","Close")}</button></header>
        ${detail?html`<p class="quiet">${[field?.room,field?.category].filter(Boolean).join(" · ")}</p>
        <div class="money"><strong class="amount">${precision(detail.summary.energy,"€",l)}</strong>
          ${indicator(data?.comparisons?.[visibleId],"€",c,l)}</div>
        <p>${precision(detail.summary.kwh,"kWh",l)} · ${labelOf(detail.summary.status,l)}</p>
        ${definitions([
          [this.t("Part du site","Site share"),fmt(data?.shares?.[visibleId],"%",l,2)],
          [this.t("Coût moyen","Average cost"),precision(detail.summary.average,"€/kWh",l,4)],
          [this.t("Jours avec coût complet","Days with complete cost"),`${detail.summary.complete_days}/${detail.summary.expected_days}`],
        ])}
         ${recorderEstimate(detail.statistical_reference,l)}
         ${this.units()}${this.timeline(detail,undefined,true)}${this.breakdown(detail.summary)}`:
          html`<p>${body.state==="loading"?this.t("Chargement…","Loading…"):missing(l)}</p>`}</section>`:nothing}
      ${data&&(data.share!=null||data.tracked?.energy!=null||data.tracked?.kwh!=null)?html`<div class="split tracked">
        ${metric(this.t("Équipements suivis","Tracked devices"),"mdi:power-plug-outline",data.tracked??{},data.comparison,c,l,"€",true,true)}
        ${tile(this.t("Part de la consommation suivie","Tracked consumption share"),"mdi:chart-donut",html`
          <div class="amount">${fmt(data.share,"%",l,1)}</div>
          ${data.share!=null?html`<progress max="100" .value=${Number(data.share)} aria-label=${tabsText(2,l)}></progress>`:nothing}
          <p class="quiet">${Object.keys(data.devices).length} ${tabsText(2,l).toLowerCase()} · ${data.untracked_kwh!=null?
            `${this.t("Non suivie","Untracked")} : ${precision(data.untracked_kwh,"kWh",l)}`:
            data.attribution_status==="attested"?this.t("Couverture incomplète ou incompatible","Incomplete or incompatible coverage"):labelOf(data.attribution_status,l)}</p>`)}
      </div>`:nothing}
      <section class="tile inventory"><header class="tile-heading"><h2>${this.t("Appareils","Devices")}</h2>${manageLink(l,c.sources.some(s=>s.role.startsWith("equipment:"))?this.t("Gérer les sources","Manage sources"):this.t("Ajouter un appareil","Add a device"),"devices")}</header>
        <div class="device-tools">
          ${filterable?html`<input type="search" aria-label=${searchLabel} placeholder=${searchLabel} maxlength="80"
            .value=${this.deviceSearch} @input=${(e:Event)=>{this.deviceSearch=(e.target as HTMLInputElement).value;}}>`:nothing}
          <div class="unit-switch">${this.units()}</div>
          ${this.select(this.t("Présentation","Presentation"),this.prefs.devices,[["bars",this.t("Barres","Bars")],["cards",this.t("Cartes","Cards")],["ring",this.t("Anneau","Ring")],["list",this.t("Liste","List")]],v=>this.change({devices:v}))}
          ${this.select(this.t("Regrouper par","Group by"),this.prefs.group,[["device",this.t("Appareils","Devices")],["room",this.t("Pièces","Rooms")],["category",this.t("Catégories","Categories")]],v=>{this.groupFilter="";this.change({group:v});})}
           ${this.select(this.t("Classer par","Sort by"),this.prefs.rank,[["auto",this.t("Automatique","Automatic")],
              ["cost",this.t("Coût","Cost")],["energy",this.t("Consommation","Consumption")],["name",this.t("Nom","Name")],["change",this.t("Évolution","Change")]],v=>this.change({rank:v}))}</div>
         ${filterable?html`<details class="filters"><summary>${icon("mdi:filter-variant")} ${this.t("Filtres","Filters")}
           ${this.deviceAvailability==="known"?this.t(" · Valeur connue"," · Known value"):
             this.deviceAvailability==="missing"?this.t(" · Valeur inconnue"," · Unknown value"):""}
           ${this.groupFilter&&members[Number(this.groupFilter)]?` · ${members[Number(this.groupFilter)][0]}`:""}</summary><div class="tools">
          ${this.select(this.t("Données","Data"),this.deviceAvailability,[["all",this.t("Toutes","All")],
            ["known",this.t("Valeur connue","Known value")],["missing",this.t("Valeur inconnue","Unknown value")]],v=>this.deviceAvailability=v)}
          ${members.length&&this.prefs.group==="device"?this.select(this.t("Groupe","Group"),this.groupFilter,[["",this.t("Tous","All")],
            ...members.map(([name],i):[string,string]=>[String(i),name])],v=>this.groupFilter=v):nothing}
         </div></details>`:nothing}
         ${this.deviceSearch||this.deviceAvailability!=="all"||this.groupFilter?html`<button @click=${()=>{
           this.deviceSearch="";this.deviceAvailability="all";this.groupFilter="";
         }}>${this.t("Effacer les filtres","Clear filters")}</button>`:nothing}
         ${wait(body,l,v => html`${devices(v,c,this.hass,l,{unit:this.prefs.unit,view:this.prefs.devices,group:this.prefs.group,rank:this.prefs.rank,
           appearance,search:this.deviceSearch,availability:this.deviceAvailability,
           filter:this.groupFilter?members[Number(this.groupFilter)]?.[1].members:undefined,pick:id=>{
             this.navigate(`${tabPath("equipements")}?asset=${encodeURIComponent(id)}`);this.scrollTop=0;
           }})}
          <p class="quiet">${this.t("Hors abonnement · groupes non cumulables","Excludes subscription · groups are not additive")}</p>
          ${v.unidentified ? this.unidentified(v.unidentified) : nothing}`
        )}
      </section>
      ${visibleId&&!group ? tile(appearance[visibleId]?.name || sourceName(c.sources.find(s=>s.scope===visibleId),l),"mdi:power-plug-outline",
        wait(this.reads.read<Device>("device"),l,v=>html`
          ${definitions([
            [this.t("Puissance actuelle","Current power"), powerText(v.power?.value,l)],
            [this.t("Débit de coût estimé","Estimated cost rate"), precision(v.eur_per_hour,"€/h",l)],
            [this.t("Part sur les jours clos du mois","Share over closed days of the month"),fmt(v.share_percent,"%",l,2)],
          ])}
          <details><summary>${this.t("Apparence sur ce navigateur","Appearance in this browser")}</summary>
            <div class="tools">
              <label>${this.t("Nom affiché","Display name")}<input maxlength="80" .value=${appearance[visibleId]?.name??""} @change=${(e: Event)=>display(visibleId,{name:(e.target as HTMLInputElement).value.trim()})}></label>
              <label>${this.t("Icône MDI","MDI icon")}<input maxlength="60" .value=${appearance[visibleId]?.icon??""} @change=${(e: Event)=>display(visibleId,{icon:safeIcon((e.target as HTMLInputElement).value)})}></label>
              <label>${this.t("Couleur","Color")}<input type="color" .value=${appearance[visibleId]?.color??"#14b8a6"} @input=${(e: Event)=>display(visibleId,{color:safeColor((e.target as HTMLInputElement).value)})}></label>
              ${this.toggle(this.t("Masquer de mes vues","Hide from my views"),appearance[visibleId]?.hidden===true,hidden=>display(visibleId,{hidden}))}
            </div></details>`)) : nothing}
      <section class="tile"><h3>${this.t("Configuration et archives","Configuration and archives")}</h3>
        <p class="quiet">${this.t("Un retrait conserve l’historique.","Removing a device retains its history.")}</p>
        ${Object.entries(appearance).filter(([,v])=>v.hidden).map(([id])=>html`<button @click=${()=>display(id,{hidden:false})}>${this.t("Réafficher","Show")} ${appearance[id]?.name||sourceName(c.sources.find(s=>s.scope===id),l)}</button>`)}
        <div class="tools">${manageLink(l)}
          <button @click=${()=>{this.past=!this.past;if(this.past&&this.archiveCursor===undefined)void this.archivePage(c);}}>${this.past?this.t("Fermer les archives","Close archive"):this.t("Voir les archives","Browse archive")}</button></div>
        ${this.past ? html`${this.archive.length ? this.select(this.t("Périmètre archivé","Archived scope"),pastScope,
          [["","—"],...[...new Map(this.archive.map(a=>[a.scope,a])).values()].map((a):[string,string]=>[a.scope,a.entity])],
          id=>{this.archivedScope=id;if(id)void this.reads.load("archived",{type:"eleconomy/finance",view:"history",entry_id:c.entry_id,scope:id,...span});}) :
          html`<p class="quiet">${this.archiveCursor===undefined?this.t("Lecture des archives…","Loading archive…"):this.t("Aucun équipement archivé sur cette page.","No archived device on this page.")}</p>`}
          ${this.archiveCursor?html`<button @click=${()=>void this.archivePage(c)}>${this.t("Plus ancien","Older")}</button>` : nothing}
          ${pastScope?wait(this.reads.read<{summary:Row;days:Row[]}>("archived"),l,v=>html`${financeRow(v.summary,l,false)}
            ${graph({bars:v.days,summary:v.summary,resolution:"day"},l,this.prefs.unit,false,this.prefs.labels,this.prefs.orientation)}`):nothing}
        `:nothing}
      </section>
    </div>`;
  }
  private unidentified(data: NonNullable<Equipment["unidentified"]>) {
    const l=this.l, rows=Object.entries(data);
    const conflicts=rows.filter(([,r])=>r.status==="inconsistent" && r.overlap_kwh!=null);
    const known=rows.filter(([,r])=>r.kwh!=null);
    return html`
      ${conflicts.length ? html`<div class="callout" role="status">
        <b>${this.t("Les équipements dépassent le compteur général","Device use exceeds the main meter")}</b>
        <p>${this.t("Consommation non identifiée indisponible sur les jours concernés.","Unidentified consumption is unavailable for those days.")}</p>
         ${definitions(conflicts.map(([day,r])=>[civilDate(day,l),precision(r.overlap_kwh,"kWh",l)]))}
         ${manageLink(l,this.t("Vérifier les groupes","Check groups"),"groups")}
      </div>`:nothing}
      ${known.length?html`<details><summary>${this.t("Consommation non identifiée · par jour","Unidentified consumption · by day")}</summary>
         ${definitions(known.map(([day,r])=>[civilDate(day,l),`${precision(r.kwh,"kWh",l)} · ${precision(r.energy,"€",l)} · ${labelOf(r.status,l)}`]))}
      </details>`:nothing}`;
  }
  private balance(s:Settlement) {
    const l = this.l;
    return definitions([
      [this.t("Présumé ou déclaré versé","Presumed or declared paid"),precision(s.paid,"€",l)],
      [this.t("Échéances futures","Future payments"),precision(s.planned,"€",l)],
      [this.t("Échéances remplacées","Replaced payments"),s.remaining_installments??"—"],
      [this.t("Reliquat d’arrondi","Rounding balance"),precision(s.rounding_balance,"€",l)],
    ]);
  }
  private simulate(c:Context, monthly:string, count:number, max:number, delay=0) {
    window.clearTimeout(this.simTimer);
    this.reads.drop("trial");
    this.sim=monthly;this.count=count;
    const value=monthly.replace(",",".");
    this.trialRequested=Number.isInteger(count)&&count>=1&&count<=24&&/^\d{1,7}(?:\.\d{1,8})?$/.test(value) && Number(value)<=max;
    if(!this.trialRequested) return;
    this.simTimer=window.setTimeout(()=>void this.reads.load("trial",ui("annual_trial",{entry_id:c.entry_id,monthly:value,count}),true),delay);
  }
  private annualTrial(a:Annual){
    if(this.count===undefined)return a;
    const trial=this.trialRequested?this.reads.read<Annual>("trial").data:undefined;
    return trial?.basis===a.basis?trial:undefined;
  }
  private annualSimulator(c:Context,a:Annual){
    const l=this.l,current=num(a.current),value=this.count===undefined?String(a.current??""):this.sim, count=this.count??a.count??0;
    const result=this.trialRequested?this.reads.read<Annual>("trial"):undefined;
    const trial=this.annualTrial(a);
    // Keep a single scale for every count, including one annual payment.
    const max=Math.min(1_000_000,Math.ceil(Math.max(100,(current??0)*2,num(a.total)??0)));
    const run=(n:string,k=count,delay=0)=>this.simulate(c,n,k,max,delay);
    return html`<details class="tile simulator">
      <summary>${this.t("Simulateur annuel","Annual simulator")}</summary>
      <p class="quiet">${civilLabel(a,l)} · ${this.t("Simulation théorique sans modification des paiements ni du cycle.","Theoretical simulation. Payments and cycle stay unchanged.")}</p>
      <p>${this.t("Dépenses annuelles estimées","Estimated annual spending")} · <b>${precision(a.total,"€",l)}</b></p>
      ${a.total==null?html`<p class="quiet">${this.t("Historique ou tarifs insuffisants pour prévoir une année.","Insufficient history or rates for an annual forecast.")}</p>`:nothing}
      <div class="money"><strong class="amount">${precision(value,"€",l)}</strong>
        ${trial?.difference!=null?html`<b>${Number(trial.difference)>0?"+":""}${precision(trial.difference,"€",l)}</b>`:nothing}</div>
      <div class="slider"><input aria-label=${this.t("Ajuster (€)","Adjust (€)")} type="range" min="0" max=${max} step="0.01"
        .value=${value} @input=${(e:Event)=>run((e.target as HTMLInputElement).value,count,200)}>
        ${current!=null?html`<i style="--at:${current/max}"></i>`:nothing}</div>
      ${current!=null?html`<small>┃ ${this.t("Mensualité actuelle","Current instalment")} · ${precision(current,"€",l)}</small>`:nothing}
      <form class="tools" @submit=${(e:SubmitEvent)=>{e.preventDefault();run(value);}}>
        <label>${this.t("Nombre de mensualités","Instalments")}<input type="number" min="1" max="24" step="1" required name="count"
          .value=${String(count||"")} @input=${(e:Event)=>run(value,Number((e.target as HTMLInputElement).value),200)}></label>
        <label>${this.t("Mensualité simulée (€)","Trial instalment (€)")}<input type="number" min="0" max=${max} step="any" required
          name="trial" .value=${value} @input=${(e:Event)=>run((e.target as HTMLInputElement).value,count,300)}></label>
        <button class="action">${this.t("Simuler sans enregistrer","Simulate without saving")}</button>
        <button type="button" ?disabled=${trial?.recommended==null} @click=${()=>run(String(trial?.recommended))}>${this.t("Utiliser le conseil","Use suggestion")}</button>
        <button type="button" ?disabled=${current==null} @click=${()=>run(String(a.current))}>${this.t("Revenir au montant actuel","Reset to current")}</button>
      </form>
      <div role="status">${trial?html`${definitions([
        [this.t("Total annuel des versements simulés","Simulated annual payments"),precision(trial.payments,"€",l)],
        [this.t("Régularisation annuelle estimée","Estimated annual settlement"),balance(trial.settlement,l)]])}`:
        result?.state==="loading"?this.t("Calcul…","Calculating…"):this.t("Vérifiez les valeurs et relancez la simulation.","Check the inputs and simulate again.")}</div>
    </details>`;
  }
  private terms(c: Context, v: Live) {
    const contract = v.tariff.contract;
    const l = this.l;
    if (!contract) return html`<p class="quiet">${this.t("Aucun barème TTC actif.","No active tax-inclusive tariff.")}</p>`;
    const hc = (ranges:number[][]) => {
      const sorted = [...ranges].sort(([a],[b])=>a-b);
      if (sorted.length>1&&sorted[0][0]===0&&sorted.at(-1)![1]===1440) {
        const end=sorted.shift()![1],start=sorted.pop()![0];
        sorted.push([start,end]);
      }
      return sorted.map(([a,b])=>`${wallTime(a,l)} – ${wallTime(b,l)}`).join(" · ");
    };
    const seasons=Array.isArray(contract.seasons)?contract.seasons:[];
    const day=c.today.slice(5);
    const activeSeason=[...seasons].reverse().find(([[m,d]])=>`${String(m).padStart(2,"0")}-${String(d).padStart(2,"0")}`<=day)??seasons.at(-1);
    const transition=v.tariff.season_day;
    const showOffset=!!transition?.length && transition.at(-1)!.end-transition[0].start!==86_400_000_000;
    const windows=contract.regime==="tempo"?[[0,360],[1320,1440]]:
      transition?[]:activeSeason?.[1]??(Array.isArray(contract.hc)?contract.hc:[]);
    const hours=windows.length?hc(windows):undefined;
    return html`<div class="amount">${contract.supplier}</div><p>${contract.offer} · ${labelOf(contract.regime,l)}</p>
      <h4>${this.t("Prix TTC en vigueur","Current tax-inclusive prices")}</h4>
      <div class="price-grid">${Object.entries(contract.prices).map(([key,price])=>html`<div class="price-tile" style="--rate:${tone[key]??tone.base}">
         <small>${labelOf(key,l)}</small><b>${precision(price,"€/kWh",l,8)}</b>
        <small>${labelOf(typeof contract.price_origins?.[key]==="string" ? String(contract.price_origins[key]) : "manual",l)}</small></div>`)}</div>
      ${hours?html`<div class="tariff-track" aria-hidden="true">${windows.map(([a,b])=>html`<i style="left:${a/14.4}%;width:${(b-a)/14.4}%"></i>`)}</div>
          <p class="quiet">${this.t("Heures creuses au calendrier","Scheduled off-peak hours")} : ${hours} · ${v.tariff.tariff_zone}</p>
          <div class="chips">${chip(labelOf("hp",l),"blue")}${chip(labelOf("hc",l),"accent")}</div>`:nothing}
      ${transition?html`<section class="quiet" data-season-transition>
        <p><b>${this.t("Jour de bascule saisonnière","Seasonal transition day")}</b> · ${v.tariff.tariff_zone}</p>
        ${definitions(transition.map(a=>[
          `${clock(a.start,l,v.tariff.tariff_zone,false,showOffset)} – ${clock(a.end,l,v.tariff.tariff_zone,false,showOffset)}`,
          a.category===null?this.t("Indéterminé selon le calendrier","Unknown from schedule"):labelOf(a.category,l)]))}
      </section>`:nothing}
      ${definitions([
        [this.t("En vigueur depuis","Effective since"),clock(contract.effective,l,c.zone,true,true)],
        contract.annual!=null?[this.t("Abonnement annuel TTC","Annual standing charge incl. tax"),precision(contract.annual,"€",l,8)]:
          [this.t("Abonnement mensuel TTC","Monthly subscription incl. tax"),precision(contract.monthly,"€",l)],
         [this.t("Coût de l’abonnement par jour","Daily standing charge"),`${precision(v.tariff.subscription_day,"€",l)}${!v.tariff.subscription_day_complete?` · ${labelOf("partial",l)}`:""}`],
      ])}
      ${hours?html`<details><summary>${this.t("Provenance des horaires","Schedule source")}</summary><p class="quiet">
        ${contract.regime==="tempo"?html`${this.t("Plages du régime Tempo (heure de Paris). Couleur : saisie ou calendrier configuré ; RTE via",
          "Tempo time bands (Paris time). Colour: entered or configured calendar; RTE via")}
          <a href="https://jourtempo.fr/api/" target="_blank" rel="noopener noreferrer">Jour Tempo</a>.`:
          this.t("Horaires du contrat configuré dans Eleconomy, pas ceux détectés par la passerelle.",
            "Hours from the contract configured in Eleconomy, not hours detected by the gateway.")}</p></details>`:nothing}`;
  }
  private async paginate(c: Context, contracts: Contracts, type: "contract" | "color") {
    const cursor = type === "contract"
      ? this.contractCursor===undefined?contracts.next_contract:this.contractCursor
      : this.colorCursor===undefined?contracts.next_color:this.colorCursor;
    if (!cursor) return;
    const result = await this.reads.load<Contracts>(`more-${type}`,{
      type:"eleconomy/finance",view:"contracts",entry_id:c.entry_id,[`${type}_cursor`]:cursor,
    });
    if (!result || this.active!=="contrat" || this.context?.entry_id!==c.entry_id) return;
    if (type==="contract") {this.moreContracts=[...new Map([...this.moreContracts,...result.contracts].map(x=>[`${x.effective}/${x.revision}`,x])).values()];this.contractCursor=result.next_contract;}
    else {this.moreColors=[...new Map([...this.moreColors,...result.colors].map(x=>[`${x.day}/${x.revision}`,x])).values()];this.colorCursor=result.next_color;}
  }
  private editTitle(action:EditAction) {
    return ({
      prices:this.t("Modifier mes tarifs","Change my rates"),contract:this.t("Changer de contrat","Change contract"),
      correct:this.t("Corriger un ancien tarif","Correct an old rate"),reschedule:this.t("Modifier le tarif programmé","Edit scheduled rate"),
      cancel:this.t("Annuler la programmation","Cancel scheduled rate"),
    })[action];
  }
  private editTariff(action:EditAction,current:Contract|null,target:Contract|null=null) {
    if(this.savingRate)return;
    this.tariffDraft=undefined;this.tariffFeedback="";
    this.tariffDialog={action,current,target};
    this.tariffRegime=action==="contract"?"base":(target?.regime??current?.regime??"base") as keyof typeof categories;
  }
  private tariffForm(c:Context) {
    const form=this.tariffDialog;
    if (!form) return this.tariffFeedback?html`<p role="status">${this.tariffFeedback}</p>`:nothing;
    const {action,current,target}=form, selected=target??current;
    const regime=this.tariffRegime,l=this.l;
    const required=action==="contract";
    const submit=async(e:SubmitEvent)=>{
      e.preventDefault();
      if(this.savingRate)return;
      const data=new FormData(e.target as HTMLFormElement);
      const str=(name:string)=>String(data.get(name)??"").trim();
      const norm=(name:string)=>str(name).replace(",",".");
      const prices:Record<string,string>={},fields:Record<string,unknown>={};
      const changes:string[]=[];
      for (const cat of categories[regime]) {
        const price=norm(cat);
        if (price && (required||price!==String(selected?.prices[cat]??""))) {
          prices[cat]=price;
          changes.push(`${labelOf(cat,l)} : ${selected?.prices[cat]??"—"} → ${price} €/kWh`);
        }
      }
      if (Object.keys(prices).length) fields.prices=prices;
      if (norm("monthly") && (required||norm("monthly")!==String(selected?.monthly??""))) {
        fields.monthly=norm("monthly");
        changes.push(`${this.t("Abonnement","Subscription")} : ${selected?.monthly??"—"} → ${fields.monthly} €`);
      }
      if (required) {
        Object.assign(fields,{regime,supplier:str("supplier"),offer:str("offer")});
        if (regime==="hphc"&&str("hc")) fields.hc=str("hc");
        changes.push(`${fields.supplier} ${fields.offer} · ${labelOf(regime,l)}`);
      }
      const expected=selected?[selected.effective,selected.revision]:[];
      const at=target?.effective??str("at");
      changes.unshift(this.editTitle(action),target?`${target.supplier} · ${target.offer} · r${target.revision} · ${clock(target.effective,l,c.zone,true,true)}`:
        `${this.t("Date d’effet","Effective date")} : ${civilDate(str("at"),l)}`);
      if(fields.hc)changes.push(`${this.t("Heures creuses","Off-peak hours")} : ${fields.hc}`);
      const message={action,at,expected,fields,confirmed:true};
      // Re-render as a separate review before any mutation.
      this.tariffDraft={message,changes};
    };
    const save=async(message:object)=>{
      if (!this.tariffDraft||this.tariffDraft.message!==message||this.savingRate) return;
      this.savingRate=true;
      this.tariffDraft=undefined;
      this.tariffFeedback=this.t("Enregistrement…","Saving…");
      const saved=await this.reads.load("rate-edit",ui("rate_edit",{entry_id:c.entry_id,rate_edit:message}),true)
        .finally(()=>{this.savingRate=false;});
      if (this.active!=="contrat" || this.tariffDialog!==form || this.detailsKey!==c.entry_id || !this.hass?.user?.is_admin) return;
      if (saved) {
        this.tariffDialog=undefined;
        this.moreContracts=[];this.contractCursor=undefined;
        this.tariffFeedback=this.t("Enregistré. Les périodes concernées sont recalculées.","Saved. Affected periods are recalculated.");
        await this.fetchPage(true);
      } else {
        this.tariffFeedback=this.t("Enregistrement non confirmé. Actualisez les tarifs avant tout nouvel essai.","Save not confirmed. Refresh rates before trying again.");
      }
    };
    const draft=this.tariffDraft;
    return keyed(form,html`<section class="tile"><h3>${this.editTitle(action)}</h3>
      <form class="tools" @submit=${submit} @input=${()=>{ this.tariffDraft=undefined; }}>
        ${target?html`<p>${clock(target.effective,l,c.zone,true,true)} · ${target.supplier}</p>`:
          html`<label>${this.t("Date d’effet","Effective date")}<input name="at" type="date" required .value=${c.today}></label>`}
        ${required?html`${this.select(this.t("Régime","Plan"),regime,[["base",labelOf("base",l)],["hphc",labelOf("hphc",l)],["tempo",labelOf("tempo",l)]],
          tariffRegime=>{this.tariffDraft=undefined;this.tariffRegime=tariffRegime;})}
          <label>${this.t("Fournisseur","Supplier")}<input name="supplier" required maxlength="120"></label>
          <label>${this.t("Offre","Offer")}<input name="offer" maxlength="120"></label>
          ${regime==="hphc"?html`<label>${this.t("Plages HC","Off-peak hours")}<input name="hc" placeholder="22:00-06:00"></label>`:nothing}`:nothing}
        ${action==="cancel"?nothing:html`${keyed(regime,categories[regime].map(cat=>html`<label>${labelOf(cat,l)} · €/kWh
          <input name=${cat} inputmode="decimal" maxlength="18" .value=${required?"":String(selected?.prices[cat]??"")} ?required=${required}></label>`))}
          <label>${this.t("Abonnement mensuel TTC (€)","Monthly subscription incl. tax (€)")}
            <input name="monthly" inputmode="decimal" maxlength="18" .value=${required?"":String(selected?.monthly??"")} ?required=${required}></label>`}
        ${!required&&action!=="cancel"?html`<small>${this.t("Champ vide : valeur conservée.","Blank fields keep the existing value.")}</small>`:nothing}
        <button type="submit" ?disabled=${this.savingRate}>${this.t("Vérifier le changement","Review change")}</button>
        <button type="button" @click=${()=>{this.tariffDialog=undefined;this.tariffDraft=undefined;}}>${this.t("Fermer","Close")}</button>
      </form>
      ${draft?html`<div class="callout" role="status"><p>${draft.changes.join(" · ") || this.editTitle(action)}</p>
        <p>${this.t("Je confirme la date et les montants TTC. Les périodes à partir de la date d’effet sont recalculées. Après purge, le détail nécessaire peut manquer.",
          "I confirm the date and tax-inclusive amounts. Periods from the effective date are recalculated. Required detail may be missing after retention.")}</p>
        <button @click=${()=>void save(draft.message)}>${this.t("Confirmer","Confirm")}</button></div>`:nothing}
      ${this.tariffFeedback?html`<p role="status">${this.tariffFeedback}</p>`:nothing}
    </section>`);
  }
  private contract(c: Context) {
    const l=this.l;
    const asOf=this.reads.read<Live>("live").data?.tariff.as_of;
    return html`<div class="section-stack">
      ${wait(this.reads.read<Dashboard>("dashboard"),l,d=>html`
          ${tile(this.t("Budget mensuel","Monthly budget"),"mdi:wallet-outline",budget(d,l,undefined,this.prefs.indicators,c.zone),"forecast")}
          ${tile(this.t("Régularisation estimée","Estimated settlement"),"mdi:scale-balance",html`
          <div class="settlement-body"><div><div class="amount">${balance(d.settlement.settlement,l)}</div>
          ${financeHelp(d,l)}
          <p>${d.plan.schedule?.balance_date?`${this.t("Date prévue","Scheduled date")} · ${civilDate(d.plan.schedule.balance_date,l)}`:d.cycle?.end?
            `${this.t("Fin indicative","Indicative end")} · ${civilDate(addDays(d.cycle.end,-1),l)}`:""}</p>
          <p class="quiet">${d.cycle?.start&&d.cycle.end?html`${civilLabel(d.cycle as Range,l)} · ${
            d.cycle.mode==="automatic"?this.t("Suggestion indicative, non confirmée","Indicative suggestion, not confirmed"):
            d.cycle.confirmed?this.t("Association aux versements confirmée","Payment association confirmed"):
            this.t("Dates manuelles, versements à associer","Manual dates, payments not linked")}`:
            nothing}</p>
          </div>
          ${definitions([
            [this.t("Total estimé du cycle","Estimated billing cycle total"),precision(d.billing?.total,"€",l)],
             [this.t("Présumé versé, sans preuve bancaire","Presumed paid, without bank confirmation"),precision(d.settlement.presumed_paid,"€",l)],
            ...(d.settlement.confirmed_paid==null?[]:[[this.t("Déclaré payé","Declared paid"),precision(d.settlement.confirmed_paid,"€",l)]] as [string,string][]),
            [this.t("Reste programmé","Remaining scheduled"),precision(d.settlement.future_planned,"€",l)]])}
          </div>
         `,"settlement-lead")}
         <div class="quartet">${d.billing?this.cycleSpending(d.billing.observed??d.billing.actual):nothing}${[
           [this.t("Dépenses restantes estimées","Estimated remaining spending"),d.remaining,""],
           [this.t("Mensualité actuelle","Current instalment"),d.annual.current,""],
            [this.t("Mensualité conseillée","Suggested instalment"),this.annualTrial(d.annual)?.recommended,
              (this.count??d.annual.count)?`${this.count??d.annual.count} × · ${civilLabel(d.annual,l)}`:this.t("Nombre de versements inconnu","Unknown instalment count")],
         ].filter(([,value])=>value!=null).map(([title,value,detail])=>html`<section class="tile"><h3>${title}</h3><div class="amount">${precision(value,"€",l)}</div><small>${detail}</small></section>`)}</div>
         ${d.cycle_lines?tile(this.t("Mon cycle de facturation","My billing cycle"),"mdi:chart-line",cycleChart(d,c,l)):nothing}
         ${this.annualSimulator(c,d.annual)}
         ${tile(this.t("Versements","Payments"),"mdi:calendar-clock",html`
           ${d.plan.payments?html`<section class="payment-summary">
           ${definitions([
             ...(d.plan.schedule?[[this.t("Mensualités programmées (avant exceptions)","Scheduled instalments (before exceptions)"),`${d.plan.schedule.count} · ${precision(d.plan.scheduled_fixed_total,"€",l)}`]] as [string,string][]:[]),
             [this.t("Échéances écoulées","Past due dates"),String(d.plan.payments?.filter(p=>p.date<c.today).length??0)],
             [this.t("Prochain prélèvement","Next payment"),d.settlement.next_payment?`${civilDate(d.settlement.next_payment,l)} · ${precision(d.next_amount,"€",l)}`:"—"],
           ])}
            ${paymentProgress(d.settlement,l)}
             </section>`:nothing}
          <details><summary>${this.t("Versements, hypothèses et couverture","Payments, assumptions and coverage")}</summary>
          <p class="quiet">${this.t("Ajustement théorique des échéances restantes","Theoretical adjustment of remaining instalments")} · ${precision(d.settlement.replacement,"€",l)}</p>
           ${this.balance(d.settlement)}${forecast(d.billing,l,undefined,"billing")}
            ${d.settlement.unresolved_past?html`<p class="quiet">${this.t("Vérifiez les dates des paiements confirmés et les montants manquants.",
              "Check confirmed payment dates and missing amounts.")}</p>`:nothing}
            ${d.plan.payments?.length?html`<details><summary>${this.t("Échéancier","Payment schedule")}</summary>
                ${definitions(d.plan.payments.map(p=>[civilDate(p.date,l),
                  html`${chip(({
                     confirmed:this.t("Déclaré payé","Declared paid"),presumed:this.t("Présumé versé","Presumed paid"),
                    skipped:this.t("Annulé","Cancelled"),refused:this.t("Refusé","Rejected"),deferred:this.t("Reporté","Deferred"),
                    today:this.t("Prévu aujourd’hui","Scheduled today"),check_date:this.t("Date à vérifier","Check date"),
                    unknown_amount:this.t("Montant à vérifier","Check amount"),
                  } as Record<string,string>)[d.settlement.payment_states?.[p.date]??""]??this.t("À venir","Upcoming"))}
                   · ${precision(["skipped","deferred","refused"].includes(p.status)?null:p.amount??d.plan.monthly,"€",l)}
                   ${p.modified?chip(this.t("Modifié","Changed")):nothing}${p.keep?chip(this.t("Maintenu","Kept")):nothing}`]))}</details>`:nothing}
          </details>
          <a class="button action" href="/eleconomy/configuration?task=payments">${this.t("Modifier mon échéancier","Edit schedule")}</a>
        `)}
      `)}
       ${tile(this.t("Mon contrat d’électricité","My electricity contract"),"mdi:file-document-outline",wait(this.reads.read<Live>("live"),l,v=>html`
         ${this.terms(c,v)}
         <div class="lines"><b>${this.t("Tarif actuel","Current tariff")} · ${labelOf(v.tariff.category,l)}</b>${tariffEvidence(v.tariff,l)}</div>
        ${c.rate_status && c.rate_status!=="manual"?html`<p class="callout">${c.rate_status==="unavailable"?
          this.t("Aucune publication tarifaire fraîche et complète. Le dernier barème reste applicable jusqu’à sa fin connue.",
            "No fresh, complete tariff publication. The last tariff applies until its known expiry."):
          c.rate_status==="refused"?this.t("Publication HA refusée : vérifier le fournisseur, le régime et les dates du contrat.",
            "HA publication rejected: check the supplier, plan and contract dates."):
            this.t("Suivi d’un barème daté publié par Home Assistant.","Tracking a dated rate publication from Home Assistant.")}
          ${this.t(" Pour reprendre la main, retirez cette source dans les options.",
            " To take manual control, remove this source in options.")}</p>`:html`<div class="tools">
          ${v.tariff.contract?html`<button @click=${()=>this.editTariff("prices",v.tariff.contract)}>${this.editTitle("prices")}</button>`:nothing}
          <button @click=${()=>this.editTariff("contract",v.tariff.contract)}>${this.editTitle("contract")}</button>
        </div>`}`),"accent",manageLink(l))}
      ${this.tariffForm(c)}
      ${c.mode!=="local"?this.remoteContract(c):nothing}
      ${tile(this.t("Historique des barèmes et signaux","History of rates and signals"),"mdi:history",wait(this.reads.read<Contracts>("contracts"),l,v=>html`
        ${[...v.contracts,...this.moreContracts].map((a,i,all)=>{
           const first=i===all.findIndex(b=>b.effective===a.effective), future=asOf!=null&&a.effective>asOf;
           return html`<details><summary>${clock(a.effective,l,c.zone,true,true)} · ${a.supplier} ${a.offer}
          · ${labelOf(a.regime,l)} · r${a.revision} ${a.automatic_status==="excluded"?this.t("· Hors contrat","· Outside contract"):
            a.automatic_status==="bounded"?this.t("· Borné par le contrat","· Limited by contract"):
            a.action==="cancel"?this.t("· Annulé","· Cancelled"):
            future?this.t("· Programmé","· Scheduled"):a.action==="correct"?this.t("· Corrigé","· Corrected"):""}</summary>
           ${a.effective_end!=null?html`<p class="quiet">${this.t("Fin d’application","Effective end")} :
              ${clock(a.effective_end,l,c.zone,true,true)}</p>`:nothing}
            ${definitions([a.annual!=null
              ?[this.t("Abonnement annuel TTC","Annual standing charge incl. tax"),precision(a.annual,"€",l,8)]
              :[labelOf("subscription",l),precision(a.monthly,"€",l)],...Object.entries(a.prices).map(([cat,price]):[string,string]=>
             [labelOf(cat,l),`${precision(price,"€/kWh",l,5)} · ${labelOf((a.price_origins?.[cat] as {kind?:string})?.kind??"manual",l)}`])])}
            ${asOf!=null&&(a.editable??first)&&a.action!=="cancel"&&(!c.rate_status||c.rate_status==="manual")?html`<div class="tools">
             <button @click=${()=>this.editTariff(future?"reschedule":"correct",null,a)}>${this.editTitle(future?"reschedule":"correct")}</button>
             ${future?html`<button @click=${()=>this.editTariff("cancel",null,a)}>${this.editTitle("cancel")}</button>`:nothing}
           </div>`:nothing}</details>`;})}
        ${(this.contractCursor===undefined?v.next_contract:this.contractCursor)?html`<button @click=${()=>void this.paginate(c,v,"contract")}>${this.t("Barèmes plus anciens","Older rates")}</button>`:nothing}
        ${v.colors.length?html`<details><summary>${this.t("Signaux Tempo datés","Dated Tempo signals")}</summary>
           ${definitions([...v.colors,...this.moreColors].map(r=>[`${civilDate(r.day,l)} · r${r.revision}`,`${labelOf(r.color,l)} · ${labelOf(r.origin,l)}`]))}
          ${(this.colorCursor===undefined?v.next_color:this.colorCursor)?html`<button @click=${()=>void this.paginate(c,v,"color")}>${this.t("Signaux plus anciens","Older signals")}</button>`:nothing}</details>`:nothing}
          `))}
    </div>`;
  }
  private reliability(c: Context) {
    const l=this.l;
    const {start,end}=this.reliabilityRange(c.today);
    const unavailable=c.sources.filter(s=>s.status!=="available").length;
    const contradiction=this.reads.read<Live>("live").data?.tariff.category_conflict;
    const consolidating=this.reads.read<{days:ReliabilityDay[]}>("reliable").data?.days.some(d=>d.pending);
    const history=c.history_status;
    const report=this.reads.read<{days:ReliabilityDay[]}>("reliable");
    const remote=this.reads.read<{remote:Remote|null}>("remote");
    const live=this.reads.read<Live>("live");
    const importIssue=c.imports?.findIndex(j=>["failed","interrupted","partial"].includes(j.status)||j.issues)??-1;
    const divergent=report.data?.days.some(r=>r.verification==="difference"||Object.values(r.differences).some(v=>v.concordance==="divergent"));
    const main=c.sources.filter(s=>["energy","power"].includes(s.role));
    const critical=main.length&&main.every(s=>s.status!=="available")&&c.mode==="local"||
      c.mode==="enedis"&&!!remote.data?.remote?.error||history==="failed";
    const jump=(section:string,label:string,day?:string)=>html`<button @click=${()=>{
      if(day){
        const month=(key:string)=>Number(key.slice(0,4))*12+Number(key.slice(5,7));
        const offset=month(day)-month(c.today);
        if(offset!==this.calendarOffset)this.reads.drop("provenance");
        if(day!==this.calendarDay)this.reads.drop("calendar_detail");
        this.calendarOffset=offset;
        this.calendarDay=day;
        void this.fetchPage();
      }
      const target=this.renderRoot.querySelector<HTMLElement>(`.${section}`);
      if(target){target.tabIndex=-1;target.focus();target.scrollIntoView({block:"start"});}
    }}>${label}</button>`;
    const compare=jump("source-check",this.t("Comparer les sources","Compare sources"));
    const issue=report.data?.days.find(r=>r.day<c.today&&(!r.reference||r.verification==="partial"));
    const contract=link("contrat",this.t("Vérifier le contrat","Check contract"));
    const diagnostics=html`<a href="/config/integrations/integration/eleconomy">${this.t("Diagnostics Home Assistant","Home Assistant diagnostics")}</a>`;
    const alerts=[
      remote.data?.remote?.error&&[this.t("Passerelle indisponible : les imports peuvent être en retard.","Gateway offline: imports may be delayed."),jump("gateway",this.t("Vérifier la connexion","Check connection"))],
      importIssue>=0&&[this.t("Import incomplet : certains jours sont à vérifier.","Incomplete import: check affected days."),
        jump(`import-${importIssue}`,this.t("Voir le bilan","View import report"))],
      divergent&&[this.t("Les sources indiquent des consommations différentes. Vérifiez leurs périmètres.","Readings differ. Check what each source covers."),compare],
      live.data&&live.data.tariff.price_eur_per_kwh==null&&[this.t("Tarif inconnu : dépenses potentiellement partielles.","Unknown rate: costs may be partial."),contract],
      issue&&[this.t("Jours absents ou partiels : le cumul est incomplet.","Missing or partial days: totals are incomplete."),
        jump("origins",this.t("Voir les jours","View days"),issue.day)],
      unavailable>0&&[this.t("Des capteurs sont indisponibles. Les cumuls peuvent être incomplets.","Sensors unavailable. Totals may be incomplete."),jump("sensors",this.t("Voir les capteurs","View sensors"))],
      !c.recorder_ok&&c.mode!=="enedis"&&[this.t("Recorder indisponible : vérifiez la collecte de l’historique.","Recorder unavailable: check history collection."),diagnostics],
      !c.imports?.some(j=>j.kind==="recorder")&&(history==="running"||!!c.history_attention||history==="failed"||history==="paused")&&
        [history==="running"?this.t("Import Home Assistant en cours","Home Assistant import in progress"):
          c.history_attention?this.t("Historique Home Assistant à vérifier","Home Assistant history needs review"):this.historyState(history!),
          jump("source-check",this.t("Détail de l’import","Import details"))],
      contradiction&&[this.t("Le capteur tarifaire et le calendrier se contredisent.","Tariff sensor and schedule disagree."),contract],
      consolidating&&[this.t("Consolidation en cours : les résultats peuvent changer.","Consolidation in progress: results may change."),nothing],
    ].filter(a=>Array.isArray(a));
    const sources=tile(this.t("Sources et disponibilité","Sources and availability"),"mdi:shield-check-outline",html`
         <p>${labelOf(c.scope,l)}</p>
         ${[
           {label:this.t("Compteur principal","Main meter"),roles:["energy","power"],open:true},
           {label:this.t("Sources tarifaires","Tariff sources"),roles:["tariff","period"],open:true},
           {label:this.t("Sources de comparaison","Comparison sources"),roles:["comparison"],open:false},
           {label:this.t("Équipements","Devices"),roles:["equipment"],open:false},
           {label:this.t("Météo","Weather"),roles:["temperature"],open:false},
         ].map(({label,roles,open})=>{
           const sources=c.sources.filter(s=>roles.includes(s.role.split(":")[0]));
           return sources.length?html`<details ?open=${open}><summary>${label} (${sources.length})</summary>
             ${sourceList({...c,sources},l,100,false)}</details>`:nothing;
         })}
         ${sourceList({...c,sources:[]},l)}
         ${c.sources.some(s=>s.status==="reconfirm")?html`<p class="callout" role="status">${this.t("Une source doit être reconfirmée dans les options.",
           "A source needs to be reconfirmed in options.")}</p>`:nothing}
         <details><summary>${this.t("Réglages de comparaison","Comparison settings")}</summary>
         <p class="quiet">${this.t("Aucun coefficient de correction appliqué.","No correction factor is applied.")}</p>
        ${definitions([
          [this.t("Seuil absolu","Absolute threshold"),fmt(c.thresholds.absolute,"kWh",l,3)],
          [this.t("Seuil relatif","Relative threshold"),fmt(c.thresholds.relative,"%",l,2)],
          [this.t("Référence minimale pour le pourcentage","Minimum reference for percent"),fmt(c.thresholds.minimum,"kWh",l,3)],
          [this.t("Persistance (jours)","Persistence (days)"),c.thresholds.consecutive],
          ])}</details>`,"sensors",manageLink(l));
      return html`<div class="section-stack">
        <section class="tile" role="status"><h2>${icon(critical?"mdi:alert-circle-outline":"mdi:shield-outline")}
          ${critical?this.t("Dysfonctionnement important","Important issue"):alerts.length?this.t("Points à vérifier","Needs attention"):
          report.state!=="ready"||live.state!=="ready"||c.mode!=="local"&&!remote.data?.remote?this.t("État à confirmer","Status unconfirmed"):
          this.t("Fonctionnement normal","Normal operation")}</h2>
          <p>${c.sources.length-unavailable}/${c.sources.length} ${this.t("sources disponibles","available sources")} ·
            ${this.t("Dernière actualisation","Last update")} ${clock(live.data?.tariff.as_of,l,c.zone,true)}</p>
          ${alerts.length?html`<ul class="alerts">${alerts.map(([text,action])=>html`<li><span>${text}</span>${action}</li>`)}</ul>`:nothing}
          ${c.recorder_ok||c.mode==="enedis"?diagnostics:nothing}
        </section>
        ${this.provenance(c)}
        ${tile(this.t("Tarif actuel","Current tariff"),"mdi:cash-multiple",wait(this.reads.read<Live>("live"),l,v=>html`
          <strong>${labelOf(v.tariff.category,l)}</strong>${tariffEvidence(v.tariff,l)}`))}
         ${sources}${c.mode && c.mode!=="local"?this.remote(c):nothing}
         <eleconomy-maintenance .hass=${this.hass} .context=${c}></eleconomy-maintenance>
      ${tile(this.t("Comparaison des sources","Source comparison"),"mdi:scale-balance",html`
        <div class="tools">${this.select(this.t("Période","Period"),this.prefs.reliabilityPeriod,[
          ["week",labelOf("week",l)],["month",labelOf("month",l)],
        ],v=>{this.reliableOffset=0;this.selectedReliability="";this.change({reliabilityPeriod:v});})}
         ${this.dateControls(this.reliableOffset,v=>{this.reliableOffset=v;this.selectedReliability="";void this.fetchPage();},civilLabel({start,end},l))}</div>
          ${wait(this.reads.read<{days:ReliabilityDay[];ha_history?:{
            status?:string;done?:number;total?:number;covered?:number;missing?:number;unsupported?:number;
             sources?:Record<string,HistorySource>; previous_sources?:Record<string,HistorySource>;
         }}>("reliable"),l,v=>{
          const d=v.days.find(r=>r.day===this.selectedReliability)??[...v.days].reverse().find(r=>r.reference)??v.days.at(-1);
          const lookup=(epoch:number)=>sourceName(c.sources.find(s=>s.epoch===epoch),l);
          const knownPairs=[...new Set(v.days.flatMap(r=>Object.keys(r.differences)))].sort();
          const pair=knownPairs.includes(this.comparisonPair)?this.comparisonPair:knownPairs[0];
          const pairName=(key:string)=>{
            const [a,b]=key.split("/");
             return `${lookup(Number(a))} / ${/^\d+$/.test(b)?lookup(Number(b)):labelOf(b,l)}`;
          };
           const comparisons=v.days.flatMap(r=>Object.values(r.differences));
            const history=v.ha_history;
            const verification:Record<string,string>={
              daily_agreement:this.t("Concordance sur le total journalier seulement","Daily total agrees only"),
              official_only:this.t("Donnée Enedis sans comparaison locale","Enedis data without local comparison"),
              difference:this.t("Écart avec Enedis sur le total journalier","Daily total differs from Enedis"),
              partial:this.t("Couverture partielle, non vérifiée","Partial coverage, unverified"),
              unverified:this.t("Sans vérification Enedis","Not verified against Enedis"),
            };
            return html`${history?.status&&!c.imports?.some(j=>j.kind==="recorder")?html`<p class="quiet" role="status">
               <b>${this.t("Import Home Assistant","Home Assistant import")}:</b> ${this.historyState(history.status)} ·
               ${c.history_attention?this.t(" · Des périodes restent à vérifier"," · Some periods need review"):nothing}
               <button @click=${()=>void this.fetchPage(true)}>${this.t("Actualiser","Refresh")}</button></p>`:nothing}
              ${history?.sources?this.historyDetails(history.sources,c):nothing}
              ${history?.previous_sources&&Object.keys(history.previous_sources).length?
                this.historyDetails(history.previous_sources,c,true):nothing}
            <div class="chips">${chip(comparisons.length
             ? comparisons.some(x=>x.concordance==="divergent")?this.t("Divergence observée","Difference observed"):this.t("Concordance des comparaisons","Comparisons agree")
             :this.t("Aucune comparaison possible","No comparison available"))}</div>
             <p class="quiet">${this.t(
               "Seuls les totaux des jours comparables sont vérifiés, pas les demi-heures, les équipements ou les coûts. Les coûts dépendent du tarif applicable.",
               "Only comparable daily totals are checked, not half-hours, devices or costs. Costs depend on the applicable rate.")}</p>
             <details><summary>${this.t("État énergétique par jour","Daily energy status")}</summary>
               ${definitions(v.days.map(r=>[labelDate(r.day,l),r.reference
                 ? `${labelOf(r.reference.origin,l)} · ${verification[r.verification??""]??""}`
                 : r.pending?labelOf("pending",l):missing(l)]))}
             </details>
             ${comparisonTable(v.days,c,l)}
             ${d?html`<details><summary>${this.t("Couverture et provenance","Coverage and provenance")}</summary>${this.select(this.t("Détail du jour","Daily details"),d.day,v.days.map(r=>[r.day,labelDate(r.day,l)]),
             day=>this.selectedReliability=day)}
              ${d?.reference?html`<p><b>${this.t("Source de référence","Reference source")} :</b>
                ${d.reference.epoch==null?labelOf(d.reference.origin,l):lookup(d.reference.epoch)} ·
                ${labelOf(d.reference.origin,l)} · ${verification[d.verification??""]??""}</p>
              ${definitions(d.sources.map(r=>[lookup(r.epoch),`${precision(r.value,"kWh",l)} · ${labelOf(r.origin,l)} · ${labelOf(r.quality,l)} · ${
                  d.duration?fmt((r.direct_coverage??0)/d.duration*100,"%",l):"—"} ${this.t("direct","direct")} · ${
                  d.duration?fmt((r.statistic_intervals_us??0)/d.duration*100,"%",l):"—"} ${
                  this.t("statistique, non vérifié","statistical, unverified")}`]))}`:
                html`<p class="quiet">${d?.pending?labelOf("pending",l):missing(l)}</p>`}
               ${d.curve?html`<p>${labelOf(d.curve.origin,l)} · ${precision(d.curve.value,"kWh",l)}
                 · ${labelOf(d.curve.complete?"complete":"partial",l)}
                 ${d.curve_difference_kwh!=null?html` · ${this.t("Écart journalier − courbe","Daily total minus curve")} :
                   ${precision(d.curve_difference_kwh,"kWh",l)}`:nothing}</p>`:nothing}</details>`:nothing}
            ${pair ? html`<h3>${this.t("Historique des écarts absolus","Absolute difference history")}</h3>
              <div class="tools">${this.select(this.t("Paire","Pair"),pair,knownPairs.map(k=>[k,pairName(k)]),key=>this.comparisonPair=key)}</div>
              <eleconomy-bars .rows=${v.days.map(r=>({label:r.day,kwh:r.differences[pair]?.absolute_kwh,
                kwh_status:r.differences[pair]?.concordance}))} .unit=${"kWh"} .lang=${l}
                .labels=${this.prefs.labels} .orientation=${this.prefs.orientation}></eleconomy-bars>`:nothing}
             `;})}
       `,"source-check")}
     </div>`;
  }
  private cycleSpending(row:Row){
    return row.total==null?nothing:html`<section class="tile"><h3>${this.t("Dépenses à ce jour","Spending to date")}</h3>
      <div class="amount">${expenseText(row,"total","€",this.l)}</div><small>${financeQuality(row,"total",this.l)}</small></section>`;
  }
  private provenance(c:Context){
    const l=this.l,span=rangeFor(c.today,"month",this.calendarOffset);
    const kinds:Record<string,string>={E:"Enedis",L:this.t("Local","Local"),M:this.t("Mixte","Mixed"),
      P:this.t("Partiel ou en cours","Partial or open"),"–":this.t("Sans donnée","Missing"),I:this.t("Import ou autre","Import or other")};
    const key=(r:Row)=>r.kwh==null?"–":r.kwh_status==="partial"||r.open?"P":r.enedis?"E":
      r.origin==="mixed"?"M":["live","statistics","recorder","local"].includes(r.origin??"")?"L":"I";
    return tile(this.t("Provenance","Origin"),"mdi:calendar-month-outline",html`
      <div class="tools">${this.dateControls(this.calendarOffset,v=>{this.calendarOffset=v;this.calendarDay="";void this.fetchPage();},civilLabel(span,l,"month"))}</div>
      ${wait(this.reads.read<CalendarMonth>("provenance"),l,month=>html`
        <div class="origin-key">${Object.entries(kinds).map(([k,name])=>html`<span><b data-kind=${k}>${k}</b>${name}</span>`)}</div>
        <div class="origin-grid">${Array.from({length:7},(_,i)=>html`<small>${new Intl.DateTimeFormat(l,{weekday:"short",timeZone:"UTC"}).format(Date.UTC(2024,0,i+1))}</small>`)}
          ${Array.from({length:(civil(span.start).getUTCDay()+6)%7},()=>html`<span></span>`)}
          ${month.days.map(r=>html`<button data-kind=${key(r)} aria-pressed=${this.calendarDay===r.label} ?disabled=${r.label>c.today}
            aria-label=${`${civilDate(r.label,l)} · ${kinds[key(r)]}`} @click=${()=>{this.calendarDay=r.label;void this.fetchPage();}}>
            ${Number(r.label.slice(-2))} ${r.label>c.today?"":key(r)}</button>`)}</div>
        <p class="quiet">${this.t("Choisissez un jour.","Pick a day.")}</p>
        ${this.calendarDay?wait(this.reads.read<CalendarDetail>("calendar_detail"),l,d=>html`
          <h3>${civilDate(this.calendarDay,l)} · ${labelOf(d.row.origin,l)}</h3>${splitBill(d.row,l,undefined,true,c.zone)}
          ${this.calendarDay<c.today&&(d.row.kwh==null||d.row.kwh_status==="partial")?this.recoveryLink(this.calendarDay):nothing}
          ${deviceRows(d.devices,c,l)}`):nothing}`)}`,"origins");
  }
  private configuration(c:Context){
    const p=this.prefs;
    const params=new URLSearchParams(location.search),recover=params.get("task")==="history";
    const day=params.get("day"),last=params.get("last")??day;
    const range=recover&&day&&last&&day<=last&&validRange({start:day,end:c.today},Infinity)&&
      validRange({start:last,end:c.today},Infinity)?{start:day,last}:undefined;
    const task=params.get("task");
    return keyed(`${c.entry_id}/${this.prefUser}/${task}/${range?.start}/${range?.last}`,html`<eleconomy-options .hass=${this.hass} .context=${c} .openHistory=${recover} .historyRange=${range} .task=${task}
      .valuesSummary=${this.reads.read("settings-summary").data} @refresh=${()=>void this.fetchPage(true)}>
      <eleconomy-entity-settings .hass=${this.hass} .context=${c}></eleconomy-entity-settings>
      ${tile(this.t("Personnalisation","Personalization"),"mdi:tune-variant",html`
        <div class="tools">${this.select(this.t("Thème","Theme"),p.theme,[["auto","Home Assistant"],["light",this.t("Clair","Light")],["dark",this.t("Sombre","Dark")]],theme=>this.change({theme}))}
          ${this.compareToggle()}${this.toggle("Animations",p.animations,animations=>this.change({animations}))}</div>
        ${this.graphTools()}
        ${settingRow("view-grid-outline",this.t("Disposition de l’accueil","Home layout"),this.t("Cartes, ordre et largeurs","Cards, order and widths"),
          ()=>{this.editOnArrival=true;this.navigate(tabPath("resume"));})}
        ${settingRow("restore",this.t("Réinitialiser mes préférences","Reset my preferences"),this.t("Sur ce navigateur uniquement","On this browser only"),
          ()=>{this.savedGrid=undefined;this.offset=this.deviceOffset=0;this.change({...sanitizePrefs(null),custom:undefined});})}
      `)}
    </eleconomy-options>`);
  }
  private remote(c:Context) {
    const l=this.l, status=this.reads.read<{remote:Remote|null}>("remote");
    const run=(kind:"remote_sync"|"remote_index")=>this.readRemote(c,kind);
    const dateTime=(at:number|null)=>clock(at,l,c.zone,true,true);
    return tile(this.t("Passerelle Enedis","Enedis gateway"),"mdi:cloud-sync-outline",
      wait(status,l,v=>{
        const r=v.remote;
        if (!r) return missing(l);
        const result=(key:string)=>r.outcomes?.[key]?labelOf(r.outcomes[key],l):this.t("Pas encore vérifié","Not checked yet");
        const problems:Record<string,string> = {
          reauth:this.t("Réautorisation requise","Reauthorization required"),
          forbidden:this.t("Accès refusé : vérifier le consentement ou le blocage de la passerelle",
            "Access refused: check consent or gateway blocking"),
          unavailable:this.t("Pas de mesure disponible pour cette demande","No measurement available for this request"),
          limited:this.t("Limite de la passerelle atteinte","Gateway limit reached"),
          temporary:this.t("Panne temporaire ou réseau indisponible","Temporary gateway or network failure"),
          invalid_payload:this.t("Réponse incompatible ou incomplète","Incompatible or incomplete response"),
        };
        const state=r.busy?this.t("En cours","In progress"):
          r.error?problems[r.error]??this.t("Synchronisation indisponible","Synchronization unavailable"):
           r.success?this.t("Connectée","Connected"):
          this.t("Connexion à valider","Connection not yet validated");
        const disabled=this.syncingRemote||r.busy||r.error==="reauth"||r.error==="forbidden";
        return html`<p><b>${labelOf(r.gateway,l)}</b> · ${this.t("Expérimental","Experimental")}</p>${definitions([
           [this.t("État","Status"),state],[this.t("Dernière lecture réussie","Last successful read"),dateTime(r.success)],
           [this.t("Dernière journée reçue","Latest day received"),civilDate(r.latest,l)],
           [this.t("Prochaine synchronisation possible","Next possible synchronization"),disabled?"—":dateTime(r.next)],
           ...(r.cursor&&r.floor?[[this.t("Historique journalier : recherche remontée jusqu’au","Daily history: searched back to"),
             `${civilDate(r.cursor,l)} · ${this.t("objectif","target")} ${civilDate(r.floor,l)}`]] as [string,string][]:[]),
         ])}
         <p class="quiet">${this.t("Une lecture réussie ne garantit pas que toutes les journées sont disponibles.",
           "A successful read does not mean all days are available.")}</p>
         <div class="tools"><button ?disabled=${disabled}
           @click=${()=>void run("remote_sync")}>${this.t("Synchroniser","Synchronize")}</button></div>
         <details><summary>${this.t("Détails de la passerelle","Gateway details")}</summary>${definitions([
           [this.t("Dernière tentative","Last attempt"),dateTime(r.attempted)],
           [this.t("Première demande autorisée au plus tôt","Earliest allowed request"),dateTime(r.next)],
           [this.t("Journalier","Daily totals"),result("daily")],
           [this.t("Courbes","Load curves"),`${result("curve")} · ${civilDate(r.curve_latest,l)} · ${r.curve_complete??"—"} ${this.t("jours complets à la dernière réception","complete days at last receipt")}`],
          [this.t("Index","Meter registers"),r.gateway==="conso_api"?`${result("index")} · ${r.index_count??"—"} · ${dateTime(r.index_at)}`:labelOf("unavailable",l)],
          [this.t("Demande au prochain créneau","Queued for next slot"),r.queued==="index"?this.t("Index","Meter registers"):r.queued==="contract"?this.t("Contrat technique","Technical contract"):"—"],
           [this.t("Borne d’import historique","Historical import boundary"),civilDate(r.cursor,l)],
           [this.t("Objectif journalier / borne des courbes","Daily target / curve boundary"),`${civilDate(r.floor,l)} / ${civilDate(r.curve_cursor,l)}`],
         ])}<div class="tools">
          ${r.gateway==="conso_api"?html`<button ?disabled=${disabled} @click=${()=>void run("remote_index")}>
            ${this.t("Demander les index","Request meter registers")}</button>`:nothing}</div>
          <p class="quiet">${this.t("La synchronisation manuelle respecte la même temporisation que l’automatique.",
             "Manual synchronization follows the same schedule limits as automatic synchronization.")}</p></details>`;
      }),"gateway",manageLink(l));
  }
  private async readRemote(c:Context,kind:"remote_sync"|"remote_index"|"remote_contract"){
    if (this.syncingRemote) return;
    this.syncingRemote=true; this.requestUpdate();
    try {
      await this.reads.load("remote-manual",ui(kind,{entry_id:c.entry_id}),true);
      if (this.active==="fiabilite" || this.active==="contrat")
        await this.reads.load("remote",ui("remote_status",{entry_id:c.entry_id}),true);
    } finally { this.syncingRemote=false; this.requestUpdate(); }
  }
  private remoteContract(c:Context){
    const l=this.l;
    return tile(this.t("Informations techniques Enedis","Technical information from Enedis"),"mdi:clock-outline",
      wait(this.reads.read<{remote:Remote|null}>("remote"),this.l,({remote:r})=>{
        const info=r?.contract;
        return html`${r?.gateway==="myelectricaldata"?html`
           ${info?.hc.length?html`<h4>${this.t("Heures creuses détectées — à confirmer","Detected off-peak hours — to be confirmed")}</h4>
             <p>${info.hc.map(range=>range.replace(/(\d\d):(\d\d)-(\d\d):(\d\d)/,
               (_,a,b,c,d)=>`${wallTime(+a*60 + +b,l)} – ${wallTime(+c*60 + +d,l)}`)).join(" · ")}</p>
             <p class="quiet">${this.t("Source : MyElectricalData V2. Ces horaires ne sont pas appliqués automatiquement.",
               "Source: MyElectricalData V2. These hours are not applied automatically.")}</p>`:nothing}
           ${info?html`<details><summary>${this.t("Détails techniques","Technical details")}</summary>${definitions([
            [this.t("Source et segment","Source and segment"),`MyElectricalData V2 · ${info.segment}`],
            [this.t("Structure d’acheminement","Distribution structure"),info.distribution==="two_season_hphc"?
              this.t("HP/HC à deux saisons","Two-season peak/off-peak"):info.distribution==="hphc_distribution"?
              this.t("HP/HC","Peak/off-peak"):missing(this.l)],
             [this.t("Début du contrat technique (distinct des heures creuses)","Technical contract start (not off-peak start)"),civilDate(info.contract_started,l)],
             [this.t("Dernière lecture technique","Last technical read"),clock(info.observed,l,c.zone,true,true)],
            [this.t("Date d’effet démontrée","Proven effective date"),missing(this.l)],
           ])}</details>`:nothing}
          <button ?disabled=${this.syncingRemote||r.busy||r.error==="reauth"||r.error==="forbidden"}
            @click=${()=>void this.readRemote(c,"remote_contract")}>${this.t("Lire les informations techniques","Read technical data")}</button>`:nothing}
          ${r?.queued==="contract"?html`<p role="status">${this.t("Lecture prévue au prochain créneau autorisé.",
            "Read queued for the next eligible request slot.")}</p>`:nothing}
          <p class="quiet">${info?.calendar==="confirm"?
            this.t("À confirmer : vérifiez les saisons et la date d’effet, puis utilisez la configuration manuelle.",
              "Confirmation required: verify seasons and the effective date, then use manual configuration."):
            this.t("Calendrier distant indisponible ou non qualifié ; configuration manuelle.",
              "Remote schedule unavailable or unqualified; use manual configuration.")}</p>
          <p class="quiet">${this.t("Aucune modification automatique des prix ou horaires manuels.",
            "No automatic changes to prices or manually configured hours.")}</p>`;
      }));
  }
  private syncingRemote=false;
  private importProgress(c:Context) {
    const kinds={recorder:this.t("Home Assistant", "Home Assistant"),
      enedis:this.t("Enedis", "Enedis"), file:this.t("Fichier", "File")};
    const phases:Record<string,string>={
      verify:this.t("Vérification des sources","Checking sources"),
      recover:this.t("Récupération","Retrieving data"),
      validate:this.t("Validation","Validating"),
      publish:this.t("Publication","Publishing"),
      costs:this.t("Vérification des bilans et coûts","Checking balances and costs"),
      final:this.t("Vérification finale","Final checks"),
    };
    const status:Record<string,string>={
      success:this.t("Terminé","Finished"), partial:this.t("Terminé avec des données partielles","Finished with partial data"),
      interrupted:this.t("Interrompu · reprise possible","Interrupted · can resume"),
      cancelled:this.t("Annulé","Cancelled"), failed:this.t("Échec","Failed"),
    };
    return (c.imports??[]).filter(job=>this.active==="fiabilite"||job.status==="active"||
      this.active==="historique"&&job.reconstruction||this.active==="resume"&&job.kind==="recorder")
      .map((job,i)=>this.active!=="fiabilite"?html`<section class="import-note" role="status">
        <a href=${tabPath("fiabilite")}>${job.reconstruction?this.t("Reconstruction","Rebuilding history"):"Import"} ${kinds[job.kind]} · ${status[job.status]??phases[job.phase]}
        ${job.status==="active"?html`<progress aria-label=${phases[job.phase]} max="100" value=${job.percent??nothing}></progress>
          ${job.percent!=null?` ${job.percent} %`:""}`:nothing} ›</a></section>`:html`<section class="callout import-${i}" role="status">
      <strong>${job.reconstruction ? this.t("Reconstruction","Rebuilding history") : "Import"} ${kinds[job.kind]}: ${job.status==="active"?this.t("En cours","Running"):status[job.status]??phases[job.phase]}</strong>
      ${job.status==="interrupted"&&job.kind==="recorder"?html`<a href="/config/integrations/integration/eleconomy">
        ${this.t("Recharger l’intégration pour reprendre","Reload the integration to resume")}</a>`:nothing}
      ${job.status==="active" || job.status==="interrupted" ? html`·
        ${job.total==null ? html`<progress aria-label=${phases[job.phase]}></progress>` :
          html`<progress max="100" value=${job.percent??0} aria-label=${phases[job.phase]}></progress>
          ${job.percent??0} %`}
        ${job.cursor} ${this.t("traités","processed")}${job.total==null?"":` / ${job.total}`}
      ` : nothing}
      ${job.complete_days==null ? nothing : html`· ${job.complete_days} ${this.t("complets","complete")},
        ${job.partial_days} ${this.t("partiels","partial")}, ${job.missing_days} ${this.t("absents","missing")}
        · ${job.source_count} ${this.t("sources","sources")}`}
      ${job.reconstruction ? html`· ${job.days_published??job.published} ${this.t("bilans publiés","published balances")}
        ${job.days_with_cost==null ? nothing : html`· ${job.days_with_cost} ${this.t("avec coût calculable","with a calculable cost")}
          · ${job.days_with_unpriced} ${this.t("avec énergie non valorisée","with unpriced energy")}`}` : nothing}
      ${job.issues ? html`· ${job.issues} ${this.t("unités à vérifier","units to review")}` : nothing}
    </section>`);
  }
  protected render() {
    const l=this.l;
    const context=this.reads.read<Context>("context");
    const tab=this.active;
    const live=this.reads.read<Live>("live").data;
    const labels=tabs.map((_,i)=>tabsText(i,l));
    const destination=(key:Tab)=>{
      const i=tabs.indexOf(key);
      return html`<a aria-label=${labels[i]} title=${labels[i]} href=${tabPath(key)} aria-current=${key===tab?"page":"false"}
        @click=${(e:MouseEvent)=>this.goto(e,key)}>${icon(tabIcons[i])}<span>${labels[i]}</span></a>`;
    };
    return html`<main data-theme=${this.prefs.theme} data-motion=${String(this.prefs.animations)}
      @click=${(e:MouseEvent)=>{
        const a=e.composedPath().find(node=>node instanceof HTMLAnchorElement) as HTMLAnchorElement|undefined;
        if(!e.defaultPrevented&&a?.pathname.startsWith("/eleconomy/")&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!e.shiftKey){
          e.preventDefault();this.navigate(a.pathname+a.search);
        }
      }}>
      <header class="hero">
        ${this.narrow?html`<button class="menu" aria-label="Home Assistant" @click=${()=>this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:true,composed:true}))}>${icon("mdi:menu")}</button>`:nothing}
        <h1 class="brand" aria-label="Eleconomy"><img src="/eleconomy-assets/icon-transparent.svg" alt="" width="58" height="58">
          <span><svg viewBox="0 0 211 40" aria-hidden="true"><g transform="translate(7 1) skewX(-11)" fill-rule="evenodd">
            <path fill="currentColor" d=${elec}></path><path class="word-accent" d=${onomy}></path></g></svg>
          </span></h1>
        <nav class="utilities" aria-label=${labels[5]}>${tabs.slice(4).map(destination)}</nav>
        <div class="refresh">${live?html`<small>${clock(live.tariff.as_of,l,context.data?.zone??"UTC")}</small>`:nothing}
          <button aria-label=${this.t("Actualiser","Refresh")} title=${this.t("Actualiser","Refresh")} @click=${()=>void this.fetchPage(true)}>${icon("mdi:refresh")}</button></div>
      </header>
      <nav class="primary" aria-label="Eleconomy">${tabs.slice(0,4).map(destination)}</nav>
        ${context.data ? html`${staleNote(context,l)}${this.importProgress(context.data)}
          ${this.renderPage(tab,context.data)}` : this.pageShell(tab,context)}
    </main>`;
  }
  private renderPage(tab:Tab,c:Context) {
    return html`
           ${keyed(`${this.homeGeneration}:${this.reads.authority}`,html`${cache(tab==="resume"?this.summary(c):nothing)}`)}
           ${tab==="resume"?nothing:tab==="historique"?html`
          <details class="recovery" ?open=${this.importOpen}><summary>${this.t("Récupérer des données","Recover data")}</summary>
            <div class="tools">${this.recoveryLink()}${c.mode==="enedis"?nothing:link("fiabilite",this.t("Voir le bilan","View report"))}</div>
            ${this.fileImport(c)}
          </details>${this.history(c)}`:
          tab==="equipements"?this.equipment(c):tab==="contrat"?this.contract(c):tab==="configuration"?this.configuration(c):this.reliability(c)}`;
  }
  private pageShell(tab:Tab,context:import("./client.ts").Result<Context>) {
    if(tab==="resume"&&context.state==="loading"){
      const {spans,stacked}=homeLayout(this.prefs);
      return html`<div class="tiles ${stacked?"stacked":""}" aria-busy="true">${this.prefs.summary.map((block,i)=>{
        const [fr,en,ico]=blockTitles[block];
        return html`<div class="slot ${block}" style="--span:${spans[i]}">${tile(this.t(fr,en),ico,
          wait(context,this.l,()=>nothing))}</div>`;
      })}</div>`;
    }
    return html`<section class="tile page-shell" aria-label=${tabsText(tabs.indexOf(tab),this.l)}>
      <h2>${tabsText(tabs.indexOf(tab),this.l)}</h2>${wait(context,this.l,()=>nothing)}
    </section>`;
  }
  static styles = [common,analysisStyles,css`
    .import-row{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr) minmax(0,1.5fr);align-items:baseline;
      gap:3px 12px;border-bottom:1px solid var(--divider-color);padding:7px 0;font-size:.88em;overflow-wrap:anywhere}
    .import-row>details,.import-row>small{grid-column:1/-1}
    @media(max-width:550px){.import-row{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}.import-row>span:nth-child(3){grid-column:1/-1}}
    :host{display:block;min-width:0;background:var(--primary-background-color,#f3f6f7);height:100%;overflow:auto}
    .hero{position:relative;display:flex;align-items:center;justify-content:space-between;gap:14px}
    .brand{display:flex;align-items:center;gap:13px;line-height:1.04;margin-right:auto}
    .brand img,.brand svg{display:block;height:auto}
    .brand svg .word-accent{fill:color-mix(in srgb,var(--econ-accent) 66%,var(--primary-text-color))}
    .refresh{display:flex;gap:8px;align-items:center;flex-wrap:wrap;justify-content:flex-end}.menu{padding-inline:6px}
    nav{display:grid;margin:6px 0 12px;overflow:auto}
    nav a{display:flex;min-height:44px;align-items:center;justify-content:center;gap:6px;text-decoration:none;
      border-radius:9px;color:var(--primary-text-color);font-weight:550}
    nav a[aria-current=page]{font-weight:730}
    .personalize{margin:0 0 12px;text-align:right}.personalize summary{min-height:29px;text-align:right}
    .personalize .custom-list{text-align:left;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,250px),1fr));gap:4px 15px}
    .tiles{display:grid;grid-template-columns:repeat(12,minmax(0,1fr))}.slot{min-width:0}
    .power-window{text-align:right;margin-block:-5px 2px}
    .power-window select{padding:2px 6px;min-height:28px;margin-left:5px}
     .split{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:12px}
     .import-tile{margin-top:12px}.import-tile fieldset{border:0;padding:0;min-width:0}
     .import-tile input{max-width:100%}.import-result .action{margin-top:8px}
     .price-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:8px;margin-block:10px}
     .payment-summary{border-block-start:1px solid var(--divider-color);margin-block-start:12px;padding-block-start:10px}
     .payment-summary progress{width:100%;height:.65rem;accent-color:var(--econ-accent)}
    .price-tile{padding:10px 12px;border-radius:8px;border-inline-start:3px solid var(--rate,var(--econ-accent));
      background:color-mix(in srgb,var(--rate,var(--econ-accent)) 9%,transparent)}
    .price-tile>*{display:block}.price-tile b{font-size:clamp(1rem,3vw,1.42rem);margin-block:4px}
    .tariff-track{height:9px;position:relative;background:var(--econ-blue);border-radius:8px;overflow:hidden}
    .tariff-track i{position:absolute;height:100%;background:var(--econ-accent)}
  `,design,rowStyles];
}
