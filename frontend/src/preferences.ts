import { arrange, periods, safeColor, safeIcon, validRange } from "./model.ts";
import type { Labels, Orientation, Period, Range, Unit } from "./model.ts";
import type { Appearance, Display, Group, Rank } from "./views.ts";
import type { IndicatorMode } from "./analysis-view.ts";

export const blocks = ["power","tariff","today","yesterday","month","year","history","devices","settlement"] as const;
export const available = [...blocks,"monthForecast","yearForecast","budget","sources","background"] as const;
export type Block = typeof available[number];
export const sizes = (key:Block) => key==="history" ? [8,6,12] : ["power","tariff","sources"].includes(key)
  ? [6,4,8,12] : ["devices","settlement"].includes(key) ? [4,6,8,12] : [3,4,6,12];
export const minuteOptions = [15,30,60,180,360,1440];
export interface Preferences {
  period: Period; unit: Unit; labels: Labels; orientation: Orientation;
  power: number; devices: Display; group: Group; rank: Rank; summary: Block[];
  appearance: Record<string, Appearance>; custom?: Range;
  equipmentPeriod: Exclude<Period,"billing">; reliabilityPeriod: "week" | "month";
  theme:"auto"|"dark"|"light"; compare:boolean; animations:boolean; widths:Partial<Record<Block,number>>;
  indicators: IndicatorMode;
}
const defaults: Preferences = {period:"week", unit:"€", labels:"auto", orientation:"auto", power:60,
  devices:"bars", group:"device", rank:"auto", summary:[...blocks], appearance:{},
  equipmentPeriod:"month", reliabilityPeriod:"week", indicators:"arrows",
  theme:"auto", compare:true, animations:true, widths:{}};
function oneOf<T>(value: unknown, values: readonly T[], fallback: T): T {
  return values.includes(value as T) ? value as T : fallback;
}
export function sanitizePrefs(value: unknown): Preferences {
  const p = value && typeof value === "object" ? value as Partial<Preferences> : {};
  const appearance: Record<string,Appearance> = {};
  for (const [id,v] of Object.entries(p.appearance ?? {}).slice(0,128)) {
    if (/^equipment:[a-f0-9]{24}$/.test(id) && v && typeof v === "object") appearance[id] = {
      name: typeof v.name === "string" ? v.name.slice(0,80) : undefined, icon:safeIcon(v.icon),
      color:safeColor(v.color), hidden:v.hidden === true,
    };
  }
  const summary=arrange(available,Array.isArray(p.summary)?p.summary:blocks);
  return {
    theme:oneOf(p.theme,["auto","dark","light"],"auto"), compare:p.compare!==false, animations:p.animations!==false,
    widths:Object.fromEntries(available.filter(b=>sizes(b).includes(p.widths?.[b]??0)).map(b=>[b,p.widths![b]])),
    period: oneOf(p.period,periods,defaults.period), unit: oneOf(p.unit,["€","kWh"],defaults.unit),
    labels: oneOf(p.labels,["auto","always","never"],defaults.labels),
    orientation: oneOf(p.orientation,["auto","horizontal","tilted"],defaults.orientation),
    power: oneOf(p.power,minuteOptions,defaults.power),
    devices: oneOf(p.devices,["bars","list","ring","cards"],defaults.devices),
    equipmentPeriod: oneOf(p.equipmentPeriod,["day","week","month","year","custom"],defaults.equipmentPeriod),
    reliabilityPeriod: oneOf(p.reliabilityPeriod,["week","month"],defaults.reliabilityPeriod),
    group: oneOf(p.group,["device","room","category"],defaults.group),
    rank: oneOf(p.rank,["auto","cost","energy","name","change"],defaults.rank),
    indicators: oneOf(p.indicators,["amounts","arrows","neutral"],defaults.indicators),
    summary: summary.length?summary:[...blocks], appearance,
    custom: p.custom && validRange(p.custom) ? {start:p.custom.start,end:p.custom.end} : undefined,
  };
}
const key = (id: string) => `eleconomy.display.v1.${id}`;
export function readPrefs(id: string): Preferences {
  try { return sanitizePrefs(JSON.parse(localStorage.getItem(key(id)) ?? "null")); }
  catch { return sanitizePrefs(null); }
}
export function writePrefs(id: string, value: Preferences) {
  try { localStorage.setItem(key(id),JSON.stringify(sanitizePrefs(value))); }
  catch { /* Display still works with in-memory preferences. */ }
}
