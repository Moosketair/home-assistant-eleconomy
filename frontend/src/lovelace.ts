import { LitElement, html, nothing } from "lit";
import { repeat } from "lit/directives/repeat.js";
import { Polls, Reads, invalidates, ui } from "./client.ts";
import type { Change } from "./client.ts";
import { assetLabel } from "./entity-settings.ts";
import type { AssetChoice } from "./entity-settings.ts";
import { noHelpLink } from "./finance-ux.ts";
import type { HelpLink } from "./finance-ux.ts";
import { actionSlots, cardDefinitions, optionsFor, periodNames } from "./lovelace-config.ts";
import type { ActionSlot, CardKind, CardOptions, CardPeriod } from "./lovelace-config.ts";
import { budgetView, historyView, liveView, lovelaceStyles, periodView } from "./lovelace-views.ts";
import { addDays, civilLabel, dayCount, langOf, observedRange, rangeFor, resolutionFor, tabPath, tr, validRange } from "./model.ts";
import type { Context, Dashboard, Equipment, Hass, Live, Range, Sample, Timeline } from "./model.ts";
import type { Comparison } from "./analysis-view.ts";
import { icon, wait } from "./views.ts";

type Assets = {assets: AssetChoice[]};
const periodRange = (p: CardPeriod, c: Context, billing?: Partial<Range>): Range | undefined => {
  if (p === "billing") {
    const start=billing?.start, end=billing?.end;
    if (!start || !end || !validRange({start,end}) || start > c.today) return;
    return observedRange({start,end},c.today);
  }
  return observedRange(rangeFor(c.today,p==="yesterday"?"day":p,p==="yesterday"?-1:0),c.today);
};
const resolution = (p: CardPeriod, span: Range) => resolutionFor(
  p==="yesterday"?"day":p==="billing"?"billing":p,span);
const interactive = (e: Event) => e.composedPath().some(el => el instanceof Element &&
  el.matches("a,button,input,select,summary,[role=button],svg"));
const clicked = (e: MouseEvent) => e.button===0 && !e.defaultPrevented &&
  !e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey && !interactive(e);

export class LovelaceCard extends LitElement {
  static kind: CardKind;
  static properties = {hass:{}, preview:{type:Boolean}, config:{state:true}};
  hass?: Hass;
  preview = false;
  private config?: CardOptions;
  private readonly reads = new Reads(()=>this.requestUpdate());
  private readonly polls = new Polls();
  private visible = false;
  private hadPanel = false;
  private observed?: IntersectionObserver;
  private lastRefresh = 0;
  private deadline?: number;
  private tap?: number;
  private hold?: number;
  private pressed?: {id:number; x:number; y:number};
  private held = false;
  private get kind() {return (this.constructor as typeof LovelaceCard).kind;}
  private get l() {return langOf(this.hass);}
  static getStubConfig() {return {};}
  static getConfigElement() {
    const editor=document.createElement("eleconomy-lovelace-editor") as HTMLElement & {kind:CardKind};
    editor.kind=this.kind;
    return editor;
  }

  setConfig(raw: Record<string, unknown> = {}) {
    const config = optionsFor(this.kind,raw??{});
    if (JSON.stringify(config)===JSON.stringify(this.config)) return;
    if (this.config && this.config.entry_id!==config.entry_id) this.reads.clear();
    else this.reads.retain(["context"]);
    this.cancelActions();
    this.lastRefresh=0;
    this.config = config;
    if (this.isConnected) this.startReading();
  }

  getGridOptions() { return {columns:6,min_columns:2,rows:"auto",min_rows:1}; }
  getCardSize() {
    const cfg=this.config;
    return this.kind==="history" || cfg?.indicators.some(x=>x==="chart" || x==="power_chart") ? 4 :
      Math.max(1,cfg?.indicators.length??1);
  }
  connectedCallback() {
    super.connectedCallback();
    this.visible = false;
    this.observed = new IntersectionObserver(([entry])=>{
      this.visible = entry.isIntersecting;
      if (this.visible) void this.refresh(performance.now()-this.lastRefresh>90_000);
      else this.reads.retain(["context"]);
    });
    this.observed.observe(this);
    this.reads.update(this.hass);
    this.startReading();
  }
  disconnectedCallback() {
    this.observed?.disconnect();
    this.polls.stop();
    this.reads.update();
    window.clearTimeout(this.deadline);
    this.cancelActions();
    super.disconnectedCallback();
  }
  protected willUpdate(previous: Map<string, unknown>) {
    if (!previous.has("hass")) return;
    const panel = Boolean(this.hass?.panels?.eleconomy);
    const changed = this.reads.update(this.isConnected ? this.hass : undefined);
    if (this.hadPanel && !panel) this.reads.clear();
    if (changed || panel!==this.hadPanel) {
      this.cancelActions();
      this.hadPanel = panel;
      this.startReading();
    }
  }
  protected updated() {
    if (this.kind==="live" && this.reads.read<Context>("context").state==="ready" && !this.reads.has("instant"))
      void this.refreshLive(false,true);
  }
  private get hasData() {
    const cfg=this.config;
    if (!cfg) return false;
    if (this.kind==="history") return cfg.periods.length > 0;
    if (this.kind==="equipment") return cfg.indicators.length>0 && !!cfg.asset && cfg.periods.length>0;
    if (this.kind==="spending") return cfg.indicators.length>0 && cfg.periods.length>0;
    return cfg.indicators.length>0;
  }
  private get usable() {
    return this.isConnected && this.visible && this.hass?.user?.is_admin && this.hass.connected!==false
      && (!this.hass.panels || this.hadPanel);
  }
  private startReading() {
    this.polls.stop();
    window.clearTimeout(this.deadline);
    if (!this.isConnected || !this.hasData) return;
    this.polls.start(this.kind==="live"?30:0,this.kind==="live"?120:90,
      ()=>void this.refreshLive(true,true),()=>void this.refresh(true),change=>this.changed(change),()=>{});
    this.polls.sync(this.hass?.panels && !this.hadPanel ? undefined : this.hass);
    void this.refresh();
  }
  private changed(change: Change) {
    const context=this.reads.read<Context>("context").data;
    if (invalidates(change) && (!context || context.entry_id===change.entry_id)) {
      this.reads.invalidate([],false);
      if(!document.hidden) void this.refresh();
      return;
    }
    if (context && context.entry_id!==change.entry_id) return;
    if (change.kind==="days" && this.kind!=="live") {
      const changed=this.reads.invalidateDays(change.days!,context?.today??"");
      if (changed && this.usable && !document.hidden) void this.refresh();
      return;
    }
    if (!this.usable) return;
    if (change.kind==="live" && this.kind==="live") void this.refreshLive(true,false);
  }
  private async refreshLive(force: boolean, curve: boolean) {
    const cfg=this.config, ctx=this.reads.read<Context>("context").data;
    if (!this.usable || !ctx || !cfg || !this.hasData || this.kind!=="live") return;
    const params={entry_id:ctx.entry_id};
    const started=performance.now();
    const livePromise=this.reads.load<Live>("instant",ui("instant",params),force);
    if (curve && ctx.recorder_ok && cfg.indicators.includes("power_chart"))
      void this.reads.load("power",ui("power",{...params,minutes:cfg.minutes}),force);
    const live=await livePromise;
    if (this.config!==cfg || !this.usable || !live ||
        this.reads.read<Live>("instant").data!==live || live.tariff.next_at===null) return;
    const delay=(live.tariff.next_at-live.tariff.as_of)/1000-(performance.now()-started);
    if (delay<=0 || delay>120_000) return; // the regular live refresh covers more distant deadlines
    window.clearTimeout(this.deadline);
    this.deadline=window.setTimeout(()=>void this.refreshLive(true,false),Math.max(50,delay+30));
  }
  private async refresh(force = false) {
    const cfg=this.config;
    if (!cfg || !this.usable || !this.hasData) return;
    this.lastRefresh=performance.now();
    const ctx=(await this.reads.load<Context>("context",ui("context",cfg.entry_id?{entry_id:cfg.entry_id}:{}),force)) ??
      this.reads.read<Context>("context").data;
    if (!ctx || this.reads.read("context").staleSince!==undefined || !this.usable || cfg!==this.config) return;
    const params={entry_id:ctx.entry_id};
    if (this.kind==="live") {
      void this.refreshLive(force,true);
      return;
    }
    const needsBudget = this.kind==="budget" || cfg.periods.includes("billing");
    const dash=needsBudget ? await this.reads.load<Dashboard>("budget",ui("dashboard",params),force) : undefined;
    if (!this.usable || cfg!==this.config || this.reads.read<Context>("context").data?.entry_id!==ctx.entry_id) return;
    if (this.kind==="budget") return;
    if (this.kind==="equipment") {
      const source=await this.reads.load<Assets>("assets",ui("assets",params),force);
      const asset=source?.assets.find(a=>a.key===cfg.asset || a.detail===cfg.asset);
      const p=cfg.periods[0], span=periodRange(p,ctx);
      if (asset && span && this.usable && cfg===this.config && cfg.indicators.some(i=>i!=="name")) {
        const bins = resolution(p,span);
        const terms = {...params,...span,lag:p==="yesterday"?"day":p,resolution:bins};
        void this.reads.load("equipment", ui("equipment_report",{
          ...terms,detail:asset.detail,focus:true,
        }),force);
        if (cfg.indicators.includes("share"))
          void this.reads.load("equipment-shares",ui("equipment_report",{...terms,detail:""}),force);
      }
      return;
    }
    for (const p of cfg.periods) {
      const span=periodRange(p,ctx,dash?.cycle);
      if (!span) continue;
      const bins=resolution(p,span);
      void this.reads.load(p,ui("timeline",{...params,...span,resolution:bins}),force);
      if (!cfg.indicators.includes("comparison")) continue;
      const ref=p==="billing"?addDays(span.start,-dayCount(span)):null;
      const lag=p==="billing"?"custom":p==="yesterday"?"day":p;
      const msg=this.kind==="history" ? ui("compare_series",{...params,...span,lag,reference:ref,resolution:bins}) :
        p==="billing" ? ui("compare_series",{...params,...span,lag,reference:ref,resolution:bins}) :
          ui("comparison",{...params,...span,lag});
      void this.reads.load(`${p}-ref`,msg,force);
    }
  }

  private detailPath(asset?: AssetChoice,p=this.config!.periods[0]) {
    const base=tabPath(cardDefinitions[this.kind].tab);
    if (this.kind==="equipment" && asset) {
      const period=p==="yesterday"?"day&previous=1":p;
      return `${base}?asset=${encodeURIComponent(asset.detail)}${period?`&period=${period}`:""}`;
    }
    if ((this.kind==="history" || this.kind==="spending") && p)
      return p==="yesterday" ? `${base}?period=day&previous=1` : `${base}?period=${p}`;
    return base;
  }
  private cancelHold() { window.clearTimeout(this.hold); this.pressed=undefined; }
  private cancelActions() {
    window.clearTimeout(this.tap);
    this.tap=undefined;
    this.held=false;
    this.cancelHold();
  }
  private run(slot: ActionSlot, path: string) {
    if (this.preview || !this.usable) return;
    const action=this.config?.actions[slot];
    if (action?.action==="more-info")
      this.dispatchEvent(new CustomEvent("hass-more-info",{detail:{entityId:action.entity},bubbles:true,composed:true}));
    if (action?.action==="navigate" || action?.action==="eleconomy") {
      const target=action.navigation_path ?? path;
      history.pushState(null,"",target);
      window.dispatchEvent(new CustomEvent("location-changed",{detail:{replace:false}}));
    }
  }
  private onCardClick(e: MouseEvent,path: string) {
    if (!clicked(e) || this.preview) return;
    if (this.held) { this.held=false; return; }
    if (this.config?.actions.double_tap_action.action==="none") { this.run("tap_action",path); return; }
    if (this.tap!==undefined) {
      window.clearTimeout(this.tap);
      this.tap=undefined;
      this.run("double_tap_action",path);
    } else {
      this.tap=window.setTimeout(()=>{this.tap=undefined;this.run("tap_action",path);},275);
    }
  }
  private press(e: PointerEvent,path: string) {
    this.held=false;
    this.cancelHold();
    if (this.preview || !e.isPrimary || e.button!==0 || interactive(e) || this.config?.actions.hold_action.action==="none")
      return;
    this.pressed={id:e.pointerId,x:e.clientX,y:e.clientY};
    this.hold=window.setTimeout(()=>{
      if (this.pressed?.id!==e.pointerId) return;
      this.held=true;
      window.clearTimeout(this.tap);
      this.tap=undefined;
      this.run("hold_action",path);
    },500);
  }
  private move(e: PointerEvent) {
    const p=this.pressed;
    if (p && p.id===e.pointerId && Math.hypot(e.clientX-p.x,e.clientY-p.y)>10) this.cancelHold();
  }
  private helpLink(cfg:CardOptions, period?:CardPeriod, asset?:AssetChoice):HelpLink {
    if(this.preview || !cfg.show_link) return noHelpLink;
    return href=>href===tabPath("historique")&&(period||asset)?this.detailPath(asset,period):href;
  }

  private equipment(c: Context,cfg: CardOptions,asset?: AssetChoice) {
    const l=this.l, p=cfg.periods[0];
    if (!asset) return wait(this.reads.read<Assets>("assets"),l,()=>html`<p class="quiet">${
      tr(l,"Sélectionnez un équipement ou un groupe configuré.","Select a configured device or group.")}</p>`);
    const name=cfg.indicators.includes("name") && (!cfg.show_title || cfg.title) ?
      html`<h3>${assetLabel(asset,l)}</h3>` : nothing;
    if (cfg.indicators.every(i=>i==="name")) return name;
    return html`${name}${wait(this.reads.read<Equipment>("equipment"),l,e=>{
      const [group,...rest]=asset.detail.split(":");
      const summary=group==="room"||group==="category" ? e.groups[group]?.[rest.join(":")]?.summary : e.devices[asset.detail];
      if (!summary) return html`<p class="quiet">${tr(l,"Bilan indisponible : vérifiez la couverture et l’attestation du groupe.",
        "Report unavailable: check coverage and group attestation.")}</p>`;
      const span=periodRange(p,c);
      return html`${span?html`<small>${civilLabel(span,l)}</small>`:nothing}
        ${periodView(undefined,e.detail?.summary??summary,c,cfg,l,false,e.detail,e.comparisons?.[asset.detail],
          this.reads.read<Equipment>("equipment-shares").data?.shares?.[asset.detail],this.helpLink(cfg,p,asset))}`;
    })}`;
  }
  private content(c: Context,cfg: CardOptions,asset?: AssetChoice) {
    const l=this.l;
    if (this.kind==="live") return wait(this.reads.read<Live>("instant"),l,v=>
      liveView(v,this.reads.read<{samples:Sample[]}>("power").data?.samples??[],c,cfg,l,this.helpLink(cfg)));
    if (this.kind==="budget") return wait(this.reads.read<Dashboard>("budget"),l,d=>budgetView(d,cfg,l,this.helpLink(cfg)));
    if (this.kind==="equipment") return this.equipment(c,cfg,asset);
    const dash=this.reads.read<Dashboard>("budget");
    return html`<div class=${`periods ${cfg.layout}`}>${repeat(cfg.periods,p=>p,p=>{
      const title=tr(l,...periodNames[p]), span=periodRange(p,c,dash.data?.cycle);
      if (!span) return p==="billing" ?
        wait(dash,l,()=>html`<p class="quiet">${tr(l,"Cycle non disponible","Billing cycle unavailable")}</p>`) : nothing;
      const cmp=this.reads.read<Comparison>(`${p}-ref`).data;
      const link=this.helpLink(cfg,p);
      return wait(this.reads.read<Timeline>(p),l,d=>this.kind==="history" ?
        html`<section class="period-block"><small>${title} · ${civilLabel(span,l)}</small>
          ${historyView(d,cmp,cfg,l,true,{legend:cfg.indicators.includes("legend"),stacked:cfg.indicators.includes("stacked"),link})}</section>` :
        periodView(title,d.summary,c,cfg,l,true,d,cmp,undefined,link));
    })}</div>`;
  }
  protected render() {
    const cfg=this.config;
    if (!cfg) return nothing;
    const l=this.l, def=cardDefinitions[this.kind], kind=this.kind;
    const ctx=this.hass?.panels && !this.hadPanel && this.hass.user?.is_admin ?
      {state:"not_found" as const} : this.reads.read<Context>("context");
    const asset=this.reads.read<Assets>("assets").data?.assets.find(a=>a.key===cfg.asset || a.detail===cfg.asset);
    const title=cfg.title || (asset && cfg.indicators.includes("name") ? assetLabel(asset,l) : tr(l,...def.title));
    const path=this.detailPath(asset);
    const actionable=!this.preview && ctx.state==="ready";
    const slots=actionSlots.filter(slot=>cfg.actions[slot].action!=="none");
    return html`<ha-card class=${kind==="live" && cfg.indicators.length===1?"single-live":""}
      @click=${(e:MouseEvent)=>this.onCardClick(e,path)}
      @pointerdown=${(e:PointerEvent)=>this.press(e,path)} @pointermove=${this.move} @pointerup=${this.cancelHold}
      @pointercancel=${this.cancelHold} @pointerleave=${this.cancelHold}
      @contextmenu=${(e:MouseEvent)=>{if(this.held && !interactive(e))e.preventDefault();}}>
      ${cfg.show_title || cfg.show_icon ? html`<header>${cfg.show_icon?icon(cfg.icon):nothing}
        ${cfg.show_title?html`<h2>${title}</h2>`:nothing}</header>` : nothing}
      ${!this.hasData ? html`<p class="quiet">${kind==="equipment" && !cfg.asset ?
        tr(l,"Sélectionnez un équipement ou un groupe.","Select a device or group.") :
        tr(l,"Aucune information sélectionnée.","No information selected.")}</p>` :
        wait(ctx,l,c=>this.content(c,cfg,asset))}
      ${actionable && (cfg.show_link || slots.length) ? html`<div class="foot">
        ${cfg.show_link ? html`<a href=${path} class="button">${tr(l,"Ouvrir Eleconomy","Open Eleconomy")}</a>` : nothing}
        ${slots.length ? html`<details><summary>${tr(l,"Actions","Actions")}</summary>${slots.map(slot=>
          html`<button type="button" @click=${()=>this.run(slot,path)}>${tr(l,actionLabels[slot][0],actionLabels[slot][1])}</button>`)}</details>` : nothing}
      </div>`:nothing}
    </ha-card>`;
  }
  static styles = lovelaceStyles;
}

export const actionLabels = {
  tap_action:["Appui simple","Tap"], double_tap_action:["Double appui","Double tap"], hold_action:["Appui long","Hold"],
} as const;
