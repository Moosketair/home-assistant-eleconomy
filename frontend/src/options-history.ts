import {html,nothing} from "lit";
import {addDays,civil,civilDate,dateKey,labelOf,tr,validCivilDay as isDay} from "./model.ts";
import type {Context,Source} from "./model.ts";

type Period = ""|"quarter"|"year"|"custom"|"all";
type Identity = "unknown"|"same"|"replaced";
export type HistoryRange={start:string;last:string};
export type HistoryDraft = {
  period:Period; start:string; last:string;
  target:""|"selected"|"all"; entities:string[]; identity:Identity; since:string;
};
export const historyDraft=():HistoryDraft=>({
  period:"",start:"",last:"",target:"",entities:[],identity:"unknown",since:"",
});
export const historyActive=(c:Context)=>["active","running"].includes(c.history_status??"")||
  !!c.imports?.some(j=>j.kind==="recorder"&&["active","running"].includes(j.status));

type Payload = {
  history_range:"all"|"custom"; history_start?:string; history_last_day:string;
  history_sources:string[]; history_identity:Identity; history_identity_start?:string;
};
type DayRange={first?:string;last:string};
export type HistoryReview={
  days:DayRange; sources:Source[]; all:boolean; payload:Payload;
};

const minDay="1971-01-01";

export function historyDays(d:HistoryDraft,today:string):DayRange|undefined {
  if(!d.period||!isDay(today)||today===minDay)return;
  const yesterday=addDays(today,-1);
  if(d.period==="all")return {last:yesterday};
  if(d.period==="custom"){
    if(isDay(d.start)&&isDay(d.last)&&d.start<=d.last&&d.last<=yesterday)return {first:d.start,last:d.last};
    return;
  }
  // Match Recorder's month subtraction (including end-of-month clamping).
  const month=civil(today);
  const day=month.getUTCDate();
  month.setUTCDate(1);
  month.setUTCMonth(month.getUTCMonth()-(d.period==="quarter"?3:12));
  if(month.getUTCFullYear()<1)return;
  const next=new Date(+month);
  next.setUTCMonth(next.getUTCMonth()+1,0);
  month.setUTCDate(Math.min(day,next.getUTCDate()));
  const first=dateKey(month);
  return isDay(first)?{first,last:yesterday}:undefined;
}

export function historyPrefill(range:HistoryRange|undefined,candidates:Source[],today:string):HistoryDraft {
  const d=historyDraft();
  if(!range)return d;
  const proposed:HistoryDraft={...d,period:"custom",start:range.start,last:range.last};
  if(!historyDays(proposed,today))return d;
  const main=candidates.filter(s=>s.role==="energy");
  return main.length===1?{...proposed,target:"selected",entities:[main[0].entity]}:proposed;
}

export function prepareHistory(d:HistoryDraft, candidates:Source[], today:string):HistoryReview|undefined {
  const days=historyDays(d,today);
  if(!days||!d.target)return;
  const all=d.target==="all";
  const selected=new Set(d.entities);
  const sources=candidates.filter(s=>all||selected.has(s.entity));
  if(!sources.length||(!all&&sources.length!==selected.size))return;
  if(d.identity!=="unknown"&&(all||sources.length!==1||!isDay(d.since)||
      d.since>days.last||(d.identity==="replaced"&&d.since===days.last)))return;
  return {days,sources:sources.map(s=>({...s})),all,payload:{
    // Send exact dates and IDs, even for presets and “all”. A new civil day
    // or an extra candidate after review must not expand the submitted scope.
    history_range:days.first?"custom":"all",...(days.first?{history_start:days.first}:{}),
    history_last_day:days.last,history_sources:sources.map(s=>s.entity),
    history_identity:d.identity,...(d.identity==="unknown"?{}:{history_identity_start:d.since}),
  }};
}

export function historyCandidates(ids:readonly string[],context:Context):Source[] {
  const order=["energy","tariff","equipment","comparison"];
  const rank=(s:Source)=>{
    const index=order.indexOf(s.role.split(":")[0]);
    return index<0?order.length:index;
  };
  return context.sources.filter(s=>s.kind==="energy"&&ids.includes(s.entity))
    .sort((a,b)=>rank(a)-rank(b)||a.name.localeCompare(b.name));
}

const role=(s:Source,l:string)=>s.role==="energy"?tr(l,"Compteur principal","Main meter"):labelOf(s.role,l);

export function historyEditor(
  d:HistoryDraft, candidates:Source[], c:Context, l:string, change:(update:Partial<HistoryDraft>)=>void,
) {
  const t=(fr:string,en:string)=>tr(l,fr,en);
  const date=(text:string,value:string,set:(day:string)=>void,max=c.today?addDays(c.today,-1):undefined)=>
    html`<label class="history-date">${text}<input type="date" .value=${value} .max=${max??""} min=${minDay}
      @input=${(e:Event)=>set((e.target as HTMLInputElement).value)}></label>`;
  const updateTarget=(target:HistoryDraft["target"],entities=d.entities)=>
    change({target,entities,identity:"unknown",since:""});
  const identityAllowed=d.target==="selected"&&d.entities.length===1;
  return html`
    <fieldset>
      <legend>${t("Quels compteurs relire ?","Which meters should be reread?")}</legend>
      ${candidates.map(s=>html`<label class="history-choice">
        <input type="checkbox" .checked=${d.target==="selected"&&d.entities.includes(s.entity)}
          @change=${(e:Event)=>{
            const previous=d.target==="selected"?d.entities:[];
            updateTarget("selected",(e.target as HTMLInputElement).checked?
              [...previous,s.entity]:previous.filter(v=>v!==s.entity));
          }}>
        <span>${s.name} · ${role(s,l)}<small>${s.entity}</small></span></label>`)}
      <label class="history-choice"><input type="checkbox" .checked=${d.target==="all"}
        @change=${(e:Event)=>updateTarget((e.target as HTMLInputElement).checked?"all":"",[])}>
        ${t("Toutes les sources admissibles","All eligible sources")} (${candidates.length})</label>
    </fieldset>
    <fieldset>
      <legend>${t("Quels jours relire ?","Which days should be reread?")}</legend>
      <label class="history-date">${t("Période","Period")}
        <select .value=${d.period} @change=${(e:Event)=>{
          const period=(e.target as HTMLSelectElement).value as Period;
          change({period,...(period==="custom"&&!d.last?{last:addDays(c.today,-1)}:{})});
        }}>
          <option value="">${t("Choisir une période","Choose a period")}</option>
          <option value="custom">${t("Dates précises","Specific dates")}</option>
          <option value="quarter">${t("3 mois","3 months")}</option>
          <option value="year">${t("12 mois","12 months")}</option>
          <option value="all">${t("Tout l’historique admissible","All eligible history")}</option>
        </select>
      </label>
      ${d.period==="custom"?html`<div class="history-dates">
        ${date(t("Premier jour inclus","First day (inclusive)"),d.start,start=>change({start}))}
        ${date(t("Dernier jour inclus","Last day (inclusive)"),d.last,last=>change({last}))}</div>`:nothing}
      <small>${t("Jusqu’à hier au plus tard","Through yesterday at the latest")} · ${c.zone}</small>
    </fieldset>
    ${identityAllowed?html`<fieldset>
      <legend>${t("Identité du compteur (facultatif)","Meter identity (optional)")}</legend>
      <label class="history-date">${t("Savez-vous si le compteur a changé ?","Do you know whether the meter changed?")}
        <select .value=${d.identity} @change=${(e:Event)=>
          change({identity:(e.target as HTMLSelectElement).value as Identity,since:""})}>
          <option value="unknown">${t("Je ne sais pas · conserver la protection","I don’t know · keep protection")}</option>
          <option value="same">${t("Même appareil et même mesure","Same device and same measurement")}</option>
          <option value="replaced">${t("Appareil remplacé","Device replaced")}</option>
        </select>
      </label>
      ${d.identity==="same"?html`
        <small>${t("Un renommage ne suffit pas. N’indiquez une date que si vous connaissez l’appareil et ce qu’il mesurait.",
          "A rename is not enough. Only enter a date if you know the device and what it measured.")}</small>
        ${date(t("Même appareil et même mesure depuis le","Same device and measurement since"),d.since,since=>change({since}))}`:nothing}
      ${d.identity==="replaced"?html`
        <small>${t("Le jour du remplacement est exclu. La reprise commence au plus tôt le lendemain. La limite reste enregistrée et n’est jamais repoussée vers le passé.",
          "The replacement day is excluded. Readings resume no earlier than the next day. The limit is saved and can never be moved earlier.")}</small>
        ${date(t("Date du remplacement","Replacement date"),d.since,since=>change({since}))}`:nothing}
    </fieldset>`:html`<p class="quiet">${t("Pour déclarer un remplacement ou une continuité, sélectionnez un seul compteur.",
      "To declare a replacement or continuity, select one meter individually.")}</p>`}
    ${!historyDays(d,c.today)&&d.period==="custom"&&d.start&&d.last?html`<p role="status">${t(
      "Vérifiez l’ordre des dates et choisissez uniquement des jours terminés.",
      "Check the date order and select closed days only.")}</p>`:nothing}
    ${d.identity!=="unknown"&&d.since&&!prepareHistory(d,candidates,c.today)?html`<p role="status">${t(
      "Choisissez une période qui inclut au moins un jour admissible après la date indiquée pour un remplacement, ou à partir de cette date pour une continuité.",
      "Choose a period that includes an eligible day after the replacement date, or on or after the continuity date.")}</p>`:nothing}`;
}

export function historySummary(review:HistoryReview,l:string,zone:string,latest?:string) {
  const t=(fr:string,en:string)=>tr(l,fr,en);
  const date=(day:string)=>civilDate(day,l);
  const {days,sources,payload}=review;
  const since=payload.history_identity_start;
  return html`
    <p><strong>${days.first?
      t(`Du ${date(days.first)} au ${date(days.last)} inclus`,`From ${date(days.first)} through ${date(days.last)} (inclusive)`):
      t(`Tout l’historique admissible jusqu’au ${date(days.last)} inclus`,`All eligible history through ${date(days.last)} (inclusive)`)}</strong> · ${zone}</p>
    ${review.all?html`<p>${t("Toutes les sources admissibles sélectionnées","All eligible sources selected")} (${sources.length})</p>`:nothing}
    <ul>${sources.map(s=>html`<li>${s.name} · ${role(s,l)} <small>(${s.entity})</small></li>`)}</ul>
    <p>${payload.history_identity==="same"&&since?
      t(`Même appareil et même mesure déclarés depuis le ${date(since)}. Home Assistant vérifiera les conditions de continuité.`,
        `Same device and measurement declared since ${date(since)}. Home Assistant will check the continuity conditions.`):
      payload.history_identity==="replaced"&&since?
      t(`Remplacement le ${date(since)} : jour exclu, reprise au plus tôt le ${date(addDays(since,1))}. La limite persistante ne peut que se resserrer.`,
        `Replacement on ${date(since)}: that day is excluded, with readings resuming no earlier than ${date(addDays(since,1))}. The saved limit can only tighten.`):
      t("Les dates à l’identité incertaine restent protégées.","Dates with uncertain meter identity remain protected.")}</p>
    <p>${t("La relecture peut corriger l’historique Eleconomy. Les relevés reconstitués ne sont pas vérifiés par Enedis ; la couverture n’est pas garantie.",
      "Rereading may correct Eleconomy history. Reconstructed readings are not verified by Enedis; coverage is not guaranteed.")}</p>
    <details><summary>${t("Dernières statistiques détectées (aperçu des sources)","Latest detected statistics (source overview)")}</summary>
      <p>${latest&&latest!=="—"?latest:t("Aucune date confirmée.","No date confirmed.")}</p>
      <small>${t("Ce n’est ni le premier relevé ni une preuve de couverture.",
        "This is neither the first reading nor proof of coverage.")}</small></details>`;
}
