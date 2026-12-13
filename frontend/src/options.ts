import {LitElement,html,css,nothing} from "lit";
import {keyed} from "lit/directives/keyed.js";
import {langOf,tr,labelOf} from "./model.ts";
import type {Context,Decimal,Hass} from "./model.ts";
import {common,icon,precision,tile} from "./views.ts";
import fr from "../../custom_components/eleconomy/translations/fr.json";
import en from "../../custom_components/eleconomy/translations/en.json";

type Field={name:string;required?:boolean;default?:unknown;description?:{suggested_value?:unknown};schema?:Field[]};
type Flow={flow_id:string;step_id:string;type:string;menu_options?:string[];reason?:string;
  data_schema?:Field[];errors?:Record<string,string>;description_placeholders?:Record<string,string>};
type Texts=Record<string,string>;
type Step={title:string;description?:string;data?:Texts;data_description?:Texts;menu_options?:Texts;
  sections?:Record<string,{name:string;data:Texts}>};
const endpoint="config/config_entries/options/flow";
export function settingRow(ico:string,title:string,hint:string,action:string|(()=>void),value="",busy=false) {
  const body=html`${icon("mdi:"+ico)}<span><strong>${title}</strong><small>${hint}</small></span>
    ${value?html`<span class="current">${value}</span>`:nothing}${icon("mdi:chevron-right")}`;
  return typeof action==="string"?html`<a class="setting" href=${action}>${body}</a>`:
    html`<button class="setting" ?disabled=${busy} @click=${action}>${body}</button>`;
}
export const rowStyles=css`
  .setting{width:100%;display:flex;align-items:center;gap:12px;padding:12px 2px;text-align:start;
    background:none;border:0;border-top:1px solid var(--divider-color);border-radius:0;text-decoration:none}
  .setting>span:first-of-type{flex:1;min-width:0}
  .setting strong,.setting small{display:block;line-height:1.45;overflow-wrap:anywhere}
  .setting small{font-size:.91rem;margin-top:2px}
  .setting ha-icon:first-child{color:color-mix(in srgb,var(--econ-accent) 72%,currentColor)}
  .setting ha-icon:last-child{color:var(--secondary-text-color);--mdc-icon-size:18px}
  .setting .current{font-size:.93rem;font-weight:600;max-width:31%;overflow-wrap:anywhere;text-align:end}
  .setting:hover{background:color-mix(in srgb,var(--econ-accent) 7%,transparent)}
  @container panel (max-width:540px){
    .setting{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:3px 9px}
    .setting ha-icon:last-child{grid-area:1/3/3}
    .setting .current{grid-column:2;max-width:none;text-align:start}
  }
`;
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
  static properties={hass:{},context:{},valuesSummary:{},flow:{state:true},busy:{state:true},message:{state:true},values:{state:true}};
  hass!:Hass;
  context!:Context;
  valuesSummary?:{monthly:Decimal;goal:Decimal};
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
    const action=(key:string,ico:string,hint:string,value?:string,name?:string)=>
      settingRow(ico,name??labels[key],hint,()=>void this.run(key),value,this.busy);
    const sources=(role:string)=>c.sources.filter(s=>s.role.split(":")[0]===role);
    const count=(role:string)=>String(sources(role).length);
    const monthly=this.valuesSummary?.monthly,goal=this.valuesSummary?.goal;
    const f=this.flow, text=(this.labels.step as Record<string,Step>)[f?.step_id??""];
    const fields:Texts={...text?.data};
    for(const [key,section] of Object.entries(text?.sections??{})){
      Object.assign(fields,section.data);
      fields[key]=section.name;
    }
    const fill=(s="")=>s.replace(/\{(\w+)\}/g,(_,key)=>f?.description_placeholders?.[key]??"");
    const fallback=html`<a href="/config/integrations/integration/eleconomy">${this.t("Secours natif Home Assistant","Home Assistant fallback")}</a>`;
    return html`${this.message&&!f?html`<p role="status">${this.message}</p>`:nothing}
    <div class="settings"><div>
      ${tile(this.t("Mes sources","My sources"),"mdi:transmission-tower",html`
        ${action("meter_only","meter-electric-outline",this.t("Énergie et puissance du logement","Home energy and power"),
          sources("energy")[0]?.name||sources("power")[0]?.name)}
        ${action("sources","connection",this.t("Choisir le mode de collecte et les sources","Choose collection mode and sources"),
          labelOf(c.mode,l),this.t("Mode de collecte","Collection mode"))}
        ${c.mode==="local"&&c.scope==="grid_import"&&c.zone==="Europe/Paris"?action("connect_existing","cloud-plus-outline",
          this.t("Relier une passerelle au compteur","Link a gateway to this meter")):nothing}
        ${action("tariff_sources","clock-outline",this.t("Tarif actif et compteurs d’énergie par catégorie","Active tariff and energy meters by category"),
          String(sources("tariff").length+sources("period").length))}
        ${action("temperature_only","thermometer",this.t("Capteur météo pour l’historique","Weather sensor for history"),sources("temperature")[0]?.name)}
        ${action("comparisons_only","compare-horizontal",this.t("Compteurs utilisés pour les vérifications","Meters used for cross-checks"),count("comparison"))}
        <details><summary>${this.t("Mes capteurs","My sensors")} (${c.sources.length})</summary>
        <p>${this.t("En local, au moins une source générale d’énergie ou de puissance est requise. Les autres sont facultatives.",
          "Local mode needs a main energy or active power source. Other sensors are optional.")}</p>
        ${c.sources.map(s=>html`<p><b>${labelOf(s.role,l)} · ${s.name}</b><br><small>${s.entity} · ${this.hass.states?.[s.entity]?.attributes.unit_of_measurement??"—"} · ${labelOf(s.issue??s.status,l)}</small></p>`)}</details>`)}
      ${tile(this.t("Mes équipements","My devices"),"mdi:power-plug-outline",html`
        ${action("equipment_only","power-plug",this.t("Sélection Énergie ou capteurs compatibles","Energy selection or compatible sensors"),count("equipment"))}
        ${action("equipment_names","rename-box-outline",this.t("Modifier les libellés partagés","Edit shared names"))}
        ${action("finance_only","layers-outline",this.t("Pièces et catégories dans le formulaire du contrat","Rooms and categories in the contract form"),
          "",this.t("Groupes et sous-compteurs","Groups and submeters"))}`)}
    </div><div>
      ${tile(this.t("Mes finances","My finances"),"mdi:wallet-outline",html`
        ${action("finance_only","file-document-outline",this.t("Fournisseur, abonnement et prix TTC","Supplier, subscription and tax-inclusive prices"))}
        ${action("payments_only","calendar-clock",this.t("Versements et dates de facturation","Payments and billing dates"),
          monthly!=null?precision(monthly,"€",l):"",this.t("Échéancier et cycle","Schedule and billing cycle"))}
        ${action("budget_only","bullseye-arrow",this.t("Objectif de dépenses mensuelles","Monthly spending goal"),goal!=null?precision(goal,"€",l):"")}
        ${settingRow("history",this.t("Tarifs et révisions","Rates and revisions"),this.t("Consulter les barèmes et leurs dates","View rates and effective dates"),"/eleconomy/contrat")}`)}
      <slot></slot>
      ${tile(this.t("Paramètres avancés","Advanced settings"),"mdi:cog-outline",html`
        ${action("history_only","database-clock-outline",this.t("Reprendre les données de Recorder","Recover Recorder data"))}
        ${action("advanced_only","tune",this.t("Seuils et conservation du détail","Thresholds and detail retention"),
          `${c.retention_days} ${this.t("jours","days")}`)}
        ${settingRow("shield-check-outline",labels.maintenance,this.t("Contrôler les sources et les imports","Check sources and imports"),"/eleconomy/fiabilite")}
        <details><summary>${this.t("Confidentialité et à propos","Privacy and about")}</summary>
          <p>Eleconomy · ${c.retention_days} ${this.t(
           "jours de détail à la demi-heure. Les interfaces financières d’Eleconomy restent réservées aux administrateurs. Les entités activées suivent les accès Home Assistant. Préférences locales par utilisateur.",
           "days of half-hour details. Eleconomy financial views remain admin-only. Enabled entities follow Home Assistant access. Local per-user preferences.")}</p></details>`)}
      ${tile("Home Assistant","mdi:home-assistant",html`
        ${settingRow("view-dashboard-outline",this.t("Tableaux de bord","Dashboards"),this.t("Ajouter une carte → Eleconomy","Add card → Eleconomy"),"/lovelace")}
        ${settingRow("cog-outline",this.t("Secours natif Home Assistant","Home Assistant fallback"),this.t("Ouvrir l’intégration et ses options","Open integration and options"),"/config/integrations/integration/eleconomy")}`)}
    </div></div>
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
  static styles=[common,rowStyles,css`
    .settings,.settings>div{display:grid;gap:14px;align-content:start;min-width:0}
    .settings{grid-template-columns:repeat(auto-fit,minmax(min(100%,430px),1fr))}
    .settings .tile{border-radius:14px;border-color:color-mix(in srgb,var(--secondary-text-color) 20%,transparent)}
    .settings h3{font-size:1.1rem}
    slot{display:contents}
    .settings p{margin-block:8px;overflow-wrap:anywhere}
    dialog{border:1px solid var(--divider-color);border-radius:16px;background:var(--card-background-color);color:inherit;
      max-height:85dvh;width:min(620px,96%);padding:20px;overflow:auto;overflow-wrap:anywhere}
    dialog::backdrop{background:#08152899}
    ha-form{display:block;margin:16px 0}
    dialog .tools{position:sticky;bottom:-20px;background:var(--card-background-color);padding:10px 0}
  `];
}
if(!customElements.get("eleconomy-options"))customElements.define("eleconomy-options",Options);
