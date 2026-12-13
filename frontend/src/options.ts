import {LitElement,html,css,nothing} from "lit";
import {keyed} from "lit/directives/keyed.js";
import {langOf,tr,labelOf} from "./model.ts";
import type {Context,Hass} from "./model.ts";
import {common,icon,tile} from "./views.ts";
import fr from "../../custom_components/eleconomy/translations/fr.json";
import en from "../../custom_components/eleconomy/translations/en.json";

type Field={name:string;required?:boolean;default?:unknown;description?:{suggested_value?:unknown};schema?:Field[]};
type Flow={flow_id:string;step_id:string;type:string;menu_options?:string[];reason?:string;
  data_schema?:Field[];errors?:Record<string,string>;description_placeholders?:Record<string,string>};
type Texts=Record<string,string>;
type Step={title:string;description?:string;data?:Texts;data_description?:Texts;menu_options?:Texts;
  sections?:Record<string,{name:string;data:Texts}>};
const endpoint="config/config_entries/options/flow";
// Home Assistant may recreate the panel between the options write and its HTTP
// acknowledgement. Retain only the acknowledgement, never the submitted data.
const receipts=new WeakMap<object,{user:string;entry:string;until:number}>();
const acknowledgements=new EventTarget();
function suggestions(fields:Field[]){
  const values:Record<string,unknown>={};
  for(const field of fields){
    const v=field.description?.suggested_value??field.default;
    if(v!=null)values[field.name]=v;
    else if(Array.isArray(field.schema)){
      const nested=suggestions(field.schema);
      if(Object.keys(nested).length)values[field.name]=nested;
    }
  }
  return values;
}

// Use the very same state machine, selectors and server validation as Configure.
// A draft is scoped to the current admin, entry and open dialog only.
class Options extends LitElement {
  static properties={hass:{},context:{},flow:{state:true},busy:{state:true},message:{state:true},values:{state:true}};
  hass!:Hass;
  context!:Context;
  private flow?:Flow;
  private busy=false;
  private message="";
  private values:Record<string,unknown>={};
  private generation=0;
  private get l(){return langOf(this.hass);}
  private get labels(){return (this.l.startsWith("fr")?fr:en).options;}
  private t(a:string,b:string){return tr(this.l,a,b);}
  private receipt=()=>{
    const saved=receipts.get(this.hass.connection);
    if(saved&&saved.entry===this.context.entry_id&&saved.user===this.hass.user?.id&&saved.until>Date.now()){
      this.message=this.t("Réglages enregistrés.","Settings saved.");
    }
  };
  connectedCallback(){
    super.connectedCallback();
    acknowledgements.addEventListener("saved",this.receipt);
  }
  protected firstUpdated(){this.receipt();}
  disconnectedCallback(){
    acknowledgements.removeEventListener("saved",this.receipt);
    this.close();super.disconnectedCallback();
  }
  private close(){
    this.generation++;
    const id=this.flow?.flow_id;
    this.flow=undefined;this.busy=false;this.values={};this.message="";
    this.shadowRoot?.querySelector("dialog")?.close();
    if(id)void this.hass.callApi?.("DELETE",`${endpoint}/${id}`,{}).catch(()=>{});
  }
  private async run(step?:string){
    if(this.busy||!this.hass?.user?.is_admin||!this.hass.callApi)return;
    const generation=++this.generation;
    const {connection,user}=this.hass,entry=this.context.entry_id;
    receipts.delete(connection);
    this.message="";this.busy=true;
    const api=this.hass.callApi.bind(this.hass);
    try{
      if(step){
        const menu=await api<Flow>("POST",endpoint,{handler:this.context.entry_id});
        if(generation!==this.generation){
          if(menu.flow_id)void api("DELETE",`${endpoint}/${menu.flow_id}`,{}).catch(()=>{});
          return;
        }
        this.flow=menu;
        if(!menu.menu_options?.includes(step))throw Error();
      }
      const previous=this.flow!;
      const result=await api<Flow>("POST",`${endpoint}/${previous.flow_id}`,step?{next_step_id:step}:this.values);
      if(result.type==="create_entry"){
        receipts.set(connection,{user:user.id,entry,until:Date.now()+5000});
        acknowledgements.dispatchEvent(new Event("saved"));
      }
      if(generation!==this.generation)return;
      if(result.type==="create_entry"||result.type==="abort"){
        this.flow=undefined;
        this.close();
        this.message=result.type==="create_entry"?this.t("Réglages enregistrés.","Settings saved."):
          (this.labels.abort as Texts)[result.reason??""]??this.t("Opération annulée.","Cancelled.");
        this.dispatchEvent(new CustomEvent("refresh"));
        return;
      }
      if(result.type!=="form")throw Error();
      this.values=suggestions(result.data_schema??[]);
      this.flow=result;
      await this.updateComplete;
      this.shadowRoot!.querySelector("dialog")!.showModal();
    }catch{
      if(generation!==this.generation)return;
      if(this.flow?.type==="menu")this.close();
      this.message=this.t("Ouverture ou validation impossible. Vérifiez les champs ou utilisez le secours natif.",
        "Could not open or validate. Check the fields or use native fallback.");
    }finally{if(generation===this.generation)this.busy=false;}
  }
  protected render(){
    const c=this.context,l=this.l;
    if(!this.hass.user?.is_admin)return nothing;
    const labels=this.labels.step.init.menu_options as Texts;
    const action=(key:string,name?:string)=>html`<button ?disabled=${this.busy} @click=${()=>void this.run(key)}>${name??labels[key]}</button>`;
    const f=this.flow, text=(this.labels.step as Record<string,Step>)[f?.step_id??""];
    const fields:Texts={...text?.data};
    for(const [key,section] of Object.entries(text?.sections??{})){
      Object.assign(fields,section.data);
      fields[key]=section.name;
    }
    const fill=(s="")=>s.replace(/\{(\w+)\}/g,(_,key)=>f?.description_placeholders?.[key]??"");
    const fallback=html`<a href="/config/integrations/integration/eleconomy">${this.t("Secours natif Home Assistant","Home Assistant fallback")}</a>`;
    return html`${this.message&&!f?html`<p role="status">${this.message}</p>`:nothing}
    <div class="settings">
      ${tile(this.t("Mes sources","My sources"),"mdi:transmission-tower",html`
        <p>${this.t("Mode","Mode")} · ${labelOf(c.mode,l)}</p>
        <div class="tools">${action("meter_only")}${action("sources")}${action("tariff_sources")}
          ${c.mode==="local"&&c.scope==="grid_import"&&c.zone==="Europe/Paris"?action("connect_existing"):nothing}
          ${action("temperature_only")}${action("comparisons_only")}</div>
        <details><summary>${this.t("Mes capteurs","My sensors")} (${c.sources.length})</summary>
        <p>${this.t("En local, au moins une source générale d’énergie ou de puissance est requise. Les autres sont facultatives.",
          "Local mode needs a main energy or active power source. Other sensors are optional.")}</p>
        ${c.sources.map(s=>html`<p><b>${labelOf(s.role,l)} · ${s.name}</b><br><small>${s.entity} · ${this.hass.states?.[s.entity]?.attributes.unit_of_measurement??"—"} · ${labelOf(s.issue??s.status,l)}</small></p>`)}</details>`)}
      ${tile(this.t("Mes équipements","My devices"),"mdi:power-plug-outline",html`
        <p class="quiet">${this.t("Sélectionnez les capteurs détectés dans Énergie ou choisissez d’autres capteurs compatibles.",
          "Select sensors detected in Energy or choose other compatible sensors.")}</p>
        <div class="tools">${action("equipment_only")}${action("equipment_names")}
        ${action("finance_only",this.t("Groupes et sous-compteurs","Groups and submeters"))}</div>`)}
      ${tile(this.t("Mes finances","My finances"),"mdi:wallet-outline",html`<div class="tools">
        ${action("finance_only")}${action("payments_only",this.t("Échéancier et cycle","Schedule and billing cycle"))}${action("budget_only")}
        <a href="/eleconomy/contrat">${this.t("Tarifs et révisions","Rates and revisions")}</a></div>`)}
      <slot></slot>
      ${tile("Home Assistant","mdi:home-assistant",html`
        <p>${this.t("Ajouter une carte → Eleconomy depuis un tableau de bord modifiable.","Add card → Eleconomy from an editable dashboard.")}</p>
        <a href="/lovelace">${this.t("Ouvrir les tableaux de bord","Open dashboards")}</a>
        <p class="quiet">${this.t("Entités personnalisables : prévues ultérieurement.","Custom entities are planned for a future release.")}</p>`)}
      ${tile(this.t("Paramètres avancés","Advanced settings"),"mdi:cog-outline",html`
        <div class="tools">${action("history_only")}${action("advanced_only")}<a href="/eleconomy/fiabilite">${labels.maintenance}</a></div>
        <details><summary>${this.t("Confidentialité et à propos","Privacy and about")}</summary>
          <p>Eleconomy · ${c.retention_days} ${this.t("jours de détail à la demi-heure. Données financières réservées aux administrateurs. Préférences locales par utilisateur.",
          "days of half-hour details. Financial data is restricted to administrators. Local per-user preferences.")}</p></details>${fallback}`)}
    </div>
    <dialog @cancel=${()=>this.close()}>
      ${f&&text&&f.type==="form"?keyed(f.step_id,html`<h2>${fill(text.title)}</h2><p class="quiet">${fill(text.description)}</p>
        ${Object.entries(f.errors??{}).map(([field,error])=>html`<p role="alert">${text.data?.[field]??""} ${(this.labels.error as Texts)[error]??error}</p>`)}
        <ha-form .hass=${this.hass} .schema=${f.data_schema} .data=${this.values} .disabled=${this.busy}
          .computeLabel=${(field:Field)=>`${fill(fields[field.name]??field.name)}${field.required?" *":""}`}
          .computeHelper=${(field:Field)=>fill(text.data_description?.[field.name])}
          @value-changed=${(e:CustomEvent)=>{this.values=e.detail.value;}}></ha-form>
        ${this.message?html`<p role="alert">${this.message}</p>`:nothing}
        <div class="tools"><button class="action" ?disabled=${this.busy} @click=${()=>void this.run()}>${this.t("Valider","Submit")}</button>
        <button ?disabled=${this.busy} @click=${()=>this.close()}>${this.t("Annuler","Cancel")}</button>${fallback}</div>`):nothing}
    </dialog>`;
  }
  static styles=[common,css`
    .settings{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr));gap:14px}
    .settings p{margin-block:8px;overflow-wrap:anywhere}
    dialog{border:1px solid var(--divider-color);border-radius:16px;background:var(--card-background-color);color:inherit;
      max-height:85dvh;width:min(620px,96%);padding:20px;overflow:auto;overflow-wrap:anywhere}
    dialog::backdrop{background:#08152899}
    ha-form{display:block;margin:16px 0}
    dialog .tools{position:sticky;bottom:-20px;background:var(--card-background-color);padding:10px 0}
  `];
}
if(!customElements.get("eleconomy-options"))customElements.define("eleconomy-options",Options);
