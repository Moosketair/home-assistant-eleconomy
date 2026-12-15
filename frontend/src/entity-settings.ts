import { LitElement, css, html, nothing } from "lit";
import { repeat } from "lit/directives/repeat.js";
import { Reads } from "./client.ts";
import { civilDate, clock, labelOf, langOf, tr } from "./model.ts";
import type { Context, Decimal, Hass } from "./model.ts";
import { common, icon, precision, wait } from "./views.ts";

type Metric = { key: string; category: string; unit: string | null; financial: boolean; name: string };
export type AssetChoice = {key: string; detail: string; name: string};
type Registration = {id: string; enabled: boolean};
type Catalogue = {metrics: Metric[]; assets: AssetChoice[]; selected: Record<string, Registration>};
type Preview = Record<string, {value: Decimal; quality: string; period_start?: string; evidence?: string}>;
const categories = {
  consumption: ["Consommation", "Consumption"], expenses: ["Dépenses", "Spending"], tariff: ["Tarification", "Tariffs"],
  budget: ["Budget", "Budget"], reliability: ["Fiabilité", "Reliability"], equipment: ["Équipements et groupes", "Devices and groups"],
} as const;
export const assetLabel = (a: AssetChoice, l: string) => a.detail.startsWith("room:") ?
  `${tr(l,"Pièce","Room")} · ${a.name}` : a.detail.startsWith("category:") ?
  `${tr(l,"Catégorie","Category")} · ${a.name}` : a.name;

export class EntitySettings extends LitElement {
  static properties = {hass: {}, context: {}, opened: {state: true}, category: {state: true},
    asset: {state: true}, draft: {state: true}, busy: {state: true}, confirmed: {state: true}, message: {state: true}};
  hass?: Hass;
  context?: Context;
  private opened = false;
  private category: keyof typeof categories = "consumption";
  private asset = "";
  private draft: Record<string, boolean> = {};
  private busy = false;
  private confirmed = false;
  private message = "";
  private readonly reads = new Reads(() => this.requestUpdate());
  private get l() { return langOf(this.hass); }
  private get language() { return this.l.startsWith("fr") ? "fr" : "en"; }
  private command(action: string, extra: object) {
    return {type: "eleconomy/entities", entry_id: this.context?.entry_id, action, ...extra};
  }
  protected willUpdate(previous: Map<string, unknown>) {
    const changed = this.reads.update(this.hass);
    const previousContext = previous.get("context") as Context | undefined;
    if (changed || (previous.has("context") && previousContext?.entry_id !== this.context?.entry_id)) {
      this.reads.clear();
      this.reset();
    }
    if (this.opened && this.context)
      void this.reads.load("catalogue", this.command("catalogue", {language: this.language}));
  }
  disconnectedCallback() {
    this.reads.update();
    super.disconnectedCallback();
  }
  private reset() {
    this.draft = {};
    this.confirmed = false;
    this.message = "";
    this.busy = false;
  }
  private rows(c: Catalogue) {
    const asset = c.assets.find(a => a.key === this.asset);
    return c.metrics.filter(m => this.category === m.category && (m.category !== "equipment" || asset)).map(m => ({
      ...m, id: m.category === "equipment" ? `${asset!.key}/${m.key}` : m.key,
      name: m.name.replace("{asset}", asset ? assetLabel(asset, this.l) : ""),
    }));
  }
  private preview(keys: string[]) {
    void this.reads.load("preview", this.command("preview", {keys}), true);
  }
  private async save(c: Catalogue) {
    if (this.busy) return;
    this.busy = true;
    this.message = "";
    const l = this.l;
    const changes = {...this.draft};
    // Drop this result on a connection or identity change, as for all reads.
    const returned = await this.reads.load<Record<string, Registration>>("save",
      this.command("select", {changes, confirm_financial: this.confirmed}), true);
    if (!this.isConnected || !this.busy) return;
    this.busy = false;
    if (returned) {
      this.reset();
      this.message = Object.entries(changes).every(([key, enabled]) => Boolean(returned[key]?.enabled) === enabled) ?
        tr(l,"Sélection enregistrée.","Selection saved.") :
        tr(l,"Vérifiez les entités laissées désactivées par Home Assistant.",
          "Check the entities Home Assistant left disabled.");
      Object.assign(c.selected, returned);
      void this.reads.load("catalogue", this.command("catalogue", {language: this.language}), true);
    } else {
      this.message = tr(l,"Sélection non confirmée. Actualisez le registre et réessayez.",
        "Selection was not confirmed. Refresh the registry and try again.");
    }
  }
  private chooser(c: Catalogue) {
    const l = this.l, rows = this.rows(c), enabled = (key: string) => c.selected[key]?.enabled ?? false;
    const preview = this.reads.read<Preview>("preview");
    const change = (values: Record<string, boolean>) => {
      this.message = "";
      this.confirmed = false;
      this.draft = Object.fromEntries(Object.entries({...this.draft, ...values}).filter(([key, on]) => enabled(key) !== on));
    };
    const keys = Object.keys(this.draft);
    const requiresConfirmation = keys.some(key => this.draft[key] &&
      c.metrics.some(m => m.key === key.split("/").at(-1) && m.financial));
    const onCategory = (e: Event) => {
      this.category = (e.currentTarget as HTMLSelectElement).value as keyof typeof categories;
      this.reads.drop("preview");
    };
    return html`
      <p class="callout">${tr(l,
        "Activer une entité publie sa valeur dans Home Assistant. Selon vos accès et services, des non-administrateurs, des automatisations ou des services externes peuvent la lire. Désactiver l’entité n’efface pas ce que Recorder ou d’autres services ont déjà conservé.",
        "Enabling an entity publishes its value in Home Assistant. Depending on your access settings and services, non-admin users, automations or external services can read it. Disabling it does not erase what Recorder or other services have already stored.")}</p>
      <div class="tools">
        <label>${tr(l,"Catégorie","Category")} <select .value=${this.category} @change=${onCategory}>
          ${Object.entries(categories).map(([id,[fr,en]])=>html`<option value=${id}>${tr(l,fr,en)}</option>`)}
        </select></label>
        ${this.category === "equipment" ? html`<label>${tr(l,"Équipement ou groupe","Device or group")}
          <select .value=${this.asset} @change=${(e: Event) => {
            this.asset = (e.currentTarget as HTMLSelectElement).value;
            this.reads.drop("preview");
          }}><option value="">${tr(l,"Sélectionner","Select")}</option>
          ${c.assets.map(a => html`<option value=${a.key}>${assetLabel(a,l)}</option>`)}</select>
        </label>` : nothing}
        <button ?disabled=${this.busy} @click=${()=>void this.reads.load("catalogue",
          this.command("catalogue", {language: this.language}), true)}>${tr(l,"Actualiser le registre","Refresh registry")}</button>
      </div>
      ${rows.length ? html`<div class="tools">
        <button ?disabled=${this.busy} @click=${()=>change(Object.fromEntries(rows.map(m=>[m.id,true])))}>
          ${tr(l,"Sélectionner cette catégorie","Select this category")}</button>
        <button ?disabled=${this.busy} @click=${()=>change(Object.fromEntries(rows.map(m=>[m.id,false])))}>
          ${tr(l,"Désélectionner","Deselect")}</button>
        <button ?disabled=${this.busy} @click=${()=>this.preview(rows.map(m=>m.id))}>${tr(l,"Voir les valeurs","Preview values")}</button>
      </div>
      ${this.reads.has("preview") && preview.state!=="ready" ? wait(preview,l,()=>nothing) : nothing}
      <ul>${repeat(rows,m=>m.id,m=>{
        const row = c.selected[m.id], p = preview.data?.[m.id];
        const value = p?.value == null ? "—" : m.key==="next_tariff"
          ? clock(Date.parse(String(p.value))*1000,l,this.context!.zone,true)
          : m.unit || m.key==="unavailable_sources"
            ? precision(p.value,m.unit??"",l,m.unit==="€/kWh"?8:undefined) : labelOf(String(p.value),l);
        return html`<li><label><input type="checkbox" ?disabled=${this.busy}
          .checked=${this.draft[m.id] ?? enabled(m.id)}
          @change=${(e: Event)=>change({[m.id]:(e.currentTarget as HTMLInputElement).checked})}>
          <span>${m.name} · ${m.unit ?? (m.key==="next_tariff"?tr(l,"Horodatage","Timestamp"):tr(l,"État","State"))}
            ${m.financial ? html`<small> · ${tr(l,"Financier","Financial")}</small>` : nothing}</span></label>
          <div class="quiet">${enabled(m.id) ? tr(l,"Activée","Enabled") : tr(l,"Désactivée","Disabled")}
            ${row ? html`<details><summary>${tr(l,"Identifiant","Entity ID")}</summary><code>${row.id}</code></details>` : nothing}
            ${p ? html` · ${value} · ${labelOf(p.quality,l)}${p.evidence==="estimated" && p.quality!=="estimated"?
              ` · ${labelOf("estimated",l)}`:""}${p.period_start?` · ${civilDate(p.period_start,l)}`:""}` : nothing}</div></li>`;
      })}</ul>` : nothing}
      ${keys.length?html`<section class="callout"><strong>${tr(l,"Modifications à publier","Changes to publish")}</strong>
        ${keys.map(key=>{
          const metric=c.metrics.find(m=>m.key===key.split("/").at(-1));
          const asset=c.assets.find(a=>key===`${a.key}/${metric?.key}`);
          return html`<div>${this.draft[key]?tr(l,"Activer","Enable"):tr(l,"Désactiver","Disable")} ·
            ${metric?.name.replace("{asset}",asset?assetLabel(asset,l):tr(l,"Appareil indisponible","Device unavailable"))??tr(l,"Valeur indisponible","Value unavailable")}
            ${metric?.financial?tr(l," · Financier"," · Financial"):nothing}</div>`;
        })}</section>`:nothing}
      ${requiresConfirmation ? html`<label class="approval"><input type="checkbox" .checked=${this.confirmed}
        ?disabled=${this.busy} @change=${(e:Event)=>{this.confirmed=(e.currentTarget as HTMLInputElement).checked;}}>
        ${tr(l,"J’autorise la publication des valeurs financières sélectionnées dans les états Home Assistant.",
          "I agree to publish the selected financial values in Home Assistant states.")}</label>` : nothing}
      <div class="tools"><button class="action" ?disabled=${this.busy || !keys.length || keys.length>36 ||
        requiresConfirmation && !this.confirmed} @click=${()=>void this.save(c)}>
        ${tr(l,"Appliquer la sélection","Apply selection")} (${keys.length})</button>
        <button ?disabled=${this.busy || !keys.length} @click=${()=>this.reset()}>${tr(l,"Annuler","Cancel")}</button></div>
      ${keys.length>36 ? html`<p class="quiet">${tr(l,"Appliquez au maximum 36 changements à la fois.",
        "Apply no more than 36 changes at a time.")}</p>` : nothing}
      <p role="status">${this.message}</p>`;
  }
  protected render() {
    const l=this.l;
    return html`<details class="tile" @toggle=${(e: Event)=>{this.opened=(e.currentTarget as HTMLDetailsElement).open;}}>
      <summary>${icon("mdi:format-list-checks")} ${tr(l,"Entités Eleconomy","Eleconomy entities")}</summary>
      ${this.opened ? wait(this.reads.read<Catalogue>("catalogue"),l,c=>this.chooser(c)) : nothing}</details>`;
  }
  static styles = [common, css`
    :host{display:block;min-width:0}details{margin:0}summary{font-size:1.04em}
    .callout{margin-block:12px}ul{padding:0;margin:0;list-style:none}li{padding:8px 0;border-top:1px solid var(--divider-color)}
    label{display:flex;gap:8px;align-items:baseline;overflow-wrap:anywhere}code{overflow-wrap:anywhere}
    .approval{padding-block:12px}select{min-width:0}.tools{margin-block:8px}
  `];
}
