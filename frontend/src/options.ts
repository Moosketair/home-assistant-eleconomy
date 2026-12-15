import {LitElement,html,css,nothing} from "lit";
import {keyed} from "lit/directives/keyed.js";
import {langOf,tr,labelOf} from "./model.ts";
import type {Context,Decimal,Hass} from "./model.ts";
import {common,icon,precision,tile} from "./views.ts";
import {financePages,financeReview,invalidFinanceDate,replacePage} from "./finance-form.ts";
import {historyActive,historyCandidates,historyDraft,historyEditor,historyPrefill,historySummary,prepareHistory} from "./options-history.ts";
import type {HistoryRange,HistoryReview} from "./options-history.ts";
import fr from "../../custom_components/eleconomy/translations/fr.json";
import en from "../../custom_components/eleconomy/translations/en.json";

type Field={name:string;required?:boolean;default?:unknown;description?:{suggested_value?:unknown};schema?:Field[];
  selector?:{entity?:{include_entities?:string[]}}};
type Flow={flow_id:string;step_id:string;type:string;menu_options?:string[];reason?:string;
  data_schema?:Field[];errors?:Record<string,string>;description_placeholders?:Record<string,string>};
type Texts=Record<string,string>;
type Step={title:string;description?:string;data?:Texts;data_description?:Texts;menu_options?:Texts;
  sections?:Record<string,{name:string;data:Texts}>};
const endpoint="config/config_entries/options/flow";
export function settingRow(ico:string,title:string,hint:string,action:string|(()=>void),value="",busy=false) {
  const body=html`${icon("mdi:"+ico)}<span><strong>${title}</strong>${hint?html`<small>${hint}</small>`:nothing}</span>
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
type Receipt={user:string;entry:string;until:number;history:boolean;task?:string;payments:boolean;state:"pending"|"saved"|"unknown"|"rejected"};
const receipts=new WeakMap<object,Receipt>();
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
  static properties={hass:{},context:{},openHistory:{type:Boolean},historyRange:{attribute:false},valuesSummary:{},
    flow:{state:true},busy:{state:true},message:{state:true},values:{state:true},draft:{state:true},review:{state:true},
    historyPage:{state:true},historyNotice:{state:true},task:{attribute:false},financePage:{state:true},checking:{state:true}};
  hass!:Hass;
  context!:Context;
  openHistory=false;
  task?:string;
  private financePage=0;
  private checking=false;
  historyRange?:HistoryRange;
  valuesSummary?:{monthly:Decimal;goal:Decimal};
  private flow?:Flow;
  private busy=false;
  private message="";
  private values:Record<string,unknown>={};
  private generation=0;
  private draft=historyDraft();
  private review?:HistoryReview;
  private reviewedActive=false;
  private historyPage:"follow"|"edit"="follow";
  private historyNotice=false;
  private sending=false;
  private initialReady=false;
  private session?:{connection:Hass["connection"];user:string;entry:string;zone:string;api:NonNullable<Hass["callApi"]>};
  private get l(){return langOf(this.hass);}
  private get labels(){return (this.l.startsWith("fr")?fr:en).options;}
  private t(a:string,b:string){return tr(this.l,a,b);}
  private get activeHistory(){return historyActive(this.context);}
  private sessionMatches(){
    return this.session?.connection===this.hass?.connection&&this.session?.user===this.hass?.user?.id&&
      this.session?.entry===this.context?.entry_id&&this.session?.zone===this.context?.zone&&
      this.hass?.connected!==false&&this.hass?.user?.is_admin===true;
  }
  private get historyIds(){
    const ids=this.flow?.data_schema?.find(f=>f.name==="history_sources")?.selector?.entity?.include_entities;
    return Array.isArray(ids)?ids:[];
  }
  private get candidates(){return historyCandidates(this.historyIds,this.context);}
  private get historyReview(){
    const candidates=this.candidates;
    return candidates.length===this.historyIds.length?prepareHistory(this.draft,candidates,this.context.today):undefined;
  }
  private reviewFocus(){
    void this.updateComplete.then(()=>{
      if(this.isConnected)this.renderRoot.querySelector<HTMLElement>("#options-title")?.focus();
    });
  }
  private get historyTitle(){return this.t("Récupérer mes anciens relevés","Recover earlier readings");}
  private followHistory(){return html`<a href="/eleconomy/fiabilite">${this.t("Voir l’avancement ou le bilan","View progress or report")}</a>`;}
  private receipt=()=>{
    if(!this.hass?.user?.is_admin||this.hass.connected===false||!this.context)return;
    const saved=receipts.get(this.hass.connection);
    // A hidden tab can stay unmounted indefinitely. Never age out a recovery
    // notice before the user can dismiss it or deliberately start another task.
    if(saved&&saved.entry===this.context.entry_id&&saved.user===this.hass.user.id&&
      (saved.history||saved.until>Date.now())){
      this.historyNotice=saved.history;
      this.message=saved.state==="pending"?this.t("Envoi en cours. Attendez la réponse.","Sending. Wait for the response."):
        saved.state==="rejected"?this.t("Demande non enregistrée. Rouvrez les réglages.","Request not saved. Reopen settings."):
        saved.state==="unknown"?saved.history?
          this.t("Accusé de réception indisponible. Vérifiez le suivi avant de préparer une autre demande.",
            "Acknowledgement unavailable. Check progress before preparing another request."):
           saved.payments?this.t("Enregistrement non confirmé. Vérifiez « Échéancier et cycle ».",
             "Save not confirmed. Check “Schedule and billing cycle”."):
          this.t("Enregistrement non confirmé. Vérifiez le contrat et les groupes avant de recommencer.",
            "Save not confirmed. Check the contract and groups before trying again."):
        saved.history?this.t("Demande de récupération acceptée.","Recovery request accepted."):
        this.t("Réglages enregistrés.","Settings saved.");
      return saved;
    }
  };
  connectedCallback(){
    super.connectedCallback();
    acknowledgements.addEventListener("saved",this.receipt);
  }
  protected updated(){
    if(this.initialReady||!this.hass||this.hass.connected===false||!this.context)return;
    this.initialReady=true;
    const saved=this.receipt();
    if(saved&&(saved.state==="pending"||saved.state==="unknown"||
      saved.history&&this.openHistory||this.task&&saved.task===this.task))return;
    if(this.openHistory)void this.run("history_only",this.historyRange&&{...this.historyRange});
    else if(this.task==="payments")void this.run("payments_only");
    else if(this.task==="budget")void this.run("budget_only");
    else if(this.task==="devices")void this.run("equipment_only");
    else if(this.task==="groups")void this.run("finance_only",undefined,true);
  }
  protected willUpdate(){
    if(this.session&&!this.sessionMatches())this.close();
  }
  disconnectedCallback(){
    acknowledgements.removeEventListener("saved",this.receipt);
    this.close();super.disconnectedCallback();
  }
  private close(){
    this.generation++;
    this.financePage=0;this.checking=false;
    const id=this.flow?.flow_id,api=this.session?.api;
    this.flow=undefined;this.busy=false;this.values={};this.message="";this.historyNotice=false;
    this.session=undefined;this.draft=historyDraft();this.review=undefined;this.historyPage="follow";
    this.shadowRoot?.querySelector("dialog")?.close();
    if(id&&!this.sending)void api?.("DELETE",`${endpoint}/${id}`,{}).catch(()=>{});
    this.sending=false;
  }
  private async run(step?:string,range?:HistoryRange,groups=false){
    if(this.busy||!this.hass?.user?.is_admin||this.hass.connected===false||!this.hass.callApi||!this.context)return;
    const {connection,user}=this.hass,{entry_id:entry,zone}=this.context;
    const history=step?step==="history_only":this.flow?.step_id==="history_only";
    const prior=receipts.get(connection);
    if(prior?.state==="pending"&&prior.user===user.id&&prior.entry===entry){
      this.receipt();
      return;
    }
    let payload:object=this.values;
    const api=this.hass.callApi.bind(this.hass);
    if(step){
      this.close();
      this.session={connection,user:user.id,entry,zone,api};
    }else{
      if(!this.flow||!this.sessionMatches())return;
      if(history){
        const review=this.review,current=this.historyReview;
        if(review&&this.reviewedActive!==this.activeHistory){
          this.review=undefined;
          this.message=this.t("La récupération a changé. Vérifiez à nouveau la demande.",
            "Recovery status changed. Review the request again.");
          this.reviewFocus();
          return;
        }
        const currentSources=current?.sources.map(s=>[s.entity,s.epoch,s.role,s.scope,s.name]);
        const reviewed=review?.sources.map(s=>[s.entity,s.epoch,s.role,s.scope,s.name]);
        // Check the source snapshot, but keep the exact dates already reviewed.
        if(!review||!current||JSON.stringify(currentSources)!==JSON.stringify(reviewed)){
          this.close();
          this.message=this.t("Les sources ont changé. Rouvrez l’assistant.","Sources changed. Reopen the assistant.");
          this.dispatchEvent(new CustomEvent("refresh"));
          return;
        }
        payload=review.payload;
      }
    }
    const generation=++this.generation;
    const isCurrent=()=>generation===this.generation&&this.sessionMatches()&&this.isConnected;
    const receipt:Receipt={user:user.id,entry,until:Infinity,history,task:this.task,
      payments:this.flow?.step_id==="payments_only",state:"pending"};
    this.sending=!step&&(history||this.checking);
    if(this.sending)receipts.set(connection,receipt);
    else receipts.delete(connection);
    const publish=(state:Receipt["state"])=>{
      receipt.state=state;
      receipt.until=Date.now()+(state==="unknown"?60000:15000);
      receipts.set(connection,receipt);
      acknowledgements.dispatchEvent(new Event("saved"));
    };
    this.message="";this.busy=true;
    try{
      if(step){
        const menu=await api<Flow>("POST",endpoint,{handler:entry});
        if(!isCurrent()){
          if(menu.flow_id)void api("DELETE",`${endpoint}/${menu.flow_id}`,{}).catch(()=>{});
          return;
        }
        this.flow=menu;
        if(!menu.menu_options?.includes(step))throw Error();
      }
      const previous=this.flow!;
      const result=await api<Flow>("POST",`${endpoint}/${previous.flow_id}`,step?{next_step_id:step}:payload);
      if(result.type==="create_entry")publish("saved");
      else if(receipts.get(connection)===receipt){
        if(!isCurrent())publish("rejected");
        else receipts.delete(connection);
      }
      if(!isCurrent())return;
      this.sending=false;
      if(result.type==="create_entry"||result.type==="abort"){
        this.flow=undefined;
        this.close();
        if(result.type==="create_entry")this.receipt();
        else this.message=
          (this.labels.abort as Texts)[result.reason??""]??this.t("Opération annulée.","Cancelled.");
        this.dispatchEvent(new CustomEvent("refresh"));
        return;
      }
      if(result.type!=="form"||(history&&result.step_id!=="history_only"))throw Error();
      this.flow=result;
      if(history){
        this.review=undefined;
        if(step){
          const candidates=this.candidates;
          this.historyPage=this.activeHistory?"follow":"edit";
          this.draft=historyPrefill(range,candidates.length===this.historyIds.length?candidates:[],this.context.today);
        }
        else this.draft={...this.draft,identity:"unknown",since:""};
      }else{
        this.checking=false;
        this.values=suggestions(result.data_schema??[]);
        this.financePage=groups?Math.max(0,financePages(result.data_schema??[],this.l)
          .findIndex(page=>page.fields.some(field=>field.name==="equipment_graph"))):0;
      }
      await this.updateComplete;
      if(!isCurrent())return;
      const dialog=this.renderRoot.querySelector("dialog");
      if(dialog&&!dialog.open)dialog.showModal();
      if(history)this.reviewFocus();
    }catch{
      if(receipts.get(connection)===receipt&&receipt.state==="pending")publish("unknown");
      if(!isCurrent())return;
      if(this.sending){
        this.close();
        this.receipt();
        this.dispatchEvent(new CustomEvent("refresh"));
        return;
      }
      if(this.flow?.type==="menu")this.close();
      this.message=this.t("Ouverture ou validation impossible. Vérifiez les champs ou utilisez le secours natif.",
        "Could not open or validate. Check the fields or use native fallback.");
    }finally{if(generation===this.generation)this.busy=false;}
  }
  private historyWizard(f:Flow,fallback:ReturnType<typeof html>){
    const c=this.context, review=this.review, candidates=this.candidates;
    const interrupted=c.history_status==="interrupted"||c.history_status==="paused";
    const cancel=html`<button ?disabled=${this.busy} @click=${()=>this.close()}>${this.t("Annuler","Cancel")}</button>`;
    const title=review?this.t("Vérifier la demande","Review the request"):this.historyTitle;
    return html`
      <h2 id="options-title" tabindex="-1">${title}</h2>
      ${this.message?html`<p role="alert">${this.message}</p>`:nothing}
      ${this.historyPage==="follow"?html`
        <p role="status">${this.t("Récupération en cours. Fermer cette fenêtre ne l’arrête pas.",
          "Recovery in progress. Closing this window will not stop it.")}</p>
        <div class="tools">${this.followHistory()}
          <button @click=${()=>{this.historyPage="edit";this.reviewFocus();}}>${this.t(
            "Préparer une autre demande","Prepare another request")}</button>${cancel}</div>`:
      review?html`
        ${historySummary(review,this.l,c.zone,f.description_placeholders?.available)}
        ${this.activeHistory?html`<p role="status">${this.t("Cette demande remplacera la récupération en cours.",
          "This request will replace the recovery in progress.")}</p>`:
          html`<p class="quiet">${this.t("Si une récupération est en cours à l’envoi, cette demande la remplacera.",
            "If a recovery is in progress when you submit, this request will replace it.")}</p>`}
        ${this.busy?html`<p role="status">${this.t("Envoi de la demande…","Sending request…")}</p>`:nothing}
        <div class="tools">
          <button class="action" ?disabled=${this.busy} @click=${()=>void this.run()}>
            ${this.activeHistory?this.t("Remplacer et relire","Replace and reread"):this.t("Relire ces jours","Reread these days")}</button>
          <button ?disabled=${this.busy} @click=${()=>{this.review=undefined;this.reviewFocus();}}>${this.t("Modifier","Edit")}</button>
          ${cancel}</div>`:
      candidates.length&&candidates.length===this.historyIds.length?html`
        ${interrupted?html`<p role="status">${this.t(
          "Récupération interrompue. Recharger l’intégration peut reprendre la demande précédente. Cet assistant prépare une nouvelle demande.",
          "Recovery interrupted. Reloading the integration may resume the previous request. This assistant prepares a new request.")}</p>`:nothing}
        ${Object.values(f.errors??{}).map(error=>html`<p role="alert">${(this.labels.error as Texts)[error]??error}</p>`)}
        ${historyEditor(this.draft,candidates,c,this.l,update=>{this.draft={...this.draft,...update};})}
        <div class="tools"><button class="action" ?disabled=${this.busy||!this.historyReview} @click=${()=>{
          this.message="";this.reviewedActive=this.activeHistory;
          this.review=this.historyReview;this.reviewFocus();
        }}>${this.t("Vérifier sans envoyer","Review without sending")}</button>${cancel}${fallback}</div>`:
      html`<p role="status">${this.historyIds.length?
        this.t("La liste des compteurs a changé. Actualisez le panneau avant de rouvrir l’assistant.",
          "The meter list changed. Refresh the panel before reopening the assistant."):
        this.t("Aucun compteur cumulé admissible à la relecture. Vérifiez les sources dans État des données.",
          "No cumulative meter is eligible for rereading. Check your sources in Data status.")}</p>
        <div class="tools"><a href="/eleconomy/fiabilite">${this.t("État des données","Data status")}</a>
          ${cancel}${fallback}</div>`}`;
  }
  protected render(){
    const c=this.context,l=this.l;
    if(!this.hass?.user?.is_admin||!c||this.hass.connected===false)return nothing;
    const labels=this.labels.step.init.menu_options as Texts;
    const action=(key:string,ico:string,hint:string,value?:string,name?:string,groups=false)=>
      settingRow(ico,name??labels[key],hint,()=>void this.run(key,undefined,groups),value,this.busy);
    const sources=(role:string)=>c.sources.filter(s=>s.role.split(":")[0]===role);
    const count=(role:string)=>String(sources(role).length);
    const monthly=this.valuesSummary?.monthly,goal=this.valuesSummary?.goal;
    const f=this.flow, text=(this.labels.step as Record<string,Step>)[f?.step_id??""];
    const schema=f?.data_schema??[];
    const pages=f?.step_id?.startsWith("finance_")?financePages(schema,l):[];
    const current=pages[this.financePage];
    const reviewable=!!current||f?.step_id==="payments_only";
    const fields:Texts={...text?.data};
    for(const [key,section] of Object.entries(text?.sections??{})){
      Object.assign(fields,section.data);
      fields[key]=section.name;
    }
    const go=(index:number)=>{
      this.message="";
      this.checking=index===pages.length;
      if(this.checking){
        const invalid=invalidFinanceDate(schema,this.values);
        if(invalid){
          this.checking=false;
          this.financePage=Math.max(0,pages.findIndex(page=>page.fields.some(field=>field.name===invalid.pageField)));
          const label=fields[invalid.field]??fields[invalid.pageField]??this.t("Date","Date");
          this.message=`${label} · ${this.t("Saisissez une date valide (AAAA-MM-JJ).","Enter a valid date (YYYY-MM-DD).")}`;
        }
      }else this.financePage=index;
      this.reviewFocus();
    };
    const fill=(s="")=>s.replace(/\{(\w+)\}/g,(_,key)=>f?.description_placeholders?.[key]??"");
    const fallback=html`<a href="/config/integrations/integration/eleconomy">${this.t("Secours natif Home Assistant","Home Assistant fallback")}</a>`;
    const notice=receipts.get(this.hass.connection);
    return html`${this.message&&!f?html`<p role="status">${this.message} ${this.historyNotice?html`
      ${this.followHistory()}
      ${notice?.history&&notice.state!=="pending"?html`<button @click=${()=>{
        if(receipts.get(this.hass.connection)!==notice)return;
        receipts.delete(this.hass.connection);
        this.message="";this.historyNotice=false;
      }}>${this.t("Fermer l’avis","Dismiss notice")}</button>`:nothing}`:nothing}</p>`:nothing}
    <div class="settings"><div>
      ${tile(this.t("Mes sources","My sources"),"mdi:transmission-tower",html`
        ${action("meter_only","meter-electric-outline",this.t("Énergie, puissance active","Energy, active power"),
          sources("energy")[0]?.name||sources("power")[0]?.name)}
        ${action("sources","connection","",labelOf(c.mode,l),this.t("Mode de collecte","Collection mode"))}
        ${c.mode==="local"&&c.scope==="grid_import"&&c.zone==="Europe/Paris"?action("connect_existing","cloud-plus-outline",""):nothing}
        ${action("tariff_sources","clock-outline",this.t("Tarif actif, index","Active rate, indexes"),
          String(sources("tariff").length+sources("period").length))}
        ${action("temperature_only","thermometer","",sources("temperature")[0]?.name)}
        ${action("comparisons_only","compare-horizontal","",count("comparison"))}
        <details><summary>${this.t("Mes capteurs","My sensors")} (${c.sources.length})</summary>
        <p>${this.t("En local, au moins une source générale d’énergie ou de puissance est requise. Les autres sont facultatives.",
          "Local mode needs a main energy or active power source. Other sensors are optional.")}</p>
        ${c.sources.map(s=>html`<p><b>${labelOf(s.role,l)} · ${s.name}</b><br><small>${s.entity} · ${this.hass.states?.[s.entity]?.attributes.unit_of_measurement??"—"} · ${labelOf(s.issue??s.status,l)}</small></p>`)}</details>`)}
      ${tile(this.t("Mes appareils","My devices"),"mdi:power-plug-outline",html`
        ${action("equipment_only","power-plug",this.t("Énergie ou capteurs","Energy or sensors"),count("equipment"))}
        ${action("equipment_names","rename-box-outline",this.t("Noms partagés","Shared names"))}
        ${action("finance_only","layers-outline","",
          "",this.t("Groupes et sous-compteurs","Groups and submeters"),true)}`)}
    </div><div>
      ${tile(this.t("Mes finances","My finances"),"mdi:wallet-outline",html`
        ${action("finance_only","file-document-outline",this.t("Abonnement, prix TTC","Subscription, prices incl. tax"))}
        ${action("payments_only","calendar-clock","",
          monthly!=null?precision(monthly,"€",l):"",this.t("Échéancier et cycle","Schedule and billing cycle"))}
        ${action("budget_only","bullseye-arrow","",goal!=null?precision(goal,"€",l):"")}
        ${settingRow("history",this.t("Tarifs et révisions","Rates and revisions"),"","/eleconomy/contrat")}`)}
       <slot></slot>
       ${tile(this.t("Récupération de données","Data recovery"),"mdi:database-clock-outline",html`
         ${this.activeHistory?settingRow("progress-clock",this.t("Récupération en cours","Recovery in progress"),
           this.t("Voir l’avancement","View progress"),"/eleconomy/fiabilite"):nothing}
         ${action("history_only","database-clock-outline",this.t("Compteurs et dates","Meters and dates"),
           "",this.activeHistory?this.t("Préparer une autre demande","Prepare another request"):this.historyTitle)}`)}
       ${tile(this.t("Paramètres avancés","Advanced settings"),"mdi:cog-outline",html`
         ${action("advanced_only","tune",this.t("Seuils, rétention","Thresholds, retention"),
           `${c.retention_days} ${this.t("jours","days")}`)}
         ${settingRow("shield-check-outline",labels.maintenance,"","/eleconomy/fiabilite")}
        <details><summary>${this.t("Confidentialité et à propos","Privacy and about")}</summary>
          <p>Eleconomy · ${c.retention_days} ${this.t(
           "jours de détail à la demi-heure. Les interfaces financières d’Eleconomy restent réservées aux administrateurs. Les entités activées suivent les accès Home Assistant. Préférences locales par utilisateur.",
           "days of half-hour details. Eleconomy financial views remain admin-only. Enabled entities follow Home Assistant access. Local per-user preferences.")}</p></details>`)}
      ${tile("Home Assistant","mdi:home-assistant",html`
         ${settingRow("view-dashboard-outline",this.t("Tableaux de bord","Dashboards"),this.t("Ajouter une carte Eleconomy","Add Eleconomy card"),"/lovelace")}
         ${settingRow("cog-outline",this.t("Secours natif Home Assistant","Home Assistant fallback"),"","/config/integrations/integration/eleconomy")}`)}
    </div></div>
    <dialog aria-labelledby="options-title" @cancel=${(e:Event)=>{e.preventDefault();if(!this.busy)this.close();}}>
      ${f?.step_id==="history_only"&&f.type==="form"?this.historyWizard(f,fallback):
        f&&text&&f.type==="form"?keyed(f.step_id,html`<h2 id="options-title" tabindex="-1">${fill(text.title)}</h2>
        ${current?html`<div class="page-choices">${pages.map((page,i)=>html`<button ?disabled=${this.busy}
          aria-pressed=${!this.checking&&i===this.financePage} @click=${()=>go(i)}>${page.title}</button>`)}</div>`:nothing}
        <p class="quiet">${fill(text.description)}</p>
        ${Object.entries(f.errors??{}).map(([field,error])=>html`<p role="alert">${text.data?.[field]??""} ${(this.labels.error as Texts)[error]??error}</p>`)}
        ${this.checking?financeReview(schema,fields,this.values,l):keyed(this.financePage,html`
        <ha-form .hass=${this.hass} .schema=${current?.fields??schema} .data=${this.values} .disabled=${this.busy}
          .computeLabel=${(field:Field)=>`${fill(fields[field.name]??field.name)}${field.required?" *":""}`}
          .computeHelper=${(field:Field)=>fill(text.data_description?.[field.name])}
          @value-changed=${(e:CustomEvent)=>{
            if(!this.busy&&!this.checking)this.values=current?replacePage(this.values,current.fields,e.detail.value):e.detail.value;
          }}></ha-form>`)}
        ${this.message?html`<p role="alert">${this.message}</p>`:nothing}
        <div class="tools">
        ${this.checking?html`<button ?disabled=${this.busy} @click=${()=>{this.checking=false;this.reviewFocus();}}>${this.t("Modifier","Edit")}</button>`:nothing}
        ${current&&!this.checking&&this.financePage+1<pages.length?html`<button ?disabled=${this.busy}
          @click=${()=>go(this.financePage+1)}>${this.t("Suivant","Next")}</button>`:nothing}
        ${reviewable&&!this.checking?html`<button class="action" ?disabled=${this.busy}
          @click=${()=>go(pages.length)}>${this.t("Vérifier sans envoyer","Review without sending")}</button>`:
          html`<button class="action" ?disabled=${this.busy} @click=${()=>void this.run()}>${this.t("Valider","Submit")}</button>`}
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
    .page-choices{display:flex;flex-wrap:wrap;gap:6px}
    .page-choices button{min-height:44px}
    dialog fieldset{border:1px solid var(--divider-color);border-radius:8px;min-width:0;margin:12px 0;padding:10px}
    .history-choice,.history-date{display:flex;gap:8px;padding:5px 0;align-items:center}
    .history-choice{min-height:44px}
    .history-choice small{display:block;color:var(--secondary-text-color)}
    .history-date{flex-direction:column;align-items:stretch}
    .history-date input,.history-date select{min-height:44px;color-scheme:light dark;min-width:0}
    .history-dates{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,165px),1fr));gap:8px}
    dialog .tools{position:sticky;bottom:-20px;background:var(--card-background-color);padding:10px 0}
  `];
}
if(!customElements.get("eleconomy-options"))customElements.define("eleconomy-options",Options);
