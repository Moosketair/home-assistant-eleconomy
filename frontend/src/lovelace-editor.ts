import { LitElement, css, html, nothing } from "lit";
import { Reads, ui } from "./client.ts";
import { assetLabel } from "./entity-settings.ts";
import type { AssetChoice } from "./entity-settings.ts";
import { actionSlots, cardDefinitions, indicatorNames, optionsFor, periodNames, periodOptions } from "./lovelace-config.ts";
import type { CardAction, CardKind } from "./lovelace-config.ts";
import { actionLabels } from "./lovelace.ts";
import { langOf, tr } from "./model.ts";
import type { Hass } from "./model.ts";
import { minuteOptions } from "./preferences.ts";
import { common, wait } from "./views.ts";

type Field = {name:string; selector:object};
const picker=(name:string, options:{value:string; label:string}[], multiple=false):Field =>
  ({name, selector:{select:{mode:"dropdown",options,multiple}}});
const bool=(name:string):Field=>({name,selector:{boolean:{}}});

export class LovelaceEditor extends LitElement {
  static properties = {hass:{},kind:{},raw:{state:true}};
  hass?: Hass;
  kind: CardKind = "live";
  private raw: Record<string,unknown> = {};
  private readonly reads = new Reads(()=>this.requestUpdate());
  private get l() {return langOf(this.hass);}
  setConfig(config: Record<string,unknown>) {this.raw=config??{};}
  disconnectedCallback() {this.reads.update();super.disconnectedCallback();}
  protected willUpdate() {
    this.reads.update(this.isConnected ? this.hass : undefined);
    if (this.kind==="equipment") {
      const {entry_id}=optionsFor(this.kind,this.raw);
      void this.reads.load("assets",ui("assets",entry_id?{entry_id}:{}));
    }
  }
  private emit(values: Record<string,unknown>) {
    this.raw={...this.raw,...values};
    this.dispatchEvent(new CustomEvent("config-changed",{detail:{config:this.raw},bubbles:true,composed:true}));
  }
  private form(fields: Field[],data: object,labels: Record<string,string>,changed: (values:Record<string,unknown>)=>void) {
    return html`<ha-form .hass=${this.hass} .schema=${fields} .data=${data}
      .computeLabel=${(field:Field)=>labels[field.name]??field.name} @value-changed=${(e:CustomEvent)=>{
        e.stopPropagation();
        changed(e.detail.value);
      }}></ha-form>`;
  }
  protected render() {
    const l=this.l, kind=this.kind, cfg=optionsFor(kind,this.raw), def=cardDefinitions[kind];
    const t=(fr:string,en:string)=>tr(l,fr,en);
    const assets=this.reads.read<{assets:AssetChoice[]}>("assets");
    const labels: Record<string,string> = {
      show_title:t("Afficher le titre","Show title"), title:t("Titre","Title"), show_icon:t("Afficher l’icône","Show icon"),
      icon:t("Icône","Icon"), layout:t("Disposition","Layout"), show_link:t("Lien vers Eleconomy","Link to Eleconomy"),
      period:t("Période","Period"), periods:t("Périodes","Periods"), indicators:t("Informations visibles","Visible information"),
      asset:t("Équipement ou groupe Eleconomy","Eleconomy device or group"), unit:t("Unité du graphique","Chart unit"),
      minutes:t("Fenêtre de puissance","Power window"), action:t("Action","Action"), entity:t("Entité","Entity"),
      navigation_path:t("Chemin Home Assistant","Home Assistant path"),
    };
    const options=periodOptions(kind).map(value=>({value,label:t(...periodNames[value])}));
    const appearance: Field[] = [
      bool("show_title"), ...(cfg.show_title?[{name:"title",selector:{text:{}}}]:[]),
      bool("show_icon"), ...(cfg.show_icon?[{name:"icon",selector:{icon:{}}}]:[]),
      picker("layout",[{value:"horizontal",label:t("Horizontale","Horizontal")},{value:"vertical",label:t("Verticale","Vertical")}]),
      bool("show_link"),
    ];
    const schema: Field[] = [
      ...(kind==="equipment" && assets.data ? [picker("asset",[
        ...assets.data.assets.map(a=>({value:a.key,label:assetLabel(a,l)})),
        ...(cfg.asset && !assets.data.assets.some(a=>a.key===cfg.asset)?[{value:cfg.asset,label:t("Ancien appareil indisponible","Previous device unavailable")}]:[]),
      ])] : []),
      ...(kind==="spending"?[picker("periods",options,true)]:["history","equipment"].includes(kind)?[picker("period",options)]:[]),
      ...(kind==="history"||kind==="equipment"?[picker("unit",["€","kWh"].map(value=>({value,label:value})))]:[]),
      ...(kind==="live" && cfg.indicators.includes("power_chart")?[picker("minutes",
        minuteOptions.map(n=>({value:String(n),label:`${n} min`})))] : []),
      picker("indicators",def.indicators.map(value=>({value,label:t(indicatorNames[value][0],indicatorNames[value][1])})),true),
    ];
    const data={...cfg,icon:this.raw.icon??cfg.icon,period:cfg.periods[0],minutes:String(cfg.minutes)};
    const group=(fields:Field[])=>{
      const visible = Object.fromEntries(fields.map(f=>[f.name,data[f.name as keyof typeof data]]));
      return this.form(fields,visible,labels,(values)=>{
        const changes=Object.fromEntries(fields.filter(({name})=>
          JSON.stringify(visible[name])!==JSON.stringify(values[name])).map(({name})=>[name,values[name]]));
        if ("minutes" in changes) changes.minutes=Number(changes.minutes)||60;
        if ("indicators" in changes && !Array.isArray(changes.indicators)) changes.indicators=[];
        if ("periods" in changes && !Array.isArray(changes.periods)) changes.periods=[];
        if (Object.keys(changes).length) this.emit(changes);
      });
    };
    const essentials={
      live:["power","power_chart","tariff","price"],spending:["spending","consumption","comparison"],
      history:["legend"],equipment:["name","consumption"],budget:["settlement","next_payment"],
    };
    return html`<div class="editor">
      ${kind==="equipment" && !assets.data?wait(assets,l,()=>nothing):nothing}
      ${kind==="equipment"&&assets.data&&!assets.data.assets.length?html`<p>${t("Ajoutez d’abord un appareil dans Eleconomy.","Add a device in Eleconomy first.")}</p>`:nothing}
      ${group(schema)}
      <div class="tools"><button @click=${()=>this.emit({indicators:essentials[kind]})}>${t("L’essentiel","Essentials")}</button>
      <button @click=${()=>this.emit({indicators:[...def.defaults]})}>${t("Par défaut","Defaults")}</button></div>
      <details><summary>${t("Apparence et actions","Appearance and actions")}</summary>
      ${group(appearance)}
      ${actionSlots.map(slot=>{
        const stored=this.raw[slot] as CardAction|undefined;
        const action=stored?.action ?? "none";
        const fields=[picker("action",[
          {value:"none",label:t("Aucune","None")},{value:"eleconomy",label:t("Ouvrir Eleconomy","Open Eleconomy")},
          {value:"navigate",label:t("Naviguer","Navigate")},{value:"more-info",label:t("Plus d’informations","More info")},
        ]), ...(action==="navigate"?[{name:"navigation_path",selector:{text:{}}}]:
          action==="more-info"?[{name:"entity",selector:{entity:{}}}]:[])];
        return html`<h3>${t(actionLabels[slot][0],actionLabels[slot][1])}</h3>
          ${this.form(fields,{...stored,action},labels,values=>this.emit({[slot]:values}))}`;
      })}
      </details></div>`;
  }
  static styles=[common,css`
    :host,ha-form{display:block;min-width:0}.editor{padding-block:8px;display:grid;gap:12px}
    details{padding:10px;border:1px solid var(--divider-color);border-radius:8px}
    h3{margin-block:12px 6px}
  `];
}
