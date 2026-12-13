import { safeIcon } from "./model.ts";
import type { Tab, Unit } from "./model.ts";
import { minuteOptions } from "./preferences.ts";

type Text = readonly [string, string];
export const indicatorNames = {
  power: ["Puissance active", "Active power"], hourly_cost: ["Coût instantané", "Instantaneous cost"],
  tariff: ["Tarif actuel", "Current tariff"], price: ["Prix du kWh", "Price per kWh"],
  next_tariff: ["Prochain changement tarifaire", "Next tariff change"], power_chart: ["Courbe de puissance", "Power chart"],
  availability: ["Disponibilité", "Availability"], spending: ["Dépenses", "Spending"], consumption: ["Consommation", "Consumption"],
  comparison: ["Comparaison", "Comparison"], enedis: ["Coche Enedis", "Enedis check"], chart: ["Graphique", "Chart"],
  breakdown: ["Ventilation tarifaire", "Tariff breakdown"], reliability: ["Détail de fiabilité", "Reliability detail"],
  stacked: ["Barres empilées", "Stacked bars"], legend: ["Légende", "Legend"],
  name: ["Nom de l’équipement ou du groupe", "Device or group name"], share: ["Part attestée", "Attested share"],
  settlement: ["Régularisation estimée", "Estimated settlement"], cycle_cost: ["Coût prévisionnel du cycle", "Forecast cycle cost"],
  payment_progress: ["Progression des versements", "Payment progress"], current_payment: ["Mensualité actuelle", "Current instalment"],
  recommended_payment: ["Mensualité conseillée", "Recommended instalment"], next_payment: ["Prochain prélèvement", "Next payment"],
  remaining: ["Dépenses restantes estimées", "Estimated remaining costs"],
} as const satisfies Record<string, Text>;
export type Indicator = keyof typeof indicatorNames;
export const cardKinds = ["live", "spending", "history", "equipment", "budget"] as const;
export type CardKind = typeof cardKinds[number];
export const cardDefinitions: Record<CardKind, {
  title: Text; icon: string; tab: Tab; indicators: readonly Indicator[]; defaults: readonly Indicator[];
}> = {
  live: {title:["Consommation en direct","Live consumption"], icon:"mdi:flash-outline", tab:"resume",
    indicators:["power","hourly_cost","tariff","price","next_tariff","power_chart","availability"],
    defaults:["power","hourly_cost","tariff","price","power_chart","availability"]},
  spending: {title:["Dépenses et consommation","Spending and consumption"], icon:"mdi:wallet-outline", tab:"historique",
    indicators:["spending","consumption","comparison","enedis","chart","breakdown","reliability"],
    defaults:["spending","consumption","comparison","enedis"]},
  history: {title:["Graphique historique","Historical chart"], icon:"mdi:chart-bar", tab:"historique",
    indicators:["comparison","stacked","legend"], defaults:["comparison","stacked","legend"]},
  equipment: {title:["Équipement ou groupe","Device or group"], icon:"mdi:power-plug-outline", tab:"equipements",
    indicators:["name","spending","consumption","comparison","chart","breakdown","share","reliability"],
    defaults:["name","spending","consumption","chart","reliability"]},
  budget: {title:["Budget","Budget"], icon:"mdi:scale-balance", tab:"contrat",
    indicators:["settlement","cycle_cost","payment_progress","current_payment","recommended_payment","next_payment","remaining"],
    defaults:["settlement","cycle_cost","current_payment","recommended_payment"]},
};
export const cardPeriods = ["day","yesterday","week","month","year","billing"] as const;
export type CardPeriod = typeof cardPeriods[number];
export const periodNames: Record<CardPeriod, Text> = {
  day: ["Aujourd’hui", "Today"], yesterday: ["Hier", "Yesterday"], week: ["Semaine", "Week"],
  month: ["Mois", "Month"], year: ["Année", "Year"], billing: ["Cycle de facturation", "Billing cycle"],
};
export const periodOptions = (kind: CardKind): readonly CardPeriod[] =>
  kind === "equipment" ? cardPeriods.filter(p => p !== "billing") : cardPeriods;

export const actionSlots = ["tap_action","double_tap_action","hold_action"] as const;
export type ActionSlot = typeof actionSlots[number];
export type CardAction = {action:"none"|"eleconomy"|"navigate"|"more-info"; navigation_path?: string; entity?: string};
export type CardOptions = {
  title: string; icon: string; show_title: boolean; show_icon: boolean; show_link: boolean;
  layout: "horizontal"|"vertical"; periods: CardPeriod[]; unit: Unit; minutes: number;
  asset: string; indicators: Indicator[]; entry_id: string; actions: Record<ActionSlot, CardAction>;
};

function actionOf(raw: unknown): CardAction {
  if (!raw || typeof raw !== "object") return {action:"none"};
  const {action, navigation_path, entity} = raw as Record<string, unknown>;
  if (action === "eleconomy") return {action};
  if (action === "navigate" && typeof navigation_path === "string" && /^\/(?![\/\\])[^\\\u0000-\u0020]*$/.test(navigation_path))
    return {action, navigation_path};
  if (action === "more-info" && typeof entity === "string" && /^[a-z0-9_]+\.[a-z0-9_]+$/.test(entity))
    return {action, entity};
  return {action:"none"};
}

export function optionsFor(kind: CardKind, raw: Record<string, unknown>): CardOptions {
  const def = cardDefinitions[kind], allowed = periodOptions(kind);
  const specified = Array.isArray(raw.periods) && kind==="spending" ? raw.periods : raw.period ? [raw.period] : null;
  const periods = specified ? [...new Set(specified.filter((p):p is CardPeriod=>allowed.includes(p as CardPeriod)))] :
    kind==="spending" ? ["day","month"] as CardPeriod[] : [kind==="history"?"week":"month"] as CardPeriod[];
  return {
    title: typeof raw.title === "string" ? raw.title.trim().slice(0,100) : "", icon: safeIcon(raw.icon) ?? def.icon,
    show_title: raw.show_title !== false, show_icon: raw.show_icon !== false, show_link: raw.show_link !== false,
    layout: raw.layout === "horizontal" ? "horizontal" : "vertical", periods,
    unit: raw.unit === "kWh" ? "kWh" : "€",
    minutes: typeof raw.minutes === "number" && minuteOptions.includes(raw.minutes) ? raw.minutes : 60,
    asset: typeof raw.asset === "string" ? raw.asset.slice(0,96) : "",
    entry_id: typeof raw.entry_id === "string" ? raw.entry_id.slice(0,64) : "",
    indicators: Array.isArray(raw.indicators) ? def.indicators.filter(i=>(raw.indicators as unknown[]).includes(i)) : [...def.defaults],
    actions: {tap_action:actionOf(raw.tap_action),double_tap_action:actionOf(raw.double_tap_action),hold_action:actionOf(raw.hold_action)},
  };
}
