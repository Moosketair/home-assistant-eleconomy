export type Unit = "€" | "kWh";
export type Labels = "auto" | "always" | "never";
export type Orientation = "auto" | "horizontal" | "tilted";
export type Metric = "kwh" | "total" | "energy";
export type Decimal = string | number | null | undefined;
export type Segment = { key: string; ratio: number; value: Decimal };
export interface Row {
  enedis?:boolean; daily_total?:Decimal; daily_kwh?:Decimal; average?:Decimal; last?:string;
  trans_civil?: {kwh: Decimal; energy: Decimal}[];
  label?: string; day?: string; at?: number; kwh?: Decimal; total?: Decimal; energy?: Decimal;
  subscription?: Decimal; status?: string; energy_status?: string; kwh_status?: string; quality?: string;
  open?: boolean; since?: number; through?: number|null; closed_total?: Decimal; includes_today?: boolean; estimated?: boolean;
  origin?: string; origins?: string[]; qualities?: string[]; pending?: boolean;
  coverage_us?: number; day_us?: number; expected_days?: number; complete_days?: number;
  direct_coverage_us?:number; statistical_coverage_us?:number; power_coverage_us?:number;
  priced_kwh?:Decimal; unpriced_kwh?:Decimal; index_difference_kwh?:Decimal; index_status?:string;
  energy_complete_days?: number; subscription_complete_days?: number; subscription_complete?: boolean;
  tariff_conflict?: unknown; tariff_conflict_days?: number; pending_days?: number;
  partition_excess_kwh?: Decimal; estimated_energy?: Decimal;
  categories_kwh?: Record<string, Decimal>; category_cost?: Record<string, Decimal>;
  segments?: Partial<Record<Metric, Segment[]>>;
}
export interface Source {
  issue?:"stale"|"incompatible"|null;
  role: string; scope: string; entity: string; kind: string; epoch: number;
  name: string; status: string; last_report: number | null;
  period_status?: string; last_change?: number | null;
}
export interface Context {
  entry_id: string; today: string; zone: string; scope: string; sources: Source[];
  billing: Partial<Range>; retention_days: number; recorder_ok: boolean;
  mode?: "local"|"hybrid"|"enedis";
  rate_status?: "manual"|"available"|"unavailable"|"refused";
  history_status?: string | null; history_attention?: number;
  imports?: ImportProgress[];
  thresholds: {absolute: Decimal; relative: Decimal; minimum: Decimal; consecutive: number};
}
export interface ImportProgress {
  kind: "recorder"|"enedis"|"file"; phase: string; status: string;
  reconstruction?: boolean;
  cursor: number; total: number|null; published: number; issues: number; percent: number|null;
  complete_days?: number; partial_days?: number; missing_days?: number; source_count?: number;
  days_published?: number; days_with_cost?: number; days_with_unpriced?: number;
}
export interface Curve {
  origin:string; curve_quality:string; value:Decimal; coverage:number; complete:boolean;
  start:number; end:number; resolution_min:number; resolution_max:number; points:number;
  difference_kwh:Decimal; used_for_tariff:boolean; detail_retained:boolean; compacted:boolean;
  intervals:{start:number;end:number;kwh:Decimal;watts:Decimal;price:Decimal;energy:Decimal;quality:string;category:string|null}[];
}
export interface Timeline {
  summary: Row; bars: Row[]; definition?: Row; resolution: Resolution; curve?:Curve|null;
  recovery_gap?: {start:string; last:string};
  statistical_reference?: (Row & {nature?: "estimated"; coverage?: "complete" | "partial"; days?: Row[];
    start?: string; end_exclusive?: string; shared_with_observed?: boolean}) | null;
}
export interface Power { value: Decimal; unit: "W"; observed_at: number; valid_until?:number }
export interface Sample { at: number; watts: string; break: boolean }
export interface Contract {
  supplier: string; offer: string; regime: string; effective: number; end: number|null; revision: number;
  prices: Record<string, Decimal>; monthly: Decimal; annual?: Decimal; price_origins?: Record<string, string | {kind: string}>;
  hc?: string | number[][]; seasons?: Record<string, string> | [number[], number[][]][];
  action?: string|null;
  automatic_status?: "excluded"|"bounded"; effective_end?:number; editable?:boolean;
}
export interface Live {
  power: Power | null;
  today?: Row;
  tariff: {
    day: string; as_of: number; regime: string|null; category: string|null; price_eur_per_kwh: Decimal;
    eur_per_hour: Decimal; next_at: number|null; next_category: string|null; next_price?:Decimal; tempo_today: string|null;
    tempo_tomorrow: string|null; tempo_day?: string; contract: Contract|null;
    subscription_day: Decimal; subscription_day_complete: boolean;
    tariff_zone: string;
    season_day?: {start:number;end:number;category:string|null}[];
    price_level?: "low"|"high"|"neutral";
    tempo_remaining?: Record<string,number>;
    category_origin?: "contract"|"sensor"|"tempo_calendar"|"manual_schedule"|null;
    category_conflict?: boolean; period_status?: string;
  };
}
export interface Forecast {
  observed?:Row;
  total: Decimal; start: string; end_exclusive: string; as_of: string; status: string; actual: Row;
  cost_minimum?: Decimal;
  historical_missing_days: number; future_days: number; modeled_energy_days: number;
  future_energy: Decimal; future_subscription: Decimal; methods: Record<string, number>;
  historical_modeled_days: number; historical_estimated_energy: Decimal;
  historical_methods: Record<string, number>;
  reason?: string;
  blockers?: Partial<Record<ForecastBlocker, string>>;
  subscription_days?: number;
}
export type ForecastBlocker = "pending"|"scope"|"closed_coverage"|"power_only"|"breakdown"|"unpriced"|
  "missing_contract"|"incompatible_rates"|"missing_price"|"subscription"|"comparable";
export interface Settlement {
  status: string; settlement: Decimal; paid: Decimal; planned: Decimal; replacement: Decimal;
  balance_minimum?: Decimal; balance_maximum?: Decimal;
  balance_direction?: "due"|"credit"|"balanced"|null;
  rounding_balance: Decimal; remaining_installments: number|null;
  balance_to_date?: Decimal; balance_to_date_status?: string|null;
  confirmed_paid?:Decimal; future_planned?:Decimal; unresolved_past?:boolean; cycle_not_linked?:boolean;
  presumed_paid?:Decimal; next_payment?:string|null; payment_states?:Record<string,string>;
  payment_plan_configured?:boolean; unknown_future_payment?:string;
}
export type Annual = Range & {total:Decimal; current:Decimal; recommended:Decimal; count:number|null; monthly:Decimal;
  payments:Decimal; settlement:Decimal; difference:Decimal; basis:string; recommendation_blocked?:"next_cycle"|null};
export interface Dashboard {
  remaining?:Decimal;next_amount?:Decimal;
  annual:Annual;
  cycle_lines?:{costs:{day:string; known?:Decimal; estimated?:Decimal; modeled?:boolean; future?:Decimal}[];
    payments:{day:string; paid:Decimal; state:string}[]; past:Decimal};
  simulation_basis: string;
  observed: Record<"today"|"month"|"year",Row>;
  today: Row; month: Forecast; year: Forecast; billing: Forecast|null; settlement: Settlement;
  cycle: Partial<Range> & {mode:string; confirmed:boolean; reason?:string};
  next_cycle: (Partial<Range> & {count:number; monthly:Decimal; total?:Decimal})|null;
  budget: {goal: Decimal; actual: Decimal; remaining: Decimal; projected_overrun: Decimal;
    dated_goal:Decimal; dated_level:string; monthly_exceeded:boolean; projected_level:string};
  plan: Partial<Range> & {monthly?: string; payments?: {date: string; status: string; amount: Decimal; keep: boolean; modified?:boolean}[];
    schedule?:{amount:string;first:string;day:number;count:number;balance_date:string|null};scheduled_fixed_total?:string};
}
export interface Equipment {
  tracked?:Row; share?:Decimal; untracked_kwh?:Decimal; detail?:Timeline;
  comparisons?:Record<string,import("./analysis-view.ts").Comparison>; comparison?:import("./analysis-view.ts").Comparison;
  devices: Record<string, Row>; metadata: Record<string, {room: string; category: string; parent: string|null; include: boolean}>;
  groups: Record<"room" | "category", Record<string, {summary: Row|null; status: string; members: string[]}>>;
  attribution_status: string; unidentified: Record<string, Row & {overlap_kwh?: Decimal}>|null;
  shares?: Record<string, Decimal>;
}
export interface Device extends Timeline {
  today: Row; month: Row; share_percent: Decimal; power?: Power|null; eur_per_hour?: Decimal;
}
export interface ReliabilityDay {
  day: string; pending: boolean; duration: number|null; reference: Evidence|null; sources: Evidence[];
  verification?: string;
  curve?: Pick<Curve,"origin"|"coverage"|"value"|"complete">|null; curve_difference_kwh?:Decimal;
  differences: Record<string, {reference_epoch: number; reference_kwh: Decimal; other_kwh: Decimal;
    signed_kwh: Decimal; absolute_kwh: Decimal; relative_percent: Decimal; concordance: string; persistent: boolean}>;
}
export interface Evidence { role: string; epoch: number; origin: string; quality: string; value: Decimal; coverage: number;
  statistic_intervals_us?: number|null; direct_coverage?:number; }
export interface Contracts {
  contracts: Contract[]; next_contract: [number,number] | null;
  colors: {day: string; color: string|null; revision: number; origin: string}[];
  next_color: [string,number] | null;
}
export interface Hass {
  connection: {socket?:object; subscribeMessage?: <T>(callback:(event:T)=>void, message:object)=>Promise<()=>void>};
  connected?: boolean; language?: string; locale?: {language?: string};
  user?: {id: string; is_admin: boolean}; panels?: Record<string, unknown>;
  states?: Record<string, {attributes: {icon?: string; friendly_name?: string; unit_of_measurement?:string}}>;
  callWS<T>(message: object): Promise<T>;
  callApi?<T>(method:string, path:string, data:object): Promise<T>;
}
export type Period = "day" | "week" | "month" | "year" | "custom" | "billing";
export type Resolution = "half" | "day" | "month";
export interface Range { start: string; end: string }
export const periods = ["day", "week", "month", "year", "custom", "billing"] as const;
export const tabs = ["resume", "historique", "equipements", "contrat", "fiabilite","configuration"] as const;
export type Tab = typeof tabs[number];
export const tabIcons = ["mdi:home-outline", "mdi:chart-bar", "mdi:power-plug-outline", "mdi:wallet-outline", "mdi:shield-check-outline","mdi:cog-outline"];

const DAY = 86400000;
export const civil = (value: string) => new Date(`${value}T00:00:00Z`);
export const dateKey = (value: Date) => value.toISOString().slice(0, 10);
export function validCivilDay(value:string):boolean {
  if(!/^\d{4}-\d{2}-\d{2}$/.test(value) || value<"1971-01-01" || value>"9998-12-31")return false;
  const day=civil(value);
  return Number.isFinite(+day) && dateKey(day)===value;
}
export const addDays = (value: string, count: number) => dateKey(new Date(+civil(value) + count * DAY));
export const dayCount = (range: Range) => (+civil(range.end) - +civil(range.start)) / DAY;
export function validRange(range: Range, limit = 366): boolean {
  return [range.start, range.end].every(validCivilDay)
    && dayCount(range) > 0 && dayCount(range) <= limit;
}
export function rangeFor(day: string, period: Period, delta = 0): Range {
  if (period === "year") {
    const y = +day.slice(0, 4) + delta;
    return {start: `${y}-01-01`, end: `${y+1}-01-01`};
  }
  if (period === "month") {
    const m = civil(`${day.slice(0, 7)}-01`);
    m.setUTCMonth(m.getUTCMonth() + delta);
    const start = dateKey(m);
    m.setUTCMonth(m.getUTCMonth() + 1);
    return {start, end: dateKey(m)};
  }
  if (period === "week") {
    const offset = (civil(day).getUTCDay() + 6) % 7;
    const start = addDays(day, delta * 7 - offset);
    return {start, end: addDays(start, 7)};
  }
  const start = addDays(day, delta);
  return {start, end: addDays(start, 1)};
}
export const observedRange = (range: Range, today: string): Range => ({...range, end: range.end <= today ? range.end : addDays(today, 1)});
export function closedRange(today: string, period: "day" | "week" | "month", offset = 0): Range {
  const first = rangeFor(today,period);
  const range = rangeFor(today,period,offset-(first.start===today?1:0));
  return {...range,end:range.end>today?today:range.end};
}
export const resolutionFor = (period: Period, range: Range): Resolution =>
  period === "day" ? "half" : period === "year" || dayCount(range) > 62 ? "month" : "day";
export const tabPath = (tab: Tab) => `/eleconomy/${tab}`;
export function readTab(path: string): Tab {
  const part = path.split("/").filter(Boolean).at(-1) as Tab;
  return tabs.includes(part) ? part : "resume";
}

export const num = (value: Decimal): number | null =>
  value == null || value === "" || !Number.isFinite(Number(value)) ? null : Number(value);
export const metricFor = (unit: Unit, fixed: boolean): Metric => unit === "kWh" ? "kwh" : fixed ? "total" : "energy";
export function metricStatus(row: Row, metric: Metric): string | undefined {
  if (row.pending) return "pending";
  if (metric === "energy") return row.energy_status ?? row.status;
  if (metric === "total") return row.status;
  if (row.kwh_status) return row.kwh_status;
  // The legacy archived-equipment endpoint carries coverage and quality, not
  // a kWh status. Never substitute its monetary status.
  if (num(row.kwh) === null) return "unavailable";
  if (row.coverage_us == null || row.day_us == null) return undefined;
  const covered=row.coverage_us+(row.statistical_coverage_us??0);
  if(row.open){
    // Period totals carry today's coverage, not the coverage of the period.
    // Without a daily boundary only the provisional label is warranted.
    if(row.since==null||row.through==null||row.expected_days!=null)return undefined;
    if(covered>0&&covered===row.through-row.since)return "provisional";
  }
  if (covered !== row.day_us) return "partial";
  return row.quality?.startsWith("estimated") ? "estimated" : "complete";
}
export const langOf = (hass?: Hass) => (hass?.locale?.language || hass?.language || "fr").toLowerCase();
export const tr = (lang: string, fr: string, en: string) => lang.startsWith("fr") ? fr : en;
export function coverageLabel(row:Row,l:string) {
  const qualities=row.qualities??[row.quality];
  if(qualities.includes("estimated_power")){
    if(qualities.every(q=>q==="estimated_power"||q==="recorder_unverified"))
      return tr(l,"Couverture des relevés de puissance","Power reading coverage");
    return tr(l,"Couverture des sources combinées","Combined source coverage");
  }
  if(qualities.some(q=>q==="consolidated"||q==="estimated_curve"))
    return tr(l,"Couverture du total consolidé","Consolidated total coverage");
  return tr(l,"Couverture mesurée","Measurement coverage");
}
export const fmt = (value: Decimal, unit: string, lang = "fr", max = unit === "€" ? 2 : 1, min = 0) => {
  const n = num(value);
  return n === null ? "—" : `${new Intl.NumberFormat(lang, {minimumFractionDigits: Math.min(min, max), maximumFractionDigits: max}).format(n)}\u00a0${unit}`;
};
export const powerText = (value: Decimal, lang: string) => {
  const n = num(value);
  return n != null && n >= 1000 ? fmt(n / 1000, "kW", lang, 2) : fmt(value, "W", lang, 0);
};
const dateFormats = new Map<string,Intl.DateTimeFormat>();
function dateFormat(lang:string,options:Intl.DateTimeFormatOptions) {
  const key=`${lang}/${JSON.stringify(options)}`;
  const existing=dateFormats.get(key);
  if(existing) return existing;
  if(dateFormats.size>=32) dateFormats.clear();
  const format=new Intl.DateTimeFormat(lang,options);
  dateFormats.set(key,format);
  return format;
}
export const clock = (at: number | null | undefined, lang: string, zone: string, date = false, offset = false) => {
  if (at == null) return "—";
  const fr = lang.startsWith("fr");
  const format = dateFormat(lang, {timeZone: zone, hour:"2-digit", minute:"2-digit",
    ...(fr ? {hourCycle:"h23"} : {}),
    ...(date ? {day:"numeric",month:"short",year:"numeric"} : {}),
    ...(offset ? {timeZoneName:"shortOffset"} : {}),
  });
  return fr ? format.formatToParts(at / 1000).map(p=>p.type==="literal" && p.value===":" ? "\u00a0h\u00a0" : p.value).join("") :
    format.format(at / 1000);
};
export const civilDate = (value:string|null|undefined, lang:string) =>
  value && validCivilDay(value) ?
    dateFormat(lang,{timeZone:"UTC",dateStyle:"medium"}).format(civil(value)) : "—";
export const wallTime = (minutes:number, lang:string) => minutes===1440 ? (lang.startsWith("fr") ? "24\u00a0h\u00a000" : "24:00") :
  clock(minutes*60_000_000,lang,"UTC");
export function labelDate(label: string, lang: string) {
  const time=/T(\d{2}):(\d{2})/.exec(label);
  if (time) return wallTime(+time[1]*60 + +time[2],lang);
  if (/^\d{4}-\d{2}$/.test(label)) return dateFormat(lang, {month:"short", year:"numeric", timeZone:"UTC"}).format(civil(`${label}-01`));
  return /^\d{4}-\d{2}-\d{2}$/.test(label)
    ? dateFormat(lang, {month:"short", day:"numeric", timeZone:"UTC"}).format(civil(label)) : label;
}
export function chartStamp(label:string,lang:string) {
  const offset=/T\d{2}:\d{2}.*([+-]\d{2}:\d{2}|Z)$/.exec(label)?.[1];
  return offset ? `${civilDate(label.slice(0,10),lang)}, ${labelDate(label,lang)} UTC${offset==="Z"?"":offset}` : labelDate(label,lang);
}

export const tone: Record<string, string> = {
  base: "#14B8A6", hc: "#14B8A6", hp: "#5288DB", subscription: "#9CA3AF", energy: "#658B96", unallocated: "#8C6D9E",
  blue_hp: "#326DD3", blue_hc: "#83AFF9", white_hp: "#C1C9D8", white_hc: "#F3F4F6",
  red_hp: "#D04755", red_hc: "#F28A94", forecast: "#A78BFA",
};
const labels: Record<string, [string,string]> = {
  power:["Puissance","Power"], period:["Période tarifaire","Tariff period"],temperature:["Température","Temperature"],
  stale:["Relevé trop ancien","Reading too old"],incompatible:["Capteur incompatible","Incompatible sensor"],
  local:["Local","Local"],hybrid:["Hybride","Hybrid"],enedis:["Enedis","Enedis"],
   provisional: ["Provisoire", "Provisional"],
   unknown: ["Inconnu", "Unknown"], configured: ["Configuré", "Configured"], scheduled: ["Programmé", "Scheduled"],
   active: ["En cours", "Active"], interrupted: ["Interrompu", "Interrupted"], failed: ["En échec", "Failed"],
   cancelled: ["Annulé", "Cancelled"], success: ["Terminé", "Completed"], multiple: ["Plusieurs imports", "Multiple imports"],
  complete: ["Complet", "Complete"], estimated: ["Estimé", "Estimated"], partial: ["Partiel", "Partial"],
  unavailable: ["Indisponible", "Unavailable"], insufficient_data: ["Données insuffisantes", "Insufficient data"],
  available: ["Disponible", "Available"], reconfirm: ["À reconfirmer (sans registre)", "Reconfirm (no registry ID)"],
  suspended: ["Suspendue", "Suspended"], conflict: ["Conflit", "Conflict"], pending: ["Actualisation en cours", "Updating"],
  unallocated:["Non attribué","Unassigned"], mixed:["Direct et Recorder","Direct and Recorder"],
  mixed_unverified:["Provenances mixtes, non vérifiées","Mixed sources, unverified"],
  measured: ["Mesuré", "Measured"], live: ["Collecte locale", "Local collection"],
  recorder: ["Recorder · états HA", "Recorder · HA states"], statistics: ["Recorder · statistiques HA", "Recorder · HA statistics"],
  recorder_unverified: ["Couverture non vérifiée", "Unverified coverage"], estimated_power: ["Estimé par puissance", "Power estimate"],
  consolidated: ["Consolidé", "Consolidated"], enedis_simulated: ["Enedis simulé", "Simulated Enedis"],
   myelectricaldata:["MyElectricalData V2","MyElectricalData V2"], conso_api:["Conso API","Conso API"],
   myelectricaldata_curve:["Courbe MyElectricalData V2","MyElectricalData V2 curve"],
   conso_api_curve:["Courbe Conso API","Conso API curve"], file:["Import utilisateur","User import"],
   file_curve:["Courbe importée","Imported curve"], file_daily:["Journalier importé","Imported daily totals"],
   estimated_curve:["Courbe estimée ou non qualifiée","Estimated or unqualified curve"],
   corrected:["Corrigée","Corrected"], unqualified:["Qualité non vérifiée","Unverified quality"],
  future:["Futur","Future"],
  base: ["Base", "Flat rate"], hphc: ["HP/HC", "Peak/off-peak"], tempo: ["Tempo", "Tempo"],
  hc: ["Heures creuses", "Off-peak"], hp: ["Heures pleines", "Peak"], day: ["Jour", "Day"], week: ["Semaine", "Week"],
  month: ["Mois", "Month"], year: ["Année", "Year"], billing: ["Cycle de facturation", "Billing cycle"], custom: ["Personnalisée", "Custom"],
  energy: ["Énergie", "Energy"], subscription: ["Abonnement", "Subscription"], total: ["Total TTC", "Total incl. tax"],
  blue: ["Bleu", "Blue"], white: ["Blanc", "White"], red: ["Rouge", "Red"], forecast: ["Prévision", "Forecast"],
  concordant: ["Concordance", "Agreement"], divergent: ["Divergence", "Difference"],
  attested: ["Périmètre attesté", "Verified scope"], unproven_disjoint: ["Sources non prouvées disjointes", "Sources not proven disjoint"],
  unattested: ["Périmètre non attesté", "Unverified scope"], unattested_epoch: ["Époque non attestée", "Unverified source epoch"],
  inconsistent: ["Mesures incompatibles", "Inconsistent measurements"], inconsistent_tariff: ["Tarifs incompatibles", "Inconsistent tariffs"],
  energy_only: ["Énergie seule", "Energy only"], estimated_energy_only: ["Énergie estimée", "Estimated energy"],
  due: ["À payer", "Due"], credit: ["Crédit théorique", "Estimated credit"], balanced: ["Équilibré", "Balanced"],
  ha_snapshot: ["Instantané HA", "HA snapshot"], manual: ["Saisie manuelle", "Manual entry"],
  prior_year: ["Profil N−1", "Prior year"], recent_day_type: ["Jours récents comparables", "Recent comparable days"],
  prior_year_month: ["Jours comparables du mois N−1", "Comparable days of the prior-year month"],
  bounded_price: ["Bornes tarifaires", "Tariff bounds"], comparable_month: ["Jours comparables du mois", "Comparable days of the month"],
  recent_days: ["Moyenne récente", "Recent average"], grid_import: ["Soutirage réseau", "Grid import"], site_load: ["Charges du site", "Site loads"],
};
export function labelOf(key: string | null | undefined, lang: string): string {
  if (!key) return "—";
  if (labels[key]) return tr(lang, ...labels[key]);
  const tariff = /^(blue|white|red)_(hp|hc)$/.exec(key);
  if (tariff) return `${labelOf(tariff[1], lang)} · ${labelOf(tariff[2], lang)}`;
  if (key.startsWith("equipment:")) return tr(lang, "Équipement", "Device");
  if (key.startsWith("comparison:")) return tr(lang, "Comparateur", "Comparator");
  if (key.startsWith("tariff:")) return labelOf(key.split(":")[1], lang);
  return key;
}
export function arrange<T>(defaults: readonly T[], chosen?: readonly T[]) {
  return chosen ? [...new Set(chosen.filter(key => defaults.includes(key)))] : [...defaults];
}
export const safeColor = (value: unknown) => typeof value === "string" && /^#[\da-f]{6}$/i.test(value) ? value : undefined;
export const safeIcon = (value: unknown) => typeof value === "string" && /^[a-z0-9-]+:[a-z0-9-]+$/i.test(value) ? value : undefined;
export function civilLabel(range: Range, lang: string, period?: string) {
  if (!validRange(range)) return "—";
  const f = (props: Intl.DateTimeFormatOptions) => dateFormat(lang,{timeZone:"UTC", ...props});
  const a=civil(range.start), b=civil(addDays(range.end,-1));
  if(period==="month")return f({month:"long",year:"numeric"}).format(a);
  if(period==="year")return `${tr(lang,"Année","Year")} ${f({year:"numeric"}).format(a)}`;
  const format=f({day:"numeric",month:"long",year:"numeric"});
  return +a===+b?format.format(a):format.formatRange(a,b);
}
