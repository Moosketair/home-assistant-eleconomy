import { css, html, LitElement, nothing } from "lit";
import { Reads } from "./client.ts";
import { civilDate, clock, labelOf, langOf, tr } from "./model.ts";
import type { Context, Hass } from "./model.ts";
import { common, definitions, missing, tile, wait } from "./views.ts";

type Erase = "erase_now"|"erase_rebuild"|"factory";
type MaintenanceState = {status:string; recalculation_pending_days:number; last_publication:number|null;
  start?:string; end?:string; scheduled_days?:number; remaining_days?:number};

class MaintenanceView extends LitElement {
  static properties = {hass:{}, context:{}, working:{state:true}, notice:{state:true}, confirmation:{state:true}};
  hass?:Hass;
  context?:Context;
  private working=false;
  private notice="";
  private confirmation?:{operation:Erase; token:string};
  private reads=new Reads(()=>this.requestUpdate());
  private version=0;
  private get l(){return langOf(this.hass);}
  private t(fr:string,en:string){return tr(this.l,fr,en);}
  private msg(action:string, fields:object={}) {
    return {type:"eleconomy/maintenance", entry_id:this.context?.entry_id, action, ...fields};
  }
  private refresh() {
    if (this.isConnected && this.context) void this.reads.load("status",this.msg("status"),true);
  }
  protected willUpdate(changed:Map<PropertyKey,unknown>) {
    const identity=this.reads.update(this.hass);
    if (identity || (changed.has("context") && (changed.get("context") as Context|undefined)?.entry_id!==this.context?.entry_id)){
      this.version++;
      this.working=false; this.notice=""; this.confirmation=undefined;
      this.reads.clear();
    }
    if (identity || changed.has("context")) this.refresh();
  }
  disconnectedCallback(){
    this.version++;
    this.working=false; this.confirmation=undefined;
    this.reads.update();
    super.disconnectedCallback();
  }
  private async run(action:string, fields:object={}) {
    const c=this.context,h=this.hass;
    if (!c || !h?.user?.is_admin || this.working) return;
    const version=this.version;
    this.working=true;
    this.notice="";
    try {
      const state=await h.callWS<{confirmation?:string; quick_check?:string; status?:string}>(this.msg(action,fields));
      if (version!==this.version) return;
      if (action==="prepare"&&state.confirmation) this.confirmation={operation:(fields as {operation:Erase}).operation, token:state.confirmation};
      else if (action==="verify") this.notice=state.quick_check==="ok"?
        this.t("Intégrité SQLite vérifiée. Aucune donnée modifiée.","SQLite integrity checked. No data changed."):
        this.t("Vérification incomplète ou anomalie détectée.","Check incomplete or issue detected.");
      else if (state.status==="restart_required") this.notice=this.t("Le retrait nécessite un redémarrage de Home Assistant.","Removal requires a Home Assistant restart.");
      else if (action==="factory") this.notice=this.t("Entrée retirée. Les cartes Lovelace n’ont pas été modifiées.",
        "Entry removed. Lovelace cards were not changed.");
      else if (action==="recalculate") this.notice=this.t("Demande de recalcul enregistrée.","Recalculation requested.");
      else this.notice=this.t("Historique Eleconomy effacé.","Eleconomy history erased.");
      if (action!=="prepare"&&action!=="factory") this.refresh();
    } catch {
      if (version===this.version) this.notice=this.t("Opération non terminée. Actualisez pour vérifier l’état avant de réessayer.",
        "Operation did not finish. Refresh to check the status before trying again.");
    } finally {
      if (version===this.version) this.working=false;
    }
  }
  private operationTitle(operation:Erase) {
    return ({
      erase_now:this.t("Effacer et repartir de maintenant","Erase and start from now"),
      erase_rebuild:this.t("Effacer puis reconstruire","Erase then recover"),
      factory:this.t("Réinitialiser complètement Eleconomy","Fully reset Eleconomy"),
    })[operation];
  }
  protected render(){
    const l=this.l, c=this.context, confirm=this.confirmation;
    if (!this.hass?.user?.is_admin || !c) return nothing;
    const mutations=(["erase_now","erase_rebuild","factory"] as const);
    return tile(this.t("Maintenance","Maintenance"),"mdi:tools",html`
      ${wait(this.reads.read<MaintenanceState>("status"),l,state=>html`
        ${definitions([
          [this.t("Journées en attente de consolidation","Days awaiting consolidation"),state.recalculation_pending_days],
          [this.t("Dernière consolidation","Last consolidation"),state.last_publication?clock(state.last_publication,l,c.zone,true,true):missing(l)],
          ...(state.scheduled_days==null?[]:[[
            this.t("Recalcul demandé","Requested recalculation"),
            `${state.start ? civilDate(state.start,l) : this.t("Tout l’historique","All history")} · ${
              state.status==="complete"?labelOf("complete",l):labelOf("pending",l)} · ${state.remaining_days} ${
              this.t("jours encore en attente","days still pending")}`,
          ]] as [string,string][]),
        ])}`)}
      <div class="tools">
        <button @click=${()=>this.refresh()}>${this.t("Actualiser","Refresh")}</button>
        <small>${this.t("Relire l’état sans modifier les données.","Read the current state without changing data.")}</small>
      </div>
      <details>
        <summary>${this.t("Recalculer les données enregistrées","Recalculate stored data")}</summary>
        <p class="quiet">${this.t("Ne relit ni Recorder ni Enedis.","Does not fetch from Recorder or Enedis.")}</p>
        <div class="tools">
          <button ?disabled=${this.working} @click=${()=>void this.run("recalculate",{range:"today"})}>${this.t("Aujourd’hui","Today")}</button>
          <button ?disabled=${this.working} @click=${()=>void this.run("recalculate",{range:"all"})}>${this.t("Tout l’historique","All history")}</button>
        </div>
        <form class="tools" @submit=${(event:SubmitEvent)=>{
          event.preventDefault();
          const fields=new FormData(event.currentTarget as HTMLFormElement);
          void this.run("recalculate",{range:"period",start:fields.get("start"),last:fields.get("last")});
        }}>
          <label>${this.t("Premier jour","First day")}<input name="start" type="date" required max=${c.today}></label>
          <label>${this.t("Dernier jour inclus","Last day included")}<input name="last" type="date" required max=${c.today}></label>
          <button type="submit" ?disabled=${this.working}>${this.t("Recalculer la période","Recalculate period")}</button>
        </form>
      </details>
      <details>
        <summary>${this.t("Réparation","Recovery")}</summary>
        <p class="quiet">${this.t("Ouvre les options de reprise par source dans Home Assistant.",
          "Opens source-specific recovery options in Home Assistant.")}</p>
        <div class="tools"><a class="button" href="/config/integrations/integration/eleconomy?operation=repair">${
          this.t("Réparer depuis Recorder","Recover from Recorder")}</a></div>
      </details>
      <details>
        <summary>${this.t("Vérification","Verification")}</summary>
        <p class="quiet">${this.t("Contrôle la base Eleconomy en lecture seule.","Checks the Eleconomy database in read-only mode.")}</p>
        <div class="tools"><button ?disabled=${this.working} @click=${()=>void this.run("verify")}>${
          this.t("Vérifier l’intégrité","Check integrity")}</button></div>
      </details>
      <details class="destructive">
        <summary>${this.t("Effacement et réinitialisation","Erase and reset")}</summary>
        <div class="tools">${mutations.map(operation=>html`<button ?disabled=${this.working||Boolean(confirm)}
          @click=${()=>void this.run("prepare",{operation})}>${this.operationTitle(operation)}</button>`)}</div>
      </details>
      ${confirm?html`<section class="warning" aria-label=${this.operationTitle(confirm.operation)}>
        <h3>${this.operationTitle(confirm.operation)}</h3>
        <p>${confirm.operation==="factory"?
          this.t("Supprime l’historique, les contrats et paiements, les sources configurées, les réglages et les connexions Eleconomy. Une nouvelle installation sera nécessaire pour réutiliser les cartes.",
            "Deletes Eleconomy history, contracts and payments, configured sources, settings and connections. Set up Eleconomy again to use the cards."):
          this.t("Supprime les consommations et leurs preuves, les projections et l’avancement des imports. Préserve les contrats, paiements et réglages.",
            "Deletes energy history and its evidence, projections and import progress. Keeps contracts, payments and settings.")}</p>
        <p>${confirm.operation==="erase_now"?this.t("Aucune reprise automatique avant la borne d’effacement.",
          "Automatic recovery will not go before the erase boundary."):confirm.operation==="erase_rebuild"?
          this.t("Les sources admissibles seront relues ; certaines périodes peuvent rester absentes.",
            "Eligible sources will be read again; some periods may remain missing."):""}</p>
        <p><strong>${this.t("Irréversible sans sauvegarde. Faites d’abord une sauvegarde cohérente de Home Assistant.",
          "Irreversible without a backup. Make a consistent Home Assistant backup first.")}</strong>
          ${this.t("Recorder, les entités d’origine et Lovelace ne seront pas modifiés.","Recorder, source entities and Lovelace will not be modified.")}</p>
        <div class="tools">
          <button @click=${()=>{this.confirmation=undefined;}}>${this.t("Annuler","Cancel")}</button>
          <button class="danger" @click=${()=>{this.confirmation=undefined;
            void this.run(confirm.operation,{confirmation:confirm.token});}}>${this.t("Confirmer cette suppression","Confirm this deletion")}</button>
        </div>
      </section>`:nothing}
      ${this.notice?html`<p role="status">${this.notice}</p>`:nothing}
    `);
  }
  static styles=[common,css`
     .warning{margin-block:12px;padding:12px;border:2px solid var(--error-color,#b00020);border-radius:8px}
     details{border-block-start:1px solid var(--divider-color);padding-block:7px}
     .destructive{border-color:var(--error-color,#b00020)}
    .danger{color:var(--error-color,#b00020);font-weight:700}
  `];
}

if(!customElements.get("eleconomy-maintenance")) customElements.define("eleconomy-maintenance",MaintenanceView);
